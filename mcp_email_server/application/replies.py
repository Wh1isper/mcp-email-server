"""Reply derivation: threading headers, subject, and the quoted original.

A reply workflow names the message it answers (mailbox and UID). The provider
reads that message and returns a :class:`ReplySource`; everything a reply
derives from it is computed here, without I/O, so the quoting rules have one
owner and can be tested directly.
"""

from __future__ import annotations

import os
import re
import string
from dataclasses import dataclass
from datetime import datetime
from email.utils import getaddresses, parsedate_to_datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp_email_server.application.limits import APPLICATION_LIMITS

DEFAULT_REPLY_ATTRIBUTION = "On {date:%Y-%m-%d %H:%M}, {name} wrote:"
DEFAULT_REPLY_ATTRIBUTION_NO_DATE = "{name} wrote:"
_ATTRIBUTION_FIELDS = frozenset({"date", "name", "address"})
_TRUNCATION_MARKER = "> [...]"
_SUBJECT_WHITESPACE = re.compile(r"[\s\x00-\x1f\x7f]+")
_REPLY_PREFIX = re.compile(r"^\s*re\s*:", re.IGNORECASE)

QUOTED_REPLY_REQUIRED_MESSAGE = (
    "This server requires replies to quote the original message. Pass reply_email_id (and reply_mailbox "
    "when the message is not in INBOX) instead of in_reply_to or references; the server then sets the "
    "threading headers, derives the subject, and quotes the original below your text."
)
QUOTED_REPLY_REQUIRED_APPEND_MESSAGE = (
    "This server requires replies to quote the original message, and save_to_mailbox cannot quote. "
    "Use save_draft or send_email with reply_email_id instead of in_reply_to or references."
)


@dataclass(frozen=True)
class ReplySource:
    """Provider evidence about the message a reply answers.

    ``body_text`` is the original's plain-text body (an HTML-only original is
    converted to text by the provider). ``sender`` is the raw From header; it is
    policy evidence for the sender allowlist and the source of the attribution
    name. ``date`` is the raw Date header, empty when the original has none.
    """

    subject: str
    sender: str
    date: str
    message_id: str | None
    in_reply_to: str | None
    references: str | None
    body_text: str


@dataclass(frozen=True)
class ReplyQuoteSettings:
    attribution: str = DEFAULT_REPLY_ATTRIBUTION
    attribution_no_date: str = DEFAULT_REPLY_ATTRIBUTION_NO_DATE
    timezone: ZoneInfo | None = None


@dataclass(frozen=True)
class DerivedReply:
    subject: str
    body: str
    in_reply_to: str | None
    references: str | None


def _validate_attribution_template(name: str, template: str, *, allow_date: bool = True) -> str:
    if not template.strip():
        raise ValueError(f"{name} must not be empty")
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in template):
        raise ValueError(f"{name} must not contain control characters")
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise ValueError(f"{name} is not a valid template: {exc}") from None
    for _literal, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if field_name not in _ATTRIBUTION_FIELDS:
            raise ValueError(f"{name} may only use the fields {{date}}, {{name}}, and {{address}}")
        if field_name == "date" and not allow_date:
            raise ValueError(f"{name} is used when the original has no date and must not use {{date}}")
        if conversion is not None:
            raise ValueError(f"{name} does not support conversions such as !r")
        if format_spec and ("{" in format_spec or field_name != "date"):
            raise ValueError(f"{name} allows a format spec only on {{date}}, without nested fields")
    return template


def reply_quote_settings() -> ReplyQuoteSettings:
    """Read the reply attribution settings from the process environment.

    The values are read each time a reply is composed, like the other process
    settings, so a restart is not needed in tests and an invalid value fails the
    reply that would use it.
    """

    attribution = os.getenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION")
    attribution_no_date = os.getenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION_NO_DATE")
    timezone_name = os.getenv("MCP_EMAIL_SERVER_REPLY_TIMEZONE")
    timezone: ZoneInfo | None = None
    if timezone_name is not None and timezone_name.strip():
        try:
            timezone = ZoneInfo(timezone_name.strip())
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("MCP_EMAIL_SERVER_REPLY_TIMEZONE must be an IANA time zone name") from None
    return ReplyQuoteSettings(
        attribution=_validate_attribution_template("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", attribution)
        if attribution is not None
        else DEFAULT_REPLY_ATTRIBUTION,
        attribution_no_date=_validate_attribution_template(
            "MCP_EMAIL_SERVER_REPLY_ATTRIBUTION_NO_DATE", attribution_no_date, allow_date=False
        )
        if attribution_no_date is not None
        else DEFAULT_REPLY_ATTRIBUTION_NO_DATE,
        timezone=timezone,
    )


def quoted_replies_required() -> bool:
    """Whether threading headers without a reply source are rejected."""

    value = os.getenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES")
    return value is not None and value.lower() in ("true", "1", "yes", "on")


