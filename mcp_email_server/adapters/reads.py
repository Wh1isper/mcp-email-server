from __future__ import annotations

import asyncio
import contextlib
import errno
import os
import re
import secrets
import stat
import unicodedata
from pathlib import Path
from typing import Any

from mcp_email_server.adapters.authority import resolve_local_account
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.management import BindingRole
from mcp_email_server.application.metadata import RuntimeMode
from mcp_email_server.application.reads import (
    AttachmentPayload,
    DownloadAttachmentCommand,
    GetEmailContentQuery,
    ListMailboxesQuery,
    ReadAccountSnapshot,
    ReadProviderAccess,
    ReadProviderError,
)
from mcp_email_server.config import EmailSettings
from mcp_email_server.emails.classic import ClassicEmailHandler
from mcp_email_server.emails.content_view import local_stdio_read
from mcp_email_server.emails.headers import ContentHeaderLimitError, content_headers_size
from mcp_email_server.emails.models import (
    EmailBodyResponse,
    EmailContentBatchResponse,
    MailboxInfo,
)
from mcp_email_server.emails.revision import account_fingerprint
from mcp_email_server.imap_keywords import ImapKeywordRegistry
from mcp_email_server.windows_security import (
    WindowsSecurityError,
    preflight_artifact_destination,
    windows_security_supported,
    write_attachment,
)


