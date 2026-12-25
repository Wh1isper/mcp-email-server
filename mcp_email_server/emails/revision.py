"""Stateless optimistic-concurrency observations for a specific IMAP message."""

import json
import re
from base64 import urlsafe_b64encode
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Literal

MailboxRole = Literal["drafts", "sent", "archive", "junk"]
MAX_REVISION_CHARS = 8192
_UIDVALIDITY = re.compile(rb"(?:\* )?(?:OK )?\[UIDVALIDITY ([0-9]{1,10})\](?: |$)", re.I)


class DraftConflictError(ValueError):
    """The requested draft does not match the caller's IMAP observation."""

    def __init__(self) -> None:
        super().__init__("conflict: draft changed or is unavailable; read it again from mailbox_role='drafts'")


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def account_fingerprint(account: str, host: str, port: int, username: str) -> str:
    return sha256(_canonical_json([account, host.casefold(), port, username])).hexdigest()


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
        return "rev1_" + urlsafe_b64encode(_canonical_json(asdict(self))).decode("ascii").rstrip("=")


def observe_revision(
    account: str | None, mailbox: str, uidvalidity: int | None, uid: str, flags: list[str], raw: bytes | None
) -> RevisionObservation | None:
    if account is None or uidvalidity is None or uidvalidity < 1 or raw is None:
        return None
    return RevisionObservation(
        account, canonical_mailbox(mailbox), uidvalidity, int(uid), has_draft_flag(flags), sha256(raw).hexdigest()
    )


def require_revision(expected: str, observation: RevisionObservation | None) -> None:
    # Compare the only valid canonical encoding, not attacker-supplied JSON fields.
    if observation is None or not observation.draft or observation.token() != expected:
        raise DraftConflictError()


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
