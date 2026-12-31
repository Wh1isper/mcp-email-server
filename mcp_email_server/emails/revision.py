"""Stateless optimistic-concurrency observations for a specific IMAP message."""

import json
import re
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

MailboxRole = Literal["drafts", "sent", "archive", "junk"]
MAX_REVISION_CHARS = 8192
_UIDVALIDITY = re.compile(rb"(?:\* )?(?:OK )?\[UIDVALIDITY ([0-9]{1,10})\](?: |$)", re.I)
_SYSTEM_FLAGS = frozenset({rb"\answered", rb"\deleted", rb"\draft", rb"\flagged", rb"\recent", rb"\seen"})
_PERMANENTFLAGS = re.compile(rb"(?:\* )?(?:OK )?\[PERMANENTFLAGS \(([^)]*)\)\]", re.I)


class DraftConflictError(ValueError):
    """The requested draft does not match the caller's IMAP observation."""

    def __init__(self, uid: str | None = None) -> None:
        draft = f"draft UID {uid}" if uid is not None else "draft"
        super().__init__(
            f"conflict: {draft} changed or is no longer available (edits from another client in IMAP typically create a new UID); "
            "no changes made. Call list_emails_metadata(mailbox_role='drafts') to find the latest draft UID, "
            "read it with get_emails_content(mailbox_role='drafts', include_html=true), and merge before retrying."
        )


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def _base64url(value: bytes) -> str:
    return urlsafe_b64encode(value).decode("ascii").rstrip("=")


def account_fingerprint(account: str, host: str, port: int, username: str) -> str:
    return _base64url(sha256(_canonical_json([account, host.casefold(), port, username])).digest())


def canonical_mailbox(mailbox: str) -> str:
    return "INBOX" if mailbox.casefold() == "inbox" else mailbox


def has_draft_flag(flags: list[str]) -> bool:
    normalized = {flag.casefold() for flag in flags}
    return r"\draft" in normalized and r"\deleted" not in normalized


@dataclass(frozen=True)
class RevisionObservation:
    account: str
    mailbox: str
    uidvalidity: int
    uid: int
    draft: bool
    sha256: str

    def token(self) -> str:
        return "rev1_" + _base64url(
            _canonical_json({
                "a": self.account,
                "m": self.mailbox,
                "v": self.uidvalidity,
                "u": self.uid,
                "d": self.draft,
                "h": self.sha256,
            })
        )


def observe_revision(
    account: str | None, mailbox: str, uidvalidity: int | None, uid: str, flags: list[str], raw: bytes | None
) -> RevisionObservation | None:
    if account is None or uidvalidity is None or uidvalidity < 1 or raw is None:
        return None
    return RevisionObservation(
        account,
        canonical_mailbox(mailbox),
        uidvalidity,
        int(uid),
        has_draft_flag(flags),
        _base64url(sha256(raw).digest()),
    )


def require_revision(expected: str, observation: RevisionObservation | None) -> None:
    # Compare the only valid canonical encoding, not attacker-supplied JSON fields.
    if observation is None or not observation.draft or observation.token() != expected:
        raise DraftConflictError()


def permits_keyword(response: object, keyword: str) -> bool:
    """Whether SELECT allows storing a keyword permanently.

    RFC 3501 section 6.3.1: without PERMANENTFLAGS, assume every flag is permanent.
    A server may acknowledge a STORE of an unlisted keyword and still ignore it.

    aioimaplib removes every ``* `` from an untagged line, so ``\\* $Work`` arrives
    as ``\\$Work``. Servers must not invent backslash flags, so an unknown one is
    the remainder of ``\\*``.
    """
    if not isinstance(response, tuple) or len(response) != 2 or not isinstance(response[1], list | tuple):
        return False
    permitted = True
    for line in response[1]:
        if isinstance(line, str):
            line = line.encode("utf-8")
        if not isinstance(line, bytes | bytearray):
            continue
        if line.upper().startswith(b"[READ-ONLY]"):
            return False
        if (match := _PERMANENTFLAGS.match(line)) is not None:
            flags = set(match[1].lower().split())
            permitted = keyword.encode("ascii").lower() in flags or any(
                flag.startswith(b"\\") and flag not in _SYSTEM_FLAGS for flag in flags
            )
    return permitted


def selected_uidvalidity(response: object) -> int | None:
    """Accept only a unique positive SELECT UIDVALIDITY response code."""
    if not isinstance(response, tuple) or len(response) != 2 or not isinstance(response[1], list | tuple):
        return None
    values: set[int] = set()
    for line in response[1]:
        if isinstance(line, str):
            line = line.encode("utf-8")
        if isinstance(line, bytes) and (match := _UIDVALIDITY.match(line)) is not None:
            values.add(int(match[1]))
    return next(iter(values)) if len(values) == 1 and 0 < next(iter(values)) <= 0xFFFFFFFF else None