class ClassicReadProvider:
    """Adapt classic IMAP reads without consulting global settings."""

    def __init__(self, handler: ClassicEmailHandler) -> None:
        self._handler = handler

    async def list_mailboxes(self, query: ListMailboxesQuery) -> list[MailboxInfo]:
        try:
            return await self._handler.list_mailboxes(query.pattern, query.reference)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise ReadProviderError("provider_failure: mailbox discovery failed") from None

    async def get_content(  # noqa: C901 - per-message outcomes and running response budgets
        self,
        query: GetEmailContentQuery,
        account: ReadAccountSnapshot,
    ) -> EmailContentBatchResponse:
        emails: list[EmailBodyResponse] = []
        failed_ids: list[str] = []
        aggregate_body_bytes = 0
        aggregate_header_bytes = 0
        aggregate_serialized_email_bytes = 0
        for email_id in query.email_ids:
            try:
                email_data = await self._handler.incoming_client.get_email_body_by_id(
                    email_id,
                    query.mailbox,
                    False,
                    allowed_senders=list(account.allowed_senders),
                    body_offset=query.body_offset,
                    max_body_length=query.max_body_length,
                    include_headers=query.include_headers,
                    include_html=query.include_html,
                    include_attachment_details=query.include_attachment_details,
                    enable_pgp_decryption=account.enable_pgp_decryption and local_stdio_read.get(),
                )
                if not email_data:
                    failed_ids.append(email_id)
                    continue
                email = EmailBodyResponse(
                    email_id=email_data["email_id"],
                    message_id=email_data.get("message_id"),
                    in_reply_to=email_data.get("in_reply_to"),
                    references=email_data.get("references"),
                    subject=email_data["subject"],
                    sender=email_data["from"],
                    to=email_data.get("to_addresses", []),
                    cc=email_data.get("cc", []),
                    bcc=email_data.get("bcc", []),
                    reply_to=email_data.get("reply_to"),
                    has_html=email_data.get("has_html", False),
                    revision=email_data.get("revision"),
                    flags=[flag for flag in email_data.get("_flags", []) if flag.startswith("\\")],
                    date=email_data["date"],
                    body=email_data["body"],
                    html_body=email_data.get("html_body"),
                    headers=email_data.get("headers", []),
                    attachments=email_data["attachments"],
                    attachment_details=email_data.get("attachment_details"),
                    links=email_data.get("links", []),
                    calendar_events=email_data.get("calendar_events", []),
                    pgp_status=email_data.get("pgp_status"),
                    provider_keywords=[
                        flag
                        for flag in email_data.get("_flags", [])
                        if isinstance(flag, str) and not flag.startswith("\\")
                    ],
                )
                selected_header_bytes = content_headers_size(email.headers, APPLICATION_LIMITS)
            except asyncio.CancelledError:
                raise
            except ContentHeaderLimitError as exc:
                raise ReadProviderError(str(exc)) from None
            except Exception:
                failed_ids.append(email_id)
                continue
            body_bytes = len(email.body.encode("utf-8"))
            if body_bytes > APPLICATION_LIMITS.body_bytes:
                raise ReadProviderError(f"limit_exceeded: an email body exceeds {APPLICATION_LIMITS.body_bytes} bytes")
            html_bytes = len(email.html_body.encode("utf-8")) if email.html_body is not None else 0
            if html_bytes > APPLICATION_LIMITS.body_bytes:
                raise ReadProviderError(
                    f"limit_exceeded: an email HTML body exceeds {APPLICATION_LIMITS.body_bytes} bytes"
                )
            aggregate_body_bytes += body_bytes + html_bytes
            if aggregate_body_bytes > APPLICATION_LIMITS.aggregate_body_bytes:
                raise ReadProviderError(
                    f"limit_exceeded: email bodies exceed {APPLICATION_LIMITS.aggregate_body_bytes} bytes in total"
                )
            thread_header_sizes = [
                len(value.encode("utf-8")) for value in (email.in_reply_to, email.references) if value is not None
            ]
            if any(size > APPLICATION_LIMITS.header_bytes for size in thread_header_sizes):
                raise ReadProviderError(
                    f"limit_exceeded: an email thread header exceeds {APPLICATION_LIMITS.header_bytes} bytes"
                )
            aggregate_header_bytes += (
                selected_header_bytes
                + len(email.email_id.encode("utf-8"))
                + len((email.message_id or "").encode("utf-8"))
                + len((email.in_reply_to or "").encode("utf-8"))
                + len((email.references or "").encode("utf-8"))
                + len(email.subject.encode("utf-8"))
                + len(email.sender.encode("utf-8"))
                + sum(len(value.encode("utf-8")) for value in (*email.to, *email.cc))
                + email.attachment_metadata_size()
            )
            if aggregate_header_bytes > APPLICATION_LIMITS.aggregate_header_bytes:
                raise ReadProviderError(
                    f"limit_exceeded: email headers exceed {APPLICATION_LIMITS.aggregate_header_bytes} bytes in total"
                )
            # Serialized email entries, including links and calendar events, are a lower bound for the full batch.
            aggregate_serialized_email_bytes += len(email.model_dump_json().encode("utf-8"))
            if aggregate_serialized_email_bytes > APPLICATION_LIMITS.spill_file_bytes:
                raise ReadProviderError(
                    f"limit_exceeded: content result exceeds {APPLICATION_LIMITS.spill_file_bytes} spill bytes"
                )
            emails.append(email)
        return EmailContentBatchResponse(
            mailbox=query.mailbox,
            emails=emails,
            requested_count=len(query.email_ids),
            retrieved_count=len(emails),
            failed_ids=failed_ids,
        )

    async def fetch_attachment(
        self,
        command: DownloadAttachmentCommand,
        account: ReadAccountSnapshot,
    ) -> AttachmentPayload:
        try:
            result = await self._handler.incoming_client.fetch_attachment(
                command.email_id,
                command.attachment_name,
                command.mailbox or "INBOX",
                allowed_senders=list(account.allowed_senders),
                attachment_id=command.attachment_id,
                enable_pgp_decryption=account.enable_pgp_decryption and local_stdio_read.get(),
            )
        except asyncio.CancelledError:
            raise
        except (PermissionError, ValueError):
            raise
        except Exception:
            raise ReadProviderError("provider_failure: attachment download failed") from None
        content = result["content"]
        if not isinstance(content, bytes):
            raise ReadProviderError("provider_failure: attachment content is invalid")
        return AttachmentPayload(
            email_id=result["email_id"],
            attachment_name=result["attachment_name"],
            mime_type=result["mime_type"],
            content=content,
            decrypted=result.get("decrypted") is True,
        )


# POSIX-only attributes are absent from Windows typeshed stubs. Keep that
# dynamic boundary inside this platform adapter.
_posix_os: Any = os


_SECURE_ATTACHMENT_WRITES_SUPPORTED = (
    os.name == "posix"
    and hasattr(os, "O_DIRECTORY")
    and hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "geteuid")
    and all(operation in os.supports_dir_fd for operation in (os.mkdir, os.open, os.rename, os.stat, os.unlink))
    and os.stat in os.supports_follow_symlinks
) or (os.name == "nt" and windows_security_supported())

