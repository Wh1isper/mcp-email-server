"""Resolve the app's optional IMAP Sent copy independently of SMTP delivery."""

import json
from importlib.resources import files
from typing import Literal, NamedTuple, Protocol

# Exact SMTP host -> required IMAP host, or null for any same-login incoming endpoint.
_AUTO_SAVES: dict[str, str | None] = json.loads(
    files("mcp_email_server").joinpath("sent_copy_defaults.json").read_text(encoding="utf-8")
)
SentCopyReason = Literal["custom_sent_folder", "provider_auto_saves", "app_default"]


class _Endpoint(Protocol):
    @property
    def host(self) -> str: ...

    @property
    def user_name(self) -> str: ...


class SentCopyDecision(NamedTuple):
    effective: bool
    default: bool
    reason: SentCopyReason


def resolve_sent_copy(
    incoming: _Endpoint, outgoing: _Endpoint | None, save_to_sent: bool | None, sent_folder_name: str | None
) -> SentCopyDecision:
    """Keep the recommendation available even when the user overrides it."""
    reason: SentCopyReason = "app_default"
    if sent_folder_name and sent_folder_name.strip():
        reason = "custom_sent_folder"
    elif outgoing is not None:
        host = outgoing.host.strip().lower()
        login = outgoing.user_name.strip().lower()
        if (
            host in _AUTO_SAVES
            and login
            and login == incoming.user_name.strip().lower()
            and _AUTO_SAVES[host] in (None, incoming.host.strip().lower())
        ):
            reason = "provider_auto_saves"
    default = reason != "provider_auto_saves"
    return SentCopyDecision(default if save_to_sent is None else save_to_sent, default, reason)