def reply_subject(subject: str) -> str:
    """Return ``Re: <subject>`` without stacking a second prefix."""

    normalized = _SUBJECT_WHITESPACE.sub(" ", subject).strip()
    if _REPLY_PREFIX.match(normalized):
        return normalized
    return f"Re: {normalized}" if normalized else "Re:"


def _single_message_id(value: str | None) -> str | None:
    if value is None:
        return None
    tokens = value.split()
    return tokens[0] if len(tokens) == 1 else None


def reply_references(source: ReplySource) -> str | None:
    """Build the References chain of a reply (RFC 5322 section 3.6.4).

    The parent's References, or failing that its single In-Reply-To ID, followed
    by the parent's Message-ID. A chain longer than the header limit keeps the
    first (thread root) ID and drops the oldest ancestors after it.
    """

    ancestors = (source.references or "").split() or (
        [ancestor] if (ancestor := _single_message_id(source.in_reply_to)) else []
    )
    parent = _single_message_id(source.message_id)
    chain = [*ancestors, parent] if parent is not None else ancestors
    if not chain:
        return None
    limit = APPLICATION_LIMITS.header_bytes
    while len(chain) > 2 and len(" ".join(chain).encode("utf-8")) > limit:
        del chain[1]
    joined = " ".join(chain)
    if len(joined.encode("utf-8")) > limit:
        return parent
    return joined


def _attribution_name(sender: str) -> tuple[str, str]:
    addresses = [(name, address) for name, address in getaddresses([sender]) if name or address]
    if not addresses:
        return sender.strip(), ""
    name, address = addresses[0]
    return (name.strip() or address.strip() or sender.strip()), address.strip()


def _source_datetime(date_header: str, timezone: ZoneInfo | None) -> datetime | None:
    if not date_header.strip():
        return None
    try:
        parsed = parsedate_to_datetime(date_header)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed is None:  # pragma: no cover - typeshed allows None on older Pythons
        return None
    if timezone is not None:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZoneInfo("UTC"))
        parsed = parsed.astimezone(timezone)
    return parsed


def attribution_line(source: ReplySource, settings: ReplyQuoteSettings) -> str:
    """Render the line above the quote, such as ``On <date>, <name> wrote:``.

    A missing or unparseable Date header uses the date-free template instead of
    inventing a time.
    """

    name, address = _attribution_name(source.sender)
    moment = _source_datetime(source.date, settings.timezone)
    template = settings.attribution if moment is not None else settings.attribution_no_date
    line = template.format(date=moment, name=name, address=address)
    return _SUBJECT_WHITESPACE.sub(" ", line).strip()


def quote_text(text: str) -> list[str]:
    """Prefix every line of the original as a plain-text quote.

    Lines that are already quoted gain another ``>`` without a space, so nested
    quotes read ``>>`` as most mail clients write them (RFC 3676 section 4.5);
    other lines gain ``> ``, and empty lines become a bare ``>``. Trailing
    whitespace and trailing empty lines are dropped.
    """

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    quoted: list[str] = []
    for raw_line in lines:
        # Trailing whitespace carries no meaning in a quote, and a quoted "-- "
        # must not read as the reply's own signature separator.
        line = raw_line.rstrip()
        if line.startswith(">"):
            quoted.append(f">{line}")
        elif line:
            quoted.append(f"> {line}")
        else:
            quoted.append(">")
    return quoted


def quoted_reply_body(body: str, source: ReplySource, settings: ReplyQuoteSettings) -> str:
    """Put the caller's text above the attribution line and the quoted original.

    The result stays within the compose body limit: when the quote would exceed
    it, trailing quoted lines are dropped and replaced by ``> [...]``. The
    caller's own text is never shortened; if it alone exceeds the limit, compose
    validation rejects the reply as it would any oversized body.
    """

    head = f"{body.rstrip()}\n\n" if body.strip() else ""
    head += attribution_line(source, settings)
    quoted = quote_text(source.body_text)
    limit = APPLICATION_LIMITS.body_bytes
    used = len(head.encode("utf-8"))
    kept: list[str] = []
    marker_bytes = len(_TRUNCATION_MARKER.encode("utf-8")) + 1
    for index, line in enumerate(quoted):
        line_bytes = len(line.encode("utf-8")) + 1
        remaining_after = index + 1 < len(quoted)
        if used + line_bytes + (marker_bytes if remaining_after else 0) > limit:
            kept.append(_TRUNCATION_MARKER)
            break
        kept.append(line)
        used += line_bytes
    return "\n".join([head, *kept]) + "\n"


def derive_reply(
    *,
    subject: str,
    body: str,
    source: ReplySource,
    settings: ReplyQuoteSettings,
) -> DerivedReply:
    """Derive the compose fields of a reply to ``source``.

    An empty ``subject`` becomes ``Re: <original subject>``; a caller subject is
    kept as given. In-Reply-To is the original's Message-ID, omitted when the
    original has none or an unusable one.
    """

    return DerivedReply(
        subject=subject if subject.strip() else reply_subject(source.subject),
        body=quoted_reply_body(body, source, settings),
        in_reply_to=_single_message_id(source.message_id),
        references=reply_references(source),
    )