_DEFAULT_ATTACHMENT_DIRECTORY = "mcp-email-server"
_DEFAULT_FILENAME_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_DOWNLOADS_FOLDER_ID = "{374DE290-123F-4565-9164-39C4925E467B}"

if os.name == "nt":  # pragma: win32 cover
    import winreg as _winreg
else:
    _winreg = None
winreg: Any = _winreg


def _truncate_utf8(value: str, maximum_bytes: int) -> str:
    encoded = value.encode("utf-8")
    if len(encoded) <= maximum_bytes:
        return value
    return encoded[:maximum_bytes].decode("utf-8", errors="ignore")


def _safe_default_filename(attachment_name: str) -> str:
    normalized = unicodedata.normalize("NFC", attachment_name)
    without_controls = "".join(
        "_" if unicodedata.category(character) in {"Cc", "Cf", "Cs"} else character for character in normalized
    )
    cleaned = _DEFAULT_FILENAME_INVALID.sub("_", without_controls).strip(" .")
    if not cleaned:
        cleaned = "attachment"
    suffix = Path(cleaned).suffix
    if len(suffix.encode("utf-8")) > 24:
        suffix = ""
    stem = cleaned[: -len(suffix)] if suffix else cleaned
    stem = _truncate_utf8(stem.rstrip(" ."), 160).rstrip(" .") or "attachment"
    return f"{stem}-{secrets.token_hex(16)}{suffix}"


def _windows_downloads_registry_value() -> tuple[object, int] | None:
    if winreg is None:
        return None
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            result = winreg.QueryValueEx(key, _WINDOWS_DOWNLOADS_FOLDER_ID)
    except OSError:
        return None
    if not isinstance(result, tuple) or len(result) != 2 or not isinstance(result[1], int):
        return None
    return result


def _default_downloads_directory() -> Path:
    if os.name == "nt" and winreg is not None:  # pragma: no cover - native Windows CI
        entry = _windows_downloads_registry_value()
        if entry is not None:
            value, value_type = entry
            if isinstance(value, str) and value_type in {winreg.REG_SZ, winreg.REG_EXPAND_SZ}:
                try:
                    expanded = Path(os.path.expandvars(value)).expanduser()
                except (OSError, ValueError):
                    pass
                else:
                    if expanded.is_absolute():
                        return expanded
    return Path.home() / "Downloads"


def _resolve_artifact_destination(save_path: str | None, attachment_name: str) -> Path:
    try:
        requested = (
            Path(save_path).expanduser()
            if save_path is not None
            else _default_downloads_directory()
            / _DEFAULT_ATTACHMENT_DIRECTORY
            / _safe_default_filename(attachment_name)
        )
        return Path(os.path.abspath(requested))
    except (OSError, RuntimeError, ValueError) as exc:
        raise PermissionError("Attachment destination could not be resolved") from exc


