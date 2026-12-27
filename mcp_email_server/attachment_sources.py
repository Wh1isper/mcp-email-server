"""Policy and bounded reads for caller-supplied attachments on the server host."""

import json
import os
import stat
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from mcp_email_server.application.limits import APPLICATION_LIMITS, validate_controlled_string
from mcp_email_server.windows_security import (
    WindowsSecurityError,
    read_attachment_source,
    validate_attachment_source_path,
)

LocalAttachmentAccess = Literal["disabled", "restricted", "unrestricted"]
MAX_ATTACHMENT_SOURCE_DIRECTORIES = 16


def parse_local_attachment_access(value: object) -> LocalAttachmentAccess:
    if value not in ("disabled", "restricted", "unrestricted"):
        raise ValueError("local_attachment_access must be disabled, restricted, or unrestricted")
    return cast(LocalAttachmentAccess, value)


def _attachment_path(value: str) -> Path:
    validate_controlled_string(
        value, field_name="attachment path", maximum_bytes=APPLICATION_LIMITS.attachment_path_bytes
    )
    path = Path(value)
    if not path.parts or ".." in path.parts or (os.name != "nt" and path.anchor == "//"):
        raise ValueError("Attachment paths must not use parent traversal")
    if os.name == "nt":
        try:
            validate_attachment_source_path(path)
        except WindowsSecurityError:
            raise ValueError("Attachment path is not an ordinary Windows path") from None
    elif sys.platform == "darwin" and path.is_absolute() and path.parts[1:2] in {("tmp",), ("var",)}:
        # These are the standard macOS aliases. Never resolve a caller-selected link.
        path = Path("/private", *path.parts[1:])
    return path


def _relative_parts(path: Path, root: Path) -> tuple[str, ...] | None:
    # Honor exact directory-component spelling below the Windows drive: an NTFS
    # directory can opt into case-sensitive lookup. A drive letter is not a name.
    if path.anchor.casefold() != root.anchor.casefold() or path.parts[1 : len(root.parts)] != root.parts[1:]:
        return None
    return path.parts[len(root.parts) :]


def normalize_source_directories(values: object) -> tuple[str, ...]:
    if not isinstance(values, (tuple, list)) or len(values) > MAX_ATTACHMENT_SOURCE_DIRECTORIES:
        raise ValueError(
            f"attachment_source_directories must be a list of at most {MAX_ATTACHMENT_SOURCE_DIRECTORIES} paths"
        )
    roots: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Attachment source directories must be absolute server paths")  # noqa: TRY004 - validation contract
        path = _attachment_path(value)
        if not path.is_absolute() or (os.name == "nt" and path == Path(path.anchor)):
            raise ValueError("Attachment source directories must be absolute server directories")
        if os.name == "nt":
            path = Path(path.anchor.upper(), *path.parts[1:])
        normalized = os.fspath(path)
        if normalized not in roots:
            roots.append(normalized)
    return tuple(roots)


def parse_source_directories_json(value: str) -> tuple[str, ...]:
    try:
        values = json.loads(value)
    except ValueError:
        raise ValueError("attachment_source_directories must be a JSON array of absolute server paths") from None
    return normalize_source_directories(values)


@dataclass(frozen=True)
class AttachmentSourcePolicy:
    access: LocalAttachmentAccess = "unrestricted"
    directories: tuple[str, ...] = ()
    account_directories: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        parse_local_attachment_access(self.access)
        object.__setattr__(self, "directories", normalize_source_directories(self.directories))
        if self.account_directories is not None:
            object.__setattr__(self, "account_directories", normalize_source_directories(self.account_directories))
        if self.access == "unrestricted" and self.directories:
            raise ValueError("Unrestricted local attachment access cannot specify global source directories")
        if self.access == "restricted" and not self.directories:
            raise ValueError("Restricted local attachment access requires at least one source directory")

    def _roots(self) -> tuple[Path, ...] | None:
        if self.access == "disabled":
            return ()
        global_roots = tuple(map(Path, self.directories))
        if self.account_directories is None:
            return global_roots if self.access == "restricted" else None
        account_roots = tuple(map(Path, self.account_directories))
        if self.access == "unrestricted":
            return account_roots
        return tuple(
            path for path in account_roots if any(_relative_parts(path, root) is not None for root in global_roots)
        )

    def require_enabled(self) -> None:
        if self._roots() == ():
            raise PermissionError("Local attachment files are disabled by policy")

    def resolve(self, value: str) -> Path:
        self.require_enabled()
        roots = self._roots()
        path = _attachment_path(value)
        if not path.is_absolute():
            if roots is None:
                return _attachment_path(os.fspath(Path.cwd() / path))
            if len(roots) != 1:
                raise PermissionError(
                    "Local attachments require an absolute path when multiple source directories apply"
                )
            path = roots[0] / path
        if roots is None:
            return path
        for root in roots:
            relative = _relative_parts(path, root)
            if relative:
                return root.joinpath(*relative)
        raise PermissionError("Local attachment path is outside the allowed source directories")


@dataclass(frozen=True)
class LoadedAttachment:
    name: str
    content: bytes


_POSIX_READS_SUPPORTED = all(hasattr(os, flag) for flag in ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK")) and {
    os.open,
    os.stat,
}.issubset(os.supports_dir_fd)


def _read_posix_file(path: Path, maximum: int) -> bytes:
    if not _POSIX_READS_SUPPORTED:
        raise PermissionError("Secure local attachment reads are unavailable on this platform")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, directory_flags)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        before = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Attachment path is not a file")
        if before.st_nlink != 1:
            raise PermissionError("Local attachment has an unsafe file identity")
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(descriptor, "rb") as source:
            opened = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_nlink != 1
                or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
            ):
                raise PermissionError("Local attachment has an unsafe file identity")
            if opened.st_size > maximum:
                raise ValueError(f"an attachment exceeds {maximum} bytes")
            return source.read(maximum + 1)
    finally:
        os.close(parent)


def load_local_attachments(
    names: Sequence[str],
    policy: AttachmentSourcePolicy | None = None,
    *,
    maximum_file_bytes: int = APPLICATION_LIMITS.attachment_bytes,
    maximum_total_bytes: int = APPLICATION_LIMITS.total_attachment_bytes,
) -> tuple[LoadedAttachment, ...]:
    if not names:
        return ()
    policy = policy if policy is not None else AttachmentSourcePolicy()
    # Authorize every requested path before opening any of them; never try roots
    # in order of existence. Keep the count limit for direct provider callers.
    policy.require_enabled()
    if len(names) > APPLICATION_LIMITS.attachments:
        raise ValueError("Too many local attachments")
    paths = tuple(map(policy.resolve, names))
    attachments: list[LoadedAttachment] = []
    total = 0
    for path in paths:
        if not path.name:
            raise ValueError("Attachment path is not a file")
        try:
            content = (
                read_attachment_source(path, maximum_file_bytes)
                if os.name == "nt"
                else _read_posix_file(path, maximum_file_bytes)
            )
        except FileNotFoundError:
            raise FileNotFoundError("Attachment file not found") from None
        except WindowsSecurityError:
            raise PermissionError("Local attachment could not be opened safely") from None
        except OSError:
            raise PermissionError("Local attachment could not be opened safely") from None
        if len(content) > maximum_file_bytes:
            raise ValueError(f"an attachment exceeds {maximum_file_bytes} bytes")
        total += len(content)
        if total > maximum_total_bytes:
            raise ValueError(f"attachments exceed {maximum_total_bytes} bytes in total")
        attachments.append(LoadedAttachment(path.name, content))
    return tuple(attachments)
