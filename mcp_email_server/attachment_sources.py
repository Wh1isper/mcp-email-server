"""Policy and bounded reads for caller-supplied attachments on the server host."""

import json
import os
import stat
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

from mcp_email_server.application.limits import APPLICATION_LIMITS, validate_controlled_string
from mcp_email_server.windows_security import (
    WindowsSecurityError,
    read_attachment_source,
    validate_attachment_source_path,
)

LocalAttachmentAccess = Literal["disabled", "restricted", "unrestricted"]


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


def _path_key(path: Path) -> tuple[str, ...]:
    # NTFS directories can opt into case-sensitive lookup; fold only the drive.
    return (path.anchor.upper(), *path.parts[1:])


def _under_source_root(path: tuple[str, ...], roots: frozenset[tuple[str, ...]], *, include_self: bool = False) -> bool:
    # Check component prefixes against the index, not each configured directory.
    stop = len(path) + int(include_self)
    return any(path[:length] in roots for length in range(1, stop))


def normalize_source_directories(values: object) -> tuple[str, ...]:
    if not isinstance(values, (tuple, list)):
        raise ValueError("attachment_source_directories must be a list of absolute server paths")  # noqa: TRY004 - validation contract
    roots: dict[str, None] = {}
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Attachment source directories must be absolute server paths")  # noqa: TRY004 - validation contract
        path = _attachment_path(value)
        if not path.is_absolute() or (os.name == "nt" and path == Path(path.anchor)):
            raise ValueError("Attachment source directories must be absolute server directories")
        if os.name == "nt":
            path = Path(path.anchor.upper(), *path.parts[1:])
        roots[os.fspath(path)] = None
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
    _effective_roots: frozenset[tuple[str, ...]] | None = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        parse_local_attachment_access(self.access)
        object.__setattr__(self, "directories", normalize_source_directories(self.directories))
        if self.account_directories is not None:
            object.__setattr__(self, "account_directories", normalize_source_directories(self.account_directories))
        if self.access == "unrestricted" and self.directories:
            raise ValueError("Unrestricted local attachment access cannot specify global source directories")
        if self.access == "restricted" and not self.directories:
            raise ValueError("Restricted local attachment access requires at least one source directory")
        object.__setattr__(self, "_effective_roots", self._index_roots())

    def _index_roots(self) -> frozenset[tuple[str, ...]] | None:
        if self.access == "disabled":
            return frozenset()
        global_roots = frozenset(_path_key(Path(root)) for root in self.directories)
        if self.account_directories is None:
            return global_roots if self.access == "restricted" else None
        account_roots = (_path_key(Path(root)) for root in self.account_directories)
        if self.access == "unrestricted":
            return frozenset(account_roots)
        return frozenset(root for root in account_roots if _under_source_root(root, global_roots, include_self=True))

    def require_enabled(self) -> None:
        if self._effective_roots is not None and not self._effective_roots:
            raise PermissionError("Local attachment files are disabled by policy")

    def resolve(self, value: str) -> Path:
        self.require_enabled()
        roots = self._effective_roots
        path = _attachment_path(value)
        if not path.is_absolute():
            if roots is None:
                return _attachment_path(os.fspath(Path.cwd() / path))
            if len(roots) != 1:
                raise PermissionError(
                    "Local attachments require an absolute path when multiple source directories apply"
                )
            return Path(*next(iter(roots)), *path.parts)
        if roots is None or _under_source_root(_path_key(path), roots):
            return path
        raise PermissionError("Local attachment path is outside the allowed source directories")


@dataclass(frozen=True)
class LoadedAttachment:
    name: str
    content: bytes


_O_DIRECTORY: int | None = getattr(os, "O_DIRECTORY", None)
_O_NOFOLLOW: int | None = getattr(os, "O_NOFOLLOW", None)
_O_NONBLOCK: int | None = getattr(os, "O_NONBLOCK", None)
_POSIX_DIR_FD_SUPPORTED = {os.open, os.stat}.issubset(os.supports_dir_fd)


def _read_posix_file(path: Path, maximum: int) -> bytes:
    if not _POSIX_DIR_FD_SUPPORTED or _O_DIRECTORY is None or _O_NOFOLLOW is None or _O_NONBLOCK is None:
        raise PermissionError("Secure local attachment reads are unavailable on this platform")
    directory_flags = os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW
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
        descriptor = os.open(path.name, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK, dir_fd=parent)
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