class LocalArtifactWriter:
    """Resolve and securely write an explicit or default local artifact path."""

    @staticmethod
    def _validate_directory(descriptor: int) -> None:
        metadata = os.fstat(descriptor)
        if not stat.S_ISDIR(metadata.st_mode):
            raise PermissionError("Attachment destination parent is unsafe")
        writable_by_others = stat.S_IMODE(metadata.st_mode) & 0o022
        if writable_by_others and not (metadata.st_mode & stat.S_ISVTX):
            raise PermissionError("Attachment destination parent permissions are unsafe")
        current_uid = _posix_os.geteuid()
        if metadata.st_uid not in {0, current_uid}:
            raise PermissionError("Attachment destination parent ownership is unsafe")

    @staticmethod
    def _open_posix_parent(path: Path) -> int:
        """Open every parent through pinned no-follow directory descriptors."""
        directory_flags = os.O_RDONLY | _posix_os.O_DIRECTORY | _posix_os.O_NOFOLLOW
        directory_descriptor = os.open(path.anchor, directory_flags)
        try:
            LocalArtifactWriter._validate_directory(directory_descriptor)
            relative_parent = path.parent.relative_to(Path(path.anchor))
            for component in relative_parent.parts:
                child_descriptor = -1
                try:
                    try:
                        child_descriptor = os.open(
                            component,
                            directory_flags,
                            dir_fd=directory_descriptor,
                        )
                    except FileNotFoundError:
                        # Another preflight may create the same component first.
                        # Reopen it through the pinned no-follow descriptor and
                        # apply the full validation below.
                        with contextlib.suppress(FileExistsError):
                            os.mkdir(component, mode=0o700, dir_fd=directory_descriptor)
                        child_descriptor = os.open(
                            component,
                            directory_flags,
                            dir_fd=directory_descriptor,
                        )
                    LocalArtifactWriter._validate_directory(child_descriptor)
                except PermissionError:
                    if child_descriptor >= 0:
                        os.close(child_descriptor)
                    raise
                except OSError as exc:
                    if child_descriptor >= 0:
                        os.close(child_descriptor)
                    raise PermissionError("Attachment destination parent is unsafe") from exc
                os.close(directory_descriptor)
                directory_descriptor = child_descriptor
            result = directory_descriptor
            directory_descriptor = -1
            return result
        finally:
            if directory_descriptor >= 0:
                os.close(directory_descriptor)

    @staticmethod
    def _validate_existing_target(parent_descriptor: int, name: str) -> None:
        try:
            metadata = os.stat(name, dir_fd=parent_descriptor, follow_symlinks=False)
        except FileNotFoundError:
            return
        if not stat.S_ISREG(metadata.st_mode):
            raise PermissionError("Attachment destination must be a regular file")
        if metadata.st_uid != _posix_os.geteuid() or metadata.st_nlink != 1:
            raise PermissionError("Attachment destination identity is unsafe")
        if stat.S_IMODE(metadata.st_mode) & 0o077:
            raise PermissionError("Attachment destination permissions are unsafe")

    @staticmethod
    def _validate_written_file(metadata: os.stat_result, *, expected_size: int) -> None:
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise PermissionError("Attachment destination must be a regular file")
        if metadata.st_uid != _posix_os.geteuid() or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise PermissionError("Attachment destination identity is unsafe")
        if metadata.st_size != expected_size:
            raise PermissionError("Attachment destination size verification failed")

    @staticmethod
    def _write_posix(path: Path, content: bytes) -> None:
        parent_descriptor = LocalArtifactWriter._open_posix_parent(path)
        temporary_name = f".mcp-email-attachment-{secrets.token_hex(16)}.tmp"
        descriptor = -1
        temporary_identity: tuple[int, int] | None = None
        try:
            LocalArtifactWriter._validate_existing_target(parent_descriptor, path.name)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _posix_os.O_NOFOLLOW
            if hasattr(os, "O_NONBLOCK"):
                flags |= _posix_os.O_NONBLOCK
            descriptor = os.open(temporary_name, flags, 0o600, dir_fd=parent_descriptor)
            opened = os.fstat(descriptor)
            temporary_identity = (opened.st_dev, opened.st_ino)
            LocalArtifactWriter._validate_written_file(opened, expected_size=0)
            with os.fdopen(descriptor, "wb") as destination:
                descriptor = -1
                destination.write(content)
                destination.flush()
                os.fsync(destination.fileno())
                written = os.fstat(destination.fileno())
            LocalArtifactWriter._validate_written_file(written, expected_size=len(content))
            # Re-check overwrite authority immediately before the atomic replace.
            LocalArtifactWriter._validate_existing_target(parent_descriptor, path.name)
            os.replace(
                temporary_name,
                path.name,
                src_dir_fd=parent_descriptor,
                dst_dir_fd=parent_descriptor,
            )
            final = os.stat(path.name, dir_fd=parent_descriptor, follow_symlinks=False)
            if (final.st_dev, final.st_ino) != temporary_identity:
                raise PermissionError("Attachment destination identity changed during write")
            LocalArtifactWriter._validate_written_file(final, expected_size=len(content))
            os.fsync(parent_descriptor)
            temporary_identity = None
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary_identity is not None:
                try:
                    current = os.stat(temporary_name, dir_fd=parent_descriptor, follow_symlinks=False)
                    if (current.st_dev, current.st_ino) == temporary_identity:
                        os.unlink(temporary_name, dir_fd=parent_descriptor)
                except FileNotFoundError:
                    pass
            os.close(parent_descriptor)

    @staticmethod
    def _preflight(save_path: str | None, attachment_name: str) -> str:
        path = _resolve_artifact_destination(save_path, attachment_name)
        if not _SECURE_ATTACHMENT_WRITES_SUPPORTED:
            raise PermissionError(
                "Attachment download is unavailable because this platform cannot enforce secure destination traversal"
            )
        try:
            if os.name == "nt":  # pragma: no cover - native Windows CI
                preflight_artifact_destination(path)
                return path.as_posix()
            parent_descriptor = LocalArtifactWriter._open_posix_parent(path)
            try:
                LocalArtifactWriter._validate_existing_target(parent_descriptor, path.name)
            finally:
                os.close(parent_descriptor)
            return path.as_posix()
        except PermissionError:
            raise
        except (OSError, WindowsSecurityError) as exc:
            raise PermissionError("Attachment destination parent is unsafe") from exc

    async def preflight(self, save_path: str | None, attachment_name: str) -> str:
        return await asyncio.to_thread(self._preflight, save_path, attachment_name)

    @staticmethod
    def _write(save_path: str, payload: AttachmentPayload) -> str:
        path = Path(os.path.abspath(Path(save_path).expanduser()))
        if not _SECURE_ATTACHMENT_WRITES_SUPPORTED:
            raise PermissionError(
                "Attachment download is unavailable because this platform cannot enforce secure destination traversal"
            )
        try:
            if os.name == "nt":  # pragma: no cover - native Windows CI
                write_attachment(path, payload.content)
            else:
                LocalArtifactWriter._write_posix(path, payload.content)
        except PermissionError:
            raise
        except (OSError, WindowsSecurityError) as exc:
            if isinstance(exc, OSError) and exc.errno in {errno.EISDIR, errno.ELOOP, errno.ENODEV, errno.ENXIO}:
                raise PermissionError("Attachment destination must be a regular file") from exc
            raise PermissionError("Attachment destination could not be written") from exc
        return path.as_posix()

    async def write(self, save_path: str, payload: AttachmentPayload) -> str:
        return await asyncio.to_thread(self._write, save_path, payload)


