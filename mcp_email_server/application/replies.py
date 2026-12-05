"""The quote a reply carries: an attribution line and the original as ``> `` lines."""

from __future__ import annotations

import os
import string
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import getaddresses, parsedate_to_datetime

from mcp_email_server.application.limits import APPLICATION_LIMITS

DEFAULT_REPLY_ATTRIBUTION = "On {date:%Y-%m-%d %H:%M}, {name} wrote:"
_TRUNCATION_MARKER = "> [...]"


@dataclass(frozen=True)
class ReplyOriginal:
    """The replied-to message, found by the Message-ID in ``in_reply_to``.

    ``sender`` and ``date`` are the raw From and Date headers (``date`` is empty
    when missing), ``body`` is the plain text (HTML-only originals are converted),
    and ``identity`` is the allowed own address the message was sent to, if any.
    """

    sender: str
    date: str
    body: str
    identity: str | None = None


def _attribution_template() -> list[tuple[str, str | None, str]]:
    template = os.getenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION") or DEFAULT_REPLY_ATTRIBUTION
    parts = [
        (literal, field, spec or "", conversion)
        for literal, field, spec, conversion in string.Formatter().parse(template)
    ]
    for _literal, field, spec, conversion in parts:
        if field is not None and (
            field not in ("date", "name", "address") or conversion or (spec and (field != "date" or "{" in spec))
        ):
            raise ValueError(
                "MCP_EMAIL_SERVER_REPLY_ATTRIBUTION may only use the fields {date} (with an optional strftime "
                "format), {name}, and {address}"
            )
    return [(literal, field, spec) for literal, field, spec, _conversion in parts]


def _local_datetime(date_header: str) -> datetime | None:
    try:
        parsed = parsedate_to_datetime(date_header)
        # A "-0000" zone is UTC with the sender's local zone unknown (RFC 5322 3.3).
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone()
    except (TypeError, ValueError, OverflowError, IndexError):
        return None


def attribution_line(original: ReplyOriginal) -> str:
    """Render the line above the quote, with the date in the process's local time zone.

    A missing, unparseable, or out-of-range Date header drops the template up to
    its last ``{date}`` field instead of inventing a time, so
    ``On {date}, {name} wrote:`` becomes ``{name} wrote:``.
    """
    parts = _attribution_template()
    moment = _local_datetime(original.date)
    if moment is None:
        last_date = max((index for index, (_, field, _) in enumerate(parts) if field == "date"), default=-1)
        parts = parts[last_date + 1 :]
    addresses = [(name, address) for name, address in getaddresses([original.sender]) if name or address]
    name, address = addresses[0] if addresses else ("", "")
    values = {"date": moment, "name": name.strip() or address.strip() or original.sender, "address": address}
    line = "".join(literal + ("" if field is None else format(values[field], spec)) for literal, field, spec in parts)
    return " ".join(line.split()).lstrip(",;:- ")


def _quote_lines(text: str) -> list[str]:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    # Quoted lines nest as ">>", as mail clients write them (RFC 3676 section 4.5).
    return [f">{line}" if line.startswith(">") else f"> {line}" if line else ">" for line in lines]


def quoted_reply_body(body: str, original: ReplyOriginal) -> str:
    """Append the attribution line and the quoted original below the caller's text.

    The result stays within the compose body limit: quoted lines that do not fit
    are replaced by one ``> [...]`` line. The caller's text is never shortened.
    """
    head = f"{body.rstrip()}\n\n" if body.strip() else ""
    head += attribution_line(original) + "\n"
    used = len(head.encode("utf-8"))
    quoted = _quote_lines(original.body)
    kept: list[str] = []
    for index, line in enumerate(quoted):
        # Every kept line costs its bytes plus "\n"; room for the marker line is
        # reserved while more lines follow.
        line_bytes = len(line.encode("utf-8")) + 1
        reserve = len(_TRUNCATION_MARKER) + 1 if index + 1 < len(quoted) else 0
        if used + line_bytes + reserve > APPLICATION_LIMITS.body_bytes:
            kept.append(_TRUNCATION_MARKER)
            break
        kept.append(line)
        used += line_bytes
    return head + "".join(f"{line}\n" for line in kept)
