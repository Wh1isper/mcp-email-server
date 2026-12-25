"""Resolve names from a provider LIST without any mailbox creation."""

from collections.abc import Sequence

from mcp_email_server.emails.models import MailboxInfo
from mcp_email_server.emails.revision import MailboxRole, canonical_mailbox

_COMMON_NAMES = {
    "drafts": frozenset(),
    "sent": frozenset({"sent", "sent items", "sent messages", "sent mail"}),
    "archive": frozenset({"archive", "archives", "all mail"}),
    "junk": frozenset({"junk", "junk email", "junk e-mail", "spam"}),
}


def resolve_mailbox_role(role: MailboxRole, mailboxes: Sequence[MailboxInfo]) -> str:
    selectable = [(item, {flag.casefold() for flag in item.flags}) for item in mailboxes]
    selectable = [(item, flags) for item, flags in selectable if r"\noselect" not in flags]
    matches = [item.name for item, flags in selectable if f"\\{role}" in flags]
    if not matches and role != "drafts":
        matches = [
            item.name
            for item, _ in selectable
            if (item.name.rsplit(item.delimiter, 1)[-1] if item.delimiter else item.name).casefold()
            in _COMMON_NAMES[role]
        ]
    if len(matches) != 1:
        if role == "drafts":
            raise ValueError("Configure drafts_mailbox or provide exactly one selectable special-use Drafts mailbox")
        raise ValueError(f"Mailbox role {role!r} is missing or ambiguous; list mailboxes and specify an exact mailbox")
    return canonical_mailbox(matches[0])