class LocalReadBackend:
    """Resolve fresh selected authority and construct read providers."""

    @staticmethod
    def _resolve(
        account_name: str,
        *,
        roles: tuple[BindingRole, ...] = (),
        expected_mode: RuntimeMode | None = None,
    ) -> tuple[EmailSettings, ReadAccountSnapshot]:
        resolved = (
            resolve_local_account(account_name, roles=roles, expected_mode=expected_mode)
            if roles
            else resolve_local_account(account_name, expected_mode=expected_mode)
        )
        return (
            resolved.account,
            ReadAccountSnapshot(
                account_name=resolved.account.account_name,
                mode=resolved.mode,
                allowed_senders=tuple(resolved.settings.allowed_senders),
                enable_attachment_download=resolved.settings.enable_attachment_download,
                enable_attachment_content=resolved.settings.enable_attachment_content,
                enable_pgp_decryption=resolved.settings.enable_pgp_decryption,
                tag_registry=ImapKeywordRegistry.from_tags(resolved.account.tags),
                drafts_mailbox=resolved.account.drafts_mailbox,
                incoming_fingerprint=account_fingerprint(
                    resolved.account.account_name,
                    resolved.account.incoming.host,
                    resolved.account.incoming.port,
                    resolved.account.incoming.user_name,
                ),
            ),
        )

    def resolve(
        self,
        account_name: str,
        *,
        expected_mode: RuntimeMode | None = None,
    ) -> ReadAccountSnapshot:
        return self._resolve(account_name, expected_mode=expected_mode)[1]

    def open(self, account_name: str, *, expected_mode: RuntimeMode) -> ReadProviderAccess:
        account, snapshot = self._resolve(
            account_name,
            roles=("incoming",),
            expected_mode=expected_mode,
        )
        return ReadProviderAccess(
            account=snapshot,
            provider=ClassicReadProvider(ClassicEmailHandler(account)),
        )
