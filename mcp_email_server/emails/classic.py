import asyncio
import base64
import binascii
import email.utils
import mimetypes
import re
import ssl
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import encoders
from email.header import Header
from email.message import EmailMessage, Message
from email.mime.base import MIMEBase
from email.parser import BytesParser
from email.policy import SMTP as SMTP_POLICY
from email.policy import SMTPUTF8 as SMTPUTF8_POLICY
from email.policy import Compat32, compat32, default
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, cast

import aioimaplib
import aiosmtplib
from aiosmtplib.errors import (
    SMTPNotSupported,
    SMTPRecipientRefused,
    SMTPResponseException,
    SMTPServerDisconnected,
    SMTPTimeoutError,
)
from bs4 import BeautifulSoup

from mcp_email_server.application.limits import (
    APPLICATION_LIMITS,
    metadata_header_budget_bytes,
    metadata_refresh_batch_limit,
    metadata_refresh_timeout_seconds,
    metadata_snapshot_row_limit,
    validate_imap_uid,
)
from mcp_email_server.application.metadata import (
    MailboxMetadataSnapshot,
    MailboxState,
    MailboxUidDelta,
    MetadataProviderObservationError,
    MetadataQueryTooBroadError,
    normalize_datetime_boundary,
)
from mcp_email_server.application.mutations import (
    MUTABLE_EMAIL_FLAGS,
    AppendMutationOutcome,
    BatchMutationOutcome,
    DeliveryMutationOutcome,
    FlagOperation,
    MailboxCreationStatus,
    MutableEmailFlag,
    MutationStatus,
    SentCopyMutationOutcome,
    TargetMutationOutcome,
    normalize_thread_message_ids,
    validate_mailbox_name,
)
from mcp_email_server.application.senders import SenderPolicyDeniedError
from mcp_email_server.attachment_sources import LoadedAttachment, load_local_attachments
from mcp_email_server.config import (
    EmailServer,
    EmailSettings,
    ImapNonAsciiSearchEncoding,
    ImapNonAsciiSearchMode,
    get_settings,
    resolve_imap_non_ascii_search,
    sender_allowed,
)
from mcp_email_server.emails import EmailHandler, charsets
from mcp_email_server.emails.calendar import CalendarEventKey, parse_calendar_events
from mcp_email_server.emails.content_view import read_content_view
from mcp_email_server.emails.headers import ContentHeaderLimitError, select_content_headers
from mcp_email_server.emails.mime_document import (
    MAX_RAW_EMAIL_BYTES as MAX_RAW_EMAIL_BYTES,
)
from mcp_email_server.emails.mime_document import (
    SmtpDataTransport,
    _addresses_for_header,
    _classify_mime_entity_transport,
    _message_requires_smtputf8,
    _related_root_parts,
    compose_body,
    is_attachment_part,
)
from mcp_email_server.emails.models import (
    AttachmentDetail,
    AttachmentDownloadResponse,
    CalendarEvent,
    EmailBodyResponse,
    EmailContentBatchResponse,
    EmailMetadata,
    EmailMetadataPageResponse,
    MailboxInfo,
)
from mcp_email_server.emails.revision import account_fingerprint, observe_revision, selected_uidvalidity
from mcp_email_server.log import log_safe_failure, logger

# GB2312 labels decode as GB18030, including in encoded-word headers (see charsets).
charsets.install_gb2312_superset_aliases()

# Maximum body length before truncation (characters)
MAX_BODY_LENGTH = 20000
MAX_METADATA_CANDIDATES = APPLICATION_LIMITS.metadata_candidates
# Historical default. Runtime refreshes call metadata_snapshot_row_limit().
MAX_INDEXED_UID_WINDOW = APPLICATION_LIMITS.metadata_snapshot_rows
MAX_METADATA_HEADER_BYTES = APPLICATION_LIMITS.header_bytes
MAX_METADATA_HEADER_TOTAL_BYTES = APPLICATION_LIMITS.aggregate_header_bytes
MAX_METADATA_HEADER_FETCH_UIDS = MAX_METADATA_HEADER_TOTAL_BYTES // (MAX_METADATA_HEADER_BYTES + 1)
MAX_IMAP_UID = 2**32 - 1
_MAILBOX_STATE_NOTICES: set[str] = set()
MAX_METADATA_UID_SEARCH_BYTES = MAX_METADATA_CANDIDATES * 11
MAX_ATTACHMENT_BYTES = APPLICATION_LIMITS.attachment_bytes
MAX_TOTAL_ATTACHMENT_BYTES = APPLICATION_LIMITS.total_attachment_bytes
# One character encodes to at least one UTF-8 byte, so a parse window one wider than
# the compose byte limit guarantees any truncated forward body already exceeds that
# limit and is rejected by application validation instead of being sent shortened.
FORWARD_SOURCE_BODY_WINDOW = APPLICATION_LIMITS.body_bytes + 1
_HIGH_BIT_OCTET = re.compile(rb"[\x80-\xff]")
_METADATA_FETCH_ROW = re.compile(rb"(?:\* )?([0-9]+) FETCH\b", re.IGNORECASE)
_FETCH_ATOM = rb'[^ ()\[\]{}"\x00-\x1f\x7f]+'
_FETCH_QUOTED = rb'"(?:[^"\\\x00\r\n]|\\["\\])*"'
_FETCH_LITERAL = re.compile(rb"(?<=[ (])\{([0-9]+)\}\Z")
_FETCH_COMPACT_ZERO_ORIGIN_LITERAL = re.compile(rb"(?<=[ (]BODY\[\]<0>)\{([0-9]+)\}\Z", re.I)
_FETCH_ZERO_ORIGIN_BODY = b"BODY[]<0>"
_FETCH_BODY_ATTRIBUTES = (b"BODY[]", b"RFC822")
_FETCH_NAME = re.compile(_FETCH_ATOM)
_FETCH_VALUE = re.compile(_FETCH_QUOTED + rb"|\x00|" + _FETCH_ATOM)
_FETCH_GROUP_TOKENS = re.compile(_FETCH_QUOTED + rb'|["()\]\x00-\x1f\x7f]')
_FETCH_ORIGIN = re.compile(rb"<[0-9]+>")
_FETCH_FROM = b"BODY[HEADER.FIELDS (FROM)]"
_FETCH_UNIQUE_ATTRIBUTES = (
    b"UID",
    b"INTERNALDATE",
    _FETCH_FROM,
    b"FLAGS",
    *_FETCH_BODY_ATTRIBUTES,
    _FETCH_ZERO_ORIGIN_BODY,
)
_FETCH_FROM_NAMES = re.compile(rb'BODY\[HEADER\.FIELDS \((?:FROM|"FROM")\)\](?:<0>)?')
_FETCH_UID_NUMBER = re.compile(rb"[1-9][0-9]{0,9}")
_METADATA_UID_FETCH_CHUNK_SIZE = 500  # Bound aioimaplib's recursive response parser.


def _fetch_group_end(raw: bytes, start: int, error: str) -> int:
    """Skip a section name or a parenthesized value, including nested lists and quoted text."""
    section = raw[start : start + 1] == b"["
    depth = 0 if section else 1
    for match in _FETCH_GROUP_TOKENS.finditer(raw, start + 1):
        token = match[0]
        if token == b"(":
            depth += 1
        elif token == b")":
            if depth == 0:
                break
            depth -= 1
            if depth == 0 and not section:
                return match.end()
        elif token == b"]":
            if depth == 0 and section:
                return match.end()
        elif token != b"\x00" and len(token) == 1:  # Neither quoted text nor a framed literal.
            break
    raise MetadataProviderObservationError(error)


def _fetch_attribute(raw: bytes, start: int, error: str) -> tuple[bytes, bytes, int]:
    name = _FETCH_NAME.match(raw, start)
    if name is None:
        raise MetadataProviderObservationError(error)
    end = name.end()
    if raw[end : end + 1] == b"[":
        end = _fetch_group_end(raw, end, error)
        if (origin := _FETCH_ORIGIN.match(raw, end)) is not None:
            end = origin.end()
    key = raw[start:end].upper()
    if _FETCH_FROM_NAMES.fullmatch(key):
        key = _FETCH_FROM
    if raw[end : end + 1] != b" ":
        raise MetadataProviderObservationError(error)
    start = end + 1
    if raw[start : start + 1] == b"(":
        end = _fetch_group_end(raw, start, error)
    else:
        value = _FETCH_VALUE.match(raw, start)
        if value is None:
            raise MetadataProviderObservationError(error)
        end = value.end()
    return key, raw[start:end], end


def _frame_fetch_row(
    data: Sequence[object], index: int, raw: bytes, error: str, *, allow_compact_zero_origin: bool = False
) -> tuple[bytes, dict[int, bytearray], int]:
    """Rejoin protocol fragments, leaving literal payloads opaque even inside lists."""
    parts: list[bytes] = []
    literals: dict[int, bytearray] = {}
    offset = 0
    while True:
        if b"\x00" in raw:  # Reserved for local literal placeholders.
            raise MetadataProviderObservationError(error)
        marker = _FETCH_LITERAL.search(raw)
        separator = b""
        if marker is None and allow_compact_zero_origin:
            # Some providers (including GreenMail) omit the space after BODY[]<0>.
            # Accept exactly this form for the bounded read that requested it.
            marker = _FETCH_COMPACT_ZERO_ORIGIN_LITERAL.search(raw)
            separator = b" "
        if marker is None:
            parts.append(raw)
            return b"".join(parts), literals, index
        if index + 2 >= len(data):
            raise MetadataProviderObservationError(error)
        literal, trailer = data[index + 1 : index + 3]
        if not isinstance(literal, bytearray) or not isinstance(trailer, bytes) or not trailer.startswith((b" ", b")")):
            raise MetadataProviderObservationError(error)
        if (marker[1].lstrip(b"0") or b"0") != str(len(literal)).encode("ascii"):
            raise MetadataProviderObservationError(error)
        parts.extend((raw[: marker.start()], separator, b"\x00"))
        offset += marker.start() + len(separator)
        literals[offset] = literal
        offset += 1
        index += 2
        raw = trailer


def _metadata_fetch_attributes(
    raw: bytes, literals: dict[int, bytearray], error: str
) -> dict[bytes, bytes | bytearray]:
    if not raw.startswith(b" ("):
        raise MetadataProviderObservationError(error)
    pos = 2
    attributes: dict[bytes, bytes | bytearray] = {}
    while True:
        name, value, end = _fetch_attribute(raw, pos, error)
        if name in _FETCH_UNIQUE_ATTRIBUTES and name in attributes:
            raise MetadataProviderObservationError(error)
        attributes[name] = literals[end - 1] if value == b"\x00" else value
        if end == len(raw) - 1 and raw[end : end + 1] == b")":
            return attributes
        if raw[end : end + 1] != b" ":
            raise MetadataProviderObservationError(error)
        pos = end + 1


def _metadata_fetch_rows(
    data: object,
    error: str,
    *,
    legacy_inventory: bool = False,
    include_unsolicited_flags: bool = False,
    allow_compact_zero_origin: bool = False,
) -> Iterator[tuple[bytes, dict[bytes, bytes | bytearray]]]:
    """Yield FETCH rows without reading UID-like text from quotes, lists or literals."""
    if not isinstance(data, list | tuple):
        raise MetadataProviderObservationError(error)
    last = -1
    for index, line in enumerate(data):
        if index <= last or not (isinstance(line, bytes) or (legacy_inventory and isinstance(line, bytearray))):
            continue
        row = _METADATA_FETCH_ROW.match(line)
        if row is None:
            continue
        raw, literals, last = _frame_fetch_row(
            data, index, bytes(line[row.end() :]), error, allow_compact_zero_origin=allow_compact_zero_origin
        )
        attributes = _metadata_fetch_attributes(raw, literals, error)
        flags = attributes.get(b"FLAGS")
        if (
            not include_unsolicited_flags
            and len(attributes) == 1
            and isinstance(flags, bytes)
            and flags.startswith(b"(")
        ):
            continue  # Unsolicited FLAGS update without UID or requested data.
        yield row[1], attributes


def _metadata_fetch_uid(attributes: dict[bytes, bytes | bytearray], error: str) -> str:
    uid = attributes.get(b"UID")
    if not isinstance(uid, bytes) or _FETCH_UID_NUMBER.fullmatch(uid) is None or int(uid) > MAX_IMAP_UID:
        raise MetadataProviderObservationError(error)
    return uid.decode("ascii")


def _classify_smtp_data_transport(message: Message, message_bytes: bytes) -> SmtpDataTransport:
    """Classify the transport required by one fully serialized SMTP DATA payload.

    SMTP ``DATA`` remains line-oriented even when the server advertises
    ``8BITMIME``. A binary transfer encoding, NUL, bare line ending, or line over
    the RFC 5321 limit therefore requires a binary submission path that this
    client does not implement. Raw high-bit leaf payloads are valid only with an
    ``8bit`` MIME transfer encoding; a capability cannot repair a mismatched CTE.
    """
    mime_transport = _classify_mime_entity_transport(message)
    if mime_transport in ("binary", "invalid"):
        return mime_transport
    if (
        b"\x00" in message_bytes
        or re.search(rb"(?<!\r)\n|\r(?!\n)", message_bytes) is not None
        or re.search(rb"[^\r\n]{999}", message_bytes) is not None
    ):
        return "binary"
    body_start = message_bytes.find(b"\r\n\r\n")
    if body_start < 0:
        return "binary"
    body_has_high_bit = _HIGH_BIT_OCTET.search(message_bytes, body_start + 4) is not None
    if body_has_high_bit and mime_transport != "8bit":
        return "invalid"
    return "8bit" if body_has_high_bit else "7bit"


class _ImapAppendCompat32Policy(Compat32):
    """Fold non-ASCII address headers structurally without refolding other headers."""

    _ADDRESS_HEADERS = frozenset({"from", "sender", "to", "cc", "bcc", "reply-to"})
    # RFC 2047 limits lines containing encoded-words to 76 characters and the
    # words themselves to 75. Leave all other headers under compat32.
    _ADDRESS_FOLD_POLICY = SMTP_POLICY.clone(max_line_length=76)

    def fold_binary(self, name: str, value: str) -> bytes:
        # Compat32 also accepts legacy Header objects at runtime.
        if name.lower() in self._ADDRESS_HEADERS and isinstance(value, str) and not value.isascii():
            return self._ADDRESS_FOLD_POLICY.fold_binary(name, value)
        return super().fold_binary(name, value)


_IMAP_APPEND_COMPAT32_POLICY = _ImapAppendCompat32Policy(linesep="\r\n")


def _serialize_message_for_imap_append(message: Message, *, utf8: bool | None = None) -> bytes:
    """Serialize one IMAP APPEND payload with RFC-compliant CRLF line endings."""
    requires_utf8 = _message_requires_smtputf8(message) if utf8 is None else utf8
    if requires_utf8:
        policy = SMTPUTF8_POLICY
    elif message.policy is compat32:
        policy = _IMAP_APPEND_COMPAT32_POLICY
    else:
        policy = message.policy.clone(linesep="\r\n")
    return message.as_bytes(policy=policy)


def _as_modern_smtp_message(message: Message) -> EmailMessage:
    """Convert legacy MIME classes so aiosmtplib can serialize RFC 6532."""
    parsed = BytesParser(policy=SMTPUTF8_POLICY).parsebytes(message.as_bytes(policy=SMTPUTF8_POLICY))
    if not isinstance(parsed, EmailMessage):  # pragma: no cover - policy invariant
        raise TypeError("SMTPUTF8 parser did not produce an EmailMessage")
    return parsed


def _first_thread_header(message: Message, name: str) -> str | None:
    """Return the first decoded thread header with folding whitespace normalized."""
    values = message.get_all(name)
    if not values:
        return None
    normalized = re.sub(r"[ \t]+", " ", str(values[0])).strip()
    return normalized or None


def normalize_forwarded_part(part: Message) -> Message:
    """Return a compat32 copy of one source MIME part for SMTP and IMAP serialization.

    ``forward_email`` parses the source message with ``BytesParser(policy=default)``,
    which yields ``EmailMessage`` sub-parts whose headers are *structured* objects.
    SMTP uses ``SMTP`` or ``SMTPUTF8`` (the legacy path can also re-flatten through
    aiosmtplib). Ordinary IMAP APPEND retains ``compat32`` folding for MIME content
    headers; internationalized IMAP APPEND uses ``SMTPUTF8``. A structured
    header re-serialized under ``SMTPUTF8`` emits raw UTF-8 parameter values; when that
    output is re-parsed and flattened again under ``SMTP`` the original RFC 2231 charset
    is lost and the parameter is re-encoded as ``unknown-8bit``. Round-tripping the part
    through ``compat32`` freezes every header as an opaque string, so all send paths
    emit byte-identical part headers.

    Payload bytes are carried verbatim, including the two cases a naive truthiness check
    drops: a zero-byte attachment (``get_payload(decode=True)`` returns ``b""``) and a
    ``message/rfc822`` part (returns ``None``).

    Known trade-off: the initial ``policy=default`` serialization re-folds any header
    parameter a non-conformant source stored as raw 8-bit octets (an unencoded
    ``filename="café.pdf"``) into RFC 2231 ``unknown-8bit`` form before the freeze.
    That representation is standard-conformant and identical on every send path, but
    it is not byte-identical to the source header; conformant RFC 2231/2047
    parameters round-trip untouched.
    """
    return BytesParser(policy=compat32).parsebytes(part.as_bytes())


def _strip_to_content_headers(part: Message) -> Message:
    """Return a compat32 copy of one part carrying only its MIME content headers.

    A single-part source whose top level IS the attachment (root Content-Disposition:
    attachment) would otherwise be re-attached whole — envelope headers included —
    leaking the source's Received/DKIM/Message-ID chain, and the Bcc header a Sent-copy
    source carries, into the outgoing forward as a malformed body part.
    """
    clone = BytesParser(policy=compat32).parsebytes(part.as_bytes())
    for name in list(clone.keys()):
        if not name.lower().startswith("content-"):
            del clone[name]
    return clone


def _format_forwarded_text(sender: str, recipients: Sequence[str], date: str, subject: str, body: str) -> str:
    """Build the plain-text forwarded-message block quoted below the caller's note.

    An empty ``date`` omits the line: a source without a Date header must not have
    a composed-at timestamp fabricated as its provenance.
    """
    header = (
        "---------- Forwarded message ----------\n"
        f"From: {sender}\n"
        # Neutral label: the parsed recipient list folds in Cc, so "To:" would mislead.
        f"Recipients: {', '.join(recipients)}\n"
    )
    if date:
        header += f"Date: {date}\n"
    header += f"Subject: {subject}\n"
    return f"{header}\n{body}"


class _SynchronizingLiteralCommand(aioimaplib.Command):
    """Supply command-specific literal data after each synchronizing continuation."""

    def __init__(
        self,
        tag: str,
        initial_line: bytes,
        continuations: Sequence[tuple[bytes, bytes]],
        *,
        writer: Callable[[bytes], None],
        on_write_failure: Callable[["_SynchronizingLiteralCommand"], None],
        timeout: float,
        command_name: str = "SEARCH",
    ) -> None:
        super().__init__(command_name, tag, loop=asyncio.get_running_loop(), timeout=timeout)
        self._initial_line = initial_line.decode("utf-8")
        self._continuations = iter(continuations)
        self._writer = writer
        self._on_write_failure = on_write_failure
        self._continuations_ready = 0
        self.write_error: Exception | None = None

    def __repr__(self) -> str:
        return self._initial_line

    def append_to_resp(self, line: bytes, result: str = "Pending") -> None:
        # aioimaplib normally stores continuation text in the response for a
        # synchronous command. SEARCH callers expect the first line to be the
        # untagged SEARCH payload, so continuation prompts are protocol-only.
        if result == "Pending":
            if line.startswith(b"+"):
                self._continuations_ready += 1
                return
            command_name, separator, payload = line.partition(b" ")
            if self.name == "SEARCH" and command_name.upper() == b"SEARCH":
                line = payload if separator else b""
        super().append_to_resp(line, result=result)

    def flush(self) -> None:
        # aioimaplib calls ``flush`` both from its continuation handler and once
        # more when the same response buffer is exhausted. Consume at most one
        # literal for each observed continuation prompt.
        if self._continuations_ready == 0:
            return
        self._continuations_ready -= 1
        try:
            literal, suffix = next(self._continuations)
            self._writer(literal)
            self._writer(suffix + b"\r\n")
        except Exception as exc:
            self.write_error = exc
            self._on_write_failure(self)


class MetadataPayloadTooLargeError(ValueError):
    """Provider-controlled headers exceeded the bounded metadata budget."""


class ImapAuthenticationError(ConnectionError):
    """An IMAP server rejected authentication without exposing provider detail."""


class ImapTransportError(ConnectionError):
    """An IMAP login failed at the transport boundary."""


class ImapUtf8UnsupportedError(RuntimeError):
    """The server cannot safely store RFC 6532 headers through IMAP."""


class ImapSearchRejectedError(RuntimeError):
    """The server rejected an IMAP SEARCH command with BAD."""


class _MetadataHeaderBudget:
    def __init__(self, *, aggregate_bytes: int | None = None) -> None:
        self.total_bytes = 0
        self._aggregate_bytes = metadata_header_budget_bytes() if aggregate_bytes is None else aggregate_bytes

    def add(self, raw_headers: bytes) -> None:
        if len(raw_headers) > MAX_METADATA_HEADER_BYTES:
            raise MetadataPayloadTooLargeError("provider_payload_too_large: metadata header exceeds 64 KiB")
        self.total_bytes += len(raw_headers)
        if self.total_bytes > self._aggregate_bytes:
            if self._aggregate_bytes == APPLICATION_LIMITS.aggregate_header_bytes:
                limit_text = "4 MiB"
            else:
                limit_text = f"{self._aggregate_bytes} bytes"
            raise MetadataPayloadTooLargeError(
                f"provider_payload_too_large: metadata header query exceeds {limit_text}"
            )


def _header_fetch_uid_limit() -> int:
    """How many maximum-size headers fit in the current aggregate budget."""

    return max(1, metadata_header_budget_bytes() // (MAX_METADATA_HEADER_BYTES + 1))


def _metadata_refresh_batches(uids: list[str], batch_size: int) -> list[list[str]]:
    return [uids[index : index + batch_size] for index in range(0, len(uids), batch_size)]


def _retained_snapshot_rows(
    rows: Sequence[dict[str, Any]] | None,
    *,
    allowed: set[str],
) -> dict[str, dict[str, Any]]:
    """Keep already stored rows that still belong in the newest UID window."""

    retained: dict[str, dict[str, Any]] = {}
    for row in rows or ():
        uid = row.get("email_id")
        if not isinstance(uid, str) or uid not in allowed or uid in retained:
            continue
        if not isinstance(row.get("_internal_date"), datetime) or not isinstance(row.get("date"), datetime):
            continue
        retained[uid] = dict(row)
    return retained


# aioimaplib's protocol-level CAPABILITY command has no built-in timeout.
_IMAP_CAPABILITY_TIMEOUT_SECONDS = 30.0

# Common Archive folder names, used as a fallback when no RFC 6154 \Archive flag is found.
_ARCHIVE_FOLDER_CANDIDATES = ("Archive", "Archives", "[Gmail]/All Mail")
_JUNK_FOLDER_CANDIDATES = ("Junk", "Spam", "[Gmail]/Spam", "Junk E-mail", "Junk Email")


# RFC 3501 atoms exclude controls and these protocol-special characters.
_IMAP_ATOM_SPECIALS = frozenset('(){%*]\\"')
# Use the canonical RFC 3501 §9 date-month spellings regardless of locale;
# case-sensitive servers such as Yandex Mail reject uppercase abbreviations.
_IMAP_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_IMAP_LITERAL_MARKER = re.compile(rb"(?P<prefix>.*?)(?:~)?\{(?P<size>[0-9]+)\}$")


@dataclass(frozen=True)
class _ImapSearchLiteral:
    data: bytes


@dataclass(frozen=True)
class _ImapAppendMode:
    message_requires_utf8: bool
    session_utf8_enabled: bool


ImapSearchToken = str | _ImapSearchLiteral


def _is_imap_atom(value: str) -> bool:
    """Return whether ``value`` is one non-empty RFC 3501 atom."""
    return bool(value) and all(0x21 <= ord(char) <= 0x7E and char not in _IMAP_ATOM_SPECIALS for char in value)


def _is_valid_imap_flag(flag: str) -> bool:
    """Accept RFC 3501 flag-keyword and flag-extension atoms."""
    atom = flag[1:] if flag.startswith("\\") else flag
    return _is_imap_atom(atom)


def _quote_imap_search_text(value: str) -> str:
    """Return one IMAP quoted string with exact backslash and quote escaping."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _is_imap_astring(value: str) -> bool:
    """Return whether ASCII text can use the unquoted ``astring`` form."""
    return bool(value) and all(
        0x21 <= ord(char) <= 0x7E and (char not in _IMAP_ATOM_SPECIALS or char == "]") for char in value
    )


def _validate_imap_uids(email_ids: list[str]) -> None:
    """Reject non-canonical UIDs before any low-level IMAP operation."""

    for email_id in email_ids:
        validate_imap_uid(email_id)


def _validate_flags(flags: list[str]) -> str:
    """Validate and format IMAP flags into a parenthesised string.

    Accepts system flags (e.g. ``\\Draft``, ``\\Seen``) and custom keyword
    atoms.  Raises ``ValueError`` on anything that could inject IMAP protocol
    characters.
    """
    for flag in flags:
        if not _is_valid_imap_flag(flag):
            msg = f"Invalid IMAP flag: {flag!r}"
            raise ValueError(msg)
    return "(" + " ".join(flags) + ")"


def _validate_mutable_email_flags(
    operation: FlagOperation,
    flags: list[MutableEmailFlag],
) -> tuple[str, str]:
    """Validate the bounded public flag policy at the provider boundary."""

    if operation not in ("add", "remove"):
        raise ValueError("operation must be 'add' or 'remove'")
    if not flags:
        raise ValueError("flags must not be empty")
    if len(flags) > len(MUTABLE_EMAIL_FLAGS):
        raise ValueError(f"flags must contain at most {len(MUTABLE_EMAIL_FLAGS)} values")
    if any(not isinstance(flag, str) for flag in flags):
        raise ValueError("flags must contain strings")
    if len(set(flags)) != len(flags):
        raise ValueError("flags must not contain duplicates")
    if any(flag not in MUTABLE_EMAIL_FLAGS for flag in flags):
        raise ValueError("flags contain an unsupported mutable email flag")
    store_operation = "+FLAGS.SILENT" if operation == "add" else "-FLAGS.SILENT"
    return store_operation, _validate_flags([str(flag) for flag in flags])


def encode_mailbox_name(mailbox: str) -> str:
    """Encode an IMAP mailbox name using RFC 3501 Modified UTF-7."""
    result: list[str] = []
    buffer: list[str] = []

    def flush_buffer() -> None:
        if not buffer:
            return
        text = "".join(buffer)
        encoded = base64.b64encode(text.encode("utf-16-be")).decode("ascii")
        result.append("&" + encoded.rstrip("=").replace("/", ",") + "-")
        buffer.clear()

    for char in mailbox:
        codepoint = ord(char)
        if char == "&":
            flush_buffer()
            result.append("&-")
        elif 0x20 <= codepoint <= 0x7E:
            flush_buffer()
            result.append(char)
        else:
            buffer.append(char)

    flush_buffer()
    return "".join(result)


def decode_mailbox_name(mailbox: str) -> str:
    """Decode an IMAP mailbox name from RFC 3501 Modified UTF-7."""
    result: list[str] = []
    index = 0

    while index < len(mailbox):
        char = mailbox[index]
        if char != "&":
            result.append(char)
            index += 1
            continue

        end = mailbox.find("-", index + 1)
        if end == -1:
            result.append(mailbox[index:])
            break
        if end == index + 1:
            result.append("&")
            index = end + 1
            continue

        encoded = mailbox[index + 1 : end].replace(",", "/")
        padding = "=" * (-len(encoded) % 4)
        try:
            decoded = base64.b64decode(encoded + padding, validate=True).decode("utf-16-be")
        except (binascii.Error, UnicodeDecodeError):
            result.append(mailbox[index : end + 1])
        else:
            result.append(decoded)
        index = end + 1

    return "".join(result)


def _skip_imap_whitespace(value: str, start: int) -> int:
    """Return the next non-whitespace index in an IMAP response line."""
    index = start
    while index < len(value) and value[index].isspace():
        index += 1
    return index


def _read_quoted_imap_token(value: str, start: int) -> tuple[str, int]:
    """Read a quoted IMAP token."""
    index = start + 1
    token: list[str] = []
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            token.append(value[index + 1])
            index += 2
            continue
        if char == '"':
            return "".join(token), index + 1
        token.append(char)
        index += 1
    return "".join(token), index


def _read_parenthesized_imap_token(value: str, start: int) -> tuple[str, int]:
    """Read a parenthesized IMAP token."""
    depth = 1
    index = start + 1
    token: list[str] = []
    while index < len(value):
        char = value[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return "".join(token), index + 1
        token.append(char)
        index += 1
    return "".join(token), index


def _read_atom_imap_token(value: str, start: int) -> tuple[str, int]:
    """Read an atom IMAP token."""
    index = start
    while index < len(value) and not value[index].isspace():
        index += 1
    return value[start:index], index


def _read_imap_list_token(value: str, start: int) -> tuple[str | None, int]:
    """Read one token from an IMAP LIST response line."""
    index = _skip_imap_whitespace(value, start)
    if index >= len(value):
        return None, index
    if value[index] == '"':
        return _read_quoted_imap_token(value, index)
    if value[index] == "(":
        return _read_parenthesized_imap_token(value, index)
    return _read_atom_imap_token(value, index)


def _parse_list_response(item: bytes | str, *, utf8: bool = False) -> MailboxInfo | None:
    """Parse one complete LIST data record in the active mailbox-name mode."""
    item_str = item.decode("utf-8", errors="replace") if isinstance(item, bytes) else str(item)
    item_str = item_str.strip()
    # Every LIST data response starts with the mandatory parenthesized attribute
    # list. Requiring it excludes aioimaplib's trailing tagged completion text.
    if not item_str.startswith("("):
        return None

    flags_token, position = _read_imap_list_token(item_str, 0)
    flags = [flag.strip() for flag in (flags_token or "").split() if flag.strip()]
    delimiter_token, position = _read_imap_list_token(item_str, position)
    mailbox_token, _position = _read_imap_list_token(item_str, position)
    if delimiter_token is None or mailbox_token is None:
        return None

    delimiter = "" if delimiter_token.upper() == "NIL" else delimiter_token
    mailbox_name = mailbox_token if utf8 else decode_mailbox_name(mailbox_token)
    return MailboxInfo(name=mailbox_name, delimiter=delimiter, flags=flags)


def _parse_list_responses(items: Sequence[Any], *, utf8: bool = False) -> list[MailboxInfo]:
    """Reassemble aioimaplib LIST lines in the active mailbox-name mode."""
    mailboxes: list[MailboxInfo] = []
    index = 0
    while index < len(items):
        item = items[index]
        raw = bytes(item) if isinstance(item, (bytes, bytearray)) else str(item).encode("utf-8")
        marker = _IMAP_LITERAL_MARKER.fullmatch(raw.strip())
        if marker is not None:
            if index + 1 >= len(items) or not isinstance(items[index + 1], (bytes, bytearray)):
                raise ValueError("Provider returned an incomplete LIST literal")
            literal = bytes(items[index + 1])
            expected_size = int(marker.group("size"))
            if len(literal) != expected_size:
                raise ValueError("Provider returned an invalid LIST literal size")
            literal_text = literal.decode("utf-8", errors="replace")
            escaped = literal_text.replace("\\", "\\\\").replace('"', r"\"")
            raw = marker.group("prefix").rstrip() + b" " + f'"{escaped}"'.encode()
            index += 2
        else:
            index += 1
        mailbox = _parse_list_response(raw, utf8=utf8)
        if mailbox is not None:
            mailboxes.append(mailbox)
    return mailboxes


def _quote_mailbox(mailbox: str, *, utf8: bool = False) -> str:
    """Quote a mailbox for the active RFC 3501 or RFC 6855 session mode.

    Some IMAP servers (notably Proton Mail Bridge) require mailbox names
    to be quoted. Before UTF8=ACCEPT is enabled, non-ASCII names use Modified
    UTF-7 as required by RFC 3501. An enabled RFC 6855 session uses the original
    UTF-8 mailbox spelling, which is also required by UTF8=ONLY servers.

    Per RFC 3501 Section 9 (Formal Syntax), quoted strings must escape
    backslashes and double-quote characters with a preceding backslash.

    See: https://github.com/Wh1isper/mcp-email-server/issues/87
    See: https://github.com/Wh1isper/mcp-email-server/issues/172
    See: https://www.rfc-editor.org/rfc/rfc3501#section-9
    """
    encoded = mailbox if utf8 else encode_mailbox_name(mailbox)
    escaped = encoded.replace("\\", "\\\\").replace('"', r"\"")
    return f'"{escaped}"'


def _notice_mailbox_state(key: str, message: str) -> None:
    """Log one process-wide INFO line for an omitted mailbox-state field."""

    if key in _MAILBOX_STATE_NOTICES:
        return
    _MAILBOX_STATE_NOTICES.add(key)
    logger.info(message)


def _uid_belongs_to_epoch(email: dict[str, Any], uidnext: int | None) -> bool:
    """Return whether one row's UID fits the observed allocation counter.

    A missing UIDNEXT does not invent ``max(uid) + 1``. Any positive UID inside
    the IMAP range is then eligible, including values separated by expunge gaps.
    """

    raw_uid = email.get("email_id")
    if not isinstance(raw_uid, str) or not raw_uid.isdigit():
        return False
    uid = int(raw_uid)
    if uid <= 0 or uid > MAX_IMAP_UID:
        return False
    return uidnext is None or uid < uidnext


def _observation_identity_changed(before: MailboxState, after: MailboxState) -> bool:
    """Return whether two observations lack a shared provider UIDVALIDITY.

    ``None`` is not an epoch. A mailbox reset can reissue the same UID numbers,
    so a missing UIDVALIDITY never matches another observation.
    """

    if before.uidvalidity is None or after.uidvalidity is None:
        return True
    return before.uidvalidity != after.uidvalidity


def _same_provider_epoch(retained_uidvalidity: int | None, state: MailboxState) -> bool:
    """Reuse retained rows only inside one observed UIDVALIDITY value."""

    return state.uidvalidity is not None and retained_uidvalidity == state.uidvalidity


def _uid_sort_key(uid: bytes | str) -> int:
    """Return a numeric sort key for already validated IMAP UIDs."""
    value = uid.decode() if isinstance(uid, bytes) else uid
    return int(value)


def _normalize_search_uids(  # noqa: C901 - bounded provider UID validation
    messages: Any,
    *,
    maximum_uids: int = MAX_METADATA_CANDIDATES,
) -> list[str]:
    """Return canonical single UIDs from one bounded UID SEARCH payload."""
    if maximum_uids < 1:
        raise ValueError("Metadata UID search limit is invalid")
    maximum_bytes = maximum_uids * (MAX_METADATA_UID_SEARCH_BYTES // MAX_METADATA_CANDIDATES)
    if not isinstance(messages, list | tuple) or not messages or not messages[0]:
        return []
    # aioimaplib places the UID SEARCH payload first and may retain a tagged
    # completion line in later response elements. Only the first element is a
    # UID set under this adapter contract.
    payload = messages[0]
    if isinstance(payload, bytes):
        if len(payload) > maximum_bytes:
            raise MetadataQueryTooBroadError(f"query_too_broad: metadata search exceeded {maximum_uids} candidate UIDs")
        try:
            text = payload.decode("ascii")
        except UnicodeDecodeError as exc:
            raise MetadataProviderObservationError("Provider returned invalid UID search results") from exc
    elif isinstance(payload, str):
        if len(payload.encode("utf-8")) > maximum_bytes:
            raise MetadataQueryTooBroadError(f"query_too_broad: metadata search exceeded {maximum_uids} candidate UIDs")
        text = payload
    else:
        raise MetadataProviderObservationError("Provider returned invalid UID search results")

    # iCloud omits the untagged `* SEARCH` line when a search has no matches.
    # aioimaplib then exposes only the tagged completion text in `lines`, while
    # compliant empty responses contain an empty payload before that text.
    # Recognize only the observed completion-only format; all other non-UID
    # payloads remain provider observation failures.
    if len(messages) == 1 and re.fullmatch(r"SEARCH completed \(took [0-9]+ ms\)", text, flags=re.IGNORECASE):
        logger.debug("Provider omitted the empty UID SEARCH payload; treating the successful search as empty")
        return []

    result: list[str] = []
    seen: set[str] = set()
    for token in text.split():
        if re.fullmatch(r"[1-9][0-9]*", token) is None:
            raise MetadataProviderObservationError("Provider returned invalid UID search results")
        value = int(token)
        if value > MAX_IMAP_UID or str(value) != token or token in seen:
            raise MetadataProviderObservationError("Provider returned invalid UID search results")
        seen.add(token)
        result.append(token)
    if len(result) > maximum_uids:
        raise MetadataQueryTooBroadError(f"query_too_broad: metadata search exceeded {maximum_uids} candidate UIDs")
    return result


def _imap_status(response: Any) -> str:
    """Return a short normalized status without exposing provider text."""
    if hasattr(response, "result"):
        raw_status = response.result
    elif isinstance(response, tuple) and response:
        raw_status = response[0]
    else:
        raw_status = response
    status = str(raw_status)[:16].upper()
    return status if status in {"OK", "NO", "BAD", "BYE", "PREAUTH"} else "UNKNOWN"


def _imap_effect_status(response: Any) -> MutationStatus:
    """Classify post-command evidence without treating disconnects as rejection."""
    status = _imap_status(response)
    if status == "OK":
        return "succeeded"
    if status in {"NO", "BAD"}:
        return "failed"
    return "unknown"


def _has_already_exists_code(response: Any) -> bool:
    """Detect the RFC 5530 ALREADYEXISTS response code without exposing server text."""
    lines = response[1] if isinstance(response, tuple | list) and len(response) > 1 else getattr(response, "lines", ())
    for line in lines or ():
        text = line.decode("utf-8", "replace") if isinstance(line, bytes | bytearray) else str(line)
        if text.lstrip().upper().startswith("[ALREADYEXISTS]"):
            return True
    return False


def _discard_metadata_imap(imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL) -> None:
    """Release a metadata connection whose command boundary is uncertain."""
    protocol = imap.protocol
    if protocol is not None:
        if isinstance(protocol, aioimaplib.IMAP4ClientProtocol):
            commands = list(protocol.pending_async_commands.values())
            if protocol.pending_sync_command is not None:
                commands.append(protocol.pending_sync_command)
            if protocol.current_command is not None:
                commands.append(protocol.current_command)
            for command in commands:
                command.close(b"Connection discarded", "KO")
            protocol.pending_async_commands.clear()
            protocol.pending_sync_command = None
            protocol.current_command = None
            protocol.incomplete_line = b""
        transport = protocol.transport
        if isinstance(transport, asyncio.BaseTransport):
            with suppress(Exception):
                if isinstance(transport, asyncio.WriteTransport):
                    transport.abort()
                else:
                    transport.close()
        imap.protocol = None


async def _close_metadata_imap(imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL, *, discard: bool = False) -> None:
    """Bound graceful logout and always release the underlying transport."""
    if discard:
        _discard_metadata_imap(imap)
        return
    if imap.protocol is None:
        return
    try:
        async with asyncio.timeout(APPLICATION_LIMITS.provider_timeout_seconds):
            await imap.logout()
    except Exception:
        logger.info("IMAP logout failed")
    finally:
        _discard_metadata_imap(imap)


async def _best_effort_imap_logout(imap: Any) -> None:
    """Close an IMAP session without replacing mutation evidence with cleanup failure."""
    try:
        await imap.logout()
    except (asyncio.CancelledError, Exception):
        logger.debug("IMAP logout failed")


def _raise_for_imap_error(response: Any, operation: str) -> None:
    """Raise a bounded error when an IMAP command returns a non-OK status."""
    status = _imap_status(response)
    if status != "OK":
        raise RuntimeError(f"{operation} failed ({status})")


def _raise_for_imap_command_failure(response: Any, operation: str) -> None:
    """Require an authoritative IMAP command to return OK."""
    _raise_for_imap_error(response, operation)


def _decoded_payload(message: Message) -> bytes | None:
    """Return a decoded MIME payload when the email API produced bytes."""
    payload = message.get_payload(decode=True)
    return payload if isinstance(payload, bytes) else None


_CALENDAR_CONTENT_TYPES = frozenset({"text/calendar", "application/ics", "text/x-vcalendar"})


def _calendar_part_priority(part: Message, is_attachment: bool) -> int | None:
    """Return inline/attachment priority for an eligible leaf, without changing MIME classification."""
    content_type = part.get_content_type()
    if part.is_multipart() or content_type == "message/rfc822":
        return None
    filename = part.get_filename()
    calendar_type = content_type in _CALENDAR_CONTENT_TYPES
    if not calendar_type and not (isinstance(filename, str) and filename.lower().endswith(".ics")):
        return None
    disposition = part.get_content_disposition()
    # The ordinary body/attachment view classifies any named leaf as an attachment.
    # For calendar precedence, a named invite without attachment disposition can still be inline.
    if not is_attachment or disposition == "inline" or (calendar_type and disposition is None):
        return 0
    return 1


def _calendar_part_events(
    part: Message, *, include_meeting_urls: bool
) -> Iterator[tuple[CalendarEventKey, CalendarEvent]]:
    payload = _decoded_payload(part)
    if payload is None:
        raw = part.get_payload()
        if not isinstance(raw, str):
            return
        payload = raw
    method = part.get_param("method")
    yield from parse_calendar_events(
        payload,
        charset=part.get_content_charset("utf-8"),
        mime_method=method if isinstance(method, str) else None,
        include_meeting_urls=include_meeting_urls,
    )


def _calendar_events(parts: Iterable[tuple[Message, bool]], *, include_meeting_urls: bool) -> list[CalendarEvent]:
    candidates = [
        (priority, part)
        for part, is_attachment in parts
        if (priority := _calendar_part_priority(part, is_attachment)) is not None
    ]
    result: list[CalendarEvent] = []
    seen: set[CalendarEventKey] = set()
    for _, part in sorted(candidates, key=lambda item: item[0]):
        for key, event in _calendar_part_events(part, include_meeting_urls=include_meeting_urls):
            if key in seen:
                continue
            seen.add(key)
            result.append(event)
            if len(result) == APPLICATION_LIMITS.calendar_events:
                return result
    return result


def _is_content_href(href: str) -> bool:
    """Whether an anchor href is a useful content link (not empty, a fragment, mailto or script)."""
    normalized_href_scheme = re.sub(r"[\x00-\x20]+", "", href).lower()
    return bool(href) and not href.startswith("#") and not normalized_href_scheme.startswith(("mailto:", "javascript:"))


def _html_links(html: str) -> list[dict[str, str]]:
    """Return the content links of an HTML email body, in document order, one per target.

    Plain-text alternatives often keep a button's label ("SIGN IN") but drop its target,
    so the HTML part is the only place the actionable URL survives.
    """
    soup = BeautifulSoup(html, "html.parser")
    links: list[dict[str, str]] = []
    seen: set[str] = set()
    for link in soup.find_all("a"):
        href = str(link.get("href") or "").strip()
        if not _is_content_href(href) or href in seen:
            continue
        seen.add(href)
        links.append({"text": link.get_text(" ", strip=True), "url": href})
    return links


def _html_to_text(html: str, *, include_link_targets: bool = True) -> str:
    """Convert an HTML email body to readable plain text."""
    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style"]):
        element.decompose()

    for link in soup.find_all("a") if include_link_targets else ():
        href = str(link.get("href") or "").strip()
        if not _is_content_href(href):
            continue

        link_text = link.get_text(" ", strip=True)
        replacement = href if not link_text or link_text == href else f"{link_text} ({href})"
        link.replace_with(replacement)

    soup.smooth()
    text = soup.get_text(separator="\n")
    text = re.sub(r"\n\s*\n", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _discard_imap_after_sync_failure(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    command: aioimaplib.Command,
) -> None:
    """Abort a stream after a multi-step synchronous command loses framing."""
    protocol = imap.protocol
    if protocol is None:
        return
    transport = protocol.transport
    if transport is not None:
        with suppress(Exception):
            if isinstance(transport, asyncio.WriteTransport):
                transport.abort()
            else:
                transport.close()
    if protocol.pending_sync_command is command:
        protocol.pending_sync_command = None
    imap.protocol = None
    command.close(b"IMAP connection aborted", "KO")


def _discard_imap_after_id_failure(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    command: aioimaplib.Command,
) -> None:
    """Abort an IMAP stream whose ID response boundary is no longer known."""
    protocol = imap.protocol
    if protocol is None:
        return
    transport = protocol.transport
    if transport is not None:
        with suppress(Exception):
            if isinstance(transport, asyncio.WriteTransport):
                transport.abort()
            else:
                transport.close()
    imap.protocol = None
    pending_command = protocol.pending_async_commands.get(command.untagged_resp_name)
    if pending_command is command:
        protocol.pending_async_commands.pop(command.untagged_resp_name, None)
    command.close(b"IMAP ID connection aborted", "KO")


async def _send_imap_id(imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL) -> None:
    """Send one compact RFC 2971 ID command when the server advertises it.

    aioimaplib formats ID lists with spaces immediately inside the parentheses,
    which the RFC 2971 grammar does not permit and strict servers such as
    163.com reject. Send the conformant compact form directly instead of first
    issuing a malformed command and then retrying it.

    See: https://github.com/Wh1isper/mcp-email-server/issues/85
    See: https://github.com/Wh1isper/mcp-email-server/issues/217
    """
    protocol = imap.protocol
    if protocol is None:
        logger.warning("IMAP ID command failed: IMAP protocol is not connected")
        return
    if "ID" not in _imap_capabilities(imap):
        return
    command = aioimaplib.Command(
        "ID",
        protocol.new_tag(),
        '("name" "mcp-email-server" "version" "1.0.0")',
        timeout=imap.timeout,
    )
    try:
        response = await protocol.execute(command)
    except asyncio.CancelledError:
        _discard_imap_after_id_failure(imap, command)
        raise
    except aioimaplib.CommandTimeout:
        _discard_imap_after_id_failure(imap, command)
        logger.warning("IMAP ID command timed out")
        raise TimeoutError("IMAP ID command timed out") from None
    except Exception:
        _discard_imap_after_id_failure(imap, command)
        logger.warning("IMAP ID command failed")
        raise ImapTransportError("IMAP ID command failed (TRANSPORT)") from None
    if _imap_status(response) != "OK":
        logger.warning("IMAP ID command failed")


async def _uid_search_with_literals(  # noqa: C901 - explicit synchronizing-command ownership and abort states
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    criteria: Sequence[ImapSearchToken],
) -> Any:
    """Issue a UID SEARCH with RFC 3501 synchronizing UTF-8 literals."""
    protocol = imap.protocol
    if protocol is None or protocol.transport is None:
        raise ImapTransportError("IMAP SEARCH failed: protocol is not connected")
    if not isinstance(protocol.transport, asyncio.WriteTransport):
        raise ImapTransportError("IMAP SEARCH failed: transport cannot write")

    tag = protocol.new_tag()
    current = f"{tag} UID SEARCH CHARSET UTF-8".encode("ascii")
    segments: list[bytes] = []
    literals: list[bytes] = []
    for token in criteria:
        if isinstance(token, _ImapSearchLiteral):
            current += f" {{{len(token.data)}}}".encode("ascii")
            segments.append(current)
            literals.append(token.data)
            current = b""
        else:
            current += b" " + token.encode("ascii")
    segments.append(current)
    continuations = [(literal, segments[index + 1]) for index, literal in enumerate(literals)]
    command = _SynchronizingLiteralCommand(
        tag,
        segments[0],
        continuations,
        writer=protocol.transport.write,
        on_write_failure=lambda failed: _discard_imap_after_sync_failure(imap, failed),
        timeout=imap.timeout,
    )

    try:
        if protocol.pending_sync_command is not None:
            await protocol.pending_sync_command.wait()
        if protocol.pending_async_commands:
            await protocol.wait_async_pending_commands()
        protocol.pending_sync_command = command
        protocol.send(str(command))
        await command.wait()
    except asyncio.CancelledError:
        _discard_imap_after_sync_failure(imap, command)
        raise
    except aioimaplib.CommandTimeout:
        _discard_imap_after_sync_failure(imap, command)
        raise TimeoutError("IMAP SEARCH timed out") from None
    except Exception:
        _discard_imap_after_sync_failure(imap, command)
        raise ImapTransportError("IMAP SEARCH failed (TRANSPORT)") from None
    if command.write_error is not None:
        raise ImapTransportError("IMAP SEARCH failed while writing a literal")
    return command.response


async def _uid_search(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    criteria: Sequence[ImapSearchToken],
) -> Any:
    """Use synchronizing literals, quoted UTF-8, or ASCII atoms as encoded.

    ASCII criteria omit CHARSET so Exchange stays on the #178 path. Non-ASCII
    literals use the #230 continuation framing. Quoted non-ASCII strings are sent
    through aioimaplib with ``CHARSET UTF-8`` because some servers, notably QQ
    Mail, mis-parse the synchronizing-literal form.
    """
    if any(isinstance(token, _ImapSearchLiteral) for token in criteria):
        return await _uid_search_with_literals(imap, criteria)
    charset = "UTF-8" if any(isinstance(token, str) and not token.isascii() for token in criteria) else None
    return await imap.uid_search(*(cast(str, token) for token in criteria), charset=charset)


async def _imap_login(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    user_name: str,
    password: str,
) -> None:
    """Authenticate to IMAP and fail loudly when the server rejects credentials.

    aioimaplib's ``login()`` returns a Response with a ``.result`` of "OK",
    "NO", or "BAD". A "NO" response (e.g. wrong credentials, account locked,
    or a transient rate-limit cool-down on servers like Proton Mail Bridge)
    does NOT raise — and an unchecked caller will happily proceed to issue
    SELECT/FETCH on a NONAUTH connection, producing the misleading error
    ``command SELECT illegal in state NONAUTH``. Worse, each tool call then
    opens a fresh TCP connection and re-attempts ``LOGIN``, which amplifies
    rate-limits on servers that count failed-login attempts and locks the
    account out for tens of minutes.

    Raise immediately on a non-OK result so callers (and end users) see the
    real error and back off, and so a one-off auth failure does not cascade
    into a multi-minute lock-out.
    """
    try:
        response = await imap.login(user_name, password)
    except (asyncio.CancelledError, TimeoutError):
        raise
    except Exception:
        raise ImapTransportError("IMAP login failed (TRANSPORT)") from None
    status = _imap_status(response)
    if status == "OK":
        return
    raise ImapAuthenticationError(f"IMAP login failed ({status})")


def _smtp_utf8_mail_options(smtp: aiosmtplib.SMTP) -> list[str]:
    """Return RFC 6531 legacy-send options or reject before MAIL."""
    if not smtp.supports_extension("smtputf8"):
        raise SMTPNotSupported("SMTPUTF8 is not supported by this server")
    if not smtp.supports_extension("8bitmime"):
        raise SMTPNotSupported("8BITMIME is required by SMTPUTF8")
    return ["SMTPUTF8", "BODY=8BITMIME"]


def _create_ssl_context(verify_ssl: bool) -> ssl.SSLContext | None:
    """Create SSL context for SMTP/IMAP connections.

    Returns None for default verification, or permissive context
    for self-signed certificates when verify_ssl=False.
    """
    if verify_ssl:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _create_starttls_ssl_context(verify_ssl: bool) -> ssl.SSLContext:
    """Create a concrete SSL context for asyncio STARTTLS upgrades."""
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    if not verify_ssl:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _imap_capabilities(imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL) -> set[str]:
    """Return normalized capabilities advertised by the connected IMAP protocol."""
    protocol = imap.protocol
    if protocol is None:
        return set()
    return {
        capability.decode("utf-8", errors="replace").upper()
        if isinstance(capability, bytes)
        else str(capability).upper()
        for capability in protocol.capabilities
    }


async def _refresh_imap_capabilities(imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL) -> set[str]:
    """Refresh and normalize the authoritative post-authentication capabilities.

    aioimaplib checks its protocol capability set again before sending UID
    EXPUNGE or MOVE. Persisting the same normalized snapshot used by our safety
    checks prevents case or authentication-phase drift between those decisions.
    """
    protocol = imap.protocol
    if protocol is None:
        raise ConnectionError("IMAP protocol is not connected")
    await asyncio.wait_for(protocol.capability(), timeout=_IMAP_CAPABILITY_TIMEOUT_SECONDS)
    capabilities = _imap_capabilities(imap)
    protocol.capabilities = capabilities
    return capabilities


async def _enable_imap_utf8_accept(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    capabilities: set[str] | None = None,
) -> None:
    """Negotiate RFC 6855 before any mailbox is selected."""
    capabilities = capabilities if capabilities is not None else await _refresh_imap_capabilities(imap)
    if "ENABLE" not in capabilities or not ({"UTF8=ACCEPT", "UTF8=ONLY"} & capabilities):
        raise ImapUtf8UnsupportedError("IMAP server does not support UTF8=ACCEPT")
    response = await imap.enable("UTF8=ACCEPT")
    enabled = False
    if isinstance(response, tuple) and len(response) > 1:
        lines = response[1]
    else:
        lines = response.lines if isinstance(response, aioimaplib.Response) else []
    for line in lines:
        text = line.decode("ascii", errors="replace") if isinstance(line, bytes | bytearray) else str(line)
        tokens = text.upper().split()
        if tokens and tokens[0] == "ENABLED" and "UTF8=ACCEPT" in tokens[1:]:
            enabled = True
            break
    if _imap_status(response) != "OK" or not enabled:
        raise ImapUtf8UnsupportedError("IMAP server did not enable UTF8=ACCEPT")


def _supports_uid_expunge(imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL) -> bool:
    """Return whether RFC 4315 target-scoped expunge is available."""
    return "UIDPLUS" in _imap_capabilities(imap)


def _append_uid(response: object) -> tuple[int, str] | None:
    if not isinstance(response, tuple) or len(response) != 2 or not isinstance(response[1], list | tuple):
        return None
    for item in response[1]:
        text = item.decode("ascii", errors="replace") if isinstance(item, bytes) else str(item)
        match = re.match(r"(?:\[|OK \[)?APPENDUID ([1-9][0-9]{0,9}) ([1-9][0-9]{0,9})(?:\]|$)", text, re.I)
        if match is not None and all(int(value) <= MAX_IMAP_UID for value in match.groups()):
            return int(match[1]), match[2]
    return None


async def _append_message(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    message: Message,
    *,
    mailbox: str,
    flags: str,
    mode: _ImapAppendMode,
    payload: bytes | None = None,
) -> Any:
    """Append through base IMAP or the RFC 6855 UTF8 data extension."""
    if payload is None:
        payload = _serialize_message_for_imap_append(message, utf8=mode.message_requires_utf8)
    if not mode.message_requires_utf8:
        return await imap.append(payload, mailbox=mailbox, flags=flags)
    if not mode.session_utf8_enabled:
        raise ImapUtf8UnsupportedError("UTF8=ACCEPT was not enabled")

    protocol = imap.protocol
    if protocol is None:
        raise ImapTransportError("IMAP APPEND failed: protocol is not connected")
    command = aioimaplib.Command(
        "APPEND",
        protocol.new_tag(),
        mailbox,
        flags,
        f"UTF8 (~{{{len(payload)}}}",
        loop=asyncio.get_running_loop(),
        timeout=imap.timeout,
    )
    protocol.literal_data = payload + b")"
    try:
        response = await protocol.execute(command)
    except asyncio.CancelledError:
        protocol.literal_data = None
        _discard_imap_after_sync_failure(imap, command)
        raise
    except aioimaplib.CommandTimeout:
        protocol.literal_data = None
        _discard_imap_after_sync_failure(imap, command)
        raise TimeoutError("IMAP APPEND timed out") from None
    except Exception:
        protocol.literal_data = None
        _discard_imap_after_sync_failure(imap, command)
        raise ImapTransportError("IMAP APPEND failed (TRANSPORT)") from None
    protocol.literal_data = None
    return response


async def _prepare_imap_append(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    message: Message,
) -> _ImapAppendMode:
    """Resolve message encoding and RFC 6855 session state before SELECT."""
    message_requires_utf8 = _message_requires_smtputf8(message)
    capabilities = await _refresh_imap_capabilities(imap)
    session_utf8_required = message_requires_utf8 or "UTF8=ONLY" in capabilities
    if session_utf8_required:
        await _enable_imap_utf8_accept(imap, capabilities)
    return _ImapAppendMode(
        message_requires_utf8=message_requires_utf8,
        session_utf8_enabled=session_utf8_required,
    )


async def _uid_expunge(
    imap: aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL,
    email_ids: list[str],
    operation: str,
) -> None:
    """Expunge exactly *email_ids*; never fall back to mailbox-wide EXPUNGE."""
    if not email_ids:
        return
    if not _supports_uid_expunge(imap):
        raise RuntimeError(f"{operation} requires the IMAP UIDPLUS capability for safe UID EXPUNGE")
    response = await imap.uid("expunge", ",".join(email_ids))
    _raise_for_imap_error(response, operation)


async def _imap_starttls(imap: aioimaplib.IMAP4, ssl_context: ssl.SSLContext, host: str) -> None:
    """Upgrade an IMAP connection to TLS via STARTTLS."""
    protocol = imap.protocol
    if protocol is None:
        raise ConnectionError("IMAP protocol is not connected")

    capabilities = _imap_capabilities(imap)
    if "STARTTLS" not in capabilities:
        await protocol.capability()
        capabilities = _imap_capabilities(imap)
    if "STARTTLS" not in capabilities:
        raise OSError("IMAP server does not advertise STARTTLS capability")

    loop = asyncio.get_running_loop()
    response = await protocol.execute(aioimaplib.Command("STARTTLS", protocol.new_tag(), loop=loop))
    status = _imap_status(response)
    if status != "OK":
        raise OSError(f"STARTTLS command failed: {status}")

    transport = protocol.transport
    if transport is None:
        raise ConnectionError("IMAP transport is not connected")
    # aioimaplib declares BaseTransport but immediately calls write() on it;
    # an active asyncio IMAP connection necessarily has a writable transport.
    write_transport = cast(asyncio.WriteTransport, transport)
    tls_transport = await loop.start_tls(
        write_transport,
        protocol,
        ssl_context,
        server_hostname=host,
    )
    if tls_transport is None:
        raise ConnectionError("IMAP STARTTLS did not return a transport")
    protocol.transport = tls_transport
    await protocol.capability()


# Backwards-compatible alias
_create_smtp_ssl_context = _create_ssl_context


def _smtp_error_category(error: Exception) -> str:
    """Map an SMTP transport exception to a bounded, non-sensitive category."""
    if isinstance(error, (SMTPTimeoutError, TimeoutError)):
        return "timeout"
    if isinstance(error, (SMTPServerDisconnected, ConnectionError)):
        return "connection"
    if isinstance(error, ssl.SSLError):
        return "tls"
    if isinstance(error, OSError):
        return "io"
    return "unexpected"


def _format_sender(sender_name: str, sender_address: str) -> str:
    if sender_address.isascii():
        return email.utils.formataddr((str(Header(sender_name, "utf-8")), sender_address))
    # formataddr accepts only ASCII addr-specs. Preserve RFC 6532 UTF-8.
    quoted_name = email.utils.quote(sender_name)
    return f'"{quoted_name}" <{sender_address}>' if quoted_name else sender_address


class EmailClient:
    def __init__(
        self,
        email_server: EmailServer,
        sender: str | None = None,
        *,
        sender_name: str | None = None,
        account_name: str | None = None,
        sender_address: str | None = None,
        imap_non_ascii_search: ImapNonAsciiSearchMode | None = None,
    ):
        self.mutation_guard: Callable[[], None] | None = None
        self.email_server = email_server
        self.account_fingerprint = (
            account_fingerprint(account_name, email_server.host, email_server.port, email_server.user_name)
            if account_name is not None
            else None
        )
        self.imap_non_ascii_search: ImapNonAsciiSearchMode | None = imap_non_ascii_search
        raw_sender = sender or email_server.user_name
        if sender_name is not None and sender_address is not None:
            self.sender_name = sender_name
            self.sender_address = sender_address
        else:
            parsed_sender_name, parsed_sender_address = email.utils.parseaddr(raw_sender)
            self.sender_name = sender_name if sender_name is not None else parsed_sender_name
            self.sender_address = sender_address or parsed_sender_address or None
        self.sender = (
            raw_sender if self.sender_address is None else _format_sender(self.sender_name, self.sender_address)
        )

        self.imap_class = aioimaplib.IMAP4_SSL if self.email_server.use_ssl else aioimaplib.IMAP4

        self.smtp_use_tls = self.email_server.use_ssl
        self.smtp_start_tls = self.email_server.start_ssl
        self.smtp_verify_ssl = self.email_server.verify_ssl

    def _check_mutation_authority(self) -> None:
        if self.mutation_guard is not None:
            self.mutation_guard()

    def _non_ascii_search_encoding(self) -> ImapNonAsciiSearchEncoding:
        """Choose literal or quoted non-ASCII SEARCH text for this account."""
        return resolve_imap_non_ascii_search(self.email_server.host, self.imap_non_ascii_search)

    @property
    def envelope_sender(self) -> str:
        """Return the RFC 5321 reverse-path address for outbound operations."""
        if self.sender_address is None:
            raise ValueError("sender must contain one email address")
        return self.sender_address

    def _imap_connect(self, *, timeout: float | None = None) -> aioimaplib.IMAP4_SSL | aioimaplib.IMAP4:
        """Create a new IMAP connection with the configured SSL context."""
        if timeout is None:
            timeout = APPLICATION_LIMITS.provider_timeout_seconds
        if self.email_server.use_ssl:
            imap_ssl_context = _create_ssl_context(self.email_server.verify_ssl)
            if imap_ssl_context is not None:
                return self.imap_class(
                    self.email_server.host,
                    self.email_server.port,
                    ssl_context=imap_ssl_context,
                    timeout=timeout,
                )
        return self.imap_class(self.email_server.host, self.email_server.port, timeout=timeout)

    async def _connect_imap(self, *, timeout: float | None = None) -> aioimaplib.IMAP4_SSL | aioimaplib.IMAP4:
        """Create, greet, and optionally STARTTLS-upgrade an IMAP connection."""
        imap = self._imap_connect(timeout=timeout)
        return await self._prepare_imap_connection(imap, self.email_server)

    @staticmethod
    async def _abort_imap_connection(imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4) -> None:
        """Close a connection that failed before ownership reached a caller."""
        protocol = imap.protocol
        if protocol is not None and protocol.transport is not None:
            with suppress(Exception):
                protocol.transport.close()
        client_task = imap._client_task
        if isinstance(client_task, asyncio.Future) and not client_task.done():
            client_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await client_task

    @staticmethod
    async def _prepare_imap_connection(
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        server: EmailServer,
    ) -> aioimaplib.IMAP4_SSL | aioimaplib.IMAP4:
        """Wait for greeting and optionally STARTTLS-upgrade an IMAP connection."""
        try:
            await imap._client_task
            await imap.wait_hello_from_server()

            if server.start_ssl:
                ssl_context = _create_starttls_ssl_context(server.verify_ssl)
                await _imap_starttls(imap, ssl_context, server.host)
        except BaseException:
            # Ownership has not reached the operation's normal logout guard yet.
            await EmailClient._abort_imap_connection(imap)
            raise

        return imap

    @staticmethod
    async def _connect_imap_server(server: EmailServer) -> aioimaplib.IMAP4_SSL | aioimaplib.IMAP4:
        """Create, greet, and optionally STARTTLS-upgrade an IMAP connection."""
        if server.use_ssl:
            imap_ssl_context = _create_ssl_context(server.verify_ssl)
            if imap_ssl_context is None:
                imap = aioimaplib.IMAP4_SSL(
                    server.host, server.port, timeout=APPLICATION_LIMITS.provider_timeout_seconds
                )
            else:
                imap = aioimaplib.IMAP4_SSL(
                    server.host,
                    server.port,
                    ssl_context=imap_ssl_context,
                    timeout=APPLICATION_LIMITS.provider_timeout_seconds,
                )
        else:
            imap = aioimaplib.IMAP4(server.host, server.port, timeout=APPLICATION_LIMITS.provider_timeout_seconds)

        return await EmailClient._prepare_imap_connection(imap, server)

    def _get_smtp_ssl_context(self) -> ssl.SSLContext | None:
        """Get SSL context for SMTP connections based on verify_ssl setting."""
        return _create_ssl_context(self.smtp_verify_ssl)

    @staticmethod
    def _parse_address_field(email_message: Message, field_name: str) -> list[str]:
        """Extract one canonical mailbox from a single RFC 5322 address field."""

        return [str(address) for address in _addresses_for_header(email_message, field_name)]

    @staticmethod
    def _parse_recipients(email_message: Message) -> list[str]:
        """Extract one canonical mailbox per To/Cc address.

        Address headers are structured RFC 5322 fields: commas can occur inside
        quoted display names and groups can contain multiple mailboxes.  Parsing
        the header registry's ``Address`` objects avoids treating either form as
        a raw comma-separated string. The display list still combines To and Cc.
        Local To search uses :meth:`_parse_address_field` for ``To`` alone.
        """
        return [
            address
            for field_name in ("To", "Cc")
            for address in EmailClient._parse_address_field(email_message, field_name)
        ]

    @staticmethod
    def _parse_date(date_str: str) -> datetime:
        """Parse email date string to datetime, with fallback to current time."""
        try:
            date_tuple = email.utils.parsedate_tz(date_str)
            if date_tuple:
                return datetime.fromtimestamp(email.utils.mktime_tz(date_tuple), tz=UTC)
            return datetime.now(UTC)
        except Exception:
            return datetime.now(UTC)

    @staticmethod
    def _normalize_attachment_name(name: str) -> str:
        """Normalize attachment filenames for robust MIME round-trip matching."""
        return unicodedata.normalize("NFC", name)

    @staticmethod
    def _is_attachment_part(part) -> bool:
        """Determine whether a MIME part should be treated as an attachment.

        A strict check on ``Content-Disposition: attachment`` misses a common case:
        many clients (notably Apple Mail on iOS/macOS) send images, PDFs and other
        files with ``Content-Disposition: inline`` (or no disposition header at all)
        but with a filename parameter on the part. Those parts are real, user-facing
        attachments — the user uploaded a file and expects it to show up — even
        though they're inlined into the body via Content-ID references.

        Treat a part as an attachment when:
          - the disposition explicitly says ``attachment``, OR
          - the part carries a filename (works for ``inline`` or no disposition), OR
          - the part encapsulates another message as ``message/rfc822``.

        Encapsulated messages are isolated even without a filename so their child
        text cannot be promoted into the outer message body.
        """
        return is_attachment_part(part)

    def _iter_content_parts(
        self,
        part: Message,
        *,
        related_root_only: bool = False,
        signed_content_only: bool = False,
        exclude_encapsulated: bool = False,
        root: bool = True,
    ) -> Iterator[tuple[Message, bool]]:
        """Yield body leaves and attachment roots without entering attachments."""
        if exclude_encapsulated and part.get_content_maintype() == "message":
            return
        signed_container = signed_content_only and part.get_content_type() == "multipart/signed" and part.is_multipart()
        # The decrypted signed root is a content wrapper, even if it has a MIME name.
        if not (root and signed_container) and self._is_attachment_part(part):
            yield part, True
            return
        if part.is_multipart():
            payload = part.get_payload()
            if isinstance(payload, list):
                if signed_container:
                    payload = payload[:1]
                if related_root_only and part.get_content_type() == "multipart/related":
                    payload = _related_root_parts(part, payload)
                for child in payload:
                    if isinstance(child, Message):
                        yield from self._iter_content_parts(
                            child,
                            related_root_only=related_root_only,
                            signed_content_only=signed_content_only,
                            exclude_encapsulated=exclude_encapsulated,
                            root=False,
                        )
            return
        yield part, False

    @staticmethod
    def _listed_attachment_name(part: Message, is_attachment: bool) -> str | None:
        filename = part.get_filename() if is_attachment else None
        return filename if isinstance(filename, str) and filename else None

    @staticmethod
    def _attachment_id(ordinal: int, *, decrypted: bool) -> str:
        view = "decrypted" if decrypted else "outer"
        return f"{view}:{ordinal}"

    def _find_attachment_part(
        self,
        message: Message,
        name: str,
        *,
        signed_content_only: bool = False,
        attachment_id: str | None = None,
    ) -> Message | None:
        """Match a listed root by explicit ID or, when omitted, by exact/NFC name."""
        normalized_name = self._normalize_attachment_name(name)
        fallback = None
        ordinal = 0
        for part, is_attachment in self._iter_content_parts(message, signed_content_only=signed_content_only):
            filename = self._listed_attachment_name(part, is_attachment)
            if filename is None:
                continue
            ordinal += 1
            if attachment_id is not None:
                if attachment_id == self._attachment_id(ordinal, decrypted=signed_content_only):
                    return part if filename == name else None
            elif filename == name:
                return part
            elif fallback is None and self._normalize_attachment_name(filename) == normalized_name:
                fallback = part
        return fallback

    @staticmethod
    def _attachment_content(part: Message) -> bytes | None:
        """Decode leaves or serialize a structured attachment as a usable MIME file.

        Encapsulated messages export the inner message, without the attachment
        wrapper. Multipart attachments need their own content headers and boundary
        to remain parseable. Structured exports use CRLF and may normalize MIME
        serialization; ordinary leaf payloads retain their exact decoded bytes.
        """
        if part.get_content_type() == "message/rfc822":
            payload = part.get_payload()
            if isinstance(payload, list) and len(payload) == 1 and isinstance(payload[0], Message):
                return payload[0].as_bytes(policy=SMTP_POLICY.clone(refold_source="none"))
            return None
        if part.get_content_maintype() == "multipart" and part.is_multipart():
            return _strip_to_content_headers(part).as_bytes(policy=SMTP_POLICY.clone(refold_source="none"))
        return _decoded_payload(part)

    @staticmethod
    def _decode_text_part(part: Message) -> str:
        """Decode a MIME text part without losing the message on a bad charset."""
        payload = _decoded_payload(part)
        if not payload:
            return ""
        return charsets.decode_text(payload, part.get_content_charset("utf-8"))

    def _iter_html_body_parts(self, part: Message) -> Iterator[str]:
        """Yield the nonblank decoded parts of the selected HTML representation."""
        content_type = part.get_content_type()
        if (
            part.get_content_maintype() == "message"
            or self._is_attachment_part(part)
            or content_type == "multipart/encrypted"
        ):
            return

        if not part.is_multipart() or not isinstance(payload := part.get_payload(), list):
            decoded = self._decode_text_part(part) if content_type == "text/html" else ""
            if decoded.strip():
                yield decoded
            return

        if content_type == "multipart/related":
            payload = _related_root_parts(part, payload)
        elif content_type == "multipart/signed":
            payload = payload[:1]

        alternative = content_type == "multipart/alternative"
        for child in reversed(payload) if alternative else payload:
            if not isinstance(child, Message):
                continue
            parts = self._iter_html_body_parts(child)
            if alternative:
                # A missing representation permits fallback; a selected one is atomic.
                first = next(parts, None)
                if first is not None:
                    yield first
                    yield from parts
                    return
            else:
                yield from parts

    def _extract_html_body(self, message: Message) -> str | None:
        """Join eligible markup within the UTF-8 budget, or omit it as a whole."""
        parts: list[str] = []
        html_bytes = 0
        for decoded in self._iter_html_body_parts(message):
            try:
                html_bytes += len(decoded.encode("utf-8"))
            except UnicodeEncodeError:
                return None
            if html_bytes > APPLICATION_LIMITS.body_bytes:
                return None
            parts.append(decoded)
        return "".join(parts) if parts else None

    def _parse_email_data(  # noqa: C901
        self,
        raw_email: bytes,
        email_id: str | None = None,
        body_offset: int = 0,
        max_body_length: int = MAX_BODY_LENGTH,
        parsed: Message | None = None,
        include_headers: tuple[str, ...] = (),
        *,
        decrypted_content: Message | None = None,
        include_calendar: bool = False,
        include_html: bool = False,
        include_attachment_details: bool = False,
    ) -> dict[str, Any]:
        """Parse raw email data into a structured dictionary.

        ``parsed`` lets a caller that already holds the ``policy=default`` parse of
        ``raw_email`` share it instead of paying a second full parse. The read
        path can supply a different root for body, attachment, and calendar data.
        """
        email_message = parsed if parsed is not None else BytesParser(policy=default).parsebytes(raw_email)
        headers = select_content_headers(email_message, include_headers)

        # Extract email parts
        subject = email_message.get("Subject", "")
        sender = email_message.get("From", "")
        date_str = email_message.get("Date", "")

        # Extract reply-thread headers from the fully parsed message. Keep References
        # as one unfolded string so it can be passed back to the compose APIs without
        # imposing a lossy Message-ID tokenization policy.
        message_id = email_message.get("Message-ID")
        in_reply_to = _first_thread_header(email_message, "In-Reply-To")
        references = _first_thread_header(email_message, "References")

        # Extract recipients and parse date. ``to`` remains the display list
        # (To plus Cc). ``to_addresses`` is only the To header, for local search.
        to_addresses = self._parse_recipients(email_message)
        header_to = self._parse_address_field(email_message, "To")
        date = self._parse_date(date_str)

        # Get body content
        body = ""
        html_body = ""  # Fallback if no text/plain
        attachments: list[str] = []
        attachment_details: list[AttachmentDetail] = []

        decrypted = decrypted_content is not None
        content = email_message if decrypted_content is None else decrypted_content
        for part, is_attachment in self._iter_content_parts(content, signed_content_only=decrypted):
            content_type = part.get_content_type()
            if is_attachment:
                filename = self._listed_attachment_name(part, is_attachment)
                if filename is not None:
                    attachments.append(filename)
                    if include_attachment_details:
                        attachment_details.append(
                            AttachmentDetail(
                                attachment_id=self._attachment_id(len(attachments), decrypted=decrypted),
                                filename=filename,
                                content_id=str(part.get("Content-ID", "")) or None,
                                mime_type=content_type,
                            )
                        )
            elif content_type == "text/plain":
                body += self._decode_text_part(part)
            elif content_type == "text/html" and not body:
                html_body += self._decode_text_part(part)

        links: list[dict[str, str]] = []
        seen_urls: set[str] = set()
        link_parts = (
            self._iter_content_parts(email_message, related_root_only=True) if decrypted_content is None else ()
        )
        for part, is_attachment in link_parts:
            if not is_attachment and part.get_content_type() == "text/html":
                for link in _html_links(self._decode_text_part(part)):
                    if link["url"] not in seen_urls:
                        seen_urls.add(link["url"])
                        links.append(link)
        # Fall back to HTML if no plain text was found.
        if not body and html_body:
            body = _html_to_text(html_body, include_link_targets=decrypted_content is None)
        if body_offset < 0:
            raise ValueError("body_offset must be >= 0")
        if max_body_length < 1:
            raise ValueError("max_body_length must be >= 1")

        # Return at most ``max_body_length`` characters starting at ``body_offset``. When more of
        # the body remains past the window, append the ``...[TRUNCATED]`` marker so callers can page
        # through a long email by re-requesting with ``body_offset += max_body_length``.
        if body:
            window = body[body_offset : body_offset + max_body_length]
            if body_offset + max_body_length < len(body):
                window += "...[TRUNCATED]"
            body = window
        email_data = {
            "email_id": email_id or "",
            "message_id": message_id,
            "in_reply_to": in_reply_to,
            "references": references,
            "headers": headers,
            "subject": subject,
            "from": sender,
            "to": to_addresses,
            "to_addresses": header_to,
            "cc": self._parse_address_field(email_message, "Cc"),
            "bcc": self._parse_address_field(email_message, "Bcc"),
            "reply_to": str(email_message.get("Reply-To", "")) or None,
            "has_html": any(
                not attached and part.get_content_type() == "text/html"
                for part, attached in self._iter_content_parts(
                    content, related_root_only=True, signed_content_only=decrypted
                )
            ),
            "body": body,
            "date": date,
            "attachments": attachments,
            "links": links,
            "calendar_events": (
                _calendar_events(
                    self._iter_content_parts(content, signed_content_only=decrypted, exclude_encapsulated=True),
                    include_meeting_urls=not decrypted,
                )
                if include_calendar
                else []
            ),
        }
        if include_attachment_details:
            email_data["attachment_details"] = attachment_details
        if include_html and not decrypted:
            selected_html = self._extract_html_body(content)
            if selected_html is not None:
                email_data["html_body"] = selected_html
        return email_data

    @staticmethod
    def _sanitize_imap_value(
        value: str,
        *,
        non_ascii: ImapNonAsciiSearchEncoding = "literal",
    ) -> ImapSearchToken:
        """Encode user text as an RFC 3501 ``astring``, quoted string, or UTF-8 literal.

        ``literal`` keeps the #230 synchronizing literal for non-ASCII text.
        ``quoted`` sends a quoted UTF-8 string instead. Quoted mode rejects CR
        and LF before the command is written, because those bytes would split
        the single-line SEARCH. Other controls stay rejected in both modes.
        """
        if non_ascii == "quoted" and any(char in "\r\n" for char in value):
            raise ValueError("IMAP search values must not contain CR or LF")
        if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
            raise ValueError("IMAP search values must not contain control characters")
        if not value.isascii():
            if non_ascii == "quoted":
                return _quote_imap_search_text(value)
            return _ImapSearchLiteral(value.encode("utf-8"))
        if _is_imap_astring(value):
            return value
        return _quote_imap_search_text(value)

    @staticmethod
    def _build_search_criteria(  # noqa: C901 - explicit independent IMAP search keys
        before: datetime | None = None,
        since: datetime | None = None,
        subject: str | None = None,
        body: str | None = None,
        text: str | None = None,
        from_address: str | None = None,
        to_address: str | None = None,
        seen: bool | None = None,
        flagged: bool | None = None,
        answered: bool | None = None,
        has_attachment: bool | None = None,
        tag_keywords: list[str] | None = None,
        tag_match: Literal["all", "any"] = "all",
        non_ascii_search: ImapNonAsciiSearchEncoding = "literal",
    ) -> list[ImapSearchToken]:
        search_criteria: list[ImapSearchToken] = []
        before_utc = normalize_datetime_boundary(before, field_name="before")
        since_utc = normalize_datetime_boundary(since, field_name="since")

        # IMAP BEFORE/SINCE compare only the calendar part of INTERNALDATE and
        # disregard its time and timezone. Accepted INTERNALDATE offsets are
        # strictly less than 24 hours, so include the adjacent local date on
        # each side and apply the exact UTC interval after FETCH INTERNALDATE.
        if before_utc is not None:
            try:
                candidate_before = before_utc.date() + timedelta(days=2)
            except OverflowError:
                candidate_before = None
            if candidate_before is not None:
                search_criteria.extend([
                    "BEFORE",
                    f"{candidate_before.day:02d}-{_IMAP_MONTHS[candidate_before.month - 1]}-"
                    f"{candidate_before.year:04d}",
                ])
        if since_utc is not None:
            try:
                candidate_since = since_utc.date() - timedelta(days=1)
            except OverflowError:
                candidate_since = None
            if candidate_since is not None:
                search_criteria.extend([
                    "SINCE",
                    f"{candidate_since.day:02d}-{_IMAP_MONTHS[candidate_since.month - 1]}-{candidate_since.year:04d}",
                ])

        # Substring-match fields (IMAP keyword, value)
        text_criteria = [
            ("SUBJECT", subject),
            ("BODY", body),
            ("TEXT", text),
            ("FROM", from_address),
            ("TO", to_address),
        ]
        for keyword, value in text_criteria:
            if value:
                search_criteria.extend([
                    keyword,
                    EmailClient._sanitize_imap_value(value, non_ascii=non_ascii_search),
                ])

        # Attachment heuristic: most attachments are carried in multipart/mixed.
        # May miss some types (e.g. inline images) or yield false positives.
        if has_attachment is True:
            search_criteria.extend(["HEADER", "Content-Type", "multipart/mixed"])
        elif has_attachment is False:
            search_criteria.extend(["NOT", "HEADER", "Content-Type", "multipart/mixed"])

        # Flag-based criteria using mapping to reduce complexity
        flag_criteria = [
            (seen, {True: "SEEN", False: "UNSEEN"}),
            (flagged, {True: "FLAGGED", False: "UNFLAGGED"}),
            (answered, {True: "ANSWERED", False: "UNANSWERED"}),
        ]
        for flag_value, criteria_map in flag_criteria:
            if flag_value in criteria_map:
                search_criteria.append(criteria_map[flag_value])

        keywords = tag_keywords or []
        if tag_match not in ("all", "any"):
            raise ValueError("tag_match must be 'all' or 'any'")
        for keyword in keywords:
            if not _is_valid_imap_flag(keyword) or keyword.startswith("\\"):
                raise ValueError("Invalid configured IMAP keyword")
        if keywords and tag_match == "all":
            for keyword in keywords:
                search_criteria.extend(["KEYWORD", keyword])
        elif keywords and tag_match == "any":
            search_criteria.extend(["OR"] * (len(keywords) - 1))
            for keyword in keywords:
                search_criteria.extend(["KEYWORD", keyword])

        return search_criteria or ["ALL"]

    def _parse_headers(self, email_id: str, raw_headers: bytes) -> dict[str, Any] | None:
        """Parse raw email headers into metadata dictionary.

        Note: this parses only header data (BODY.PEEK[HEADER]) so it cannot
        populate the attachments list — that requires fetching BODYSTRUCTURE
        or the full body. The attachments list is intentionally returned
        empty here; ``_parse_email_data`` populates it from the full body.
        """
        try:
            parser = BytesParser(policy=default)
            email_message = parser.parsebytes(raw_headers)

            subject = email_message.get("Subject", "")
            sender = email_message.get("From", "")
            date_str = email_message.get("Date", "")
            # Expose Message-ID for reply threading and de-duplication on the client.
            message_id = email_message.get("Message-ID")

            header_to = self._parse_address_field(email_message, "To")
            header_cc = self._parse_address_field(email_message, "Cc")
            date = self._parse_date(date_str)

            return {
                "email_id": email_id,
                "message_id": message_id,
                "subject": subject,
                "from": sender,
                "to": [*header_to, *header_cc],  # Existing projection stores To+Cc in this order.
                "to_addresses": header_to,
                "cc": header_cc,
                "date": date,
                "attachments": [],
            }
        except Exception:
            logger.error("Error parsing email headers")
            return None

    async def _fetch_dates_chunk(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        chunk: list[bytes] | list[str],
        chunk_num: int,
        total_chunks: int,
        timeout: float = 30.0,
    ) -> dict[str, datetime]:
        """Fetch INTERNALDATE for the returned UIDs in one chunk."""
        uid_list = ",".join(uid.decode() if isinstance(uid, bytes) else uid for uid in chunk)
        chunk_start = time.perf_counter()
        response = await asyncio.wait_for(
            imap.uid("fetch", uid_list, "(INTERNALDATE)"),
            timeout=timeout,
        )
        _raise_for_imap_command_failure(response, f"FETCH INTERNALDATE for {len(chunk)} UIDs")
        _, data = response
        chunk_elapsed = time.perf_counter() - chunk_start

        expected_uids = {uid.decode() if isinstance(uid, bytes) else uid for uid in chunk}
        chunk_dates: dict[str, datetime] = {}
        error = "Provider returned invalid INTERNALDATE metadata"
        for _, attributes in _metadata_fetch_rows(data, error):
            uid = _metadata_fetch_uid(attributes, error)
            date = attributes.get(b"INTERNALDATE")
            if (
                uid not in expected_uids
                or uid in chunk_dates
                or not isinstance(date, bytes)
                or not date.startswith(b'"')
            ):
                raise MetadataProviderObservationError(error)
            try:
                date_str = date[1:-1].decode("ascii").strip()
                chunk_dates[uid] = datetime.strptime(date_str, "%d-%b-%Y %H:%M:%S %z")
            except (UnicodeDecodeError, ValueError) as exc:
                raise MetadataProviderObservationError(error) from exc

        # UID FETCH can succeed while omitting expunged UIDs (RFC 3501 §6.4.8).
        if total_chunks > 1:
            logger.info(
                f"Fetched dates chunk {chunk_num}/{total_chunks}: {len(chunk_dates)} UIDs in {chunk_elapsed:.2f}s"
            )

        return chunk_dates

    async def _batch_fetch_dates(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        email_ids: list[bytes] | list[str],
        chunk_size: int = _METADATA_UID_FETCH_CHUNK_SIZE,
    ) -> dict[str, datetime]:
        """Batch fetch INTERNALDATE for all UIDs in sequential chunks.

        Uses a conservative chunk_size (default 500) to avoid hitting
        Python's recursion limit in aioimaplib's recursive response parser
        (see: aioimaplib _handle_responses). IMAP connections are sequential
        by protocol, so chunks must be fetched serially — not in parallel.
        """
        if not email_ids:
            return {}

        # Split into chunks
        chunks = [email_ids[i : i + chunk_size] for i in range(0, len(email_ids), chunk_size)]
        total_chunks = len(chunks)

        # Fetch chunks sequentially (IMAP protocol is sequential on a single connection)
        uid_dates: dict[str, datetime] = {}
        for chunk_num, chunk in enumerate(chunks, 1):
            chunk_dates = await self._fetch_dates_chunk(imap, chunk, chunk_num, total_chunks)
            uid_dates.update(chunk_dates)

        return uid_dates

    async def _batch_fetch_headers(  # noqa: C901 - bounded provider response alternatives
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        email_ids: list[bytes] | list[str],
        *,
        include_flags: bool = False,
        chunk_size: int = 100,
        header_budget: _MetadataHeaderBudget | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Fetch bounded header chunks, optionally retaining canonical flags."""
        if not email_ids:
            return {}

        str_ids = [uid.decode() if isinstance(uid, bytes) else uid for uid in email_ids]
        results: dict[str, dict[str, Any]] = {}
        budget = header_budget or _MetadataHeaderBudget()
        partial = f"<0.{MAX_METADATA_HEADER_BYTES + 1}>"
        fetch_item = f"(FLAGS BODY.PEEK[HEADER]{partial})" if include_flags else f"BODY.PEEK[HEADER]{partial}"
        chunk_size = min(chunk_size, _header_fetch_uid_limit())
        for start in range(0, len(str_ids), chunk_size):
            chunk = str_ids[start : start + chunk_size]
            uid_list = ",".join(chunk)
            response = await imap.uid("fetch", uid_list, fetch_item)
            _raise_for_imap_command_failure(response, f"FETCH headers for {len(chunk)} UIDs")
            _, data = response
            for i, item in enumerate(data):
                if not isinstance(item, bytes) or b"BODY[HEADER]" not in item:
                    continue
                uid_match = re.search(rb"UID (\d+)", item)
                protocol_items = [item]
                if i + 2 < len(data) and isinstance(data[i + 2], bytes):
                    protocol_items.append(data[i + 2])
                if uid_match and i + 1 < len(data) and isinstance(data[i + 1], bytearray):
                    uid = uid_match.group(1).decode()
                    raw_headers = bytes(data[i + 1])
                    budget.add(raw_headers)
                    metadata = self._parse_headers(uid, raw_headers)
                elif i + 2 < len(data) and isinstance(data[i + 1], bytearray):
                    uid_after_match = re.search(rb"UID (\d+)", data[i + 2]) if isinstance(data[i + 2], bytes) else None
                    if uid_after_match is None:
                        continue
                    uid = uid_after_match.group(1).decode()
                    raw_headers = bytes(data[i + 1])
                    budget.add(raw_headers)
                    metadata = self._parse_headers(uid, raw_headers)
                else:
                    continue
                if metadata:
                    if include_flags:
                        flags_match = next(
                            (
                                match
                                for protocol in protocol_items
                                if (match := re.search(rb"FLAGS \(([^)]*)\)", protocol)) is not None
                            ),
                            None,
                        )
                        metadata["_flags"] = (
                            flags_match.group(1).decode(errors="replace").split() if flags_match is not None else []
                        )
                    results[uid] = metadata
        return results

    async def _batch_fetch_flags(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        email_ids: list[str],
        *,
        chunk_size: int = 500,
    ) -> dict[str, list[str]]:
        if not email_ids:
            return {}
        results: dict[str, list[str]] = {}
        for start in range(0, len(email_ids), chunk_size):
            chunk = email_ids[start : start + chunk_size]
            response = await imap.uid("fetch", ",".join(chunk), "(FLAGS)")
            _raise_for_imap_command_failure(response, f"FETCH flags for {len(chunk)} UIDs")
            for item in response[1]:
                if not isinstance(item, bytes):
                    continue
                uid_match = re.search(rb"UID (\d+)", item)
                flags_match = re.search(rb"FLAGS \(([^)]*)\)", item)
                if uid_match is not None and flags_match is not None:
                    results[uid_match.group(1).decode()] = flags_match.group(1).decode(errors="replace").split()
        return results

    async def get_email_flags(self, email_ids: list[str], mailbox: str = "INBOX") -> dict[str, list[str]]:
        """Fetch current flags for a bounded UID page without reading headers or bodies."""
        _validate_imap_uids(email_ids)
        if len(email_ids) > 100:
            raise ValueError("email_ids must contain at most 100 values")
        imap = await self._connect_imap()
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")
            flags = await self._batch_fetch_flags(imap, email_ids)
            if set(flags) != set(email_ids):
                raise RuntimeError("Provider returned incomplete flag metadata")
            return flags
        except (TimeoutError, aioimaplib.CommandTimeout, asyncio.CancelledError):
            _discard_metadata_imap(imap)
            raise
        finally:
            await _close_metadata_imap(imap)

    async def _batch_fetch_senders(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        email_ids: list[bytes] | list[str],
        chunk_size: int = 500,
        header_budget: _MetadataHeaderBudget | None = None,
    ) -> dict[str, str]:
        """Batch fetch the From header for all UIDs (chunked, sequential), for allowlist filtering.

        Returns {uid: raw From header} for UIDs with a FETCH row. A row that
        cannot establish its UID or sender header fails the fetch.
        """
        if not email_ids:
            return {}

        chunk_size = min(chunk_size, _header_fetch_uid_limit())
        chunks = [email_ids[i : i + chunk_size] for i in range(0, len(email_ids), chunk_size)]
        senders: dict[str, str] = {}
        budget = header_budget or _MetadataHeaderBudget()
        for chunk in chunks:
            str_ids = [uid.decode() if isinstance(uid, bytes) else uid for uid in chunk]
            uid_list = ",".join(str_ids)
            partial = f"<0.{MAX_METADATA_HEADER_BYTES + 1}>"
            fetch_response = await imap.uid("fetch", uid_list, f"BODY.PEEK[HEADER.FIELDS (FROM)]{partial}")
            _raise_for_imap_command_failure(fetch_response, f"FETCH From headers for {len(chunk)} UIDs")
            _, data = fetch_response
            requested = set(str_ids)
            error = "Provider returned invalid sender metadata"
            for _, attributes in _metadata_fetch_rows(data, error):
                uid = _metadata_fetch_uid(attributes, error)
                literal = attributes.get(_FETCH_FROM)
                if uid not in requested or uid in senders or not isinstance(literal, bytearray):
                    raise MetadataProviderObservationError(error)
                raw_headers = bytes(literal)
                budget.add(raw_headers)
                metadata = self._parse_headers(uid, raw_headers)
                if metadata is None:
                    raise MetadataProviderObservationError(error)
                senders[uid] = metadata["from"]
        return senders

    async def _enforce_sender_allowlist(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        email_id: str,
        allowed_senders: list[str] | None,
    ) -> None:
        """Raise ValueError (identical to not-found) when sender is not on the allowlist.

        No-op when ``allowed_senders`` is empty or None (backwards-compatible).
        """
        if allowed_senders:
            uid_senders = await self._batch_fetch_senders(imap, [email_id])
            if not sender_allowed(uid_senders.get(email_id, ""), allowed_senders):
                msg = f"Failed to fetch email with UID {email_id}"
                logger.error(msg)
                raise ValueError(msg)

    async def _blocked_uids(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        email_ids: list[str],
        allowed_senders: list[str] | None,
    ) -> set[str]:
        """UIDs whose From is not on the allowlist. Empty set when no allowlist (no IMAP work)."""
        if not allowed_senders:
            return set()
        uid_senders = await self._batch_fetch_senders(imap, email_ids)
        return {uid for uid in email_ids if not sender_allowed(uid_senders.get(uid, ""), allowed_senders)}

    @staticmethod
    def _response_bytes(data: Any) -> bytes:
        if not isinstance(data, list | tuple):
            return b""
        parts: list[bytes] = []
        for item in data:
            if isinstance(item, bytes):
                parts.append(item)
            elif isinstance(item, bytearray):
                parts.append(bytes(item))
        return b" ".join(parts)

    @staticmethod
    def _match_status_int(payload: bytes, name: bytes) -> int | None:
        match = re.search(rb"\b" + name + rb"\s+(\d+)\b", payload, re.IGNORECASE)
        if match is None:
            return None
        return int(match.group(1))

    @staticmethod
    def _parse_mailbox_status_fields(response: Any) -> tuple[int | None, int | None, int]:
        """Return UIDVALIDITY, UIDNEXT, and MESSAGES.

        MESSAGES is required. UIDVALIDITY and UIDNEXT may be omitted.
        ``None`` means that response did not carry the field. Callers keep the
        absence instead of inventing an epoch or an allocation counter.
        """

        _raise_for_imap_command_failure(response, "STATUS mailbox")
        _, data = response
        payload = EmailClient._response_bytes(data)
        message_count = EmailClient._match_status_int(payload, b"MESSAGES")
        if message_count is None:
            raise RuntimeError("STATUS mailbox did not return required bounded state")
        uidvalidity = EmailClient._match_status_int(payload, b"UIDVALIDITY")
        uidnext = EmailClient._match_status_int(payload, b"UIDNEXT")
        if message_count < 0 or (uidvalidity is not None and uidvalidity < 1) or (uidnext is not None and uidnext < 1):
            raise RuntimeError("STATUS mailbox returned invalid state")
        return uidvalidity, uidnext, message_count

    @staticmethod
    def _parse_select_state_fields(response: Any) -> tuple[int | None, int | None]:
        """Return UIDVALIDITY and UIDNEXT when SELECT carried them.

        EXISTS is not a substitute for STATUS MESSAGES. A bare untagged count
        is ignored so a short SELECT payload cannot be mistaken for UIDNEXT.
        """

        if not isinstance(response, tuple) or len(response) < 2:
            return None, None
        payload = EmailClient._response_bytes(response[1])
        uidvalidity = EmailClient._match_status_int(payload, b"UIDVALIDITY")
        uidnext = EmailClient._match_status_int(payload, b"UIDNEXT")
        if uidvalidity is not None and uidvalidity < 1:
            uidvalidity = None
        if uidnext is not None and uidnext < 1:
            uidnext = None
        return uidvalidity, uidnext

    @staticmethod
    def _parse_select_exists(response: object) -> int | None:
        if not isinstance(response, tuple) or len(response) < 2 or not isinstance(response[1], list | tuple):
            return None
        for raw in reversed(response[1]):
            if isinstance(raw, bytes | bytearray):
                match = re.fullmatch(rb"(?:\* )?([0-9]{1,10}) EXISTS", raw.strip(), re.IGNORECASE)
                if match is not None:
                    return int(match[1])
        return None

    @staticmethod
    def _parse_mailbox_state(response: Any) -> MailboxState:
        """Parse a STATUS response that includes every qualification field.

        Qualification itself uses :meth:`_status_mailbox`, which preserves an
        omitted UIDNEXT or UIDVALIDITY as unknown. This helper remains strict
        for callers that already hold a complete response.
        """

        uidvalidity, uidnext, message_count = EmailClient._parse_mailbox_status_fields(response)
        if uidvalidity is None or uidnext is None:
            raise RuntimeError("STATUS mailbox did not return required bounded state")
        return MailboxState(uidvalidity=uidvalidity, uidnext=uidnext, message_count=message_count)

    @staticmethod
    def _inventory_response_uids(response: aioimaplib.Response, sequences: range | None) -> Iterator[str]:
        _raise_for_imap_command_failure(response, "FETCH mailbox UID inventory")
        _, data = response
        error = "Provider returned invalid UID inventory"
        seen_sequences: set[int] = set()
        for raw_sequence, attributes in _metadata_fetch_rows(data, error, legacy_inventory=sequences is None):
            uid = _metadata_fetch_uid(attributes, error)
            if sequences is not None:
                if _FETCH_UID_NUMBER.fullmatch(raw_sequence) is None:
                    raise MetadataProviderObservationError(error)
                sequence = int(raw_sequence)
                if sequence not in sequences or sequence in seen_sequences:
                    raise MetadataProviderObservationError(error)
                seen_sequences.add(sequence)
            yield uid

    async def _fetch_uid_inventory(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        *,
        maximum_uids: int,
        message_count: int | None = None,
    ) -> list[str]:
        """Read actual mailbox membership without relying on the search index.

        With a known count, sequence-number FETCH keeps each response bounded.
        Otherwise use a single UID FETCH. Expunge gaps in the UID set are not
        allocation counters, and a partial inventory cannot prove coverage.
        """
        if maximum_uids < 1:
            raise ValueError("Metadata UID inventory limit is invalid")
        limit_message = f"query_too_broad: metadata search exceeded {maximum_uids} candidate UIDs"
        if message_count is not None and message_count > maximum_uids:
            raise MetadataQueryTooBroadError(limit_message)

        batches = (
            (None,)
            if message_count is None
            else (
                range(start, min(start + _METADATA_UID_FETCH_CHUNK_SIZE, message_count + 1))
                for start in range(1, message_count + 1, _METADATA_UID_FETCH_CHUNK_SIZE)
            )
        )
        found: dict[str, None] = {}
        for batch in batches:
            if batch is None:
                response = await imap.uid("fetch", "1:*", "(UID)")
            else:
                response = await imap.fetch(f"{batch.start}:{batch.stop - 1}", "(UID)")
            for uid in self._inventory_response_uids(response, batch):
                if uid in found:
                    raise MetadataProviderObservationError("Provider returned invalid UID inventory")
                found[uid] = None
                if len(found) > maximum_uids:
                    raise MetadataQueryTooBroadError(limit_message)
        return list(found)

    async def _status_mailbox(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        mailbox: str,
    ) -> MailboxState:
        """Read mailbox qualification without inventing omitted provider fields.

        A complete STATUS response is returned unchanged. When UIDNEXT or
        UIDVALIDITY is missing, SELECT is checked next because some servers
        put those values only in the SELECT response codes. A field that is
        still missing stays ``None``. Conflicting UIDVALIDITY values reject
        the observation instead of combining fields from different epochs.

        Omitted UIDNEXT is not replaced with ``max(uid) + 1``. Snapshot and
        delta reads use ``UID FETCH 1:* (UID)`` as coverage evidence, so an
        expunge gap does not change the message count or hide a UID. Omitted
        UIDVALIDITY is not replaced with a hash of the UID set. Callers must
        not reuse rows across observations that have no UIDVALIDITY. MESSAGES
        remains required.
        """

        response = await imap.status(_quote_mailbox(mailbox), "(UIDVALIDITY UIDNEXT MESSAGES)")
        uidvalidity, uidnext, message_count = self._parse_mailbox_status_fields(response)
        if uidvalidity is None or uidnext is None:
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")
            selected_validity, selected_next = self._parse_select_state_fields(select_response)
            if uidvalidity is not None and selected_validity is not None and uidvalidity != selected_validity:
                raise MetadataProviderObservationError("Provider UIDVALIDITY changed between STATUS and SELECT")
            if uidvalidity is None and selected_validity is not None:
                uidvalidity = selected_validity
            if uidnext is None and selected_next is not None:
                uidnext = selected_next
        if uidnext is None:
            _notice_mailbox_state(
                "uidnext",
                "IMAP STATUS omitted UIDNEXT; coverage uses the UID inventory instead of an allocation counter",
            )
        if uidvalidity is None:
            _notice_mailbox_state(
                "uidvalidity",
                "IMAP STATUS omitted UIDVALIDITY; cached rows will not be reused",
            )
        return MailboxState(
            uidvalidity=uidvalidity,
            uidnext=uidnext,
            message_count=message_count,
        )

    @staticmethod
    def _reconcile_select_count(state: MailboxState, select_response: Any) -> tuple[int, bool]:
        """Reconcile SELECT EXISTS against STATUS MESSAGES.

        RFC 3501 defines EXISTS as the selected mailbox's message count. Some
        providers (such as Alibaba Enterprise Mail) report the highest UID in
        STATUS MESSAGES while SELECT EXISTS still carries the true count.
        """
        selected_validity, _ = EmailClient._parse_select_state_fields(select_response)
        if state.uidvalidity is not None and selected_validity is not None and state.uidvalidity != selected_validity:
            raise MetadataProviderObservationError("Provider UIDVALIDITY changed between STATUS and SELECT")
        select_exists = EmailClient._parse_select_exists(select_response)
        if select_exists is not None and select_exists != state.message_count:
            _notice_mailbox_state(
                "status_messages",
                "IMAP STATUS MESSAGES disagreed with SELECT EXISTS; coverage uses SELECT EXISTS and the observed UID set",
            )
            return select_exists, True
        return state.message_count, False

    async def _reverify_select_count(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        mailbox: str,
        final_state: MailboxState,
        expected_count: int,
    ) -> tuple[int, bool, bool]:
        """Re-check SELECT EXISTS when STATUS MESSAGES disagreed with SELECT.

        A server that reports the highest UID as STATUS MESSAGES can leave
        STATUS unchanged after an expunge of an older message. Re-selecting
        confirms that EXISTS and the epoch codes stayed stable across the read.
        """
        final_select = await imap.select(_quote_mailbox(mailbox))
        _raise_for_imap_error(final_select, f"SELECT mailbox {mailbox}")
        final_exists = self._parse_select_exists(final_select)
        final_validity, final_next = self._parse_select_state_fields(final_select)
        uidvalidity_changed = (
            final_state.uidvalidity is not None
            and final_validity is not None
            and final_state.uidvalidity != final_validity
        )
        uidnext_changed = (
            final_state.uidnext is not None and final_next is not None and final_state.uidnext != final_next
        )
        exists_stable = not uidvalidity_changed and not uidnext_changed and final_exists == expected_count
        return (
            final_exists if final_exists is not None else expected_count,
            exists_stable,
            uidvalidity_changed,
        )

    async def _snapshot_uid_list(
        self,
        imap: aioimaplib.IMAP4_SSL | aioimaplib.IMAP4,
        state: MailboxState,
        mailbox: str,
        *,
        maximum_uids: int,
        message_count: int | None = None,
    ) -> list[str]:
        """List snapshot UIDs, using UID FETCH when qualification is incomplete.

        A server that omits UIDNEXT or UIDVALIDITY does not get ``UID SEARCH``
        as its membership source. Some of those servers accept SEARCH and then
        return an empty set for a mailbox that has messages. The UID inventory
        is the coverage evidence instead. A qualified SEARCH result that
        exceeds the mailbox message count also requires a mailstore inventory.
        """

        expected_count = state.message_count if message_count is None else message_count
        if state.uidnext is None or state.uidvalidity is None:
            if expected_count == 0:
                return []
            return await self._fetch_uid_inventory(imap, maximum_uids=maximum_uids)
        search_response = await imap.uid_search("ALL", charset=None)
        _raise_for_imap_command_failure(search_response, f"SEARCH mailbox {mailbox}")
        _, messages = search_response
        search_uids = _normalize_search_uids(messages, maximum_uids=maximum_uids)
        if len(search_uids) > expected_count:
            if expected_count == 0:
                return []
            return await self._fetch_uid_inventory(imap, maximum_uids=maximum_uids, message_count=expected_count)
        return search_uids

    async def get_mailbox_state(self, mailbox: str = "INBOX") -> MailboxState:
        """Read the small provider state needed to qualify a complete projection."""
        imap = await self._connect_imap()
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            return await self._status_mailbox(imap, mailbox)
        except (TimeoutError, aioimaplib.CommandTimeout, asyncio.CancelledError):
            _discard_metadata_imap(imap)
            raise
        finally:
            await _close_metadata_imap(imap)

    async def get_mailbox_metadata_snapshot(  # noqa: C901 - bounded snapshot evidence checks
        self,
        mailbox: str = "INBOX",
        *,
        maximum_window: int | None = None,
        candidate_limit: int = MAX_METADATA_CANDIDATES,
        retained_emails: Sequence[dict[str, Any]] | None = None,
        retained_uidvalidity: int | None = None,
    ) -> MailboxMetadataSnapshot:
        """Observe one bounded recent UID window without fetching message bodies.

        UIDs are fetched newest-first. Each batch has its own refresh timeout and
        header budget. Connection establishment has the same bounded timeout.
        Rows retained from an earlier snapshot are reused only when their supplied
        UIDVALIDITY is a real provider value and matches this observation. A
        missing UIDVALIDITY never reuses rows. A batch failure returns the newest
        rows with ``complete=False`` instead of dropping them. A partial result
        never claims complete coverage.
        """
        if maximum_window is None:
            maximum_window = metadata_snapshot_row_limit()
        if maximum_window < 1 or candidate_limit < 1:
            raise ValueError("Metadata snapshot window is invalid")
        timeout_seconds = metadata_refresh_timeout_seconds()
        batch_limit = metadata_refresh_batch_limit()
        uid_ceiling = max(candidate_limit, maximum_window)
        async with asyncio.timeout(timeout_seconds):
            imap = await self._connect_imap(timeout=timeout_seconds)
        observed_at = datetime.now(UTC)
        mailbox_info = MailboxInfo(name=mailbox, delimiter="", flags=[])
        batch_failed = False
        try:
            async with asyncio.timeout(timeout_seconds):
                await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
                await _send_imap_id(imap)
                list_response = await imap.list(
                    '""',
                    _quote_mailbox(mailbox),  # pyright: ignore[reportArgumentType]
                )
                if isinstance(list_response, tuple) and str(list_response[0]).upper() == "OK":
                    for parsed in _parse_list_responses(list_response[1]):
                        if parsed.name == mailbox:
                            mailbox_info = parsed
                            break
                state = await self._status_mailbox(imap, mailbox)
                select_response = await imap.select(_quote_mailbox(mailbox))
                _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")
                observed_count, status_disagrees = self._reconcile_select_count(state, select_response)
                email_ids = await self._snapshot_uid_list(
                    imap,
                    state,
                    mailbox,
                    maximum_uids=uid_ceiling,
                    message_count=observed_count,
                )
            if len(email_ids) > uid_ceiling:
                raise MetadataQueryTooBroadError(
                    f"query_too_broad: metadata search exceeded {uid_ceiling} candidate UIDs"
                )
            selected_ids = sorted(email_ids, key=_uid_sort_key, reverse=True)[:maximum_window]
            retained = _retained_snapshot_rows(
                retained_emails if _same_provider_epoch(retained_uidvalidity, state) else None,
                allowed=set(selected_ids),
            )
            missing = [uid for uid in selected_ids if uid not in retained]
            fetched: dict[str, dict[str, Any]] = {}
            uid_dates: dict[str, datetime] = {
                uid: row["_internal_date"]
                for uid, row in retained.items()
                if isinstance(row.get("_internal_date"), datetime)
            }
            for batch in _metadata_refresh_batches(missing, batch_limit):
                try:
                    async with asyncio.timeout(timeout_seconds):
                        batch_dates = await self._batch_fetch_dates(imap, batch)
                        metadata_by_uid = await self._batch_fetch_headers(imap, batch, include_flags=True)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not any(uid in fetched or uid in retained for uid in selected_ids):
                        raise
                    batch_failed = True
                    log_safe_failure("Metadata snapshot batch failed; keeping the newest fetched rows", exc)
                    break
                for uid in batch:
                    metadata = metadata_by_uid.get(uid)
                    if not isinstance(metadata, dict):
                        continue
                    copied = dict(metadata)
                    copied["_internal_date"] = batch_dates.get(uid)
                    fetched[uid] = copied
                    internal_date = copied["_internal_date"]
                    if isinstance(internal_date, datetime):
                        uid_dates[uid] = internal_date
                    else:
                        uid_dates.pop(uid, None)
            emails: list[dict[str, Any]] = []
            for uid in selected_ids:
                row = fetched.get(uid)
                if row is None:
                    row = retained.get(uid)
                if row is not None:
                    emails.append(row)
            final_state = state
            exists_stable = True
            select_uidvalidity_changed = False
            final_message_count = observed_count
            if not batch_failed:
                try:
                    async with asyncio.timeout(timeout_seconds):
                        final_state = await self._status_mailbox(imap, mailbox)
                        if status_disagrees:
                            (
                                final_message_count,
                                exists_stable,
                                select_uidvalidity_changed,
                            ) = await self._reverify_select_count(imap, mailbox, final_state, observed_count)
                        else:
                            final_message_count = final_state.message_count
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not emails:
                        raise
                    batch_failed = True
                    log_safe_failure("Metadata snapshot batch failed; keeping the newest fetched rows", exc)
            if not batch_failed and (state.uidvalidity != final_state.uidvalidity or select_uidvalidity_changed):
                # The two observations disagree, including unknown versus a real
                # epoch. Two omitted UIDVALIDITY values are one consistent read;
                # they are still ineligible for reuse on a later request.
                emails = []
            reported_state = (
                MailboxState(
                    uidvalidity=final_state.uidvalidity,
                    uidnext=final_state.uidnext,
                    message_count=final_message_count,
                )
                if status_disagrees
                else final_state
            )
            valid_epoch_uids = all(_uid_belongs_to_epoch(email, reported_state.uidnext) for email in emails)
            complete = (
                not batch_failed
                and state == final_state
                and exists_stable
                and valid_epoch_uids
                and len(email_ids) <= maximum_window
                and set(uid_dates) == set(email_ids)
                and len(emails) == len(email_ids)
                and all(isinstance(email.get("_internal_date"), datetime) for email in emails)
                and reported_state.message_count == len(email_ids)
            )
            return MailboxMetadataSnapshot(
                state=reported_state,
                mailbox=mailbox_info,
                emails=tuple(emails),
                complete=complete,
                observed_at=observed_at,
            )
        except (TimeoutError, aioimaplib.CommandTimeout, asyncio.CancelledError):
            batch_failed = True
            raise
        finally:
            await _close_metadata_imap(imap, discard=batch_failed)

    async def get_mailbox_uid_delta(  # noqa: C901 - explicit UIDVALIDITY and append-only evidence checks
        self,
        mailbox: str,
        minimum_exclusive_uid: int,
        *,
        maximum_new_messages: int,
    ) -> MailboxUidDelta:
        """Fetch only UIDs above a cached high-water mark for one UIDVALIDITY epoch.

        A result is resumable only when every returned UID is strictly above the
        watermark and header/INTERNALDATE evidence is complete. Callers still
        have to prove the message count grew by exactly that many UIDs before
        treating the merge as complete coverage. UIDVALIDITY, UIDNEXT, and the
        message count must also remain stable throughout this fetch; otherwise
        concurrent expunges and arrivals can hide an unobserved replacement.
        """
        if minimum_exclusive_uid < 0 or minimum_exclusive_uid > MAX_IMAP_UID:
            raise ValueError("Incremental metadata UID is invalid")
        if maximum_new_messages < 0:
            raise ValueError("Incremental metadata window is invalid")
        observed_at = datetime.now(UTC)
        if maximum_new_messages == 0:
            return MailboxUidDelta(
                state=MailboxState(uidvalidity=1, uidnext=1, message_count=0),
                mailbox=MailboxInfo(name=mailbox, delimiter="", flags=[]),
                emails=(),
                observed_at=observed_at,
                uidvalidity_changed=False,
                resumable=False,
            )
        imap = await self._connect_imap()
        mailbox_info = MailboxInfo(name=mailbox, delimiter="", flags=[])
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            list_response = await imap.list(
                '""',
                _quote_mailbox(mailbox),  # pyright: ignore[reportArgumentType]
            )
            if isinstance(list_response, tuple) and str(list_response[0]).upper() == "OK":
                for parsed in _parse_list_responses(list_response[1]):
                    if parsed.name == mailbox:
                        mailbox_info = parsed
                        break
            state = await self._status_mailbox(imap, mailbox)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")
            observed_count, status_disagrees = self._reconcile_select_count(state, select_response)
            uid_limit = max(MAX_METADATA_CANDIDATES, metadata_snapshot_row_limit())
            if minimum_exclusive_uid >= MAX_IMAP_UID:
                email_ids: list[str] = []
            elif state.uidnext is None or state.uidvalidity is None:
                # UID SEARCH is not coverage evidence without both qualification
                # fields. The UID inventory lists messages above the watermark.
                if observed_count == 0:
                    email_ids = []
                else:
                    inventory = await self._fetch_uid_inventory(imap, maximum_uids=uid_limit)
                    email_ids = [uid for uid in inventory if int(uid) > minimum_exclusive_uid]
            else:
                search_response = await imap.uid_search("UID", f"{minimum_exclusive_uid + 1}:*", charset=None)
                _raise_for_imap_command_failure(search_response, f"SEARCH mailbox {mailbox}")
                _, messages = search_response
                email_ids = _normalize_search_uids(messages, maximum_uids=uid_limit)
            above_watermark = all(int(uid) > minimum_exclusive_uid for uid in email_ids)
            if not above_watermark or len(email_ids) > maximum_new_messages:
                final_state = await self._status_mailbox(imap, mailbox)
                return MailboxUidDelta(
                    state=final_state,
                    mailbox=mailbox_info,
                    emails=(),
                    observed_at=observed_at,
                    uidvalidity_changed=_observation_identity_changed(state, final_state),
                    resumable=False,
                )
            uid_dates = await self._batch_fetch_dates(imap, email_ids)
            metadata_by_uid = await self._batch_fetch_headers(imap, email_ids, include_flags=True)
            emails: list[dict[str, Any]] = []
            for uid in email_ids:
                metadata = metadata_by_uid.get(uid)
                if metadata is None:
                    continue
                metadata["_internal_date"] = uid_dates.get(uid)
                emails.append(metadata)
            final_state = await self._status_mailbox(imap, mailbox)
            exists_stable = True
            select_uidvalidity_changed = False
            reported_state = final_state
            if status_disagrees:
                final_message_count, exists_stable, select_uidvalidity_changed = await self._reverify_select_count(
                    imap, mailbox, final_state, observed_count
                )
                reported_state = MailboxState(
                    uidvalidity=final_state.uidvalidity,
                    uidnext=final_state.uidnext,
                    message_count=final_message_count,
                )
            changed = _observation_identity_changed(state, final_state) or select_uidvalidity_changed
            resumable = (
                not changed
                and exists_stable
                and state.uidnext is not None
                and reported_state.uidnext is not None
                and state == final_state
                and len(emails) == len(email_ids)
                and set(uid_dates) == set(email_ids)
                and all(isinstance(email.get("_internal_date"), datetime) for email in emails)
                and all(_uid_belongs_to_epoch(email, reported_state.uidnext) for email in emails)
            )
            if changed:
                emails = []
            return MailboxUidDelta(
                state=reported_state,
                mailbox=mailbox_info,
                emails=tuple(emails),
                observed_at=observed_at,
                uidvalidity_changed=changed,
                resumable=resumable,
            )
        except (TimeoutError, aioimaplib.CommandTimeout, asyncio.CancelledError):
            _discard_metadata_imap(imap)
            raise
        finally:
            await _close_metadata_imap(imap)

    async def get_emails_metadata(  # noqa: C901 - bounded compatibility query decision tree
        self,
        page: int = 1,
        page_size: int = 10,
        before: datetime | None = None,
        since: datetime | None = None,
        subject: str | None = None,
        from_address: str | None = None,
        to_address: str | None = None,
        order: str = "desc",
        mailbox: str = "INBOX",
        seen: bool | None = None,
        flagged: bool | None = None,
        answered: bool | None = None,
        body: str | None = None,
        text: str | None = None,
        has_attachment: bool | None = None,
        tag_keywords: list[str] | None = None,
        tag_match: Literal["all", "any"] = "all",
        allowed_senders: list[str] | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        if page < 1:
            raise ValueError("page must be at least 1")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size must be between 1 and 100")
        non_ascii_search = self._non_ascii_search_encoding()
        before_utc = normalize_datetime_boundary(before, field_name="before")
        since_utc = normalize_datetime_boundary(since, field_name="since")
        imap = await self._connect_imap()
        try:
            # Login and select mailbox
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")

            search_criteria = self._build_search_criteria(
                before_utc,
                since_utc,
                subject,
                body=body,
                text=text,
                from_address=from_address,
                to_address=to_address,
                seen=seen,
                flagged=flagged,
                answered=answered,
                has_attachment=has_attachment,
                tag_keywords=tag_keywords,
                tag_match=tag_match,
                non_ascii_search=non_ascii_search,
            )
            logger.info(f"Get metadata: Search criteria: {search_criteria}")

            # ASCII searches omit CHARSET for Exchange compatibility (#178).
            # Non-ASCII values use synchronizing UTF-8 literals (#189, #230)
            # unless this account resolved quoted mode, which sends one quoted
            # UTF-8 string with CHARSET UTF-8 for servers such as QQ Mail.
            search_response = await _uid_search(imap, search_criteria)
            if _imap_status(search_response) == "BAD":
                raise ImapSearchRejectedError(f"SEARCH mailbox {mailbox} failed (BAD)")
            _raise_for_imap_command_failure(search_response, f"SEARCH mailbox {mailbox}")
            _, messages = search_response

            # Handle empty or None responses
            if not messages or not messages[0]:
                logger.warning("No messages returned from search")
                return 0, []

            email_ids = _normalize_search_uids(messages)
            if not email_ids:
                logger.warning("No messages returned from search")
                return 0, []
            logger.info(f"Found {len(email_ids)} email IDs")
            select_exists = self._parse_select_exists(select_response)
            nonempty_all = search_criteria == ["ALL"] and select_exists is not None and select_exists > 0
            header_budget = _MetadataHeaderBudget()

            # Sender allowlist: filter candidates BEFORE sorting/pagination so total + pages stay honest.
            if allowed_senders:
                uid_senders = await self._batch_fetch_senders(imap, email_ids, header_budget=header_budget)
                if uid_senders.keys() - set(email_ids):
                    raise MetadataProviderObservationError("Provider returned invalid sender metadata")
                missing_sender_count = len(email_ids) - len(uid_senders)
                if missing_sender_count:
                    if nonempty_all and not uid_senders:
                        raise RuntimeError("Provider returned incomplete sender metadata")
                    logger.warning("Skipping {} UID SEARCH candidates with no sender FETCH row", missing_sender_count)
                    email_ids = [uid for uid in email_ids if uid in uid_senders]
                email_ids = [uid for uid in email_ids if sender_allowed(uid_senders[uid], allowed_senders)]
                logger.info(f"Sender allowlist active: {len(email_ids)} of {len(uid_senders)} match")
                if not email_ids:
                    return 0, []

            # Phase 1: Batch fetch INTERNALDATE for exact datetime filtering and sorting.
            fetch_dates_start = time.perf_counter()
            uid_dates = await self._batch_fetch_dates(imap, email_ids)
            fetch_dates_elapsed = time.perf_counter() - fetch_dates_start

            requested_uid_set = set(email_ids)
            returned_uid_set = set(uid_dates)
            if returned_uid_set - requested_uid_set:
                raise MetadataProviderObservationError(
                    "Provider returned invalid INTERNALDATE metadata: unexpected UID"
                )
            missing = requested_uid_set - returned_uid_set
            if missing:
                # EXISTS describes the selected mailbox, not the allowlisted subset.
                if nonempty_all and not allowed_senders and not returned_uid_set:
                    raise MetadataProviderObservationError(
                        f"Provider returned incomplete INTERNALDATE metadata for {len(missing)} UIDs"
                    )
                logger.warning("Skipping {} UID SEARCH candidates with no INTERNALDATE FETCH row", len(missing))
                email_ids = [uid for uid in email_ids if uid in returned_uid_set]
                if not email_ids:
                    return 0, []

            if before_utc is not None or since_utc is not None:
                candidate_count = len(email_ids)
                email_ids = [
                    uid
                    for uid in email_ids
                    if (since_utc is None or uid_dates[uid] >= since_utc)
                    and (before_utc is None or uid_dates[uid] < before_utc)
                ]
                logger.info(f"Exact INTERNALDATE filter: {len(email_ids)} of {candidate_count} match")
                if not email_ids:
                    return 0, []

            sorted_uids = sorted(
                email_ids,
                key=lambda uid: (uid_dates[uid], _uid_sort_key(uid)),
                reverse=order == "desc",
            )

            # Paginate
            start = (page - 1) * page_size
            page_uids = sorted_uids[start : start + page_size]

            if not page_uids:
                logger.info(f"Phase 1 (dates): {len(uid_dates)} UIDs in {fetch_dates_elapsed:.2f}s, page {page} empty")
                return len(email_ids), []

            # Phase 2: Batch fetch headers for requested page only
            fetch_headers_start = time.perf_counter()
            metadata_by_uid = await self._batch_fetch_headers(
                imap, page_uids, include_flags=True, header_budget=header_budget
            )
            fetch_headers_elapsed = time.perf_counter() - fetch_headers_start

            logger.info(
                f"Fetched page {page}: {fetch_dates_elapsed:.2f}s dates ({len(uid_dates)} UIDs), "
                f"{fetch_headers_elapsed:.2f}s headers ({len(page_uids)} UIDs)"
            )

            missing_page_uids = [uid for uid in page_uids if uid not in metadata_by_uid]
            if missing_page_uids:
                raise RuntimeError("Provider returned an incomplete metadata page")
            page_emails = [metadata_by_uid[uid] for uid in page_uids]
            return len(email_ids), page_emails
        except (TimeoutError, aioimaplib.CommandTimeout, asyncio.CancelledError):
            _discard_metadata_imap(imap)
            raise
        finally:
            await _close_metadata_imap(imap)

    @staticmethod
    def _observe_raw_message(
        data: object, email_id: str, *, allow_zero_origin: bool = False
    ) -> tuple[list[str], bytes] | None:
        """Bind the literal and flags to one UID and reject conflicting subsequent flags."""
        error = "invalid provider FETCH observation"
        observed: tuple[list[str], bytes] | None = None
        sequence: bytes | None = None
        body_keys = (*_FETCH_BODY_ATTRIBUTES, _FETCH_ZERO_ORIGIN_BODY) if allow_zero_origin else _FETCH_BODY_ATTRIBUTES
        for seq, attributes in _metadata_fetch_rows(
            data, error, include_unsolicited_flags=True, allow_compact_zero_origin=allow_zero_origin
        ):
            uid = _metadata_fetch_uid(attributes, error) if b"UID" in attributes else None
            body_values = [attributes[key] for key in body_keys if key in attributes]
            raw = body_values[0] if body_values else None
            flags = attributes.get(b"FLAGS")
            if not isinstance(flags, bytes) or not flags.startswith(b"(") or not flags.endswith(b")"):
                continue
            decoded_flags = flags[1:-1].decode("ascii", errors="replace").split()
            if (
                observed is not None
                and (uid == email_id or (uid is None and seq == sequence))
                and (isinstance(raw, bytearray) or set(decoded_flags) != set(observed[0]))
            ):
                raise MetadataProviderObservationError(error)
            if uid != email_id or not isinstance(raw, bytearray):
                continue
            if len(body_values) > 1:
                raise MetadataProviderObservationError(error)
            observed, sequence = (decoded_flags, bytes(raw)), seq
        return observed

    def _check_email_content(self, data: list) -> bool:
        """Check whether a FETCH response contains a full-message literal."""
        return self._extract_raw_email(data) is not None

    def _extract_raw_email(self, data: list) -> bytes | None:
        """Extract the full-message literal that follows its FETCH marker."""
        for marker, payload in pairwise(data):
            if (
                not isinstance(marker, bytes)
                or re.match(
                    rb"(?:\d+\s+)?FETCH\b.*(?:BODY(?:\.PEEK)?\[\]|RFC822)(?=$|[\s<{])",
                    marker,
                    flags=re.IGNORECASE,
                )
                is None
            ):
                continue
            if not isinstance(payload, bytes | bytearray):
                continue

            literal_size = re.search(rb"\{(\d+)\}\s*$", marker)
            if literal_size is not None and len(payload) != int(literal_size.group(1)):
                continue
            # aioimaplib represents parsed literals as bytearray. Plain bytes are
            # accepted only when the wire marker supplies the literal length.
            if isinstance(payload, bytearray):
                return bytes(payload)
            if literal_size is not None:
                return payload
        return None

    @staticmethod
    def _extract_message_flags(data: list) -> list[str]:
        for item in data:
            if not isinstance(item, bytes):
                continue
            match = re.search(rb"FLAGS \(([^)]*)\)", item)
            if match is not None:
                return match.group(1).decode(errors="replace").split()
        return []

    async def _fetch_email_with_formats(self, imap, email_id: str) -> list | None:
        """Fetch flags and the full message without marking it as read."""
        # RFC 3501 requires parentheses around multiple fetch items. Do not retry without
        # them: some servers reject that without a tag, so the client waits for its timeout.
        fetch_format = "(FLAGS BODY.PEEK[])"
        try:
            response = await imap.uid("fetch", email_id, fetch_format)
            _raise_for_imap_error(response, f"FETCH email {email_id} with {fetch_format}")
            _, data = response

            if data and len(data) > 0 and self._check_email_content(data):
                return data

        except Exception as e:
            logger.debug(f"Fetch format {fetch_format} failed: {e}")

        return None

    async def get_email_body_by_id(  # noqa: C901 - bounded read and revision evidence
        self,
        email_id: str,
        mailbox: str = "INBOX",
        mark_as_read: bool = False,
        allowed_senders: list[str] | None = None,
        body_offset: int = 0,
        max_body_length: int = MAX_BODY_LENGTH,
        include_headers: tuple[str, ...] = (),
        *,
        enable_pgp_decryption: bool = False,
        include_html: bool = False,
        include_attachment_details: bool = False,
    ) -> dict[str, Any] | None:
        del mark_as_read  # Compatibility argument; the application owns the mutation.
        validate_imap_uid(email_id)
        imap = await self._connect_imap()
        try:
            # Login and select mailbox
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")

            # Sender allowlist: check the From header BEFORE reading the body, so a blocked
            # message is never fetched/parsed, never marked read, and is indistinguishable from
            # a missing/inaccessible one (caller sees None either way).
            if allowed_senders:
                uid_senders = await self._batch_fetch_senders(imap, [email_id])
                if not sender_allowed(uid_senders.get(email_id, ""), allowed_senders):
                    return None

            # Fetch the specific email by UID without implicitly marking it as read
            data = await self._fetch_email_with_formats(imap, email_id)
            if not data:
                logger.error(f"Failed to fetch UID {email_id}")
                return None

            # Extract raw email data
            raw_email = self._extract_raw_email(data)
            if not raw_email:
                logger.error(f"Could not find email data in response for email ID: {email_id}")
                return None
            if len(raw_email) > MAX_RAW_EMAIL_BYTES:
                logger.error(f"Email {email_id} exceeds the raw message size limit")
                return None

            # Parse the email
            try:
                outer = BytesParser(policy=default).parsebytes(raw_email)
                view = await read_content_view(outer, enable_pgp_decryption=enable_pgp_decryption)
                email_data = self._parse_email_data(
                    raw_email,
                    email_id,
                    body_offset=body_offset,
                    max_body_length=max_body_length,
                    include_headers=include_headers,
                    parsed=outer,
                    decrypted_content=view.content if view.pgp_status == "decrypted" else None,
                    include_calendar=True,
                    include_html=include_html and view.pgp_status is None,
                    include_attachment_details=include_attachment_details,
                )
                if view.pgp_status is not None:
                    email_data["pgp_status"] = view.pgp_status
                flags = self._extract_message_flags(data)
                try:
                    observed = self._observe_raw_message(data, email_id)
                except MetadataProviderObservationError:
                    observed = None
                if observed is not None and observed[1] == raw_email:
                    flags = observed[0]
                    uidvalidity = selected_uidvalidity(select_response)
                    revision = observe_revision(
                        self.account_fingerprint, mailbox, uidvalidity, email_id, flags, raw_email
                    )
                    if revision is not None and revision.draft:
                        email_data["revision"] = revision.token()
                email_data["_flags"] = flags
            except ContentHeaderLimitError:
                raise
            except Exception:
                logger.error("Error parsing email content")
                return None

            # Marking is intentionally owned by the application mutation
            # service after a successful body retrieval.
            return email_data

        finally:
            # Ensure we logout properly
            try:
                await imap.logout()
            except Exception:
                logger.info("IMAP logout failed")

    async def fetch_attachment(
        self,
        email_id: str,
        attachment_name: str,
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        *,
        enable_pgp_decryption: bool = False,
        attachment_id: str | None = None,
    ) -> dict[str, Any]:
        """Fetch a specific attachment without performing a filesystem write.

        Args:
            email_id: The UID of the email containing the attachment.
            attachment_name: The filename of the attachment to download.
            mailbox: The mailbox to search in (default: "INBOX").
            allowed_senders: Optional sender allowlist; when set, a non-allowed sender's
                message is treated as not found and its body is never fetched.
            attachment_id: Optional exact selector from the current MIME view.

        Returns:
            A dictionary with download result information.
        """
        validate_imap_uid(email_id)
        imap = await self._connect_imap()
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")

            # Read-path allowlist: check the From header before fetching the body, so a
            # blocked sender's message is never read. Blocked fails identically to a missing
            # UID (same ValueError below), so it does not reveal whether the message exists.
            await self._enforce_sender_allowlist(imap, email_id, allowed_senders)

            data = await self._fetch_email_with_formats(imap, email_id)
            if not data:
                msg = f"Failed to fetch email with UID {email_id}"
                logger.error(msg)
                raise ValueError(msg)

            raw_email = self._extract_raw_email(data)
            if not raw_email:
                msg = f"Could not find email data for email ID: {email_id}"
                logger.error(msg)
                raise ValueError(msg)
            if len(raw_email) > MAX_RAW_EMAIL_BYTES:
                raise ValueError("Email exceeds the raw message size limit")

            outer = BytesParser(policy=default).parsebytes(raw_email)
            view = await read_content_view(outer, enable_pgp_decryption=enable_pgp_decryption)
            if view.pgp_status == "unavailable":
                raise ValueError("decryption_unavailable: could not decrypt the PGP/MIME attachment")
            decrypted = view.pgp_status == "decrypted"

            # Use the same roots as the list, including single-part messages,
            # without allowing a nested attachment to shadow a listed filename.
            part = self._find_attachment_part(
                view.content, attachment_name, signed_content_only=decrypted, attachment_id=attachment_id
            )
            attachment_data = self._attachment_content(part) if part is not None else None
            if attachment_data is None:
                if attachment_id is not None:
                    raise ValueError("Attachment not available for this attachment_id and attachment_name")
                if decrypted:
                    raise ValueError("Attachment not found in decrypted email")
                msg = f"Attachment '{attachment_name}' not found in email {email_id}"
                logger.error(msg)
                raise ValueError(msg)

            return {
                "email_id": email_id,
                "attachment_name": attachment_name,
                "mime_type": part.get_content_type() if part is not None else "application/octet-stream",
                "content": attachment_data,
                **({"decrypted": True} if decrypted else {}),
            }

        finally:
            try:
                await imap.logout()
            except Exception:
                logger.info("IMAP logout failed")

    async def download_attachment(
        self,
        email_id: str,
        attachment_name: str,
        save_path: str,
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compatibility wrapper that writes a fetched attachment to the requested path."""
        result = await self.fetch_attachment(email_id, attachment_name, mailbox, allowed_senders)
        content = result["content"]
        if not isinstance(content, bytes):
            raise TypeError("Attachment content is invalid")
        if len(content) > MAX_ATTACHMENT_BYTES:
            raise ValueError(f"attachment exceeds {MAX_ATTACHMENT_BYTES} bytes")
        save_file = Path(save_path)
        save_file.parent.mkdir(parents=True, exist_ok=True)
        save_file.write_bytes(content)
        return {
            "email_id": result["email_id"],
            "attachment_name": result["attachment_name"],
            "mime_type": result["mime_type"],
            "size": len(content),
            "saved_path": str(save_file.resolve()),
        }

    async def fetch_forward_source(
        self,
        email_id: str,
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        include_attachments: bool = True,
    ) -> dict[str, Any]:
        """Read one source message and return everything a forward needs to compose.

        The whole read runs inside a single IMAP session: the sender allowlist is
        checked against the same SELECTed mailbox view that the body is then fetched
        from, so there is no second round trip and no window in which the message
        could be replaced between the authority check and the read.

        Every unreadable-source outcome raises instead of degrading to an empty or
        partial result. A forward delivered without the parts it was supposed to carry
        is silent content loss, not partial success, so the caller must never be able
        to confuse "the source had no attachments" with "the source could not be read".
        A blocked sender raises the identical not-found-shaped error as a missing UID,
        keeping the allowlist from acting as an existence oracle.

        Args:
            email_id: UID of the source message to forward.
            mailbox: Mailbox that holds the source message (default: "INBOX").
            allowed_senders: Optional sender allowlist; a non-allowed sender's message
                is treated as not found and its body is never fetched.
            include_attachments: Re-attach the source's attachment parts when True.

        Returns:
            ``subject``, ``from``, ``recipients`` and ``date`` from the source headers,
            ``body`` holding the complete composed forwarded-message block, and
            ``parts`` holding the source's attachment parts normalized for
            re-attachment (empty when ``include_attachments`` is False).

        Raises:
            ValueError: The UID is malformed, the message is missing or blocked, the
                source exceeds the raw message size limit, or it cannot be parsed.
            RuntimeError: An IMAP command returned a non-OK status.
        """
        validate_imap_uid(email_id)
        imap = await self._connect_imap()
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")

            # Read-path allowlist: check the From header before fetching the body, so a
            # blocked sender's message is never read and never reaches a compose call.
            await self._enforce_sender_allowlist(imap, email_id, allowed_senders)

            data = await self._fetch_email_with_formats(imap, email_id)
            if not data:
                msg = f"Failed to fetch email with UID {email_id}"
                logger.error(msg)
                raise ValueError(msg)

            raw_email = self._extract_raw_email(data)
            if not raw_email:
                msg = f"Could not find email data for email ID: {email_id}"
                logger.error(msg)
                raise ValueError(msg)
            if len(raw_email) > MAX_RAW_EMAIL_BYTES:
                raise ValueError("Email exceeds the raw message size limit")

            try:
                email_message = BytesParser(policy=default).parsebytes(raw_email)
                # The read-path 20k display window must not decide what a forward
                # carries: parse past the compose byte limit so the application
                # layer's body validation stays authoritative for oversize.
                email_data = self._parse_email_data(
                    raw_email,
                    email_id,
                    max_body_length=FORWARD_SOURCE_BODY_WINDOW,
                    parsed=email_message,
                )
            except Exception as error:
                # The public message stays fixed-shape: parser exception text can
                # embed fragments of the offending header or payload.
                logger.error(f"Could not parse email {email_id} for forwarding: {error}")
                msg = f"Could not parse email {email_id} for forwarding"
                raise ValueError(msg) from error

            # Collect attachment roots without descending into them, so a nested
            # subtree (a multipart/related gallery, a message/rfc822 capsule) is
            # carried across whole instead of being flattened into its leaves.
            parts: list[Message] = []
            if include_attachments:
                # A root that is itself the attachment is stripped to its content
                # headers so the source's envelope block never rides along.
                parts = [
                    _strip_to_content_headers(part) if part is email_message else normalize_forwarded_part(part)
                    for part, is_attachment in self._iter_content_parts(email_message)
                    if is_attachment
                ]

            recipients = email_data["to"]
            # No fabricated provenance: a source without a Date header yields an
            # empty date and the quoting block omits the line entirely.
            date = _first_thread_header(email_message, "Date") or ""
            return {
                # The policy=default Subject is a structured header object (a str
                # subclass); coerce so both derived-subject branches downstream
                # carry a plain str with uniform folding behavior.
                "subject": str(email_data["subject"]),
                "from": email_data["from"],
                "recipients": recipients,
                "date": date,
                "body": _format_forwarded_text(
                    email_data["from"], recipients, date, email_data["subject"], email_data["body"]
                ),
                "parts": parts,
            }
        finally:
            try:
                await imap.logout()
            except Exception:
                logger.info("IMAP logout failed")

    @staticmethod
    def make_attachment_parts(attachments: Sequence[LoadedAttachment]) -> list[Message]:
        parts: list[Message] = []
        for attachment in attachments:
            mime_type, _ = mimetypes.guess_type(attachment.name)
            main_type, sub_type = (mime_type or "application/octet-stream").split("/", 1)
            part = MIMEBase(main_type, sub_type)
            part.set_payload(attachment.content)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=attachment.name)
            parts.append(part)
        return parts

    def load_attachment_parts(self, attachments: Sequence[str]) -> list[Message]:
        """Compatibility path for direct callers; use the same safe file reader."""
        return self.make_attachment_parts(
            load_local_attachments(
                attachments, maximum_file_bytes=MAX_ATTACHMENT_BYTES, maximum_total_bytes=MAX_TOTAL_ATTACHMENT_BYTES
            )
        )

    def compose_message(
        self,
        recipients: list[str],
        subject: str,
        body: str | None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        html: bool = False,
        attachments: list[str] | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
        include_bcc_header: bool = False,
        reply_to: str | None = None,
        *,
        html_body: str | None = None,
        extra_parts: list[Message] | None = None,
        sender_override: tuple[str, str] | None = None,
    ) -> Message:
        """Compose an email message without sending it.

        Builds MIME structure, sets headers (Subject, From, To, Cc, Date,
        Message-Id, User-Agent, X-Mailer, and threading headers). Local path input
        is supported only for direct compatibility callers; application compose
        supplies already-loaded MIME parts.

        When ``include_bcc_header`` is True (used for local IMAP storage such
        as Drafts or Sent copies), the Bcc header is included so mail clients
        can display the BCC recipients.  When False (default, used for SMTP
        sending), the Bcc header is omitted — BCC recipients are delivered
        via the SMTP envelope only.

        ``extra_parts`` carries already-built MIME parts (a forward's re-attached
        source parts) into the same multipart container as file attachments. It is
        keyword-only so existing positional call sites keep their meaning.
        """
        envelope_sender = self.envelope_sender if sender_override is None else sender_override[1]

        if html:  # Compatibility wrapper; MCP only accepts the independent fields.
            body, html_body = None, body
        msg = compose_body(body, html_body, [*self.load_attachment_parts(attachments or []), *(extra_parts or [])])

        # Handle subject with special characters
        if any(ord(c) > 127 for c in subject):
            msg["Subject"] = str(Header(subject, "utf-8"))
        else:
            msg["Subject"] = subject

        # The sender mailbox was formatted from structured identity fields at
        # construction time; do not parse the RFC 5322 header to recover it.
        msg["From"] = self.sender if sender_override is None else _format_sender(*sender_override)
        msg["To"] = ", ".join(recipients)

        # Add CC header if provided (visible to recipients)
        if cc:
            msg["Cc"] = ", ".join(cc)

        # Add BCC header when saving locally (drafts, sent copies)
        if bcc and include_bcc_header:
            msg["Bcc"] = ", ".join(bcc)

        # Set threading headers for replies. MCP callers may provide simple
        # Message-IDs without angle brackets; emit the RFC 5322 msg-id form while
        # preserving already-delimited and non-simple historical syntax.
        if in_reply_to:
            msg["In-Reply-To"] = normalize_thread_message_ids(in_reply_to)
        if references:
            msg["References"] = normalize_thread_message_ids(references)
        if reply_to:
            msg["Reply-To"] = reply_to

        # Set Date and Message-Id headers. The domain comes from the structured
        # sender address, never from the formatted RFC 5322 From header.
        msg["Date"] = email.utils.formatdate(localtime=True)
        sender_domain = envelope_sender.rsplit("@", 1)[-1]
        msg["Message-Id"] = email.utils.make_msgid(domain=sender_domain)

        # De-facto sender identification headers improve compatibility with
        # providers that inspect sender-software identification.
        msg["User-Agent"] = "mcp-email-server"
        msg["X-Mailer"] = "mcp-email-server"

        # Policy must follow every address-bearing and threading header, not
        # only the SMTP envelope sender. This also keeps later Sent/Draft
        # serialization from downgrading an internationalized addr-spec into an
        # illegal RFC 2047 encoded-word.
        if _message_requires_smtputf8(msg):
            msg.policy = SMTPUTF8_POLICY

        return msg

    async def send_email_with_outcome(
        self,
        recipients: list[str],
        subject: str,
        body: str | None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        html: bool = False,
        attachments: list[str] | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
        reply_to: str | None = None,
        *,
        html_body: str | None = None,
        extra_parts: list[Message] | None = None,
        sender_override: tuple[str, str] | None = None,
    ) -> DeliveryMutationOutcome:
        """Run one SMTP transaction and preserve phase-specific delivery evidence."""
        msg = self.compose_message(
            recipients,
            subject,
            body,
            cc,
            bcc,
            html,
            attachments,
            in_reply_to,
            references,
            False,
            reply_to,
            extra_parts=extra_parts,
            html_body=html_body,
            sender_override=sender_override,
        )
        all_recipients = [*recipients, *(cc or []), *(bcc or [])]
        envelope_recipients = [email.utils.parseaddr(recipient)[1] for recipient in all_recipients]
        envelope_sender = self.envelope_sender if sender_override is None else sender_override[1]
        return await self.submit_message_with_outcome(msg, envelope_sender, all_recipients, envelope_recipients)

    async def submit_message_with_outcome(  # noqa: C901 - explicit SMTP phase evidence
        self,
        msg: Message,
        envelope_sender: str,
        all_recipients: list[str],
        envelope_recipients: list[str],
        *,
        wire_bytes: bytes | None = None,
        reported_message_id: str | None = None,
    ) -> DeliveryMutationOutcome:
        """Submit a composed or exact previously verified message through the same SMTP phases."""

        async def submit(smtp: aiosmtplib.SMTP) -> DeliveryMutationOutcome:  # noqa: C901
            utf8_required = (
                _message_requires_smtputf8(msg)
                or (wire_bytes is not None and not wire_bytes.split(b"\r\n\r\n", 1)[0].isascii())
                or not envelope_sender.isascii()
                or any(not recipient.isascii() for recipient in envelope_recipients)
            )

            mail_options: list[str] = []
            if utf8_required:
                if not smtp.supports_extension("smtputf8"):
                    return DeliveryMutationOutcome(
                        tuple(
                            TargetMutationOutcome(target, "failed", "smtp-utf8-unsupported")
                            for target in all_recipients
                        ),
                        None,
                    )
                mail_options.append("SMTPUTF8")
            policy = SMTPUTF8_POLICY if utf8_required else SMTP_POLICY
            message_bytes = msg.as_bytes(policy=policy) if wire_bytes is None else wire_bytes
            data_transport = _classify_smtp_data_transport(msg, message_bytes)
            if data_transport in ("binary", "invalid"):
                detail = "smtp-binarymime-unsupported" if data_transport == "binary" else "smtp-mime-transport-invalid"
                logger.warning("SMTP phase=message outcome=rejected reason={}", detail.removeprefix("smtp-"))
                return DeliveryMutationOutcome(
                    tuple(TargetMutationOutcome(target, "failed", detail) for target in all_recipients),
                    None,
                )
            if utf8_required or data_transport == "8bit":
                if not smtp.supports_extension("8bitmime"):
                    logger.warning("SMTP phase=message outcome=rejected reason=8bitmime-required")
                    return DeliveryMutationOutcome(
                        tuple(
                            TargetMutationOutcome(target, "failed", "smtp-8bitmime-required")
                            for target in all_recipients
                        ),
                        None,
                    )
                mail_options.append("BODY=8BITMIME")
            logger.debug("SMTP phase=message outcome=prepared transport={}", data_transport)
            if smtp.supports_extension("size"):
                mail_options.insert(0, f"SIZE={len(message_bytes)}")

            self._check_mutation_authority()
            try:
                await smtp.mail(
                    envelope_sender,
                    options=mail_options,
                    encoding="utf-8" if utf8_required else "ascii",
                )
            except asyncio.CancelledError:
                return DeliveryMutationOutcome(
                    tuple(TargetMutationOutcome(target, "failed", "smtp-mail-cancelled") for target in all_recipients),
                    None,
                )
            except SMTPResponseException as error:
                logger.warning("SMTP phase=mail outcome=rejected code={}", error.code)
                return DeliveryMutationOutcome(
                    tuple(TargetMutationOutcome(target, "failed", "smtp-mail-rejected") for target in all_recipients),
                    None,
                )
            except SMTPNotSupported:
                logger.warning("SMTP phase=mail outcome=unsupported")
                return DeliveryMutationOutcome(
                    tuple(TargetMutationOutcome(target, "failed", "smtp-mail-rejected") for target in all_recipients),
                    None,
                )
            except Exception as error:
                logger.warning(
                    "SMTP phase=mail outcome=unavailable category={}",
                    _smtp_error_category(error),
                )
                return DeliveryMutationOutcome(
                    tuple(
                        TargetMutationOutcome(target, "failed", "smtp-mail-unavailable") for target in all_recipients
                    ),
                    None,
                )

            outcomes: list[TargetMutationOutcome | None] = [None] * len(all_recipients)
            accepted_indexes: list[int] = []
            for index, (target, recipient) in enumerate(zip(all_recipients, envelope_recipients, strict=True)):
                try:
                    await smtp.rcpt(recipient, encoding="utf-8" if utf8_required else "ascii")
                except asyncio.CancelledError:
                    for accepted_index in accepted_indexes:
                        outcomes[accepted_index] = TargetMutationOutcome(
                            all_recipients[accepted_index], "failed", "smtp-cancelled-before-data"
                        )
                    outcomes[index] = TargetMutationOutcome(target, "failed", "smtp-cancelled-before-data")
                    for remaining_index in range(index + 1, len(all_recipients)):
                        outcomes[remaining_index] = TargetMutationOutcome(
                            all_recipients[remaining_index], "failed", "not-attempted"
                        )
                    return DeliveryMutationOutcome(tuple(item for item in outcomes if item is not None), None)
                except (SMTPRecipientRefused, SMTPResponseException) as error:
                    logger.warning("SMTP phase=rcpt outcome=rejected code={}", error.code)
                    outcomes[index] = TargetMutationOutcome(target, "failed", "smtp-recipient-rejected")
                except Exception as error:
                    logger.warning(
                        "SMTP phase=rcpt outcome=unavailable category={}",
                        _smtp_error_category(error),
                    )
                    for accepted_index in accepted_indexes:
                        outcomes[accepted_index] = TargetMutationOutcome(
                            all_recipients[accepted_index], "failed", "smtp-session-lost-before-data"
                        )
                    outcomes[index] = TargetMutationOutcome(target, "failed", "smtp-session-lost-before-data")
                    for remaining_index in range(index + 1, len(all_recipients)):
                        outcomes[remaining_index] = TargetMutationOutcome(
                            all_recipients[remaining_index], "failed", "not-attempted"
                        )
                    return DeliveryMutationOutcome(tuple(item for item in outcomes if item is not None), None)
                else:
                    accepted_indexes.append(index)

            if not accepted_indexes:
                return DeliveryMutationOutcome(tuple(item for item in outcomes if item is not None), None)

            try:
                self._check_mutation_authority()
            except SenderPolicyDeniedError:
                raise
            except PermissionError:
                for accepted_index in accepted_indexes:
                    outcomes[accepted_index] = TargetMutationOutcome(
                        all_recipients[accepted_index], "failed", "mutation-policy"
                    )
                return DeliveryMutationOutcome(tuple(item for item in outcomes if item is not None), None)
            accepted_status: MutationStatus
            try:
                await smtp.data(message_bytes)
            except asyncio.CancelledError:
                accepted_status = "unknown"
                accepted_detail = "smtp-data-unknown"
            except SMTPResponseException as error:
                logger.warning("SMTP phase=data outcome=rejected code={}", error.code)
                accepted_status = "failed"
                accepted_detail = "smtp-data-rejected"
            except Exception as error:
                logger.warning(
                    "SMTP phase=data outcome=unknown category={}",
                    _smtp_error_category(error),
                )
                accepted_status = "unknown"
                accepted_detail = "smtp-data-unknown"
            else:
                accepted_status = "succeeded"
                accepted_detail = None

            for accepted_index in accepted_indexes:
                outcomes[accepted_index] = TargetMutationOutcome(
                    all_recipients[accepted_index], accepted_status, accepted_detail
                )
            delivery_outcomes = tuple(item for item in outcomes if item is not None)
            accepted_message = msg if accepted_status == "succeeded" else None
            # Only an accepted DATA phase proves which message the provider took,
            # so a rejected or ambiguous submission reports no Message-Id at all.
            accepted_message_id = (
                (reported_message_id if wire_bytes is not None else accepted_message["Message-Id"])
                if accepted_message is not None
                else None
            )
            return DeliveryMutationOutcome(
                delivery_outcomes,
                accepted_message,
                message_id=str(accepted_message_id) if accepted_message_id else None,
            )

        known_outcome: DeliveryMutationOutcome | None = None
        session_phase = "connect"
        try:
            async with aiosmtplib.SMTP(
                hostname=self.email_server.host,
                port=self.email_server.port,
                start_tls=self.smtp_start_tls,
                use_tls=self.smtp_use_tls,
                tls_context=self._get_smtp_ssl_context(),
            ) as smtp:
                logger.debug("SMTP phase=connect outcome=succeeded")
                session_phase = "authenticate"
                await smtp.login(self.email_server.user_name, self.email_server.password.get_secret_value())
                logger.debug("SMTP phase=authenticate outcome=succeeded")
                session_phase = "transaction"
                known_outcome = await submit(smtp)
                session_phase = "cleanup"
        except asyncio.CancelledError:
            # Cancellation while closing a completed transaction must not erase
            # DATA evidence. Setup cancellation still propagates to the caller.
            if known_outcome is not None:
                logger.debug("SMTP phase=cleanup outcome=cancelled")
                return known_outcome
            raise
        except SMTPResponseException as error:
            logger.warning(
                "SMTP phase={} outcome=rejected code={}",
                session_phase,
                error.code,
            )
            if known_outcome is not None:
                return known_outcome
            raise
        except Exception as error:
            logger.warning(
                "SMTP phase={} outcome=error category={}",
                session_phase,
                _smtp_error_category(error),
            )
            # QUIT is cleanup: once a phase outcome exists, a close failure
            # cannot change SMTP delivery evidence.
            if known_outcome is not None:
                return known_outcome
            raise
        if known_outcome is None:  # pragma: no cover - defensive control-flow invariant
            raise RuntimeError("SMTP transaction completed without an outcome")
        return known_outcome

    async def send_email(
        self,
        recipients: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        html: bool = False,
        attachments: list[str] | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
        reply_to: str | None = None,
    ) -> Message:
        msg = self.compose_message(
            recipients, subject, body, cc, bcc, html, attachments, in_reply_to, references, False, reply_to
        )
        all_recipients = [*recipients, *(cc or []), *(bcc or [])]
        session_phase = "connect"

        try:
            async with aiosmtplib.SMTP(
                hostname=self.email_server.host,
                port=self.email_server.port,
                start_tls=self.smtp_start_tls,
                use_tls=self.smtp_use_tls,
                tls_context=self._get_smtp_ssl_context(),
            ) as smtp:
                logger.debug("SMTP phase=connect outcome=succeeded")
                session_phase = "authenticate"
                await smtp.login(self.email_server.user_name, self.email_server.password.get_secret_value())
                logger.debug("SMTP phase=authenticate outcome=succeeded")
                session_phase = "send"
                logger.debug("SMTP phase=send outcome=started")
                envelope_recipients = [email.utils.parseaddr(recipient)[1] for recipient in all_recipients]
                envelope_requires_utf8 = not self.envelope_sender.isascii() or any(
                    not recipient.isascii() for recipient in envelope_recipients
                )
                message_requires_utf8 = _message_requires_smtputf8(msg)
                if message_requires_utf8 and not envelope_requires_utf8:
                    # aiosmtplib.send_message() selects its serialization policy
                    # from only the envelope. Bypass that convenience path when
                    # an address/thread header independently requires RFC 6532.
                    mail_options = _smtp_utf8_mail_options(smtp)
                    await smtp.sendmail(
                        self.envelope_sender,
                        envelope_recipients,
                        msg.as_bytes(policy=SMTPUTF8_POLICY),
                        mail_options=mail_options,
                    )
                else:
                    await smtp.send_message(
                        _as_modern_smtp_message(msg),
                        sender=self.envelope_sender,
                        recipients=all_recipients,
                    )
                logger.debug("SMTP phase=send outcome=succeeded")
                session_phase = "cleanup"
        except SMTPResponseException as error:
            logger.warning(
                "SMTP phase={} outcome=rejected code={}",
                session_phase,
                error.code,
            )
            raise
        except Exception as error:
            logger.warning(
                "SMTP phase={} outcome=error category={}",
                session_phase,
                _smtp_error_category(error),
            )
            raise

        # Return the message for potential saving to Sent folder
        return msg

    async def _find_sent_folder_by_flag(self, imap, *, utf8: bool = False) -> str | None:
        """Find the Sent folder by searching for the \\Sent IMAP flag.

        Args:
            imap: Connected IMAP client

        Returns:
            The folder name with the \\Sent flag, or None if not found
        """
        try:
            # List all folders - aioimaplib requires reference_name and mailbox_pattern
            _, folders = await imap.list('""', "*")

            # Search for folder with the case-insensitive \Sent attribute.
            for mailbox in _parse_list_responses(folders, utf8=utf8):
                if any(flag.casefold() == r"\sent" for flag in mailbox.flags):
                    logger.info(f"Found Sent folder by \\Sent flag: '{mailbox.name}'")
                    return mailbox.name
        except Exception as e:
            logger.debug(f"Error finding Sent folder by flag: {e}")

        return None

    async def append_to_sent_with_outcome(  # noqa: C901 - mailbox discovery plus APPEND evidence
        self,
        msg: Message,
        incoming_server: EmailServer,
        sent_folder_name: str | None = None,
    ) -> SentCopyMutationOutcome:
        """Append a sent copy once, without replay after an ambiguous APPEND."""
        imap = await self._connect_imap_server(incoming_server)
        candidates = [
            sent_folder_name,
            "Sent",
            "INBOX.Sent",
            "Sent Items",
            "Sent Mail",
            "[Gmail]/Sent Mail",
            "INBOX/Sent",
        ]
        folders: list[str] = []
        for folder in candidates:
            if folder is None or folder in folders:
                continue
            try:
                validate_mailbox_name(folder)
            except ValueError:
                continue
            folders.append(folder)
        try:
            await _imap_login(imap, incoming_server.user_name, incoming_server.password.get_secret_value())
            await _send_imap_id(imap)
            try:
                append_mode = await _prepare_imap_append(imap, msg)
            except ImapUtf8UnsupportedError:
                return SentCopyMutationOutcome("failed", detail="utf8-append-unsupported")
            flag_folder = await self._find_sent_folder_by_flag(
                imap,
                utf8=append_mode.session_utf8_enabled,
            )
            if flag_folder is not None and flag_folder not in folders:
                try:
                    validate_mailbox_name(flag_folder)
                except ValueError:
                    logger.debug("Ignoring invalid provider-derived Sent mailbox")
                else:
                    folders.insert(0, flag_folder)
            for folder in folders:
                try:
                    select_result = await imap.select(_quote_mailbox(folder, utf8=append_mode.session_utf8_enabled))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.debug("Sent mailbox selection failed")
                    continue
                if _imap_status(select_result) != "OK":
                    continue
                try:
                    self._check_mutation_authority()
                except PermissionError:
                    return SentCopyMutationOutcome("failed", folder, "mutation-policy")
                try:
                    append_result = await _append_message(
                        imap,
                        msg,
                        mailbox=_quote_mailbox(folder, utf8=append_mode.session_utf8_enabled),
                        flags=r"(\Seen)",
                        mode=append_mode,
                    )
                except asyncio.CancelledError:
                    return SentCopyMutationOutcome("unknown", folder, "append-unknown")
                except Exception:
                    return SentCopyMutationOutcome("unknown", folder, "append-unknown")
                append_status = _imap_effect_status(append_result)
                if append_status == "succeeded":
                    mapping = _append_uid(append_result)
                    return SentCopyMutationOutcome("succeeded", folder, email_id=mapping[1] if mapping else None)
                return SentCopyMutationOutcome(
                    append_status,
                    folder,
                    "append-rejected" if append_status == "failed" else "append-unknown",
                )
            return SentCopyMutationOutcome("failed", detail="mailbox-unavailable")
        finally:
            await _best_effort_imap_logout(imap)

    async def append_to_sent(
        self,
        msg: Message,
        incoming_server: EmailServer,
        sent_folder_name: str | None = None,
    ) -> bool:
        """Compatibility wrapper around the non-replaying Sent-copy workflow."""
        outcome = await self.append_to_sent_with_outcome(msg, incoming_server, sent_folder_name)
        return outcome.status == "succeeded"

    async def append_to_mailbox_with_outcome(
        self,
        msg: Message,
        incoming_server: EmailServer,
        mailbox: str,
        flags: str = r"(\Draft \Seen)",
        *,
        draft_allowed_senders: tuple[str, ...] | None = None,
    ) -> AppendMutationOutcome:
        """Append exactly once and distinguish rejection from a lost result."""
        message_id = msg["Message-Id"] or "saved"
        imap = await self._connect_imap_server(incoming_server)
        try:
            await _imap_login(imap, incoming_server.user_name, incoming_server.password.get_secret_value())
            await _send_imap_id(imap)
            try:
                append_mode = await _prepare_imap_append(imap, msg)
            except ImapUtf8UnsupportedError:
                return AppendMutationOutcome("failed", message_id, mailbox=mailbox, detail="utf8-append-unsupported")
            select_result = await imap.select(_quote_mailbox(mailbox, utf8=append_mode.session_utf8_enabled))
            if _imap_status(select_result) != "OK":
                return AppendMutationOutcome("failed", message_id, mailbox=mailbox, detail="mailbox-unavailable")
            payload = _serialize_message_for_imap_append(msg, utf8=append_mode.message_requires_utf8)
            if len(payload) > MAX_RAW_EMAIL_BYTES:
                raise ValueError(f"limit_exceeded: message exceeds {MAX_RAW_EMAIL_BYTES} raw bytes")
            self._check_mutation_authority()
            try:
                append_result = await _append_message(
                    imap,
                    msg,
                    mailbox=_quote_mailbox(mailbox, utf8=append_mode.session_utf8_enabled),
                    flags=flags,
                    mode=append_mode,
                    payload=payload,
                )
            except asyncio.CancelledError:
                return AppendMutationOutcome("unknown", message_id, mailbox=mailbox, detail="append-unknown")
            except Exception:
                return AppendMutationOutcome("unknown", message_id, mailbox=mailbox, detail="append-unknown")
            append_status = _imap_effect_status(append_result)
            if append_status != "succeeded":
                return AppendMutationOutcome(
                    append_status,
                    message_id,
                    mailbox=mailbox,
                    detail="append-rejected" if append_status == "failed" else "append-unknown",
                )
            if draft_allowed_senders is not None:
                # Draft verification uses classic IMAP primitives, but applies only to save_draft.
                from mcp_email_server.emails.draft_imap import verify_created_draft

                observed = await verify_created_draft(
                    self,
                    imap,
                    mailbox,
                    selected_uidvalidity(select_result),
                    append_result,
                    msg,
                    payload,
                    draft_allowed_senders,
                )
                return AppendMutationOutcome(
                    "succeeded",
                    message_id,
                    uid=observed.email_id,
                    mailbox=mailbox,
                    revision=observed.revision,
                    reconciliation_needed=observed.revision is None,
                )
            mapping = _append_uid(append_result)
            uid = mapping[1] if mapping else None
            revision = (
                observe_revision(self.account_fingerprint, mailbox, mapping[0], mapping[1], [r"\Draft"], payload)
                if mapping and flags.casefold() == r"(\draft)"
                else None
            )
            return AppendMutationOutcome(
                "succeeded", message_id, uid=uid, mailbox=mailbox, revision=revision.token() if revision else None
            )
        finally:
            await _best_effort_imap_logout(imap)

    async def append_to_mailbox(
        self,
        msg: Message,
        incoming_server: EmailServer,
        mailbox: str,
        flags: str = r"(\Draft \Seen)",
    ) -> str | None:
        """Append a message to the specified IMAP folder.

        Unlike append_to_sent, this targets a single user-specified mailbox
        without folder discovery. Returns the IMAP UID of the appended message
        (if the server supports APPENDUID / RFC 4315), or ``"unknown"`` on
        success without UID, or ``None`` on failure.
        """
        imap = await self._connect_imap_server(incoming_server)

        try:
            await _imap_login(imap, incoming_server.user_name, incoming_server.password.get_secret_value())
            await _send_imap_id(imap)
            try:
                append_mode = await _prepare_imap_append(imap, msg)
            except ImapUtf8UnsupportedError:
                logger.warning("IMAP server does not support internationalized mailbox APPEND")
                return None

            result = await imap.select(_quote_mailbox(mailbox, utf8=append_mode.session_utf8_enabled))
            status = result[0] if isinstance(result, tuple) else result
            if str(status).upper() != "OK":
                logger.warning(f"Mailbox '{mailbox}' not found or not selectable: {status}")
                return None

            append_result = await _append_message(
                imap,
                msg,
                mailbox=_quote_mailbox(mailbox, utf8=append_mode.session_utf8_enabled),
                flags=flags,
                mode=append_mode,
            )
            append_status = append_result[0] if isinstance(append_result, tuple) else append_result
            if str(append_status).upper() == "OK":
                # Try to extract UID from APPENDUID response (RFC 4315)
                uid = None
                if isinstance(append_result, tuple) and len(append_result) > 1:
                    for part in append_result[1]:
                        part_str = part.decode("utf-8") if isinstance(part, bytes) else str(part)
                        match = re.search(r"APPENDUID\s+\d+\s+(\d+)", part_str, re.IGNORECASE)
                        if match:
                            uid = match.group(1)
                            break
                logger.info(f"Saved email to '{mailbox}'" + (f" (UID {uid})" if uid else ""))
                return uid or "unknown"
            else:
                logger.warning(f"Failed to append to '{mailbox}': {append_status}")
                return None

        except ConnectionError:
            raise
        except Exception as e:
            logger.error(f"Error saving to mailbox '{mailbox}': {e}")
            return None
        finally:
            try:
                await imap.logout()
            except Exception:
                logger.debug("IMAP logout failed")

    async def delete_emails_with_outcome(  # noqa: C901 - explicit effect-boundary states
        self,
        email_ids: list[str],
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> BatchMutationOutcome:
        """Delete scoped UIDs while preserving STORE and UID EXPUNGE evidence."""
        _validate_imap_uids(email_ids)
        imap = await self._connect_imap()
        outcomes: dict[str, TargetMutationOutcome] = {}
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            await _refresh_imap_capabilities(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")
            blocked = await self._blocked_uids(imap, email_ids, allowed_senders)
            permitted: list[str] = []
            for email_id in email_ids:
                if email_id in blocked:
                    outcomes[email_id] = TargetMutationOutcome(
                        email_id,
                        "failed" if report_blocked_mutations else "succeeded",
                        "sender-policy" if report_blocked_mutations else None,
                    )
                else:
                    permitted.append(email_id)
            if permitted and not _supports_uid_expunge(imap):
                for email_id in permitted:
                    outcomes[email_id] = TargetMutationOutcome(email_id, "failed", "uidplus-unavailable")
            else:
                pending_expunge: list[str] = []
                store_cancelled = False
                for index, email_id in enumerate(permitted):
                    try:
                        self._check_mutation_authority()
                        response = await imap.uid("store", email_id, "+FLAGS", r"(\Deleted)")
                    except PermissionError:
                        outcomes[email_id] = TargetMutationOutcome(email_id, "failed", "mutation-policy")
                        continue
                    except asyncio.CancelledError:
                        outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", "store-unknown")
                        for remaining_id in permitted[index + 1 :]:
                            outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                        for pending_id in pending_expunge:
                            outcomes[pending_id] = TargetMutationOutcome(pending_id, "unknown", "expunge-not-attempted")
                        store_cancelled = True
                        break
                    except Exception:
                        outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", "store-unknown")
                        continue
                    store_status = _imap_effect_status(response)
                    if store_status != "succeeded":
                        outcomes[email_id] = TargetMutationOutcome(
                            email_id,
                            store_status,
                            "store-rejected" if store_status == "failed" else "store-unknown",
                        )
                        continue
                    pending_expunge.append(email_id)
                if pending_expunge and not store_cancelled:
                    expunge_detail = "expunge-unknown"
                    try:
                        self._check_mutation_authority()
                        response = await imap.uid("expunge", ",".join(pending_expunge))
                    except PermissionError:
                        response = None
                        expunge_detail = "mutation-policy-cleanup-pending"
                    except asyncio.CancelledError:
                        response = None
                    except Exception:
                        response = None
                    else:
                        if _imap_effect_status(response) == "failed":
                            expunge_detail = "expunge-rejected"
                    if response is not None and _imap_effect_status(response) == "succeeded":
                        for email_id in pending_expunge:
                            outcomes[email_id] = TargetMutationOutcome(email_id, "succeeded")
                    else:
                        for email_id in pending_expunge:
                            outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", expunge_detail)
        finally:
            await _best_effort_imap_logout(imap)
        return BatchMutationOutcome(tuple(outcomes[email_id] for email_id in email_ids))

    async def set_email_flags_with_outcome(
        self,
        email_ids: list[str],
        operation: FlagOperation,
        flags: list[MutableEmailFlag],
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> BatchMutationOutcome:
        """Add or remove approved flags once per UID and retain effect evidence."""
        _validate_imap_uids(email_ids)
        store_operation, formatted_flags = _validate_mutable_email_flags(operation, flags)
        imap = await self._connect_imap()
        outcomes: list[TargetMutationOutcome] = []
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")
            blocked = await self._blocked_uids(imap, email_ids, allowed_senders)
            for index, email_id in enumerate(email_ids):
                if email_id in blocked:
                    outcomes.append(
                        TargetMutationOutcome(
                            email_id,
                            "failed" if report_blocked_mutations else "succeeded",
                            "sender-policy" if report_blocked_mutations else None,
                        )
                    )
                    continue
                try:
                    self._check_mutation_authority()
                    response = await imap.uid("store", email_id, store_operation, formatted_flags)
                except PermissionError:
                    outcomes.append(TargetMutationOutcome(email_id, "failed", "mutation-policy"))
                    continue
                except asyncio.CancelledError:
                    outcomes.append(TargetMutationOutcome(email_id, "unknown", "store-unknown"))
                    for remaining_id in email_ids[index + 1 :]:
                        if remaining_id in blocked:
                            outcomes.append(
                                TargetMutationOutcome(
                                    remaining_id,
                                    "failed" if report_blocked_mutations else "succeeded",
                                    "sender-policy" if report_blocked_mutations else None,
                                )
                            )
                        else:
                            outcomes.append(TargetMutationOutcome(remaining_id, "failed", "not-attempted"))
                    break
                except Exception:
                    outcomes.append(TargetMutationOutcome(email_id, "unknown", "store-unknown"))
                    continue
                store_status = _imap_effect_status(response)
                outcomes.append(
                    TargetMutationOutcome(
                        email_id,
                        store_status,
                        None
                        if store_status == "succeeded"
                        else "store-rejected"
                        if store_status == "failed"
                        else "store-unknown",
                    )
                )
        finally:
            await _best_effort_imap_logout(imap)
        return BatchMutationOutcome(tuple(outcomes))

    async def set_email_tags_with_outcome(  # noqa: C901 - preserve per-UID effect evidence
        self,
        email_ids: list[str],
        operation: Literal["add", "remove"],
        tags: list[str],
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> BatchMutationOutcome:
        """Add or remove explicitly configured writable IMAP keywords."""
        _validate_imap_uids(email_ids)
        if operation not in ("add", "remove"):
            raise ValueError("operation must be 'add' or 'remove'")
        if not tags or len(tags) > APPLICATION_LIMITS.flags:
            raise ValueError(f"tags must contain between 1 and {APPLICATION_LIMITS.flags} values")
        if any(not isinstance(tag, str) for tag in tags):
            raise ValueError("tags must contain strings")
        if len(set(tags)) != len(tags):
            raise ValueError("tags must not contain duplicates")
        if any(tag.startswith("\\") for tag in tags):
            raise ValueError("system flags are not valid email tags")
        formatted_tags = _validate_flags(tags)
        store_operation = "+FLAGS.SILENT" if operation == "add" else "-FLAGS.SILENT"
        imap = await self._connect_imap()
        outcomes: list[TargetMutationOutcome] = []
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")
            blocked = await self._blocked_uids(imap, email_ids, allowed_senders)
            for index, email_id in enumerate(email_ids):
                if email_id in blocked:
                    outcomes.append(
                        TargetMutationOutcome(
                            email_id,
                            "failed" if report_blocked_mutations else "succeeded",
                            "sender-policy" if report_blocked_mutations else None,
                        )
                    )
                    continue
                try:
                    self._check_mutation_authority()
                    response = await imap.uid("store", email_id, store_operation, formatted_tags)
                    status = _imap_effect_status(response)
                    outcomes.append(
                        TargetMutationOutcome(
                            email_id,
                            status,
                            None
                            if status == "succeeded"
                            else "tag-store-rejected"
                            if status == "failed"
                            else "tag-store-unknown",
                        )
                    )
                except asyncio.CancelledError:
                    outcomes.append(TargetMutationOutcome(email_id, "unknown", "tag-store-unknown"))
                    for remaining_id in email_ids[index + 1 :]:
                        if remaining_id in blocked:
                            outcomes.append(
                                TargetMutationOutcome(
                                    remaining_id,
                                    "failed" if report_blocked_mutations else "succeeded",
                                    "sender-policy" if report_blocked_mutations else None,
                                )
                            )
                        else:
                            outcomes.append(TargetMutationOutcome(remaining_id, "failed", "not-attempted"))
                    break
                except PermissionError:
                    outcomes.append(TargetMutationOutcome(email_id, "failed", "mutation-policy"))
                except Exception:
                    outcomes.append(TargetMutationOutcome(email_id, "unknown", "tag-store-unknown"))
        finally:
            await _best_effort_imap_logout(imap)
        return BatchMutationOutcome(tuple(outcomes))

    async def mark_emails_as_read_with_outcome(
        self,
        email_ids: list[str],
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> BatchMutationOutcome:
        """Focused wrapper for adding \\Seen through the generic flag path."""
        return await self.set_email_flags_with_outcome(
            email_ids,
            "add",
            [r"\Seen"],
            mailbox,
            allowed_senders,
            report_blocked_mutations,
        )

    async def move_emails_with_outcome(  # noqa: C901 - explicit native/fallback states
        self,
        email_ids: list[str],
        source_mailbox: str,
        destination_mailbox: str,
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> BatchMutationOutcome:
        """Move UIDs with native MOVE or scoped COPY/STORE/UID EXPUNGE evidence."""
        _validate_imap_uids(email_ids)
        imap = await self._connect_imap()
        outcomes: dict[str, TargetMutationOutcome] = {}
        interrupted = False
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            capabilities = await _refresh_imap_capabilities(imap)
            select_response = await imap.select(_quote_mailbox(source_mailbox))
            _raise_for_imap_error(select_response, f"SELECT source mailbox {source_mailbox}")
            has_move = "MOVE" in capabilities
            blocked = await self._blocked_uids(imap, email_ids, allowed_senders)
            permitted: list[str] = []
            for email_id in email_ids:
                if email_id in blocked:
                    outcomes[email_id] = TargetMutationOutcome(
                        email_id,
                        "failed" if report_blocked_mutations else "succeeded",
                        "sender-policy" if report_blocked_mutations else None,
                    )
                else:
                    permitted.append(email_id)
            if permitted and not has_move and not _supports_uid_expunge(imap):
                for email_id in permitted:
                    outcomes[email_id] = TargetMutationOutcome(email_id, "failed", "uidplus-unavailable")
            elif has_move:
                for index, email_id in enumerate(permitted):
                    try:
                        self._check_mutation_authority()
                        response = await imap.uid("move", email_id, _quote_mailbox(destination_mailbox))
                    except PermissionError:
                        outcomes[email_id] = TargetMutationOutcome(email_id, "failed", "mutation-policy")
                        continue
                    except asyncio.CancelledError:
                        outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", "move-unknown")
                        for remaining_id in permitted[index + 1 :]:
                            outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                        break
                    except Exception:
                        outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", "move-unknown")
                        continue
                    move_status = _imap_effect_status(response)
                    outcomes[email_id] = TargetMutationOutcome(
                        email_id,
                        move_status,
                        None
                        if move_status == "succeeded"
                        else "move-rejected"
                        if move_status == "failed"
                        else "move-unknown",
                    )
            else:
                for index, email_id in enumerate(permitted):
                    try:
                        self._check_mutation_authority()
                        copy_response = await imap.uid("copy", email_id, _quote_mailbox(destination_mailbox))
                    except PermissionError:
                        outcomes[email_id] = TargetMutationOutcome(email_id, "failed", "mutation-policy")
                        continue
                    except (asyncio.CancelledError, Exception):
                        outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", "copy-unknown")
                        for remaining_id in permitted[index + 1 :]:
                            outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                        interrupted = True
                        break
                    copy_status = _imap_effect_status(copy_response)
                    if copy_status != "succeeded":
                        outcomes[email_id] = TargetMutationOutcome(
                            email_id, copy_status, "copy-rejected" if copy_status == "failed" else "copy-unknown"
                        )
                        if copy_status == "unknown":
                            for remaining_id in permitted[index + 1 :]:
                                outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                            interrupted = True
                            break
                        continue
                    try:
                        self._check_mutation_authority()
                        store_response = await imap.uid("store", email_id, "+FLAGS", r"(\Deleted)")
                    except PermissionError:
                        outcomes[email_id] = TargetMutationOutcome(
                            email_id, "unknown", "copy-succeeded-policy-cleanup-pending"
                        )
                        continue
                    except (asyncio.CancelledError, Exception):
                        outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", "copy-succeeded-store-unknown")
                        for remaining_id in permitted[index + 1 :]:
                            outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                        interrupted = True
                        break
                    store_status = _imap_effect_status(store_response)
                    if store_status != "succeeded":
                        outcomes[email_id] = TargetMutationOutcome(
                            email_id,
                            "unknown",
                            "copy-succeeded-store-failed"
                            if store_status == "failed"
                            else "copy-succeeded-store-unknown",
                        )
                        if store_status == "unknown":
                            for remaining_id in permitted[index + 1 :]:
                                outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                            interrupted = True
                            break
                        continue
                    try:
                        self._check_mutation_authority()
                        expunge_response = await imap.uid("expunge", email_id)
                    except PermissionError:
                        outcomes[email_id] = TargetMutationOutcome(
                            email_id, "unknown", "mutation-policy-cleanup-pending"
                        )
                        continue
                    except (asyncio.CancelledError, Exception):
                        outcomes[email_id] = TargetMutationOutcome(email_id, "unknown", "expunge-after-copy-unknown")
                        for remaining_id in permitted[index + 1 :]:
                            outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                        interrupted = True
                        break
                    expunge_status = _imap_effect_status(expunge_response)
                    if expunge_status == "succeeded":
                        outcomes[email_id] = TargetMutationOutcome(email_id, "succeeded")
                    else:
                        outcomes[email_id] = TargetMutationOutcome(
                            email_id,
                            "unknown",
                            "expunge-after-copy-failed" if expunge_status == "failed" else "expunge-after-copy-unknown",
                        )
                        if expunge_status == "unknown":
                            for remaining_id in permitted[index + 1 :]:
                                outcomes[remaining_id] = TargetMutationOutcome(remaining_id, "failed", "not-attempted")
                            interrupted = True
                            break
        finally:
            if interrupted:
                with suppress(asyncio.CancelledError, Exception):
                    await self._abort_imap_connection(imap)
            else:
                await _best_effort_imap_logout(imap)
        return BatchMutationOutcome(tuple(outcomes[email_id] for email_id in email_ids))

    async def delete_emails(
        self,
        email_ids: list[str],
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> tuple[list[str], list[str]]:
        """Delete emails by their UIDs. Returns (deleted_ids, failed_ids).

        A blocked sender's UID is never flagged \\Deleted: by default it is reported as a
        no-op success (indistinguishable from a nonexistent UID); when
        report_blocked_mutations is True it is reported in failed_ids instead.
        """
        imap = await self._connect_imap()
        deleted_ids = []
        failed_ids = []

        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            await _refresh_imap_capabilities(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")

            unique_email_ids = list(dict.fromkeys(email_ids))
            blocked = await self._blocked_uids(imap, unique_email_ids, allowed_senders)
            permitted_ids = [email_id for email_id in unique_email_ids if email_id not in blocked]
            for email_id in blocked:
                (failed_ids if report_blocked_mutations else deleted_ids).append(email_id)

            # Bare EXPUNGE would remove unrelated messages already marked
            # \Deleted by another client. Refuse before STORE unless the exact
            # target UIDs can be expunged through RFC 4315 UIDPLUS.
            if permitted_ids and not _supports_uid_expunge(imap):
                logger.warning("Refusing message-scoped delete because the server does not advertise UIDPLUS")
                failed_ids.extend(permitted_ids)
            else:
                expunge_ids: list[str] = []
                for email_id in permitted_ids:
                    try:
                        store_response = await imap.uid("store", email_id, "+FLAGS", r"(\Deleted)")
                        _raise_for_imap_error(store_response, f"STORE \\Deleted for email {email_id}")
                        deleted_ids.append(email_id)
                        expunge_ids.append(email_id)
                    except Exception as e:
                        logger.error(f"Failed to delete email {email_id}: {e}")
                        failed_ids.append(email_id)

                if expunge_ids:
                    try:
                        await _uid_expunge(imap, expunge_ids, "UID EXPUNGE deleted emails")
                    except Exception as e:
                        logger.error(f"Failed to expunge deleted emails: {e}")
                        expunge_set = set(expunge_ids)
                        failed_ids.extend(expunge_ids)
                        deleted_ids = [email_id for email_id in deleted_ids if email_id not in expunge_set]
        finally:
            try:
                await imap.logout()
            except Exception:
                logger.info("IMAP logout failed")

        deleted_set = set(deleted_ids)
        failed_set = set(failed_ids)
        return (
            [email_id for email_id in email_ids if email_id in deleted_set],
            [email_id for email_id in email_ids if email_id in failed_set],
        )

    async def mark_emails_as_read(
        self,
        email_ids: list[str],
        mailbox: str = "INBOX",
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> tuple[list[str], list[str]]:
        """Mark emails as read by setting the \\Seen flag. Returns (marked_ids, failed_ids).

        A blocked sender's UID is never flagged \\Seen: reported as a no-op success by
        default, or in failed_ids when report_blocked_mutations is True.
        """
        imap = await self._connect_imap()
        marked_ids: list[str] = []
        failed_ids: list[str] = []

        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            select_response = await imap.select(_quote_mailbox(mailbox))
            _raise_for_imap_error(select_response, f"SELECT mailbox {mailbox}")

            blocked = await self._blocked_uids(imap, email_ids, allowed_senders)
            for email_id in email_ids:
                if email_id in blocked:
                    (failed_ids if report_blocked_mutations else marked_ids).append(email_id)
                    continue
                try:
                    store_response = await imap.uid("store", email_id, "+FLAGS", r"(\Seen)")
                    _raise_for_imap_error(store_response, f"STORE \\Seen for email {email_id}")
                    marked_ids.append(email_id)
                except Exception as e:
                    logger.error(f"Failed to mark email {email_id} as read: {e}")
                    failed_ids.append(email_id)
        finally:
            try:
                await imap.logout()
            except Exception:
                logger.info("IMAP logout failed")

        return marked_ids, failed_ids

    async def move_emails(
        self,
        email_ids: list[str],
        source_mailbox: str,
        destination_mailbox: str,
        allowed_senders: list[str] | None = None,
        report_blocked_mutations: bool = False,
    ) -> tuple[list[str], list[str]]:
        """Move emails to a different mailbox. Uses IMAP MOVE (RFC 6851) with COPY+DELETE fallback.

        A blocked sender's UID is never copied/moved: reported as a no-op success by default,
        or in failed_ids when report_blocked_mutations is True.
        """
        imap = await self._connect_imap()
        moved_ids = []
        failed_ids = []

        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            capabilities = await _refresh_imap_capabilities(imap)
            select_response = await imap.select(_quote_mailbox(source_mailbox))
            _raise_for_imap_error(select_response, f"SELECT source mailbox {source_mailbox}")

            has_move = "MOVE" in capabilities

            unique_email_ids = list(dict.fromkeys(email_ids))
            blocked = await self._blocked_uids(imap, unique_email_ids, allowed_senders)
            permitted_ids = [email_id for email_id in unique_email_ids if email_id not in blocked]
            for email_id in blocked:
                (failed_ids if report_blocked_mutations else moved_ids).append(email_id)

            # Reject the COPY+DELETE fallback before COPY unless its exact source
            # UIDs can be expunged. This prevents both duplicate destinations and
            # mailbox-wide deletion of another client's \Deleted messages.
            if permitted_ids and not has_move and not _supports_uid_expunge(imap):
                logger.warning("Refusing COPY+DELETE move fallback because the server does not advertise UIDPLUS")
                failed_ids.extend(permitted_ids)
            else:
                copied: list[str] = []
                for email_id in permitted_ids:
                    try:
                        if has_move:
                            move_response = await imap.uid("move", email_id, _quote_mailbox(destination_mailbox))
                            _raise_for_imap_error(move_response, f"MOVE email {email_id}")
                        else:
                            copy_response = await imap.uid("copy", email_id, _quote_mailbox(destination_mailbox))
                            _raise_for_imap_error(copy_response, f"COPY email {email_id}")
                            store_response = await imap.uid("store", email_id, "+FLAGS", r"(\Deleted)")
                            _raise_for_imap_error(store_response, f"STORE \\Deleted for email {email_id}")
                            copied.append(email_id)
                        moved_ids.append(email_id)
                    except Exception as e:
                        logger.error(f"Failed to move email {email_id}: {e}")
                        failed_ids.append(email_id)

                if copied:
                    try:
                        await _uid_expunge(imap, copied, "UID EXPUNGE moved emails")
                    except Exception as e:
                        logger.error(f"Failed to expunge moved emails: {e}")
                        copied_set = set(copied)
                        failed_ids.extend(copied)
                        moved_ids = [uid for uid in moved_ids if uid not in copied_set]
        finally:
            try:
                await imap.logout()
            except Exception:
                logger.info("IMAP logout failed")

        moved_set = set(moved_ids)
        failed_set = set(failed_ids)
        return (
            [email_id for email_id in email_ids if email_id in moved_set],
            [email_id for email_id in email_ids if email_id in failed_set],
        )

    async def list_mailboxes(self, pattern: str = "*", reference: str = "") -> list[MailboxInfo]:
        """List available IMAP mailboxes with flags and delimiter."""
        imap = await self._connect_imap()
        mailboxes = []

        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)

            quoted_ref = _quote_mailbox(reference) if reference else '""'
            quoted_pattern = _quote_mailbox(pattern)
            # aioimaplib annotates mailbox_pattern as re.Pattern, but its wire
            # implementation and public API expect a preformatted IMAP string.
            response = await imap.list(quoted_ref, quoted_pattern)  # pyright: ignore[reportArgumentType]
            _raise_for_imap_error(response, f"LIST mailboxes with pattern {pattern}")
            _, data = response

            mailboxes.extend(_parse_list_responses(data))
        finally:
            try:
                await imap.logout()
            except Exception:
                logger.info("IMAP logout failed")

        return mailboxes

    async def create_mailbox(self, mailbox: str) -> MailboxCreationStatus:
        """Create one mailbox by exact name; report existence instead of failing.

        The LIST existence check and CREATE share one session so the reported
        status reflects a single provider view. Once CREATE may have reached the
        server, interruption is ``unknown`` and is never replayed here.
        """
        imap = await self._connect_imap()
        try:
            await _imap_login(imap, self.email_server.user_name, self.email_server.password.get_secret_value())
            await _send_imap_id(imap)
            quoted = _quote_mailbox(mailbox)
            # An empty LIST pattern discovers the reference namespace's delimiter
            # even when the requested mailbox does not exist (RFC 3501 6.3.8).
            hierarchy = await imap.list(quoted, '""')  # pyright: ignore[reportArgumentType]
            _raise_for_imap_error(hierarchy, "LIST mailbox hierarchy before CREATE")
            roots = _parse_list_responses(hierarchy[1])
            if len(roots) != 1:
                raise RuntimeError("LIST mailbox hierarchy returned no unique delimiter")
            delimiter = roots[0].delimiter
            if delimiter and mailbox.endswith(delimiter):
                raise ValueError("mailbox must not end with the server's hierarchy delimiter")
            response = await imap.list('""', quoted)  # pyright: ignore[reportArgumentType]
            _raise_for_imap_error(response, "LIST mailbox before CREATE")
            for existing in _parse_list_responses(response[1]):
                # \Noselect/\NonExistent entries are hierarchy placeholders, not
                # mailboxes; CREATE is what turns them into real ones.
                if any(flag.casefold() in (r"\noselect", r"\nonexistent") for flag in existing.flags):
                    continue
                if existing.name == mailbox or existing.name.casefold() == "inbox" == mailbox.casefold():
                    return "already_exists"
            self._check_mutation_authority()
            try:
                created = await imap.create(quoted)
            except Exception:
                return "unknown"
            status = _imap_effect_status(created)
            if status == "succeeded":
                return "created"
            if status == "failed":
                if _has_already_exists_code(created):
                    return "already_exists"
                raise RuntimeError(f"CREATE mailbox failed ({_imap_status(created)})")
            return "unknown"
        finally:
            await _best_effort_imap_logout(imap)


class ClassicEmailHandler(EmailHandler):
    def __init__(self, email_settings: EmailSettings):
        self.email_settings = email_settings
        # RFC 5322 display names may contain specials such as "@" when the
        # formatter quotes them. Keep the RFC 5321 envelope address separate.
        self.incoming_client = EmailClient(
            email_settings.incoming,
            account_name=email_settings.account_name,
            sender_name=email_settings.full_name,
            sender_address=email_settings.email_address,
            imap_non_ascii_search=email_settings.imap_non_ascii_search,
        )
        self.outgoing_client = (
            EmailClient(
                email_settings.outgoing,
                sender_name=email_settings.full_name,
                sender_address=email_settings.email_address,
                imap_non_ascii_search=email_settings.imap_non_ascii_search,
            )
            if email_settings.outgoing
            else None
        )
        self.save_to_sent = email_settings.sent_copy.effective
        self.sent_folder_name = email_settings.sent_folder_name

    async def get_emails_metadata(
        self,
        page: int = 1,
        page_size: int = 10,
        before: datetime | None = None,
        since: datetime | None = None,
        subject: str | None = None,
        from_address: str | None = None,
        to_address: str | None = None,
        order: str = "desc",
        mailbox: str = "INBOX",
        seen: bool | None = None,
        flagged: bool | None = None,
        answered: bool | None = None,
        body: str | None = None,
        text: str | None = None,
        has_attachment: bool | None = None,
    ) -> EmailMetadataPageResponse:
        total, email_dicts = await self.incoming_client.get_emails_metadata(
            page,
            page_size,
            before,
            since,
            subject,
            from_address,
            to_address,
            order,
            mailbox,
            seen,
            flagged,
            answered,
            body,
            text,
            has_attachment,
            allowed_senders=get_settings().allowed_senders,
        )
        emails = [EmailMetadata.from_email(d) for d in email_dicts]
        return EmailMetadataPageResponse(
            page=page,
            page_size=page_size,
            before=before,
            since=since,
            subject=subject,
            emails=emails,
            total=total,
        )

    async def get_emails_content(
        self,
        email_ids: list[str],
        mailbox: str = "INBOX",
        mark_as_read: bool = False,
        body_offset: int = 0,
        max_body_length: int = MAX_BODY_LENGTH,
    ) -> EmailContentBatchResponse:
        """Batch retrieve email body content, honoring the sender allowlist.

        The allowlist is enforced in the read path: get_email_body_by_id checks the From header
        before fetching the body, so a blocked message is never read or marked and returns None —
        indistinguishable from a missing/inaccessible one (both land in failed_ids).
        """
        del mark_as_read  # The MCP/application adapter sequences this separate mutation.
        allowed_senders = get_settings().allowed_senders
        emails = []
        failed_ids = []

        for email_id in email_ids:
            try:
                email_data = await self.incoming_client.get_email_body_by_id(
                    email_id,
                    mailbox,
                    False,
                    allowed_senders=allowed_senders,
                    body_offset=body_offset,
                    max_body_length=max_body_length,
                )
                if not email_data:
                    failed_ids.append(email_id)
                    continue
                emails.append(
                    EmailBodyResponse(
                        email_id=email_data["email_id"],
                        message_id=email_data.get("message_id"),
                        in_reply_to=email_data.get("in_reply_to"),
                        references=email_data.get("references"),
                        subject=email_data["subject"],
                        sender=email_data["from"],
                        to=email_data["to_addresses"],
                        cc=email_data["cc"],
                        date=email_data["date"],
                        body=email_data["body"],
                        attachments=email_data["attachments"],
                        links=email_data.get("links", []),
                        calendar_events=email_data.get("calendar_events", []),
                    )
                )
            except Exception as e:
                logger.error(f"Failed to retrieve email {email_id}: {e}")
                failed_ids.append(email_id)

        return EmailContentBatchResponse(
            emails=emails,
            requested_count=len(email_ids),
            retrieved_count=len(emails),
            failed_ids=failed_ids,
        )

    async def send_email(
        self,
        recipients: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        html: bool = False,
        attachments: list[str] | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
        reply_to: str | None = None,
    ) -> None:
        if self.outgoing_client is None:
            raise RuntimeError(f"SMTP is not configured for account '{self.email_settings.account_name}'")

        msg = await self.outgoing_client.send_email(
            recipients, subject, body, cc, bcc, html, attachments, in_reply_to, references, reply_to
        )

        # Save to Sent folder if enabled
        if self.save_to_sent and msg:
            # Add BCC header to the saved copy so users can see who was BCC'd.
            # This MUST happen after smtp.send_message() — that ordering is
            # load-bearing for security (BCC must not appear in sent headers).
            if bcc and msg["Bcc"] is None:
                msg["Bcc"] = ", ".join(bcc)
            try:
                await self.outgoing_client.append_to_sent(
                    msg,
                    self.email_settings.incoming,
                    self.sent_folder_name,
                )
            except Exception as e:
                logger.error(f"Failed to save email to Sent folder: {e}", exc_info=True)

    async def save_to_mailbox(
        self,
        recipients: list[str],
        subject: str,
        body: str,
        mailbox: str = "Drafts",
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        html: bool = False,
        attachments: list[str] | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
        flags: list[str] | None = None,
    ) -> str:
        """Compose and save an email to the specified IMAP mailbox.

        BCC headers are preserved in the saved message so mail clients can
        display BCC recipients (unlike ``send_email``, where BCC is handled
        via the SMTP envelope only).

        Returns:
            A string in the format ``<message-id>|uid:<uid>``.

        Raises:
            ValueError: If any flag in *flags* is invalid per RFC 3501.
            RuntimeError: If the IMAP APPEND operation fails.
        """
        msg = self.incoming_client.compose_message(
            recipients,
            subject,
            body,
            cc,
            bcc,
            html,
            attachments,
            in_reply_to,
            references,
            include_bcc_header=True,
        )

        flags_str = r"(\Draft \Seen)" if flags is None else _validate_flags(flags)

        uid = await self.incoming_client.append_to_mailbox(msg, self.email_settings.incoming, mailbox, flags_str)

        if uid is None:
            raise RuntimeError(f"Failed to save email to mailbox '{mailbox}'")

        message_id = msg["Message-Id"] or "saved"
        return f"{message_id}|uid:{uid}"

    async def delete_emails(self, email_ids: list[str], mailbox: str = "INBOX") -> tuple[list[str], list[str]]:
        """Delete emails by their UIDs. Returns (deleted_ids, failed_ids)."""
        settings = get_settings()
        return await self.incoming_client.delete_emails(
            email_ids,
            mailbox,
            allowed_senders=settings.allowed_senders,
            report_blocked_mutations=settings.report_blocked_mutations,
        )

    async def mark_emails_as_read(self, email_ids: list[str], mailbox: str = "INBOX") -> tuple[list[str], list[str]]:
        """Mark emails as read by their UIDs. Returns (marked_ids, failed_ids)."""
        settings = get_settings()
        return await self.incoming_client.mark_emails_as_read(
            email_ids,
            mailbox,
            allowed_senders=settings.allowed_senders,
            report_blocked_mutations=settings.report_blocked_mutations,
        )

    async def move_emails(
        self, email_ids: list[str], source_mailbox: str, destination_mailbox: str
    ) -> tuple[list[str], list[str]]:
        """Move emails between mailboxes. Returns (moved_ids, failed_ids)."""
        settings = get_settings()
        return await self.incoming_client.move_emails(
            email_ids,
            source_mailbox,
            destination_mailbox,
            allowed_senders=settings.allowed_senders,
            report_blocked_mutations=settings.report_blocked_mutations,
        )

    async def _find_junk_folder(self) -> str | None:
        """Find one selectable Junk mailbox; never choose by LIST order."""
        mailboxes = await self.incoming_client.list_mailboxes()
        selectable = [
            mailbox for mailbox in mailboxes if not any(flag.casefold() == r"\noselect" for flag in mailbox.flags)
        ]
        candidates = [
            mailbox.name for mailbox in selectable if any(flag.casefold() == r"\junk" for flag in mailbox.flags)
        ]
        if not candidates:
            common_names = {name.casefold() for name in _JUNK_FOLDER_CANDIDATES}
            candidates = [mailbox.name for mailbox in selectable if mailbox.name.casefold() in common_names]
        if len(candidates) > 1:
            raise ValueError("Junk mailbox is ambiguous; use list_mailboxes and specify destination_mailbox")
        return candidates[0] if candidates else None

    async def _find_archive_folder(self) -> str | None:
        """Locate the Archive folder via the RFC 6154 ``\\Archive`` flag, then common names."""
        mailboxes = await self.incoming_client.list_mailboxes()
        for mailbox_info in mailboxes:
            if any(flag.lstrip("\\").lower() == "archive" for flag in mailbox_info.flags):
                return mailbox_info.name

        names_by_lowercase = {mailbox_info.name.lower(): mailbox_info.name for mailbox_info in mailboxes}
        for candidate in _ARCHIVE_FOLDER_CANDIDATES:
            archive_folder = names_by_lowercase.get(candidate.lower())
            if archive_folder is not None:
                return archive_folder
        return None

    async def archive_emails(self, email_ids: list[str], mailbox: str = "INBOX") -> tuple[list[str], list[str], str]:
        """Move emails to the auto-detected Archive folder. Returns (moved_ids, failed_ids, archive_folder)."""
        archive_folder = await self._find_archive_folder()
        if archive_folder is None:
            raise ValueError(
                "No Archive folder found (looked for the RFC 6154 \\Archive flag and common names: "
                f"{', '.join(_ARCHIVE_FOLDER_CANDIDATES)}). Use move_emails with an explicit folder instead."
            )
        settings = get_settings()
        moved_ids, failed_ids = await self.incoming_client.move_emails(
            email_ids,
            mailbox,
            archive_folder,
            allowed_senders=settings.allowed_senders,
            report_blocked_mutations=settings.report_blocked_mutations,
        )
        return moved_ids, failed_ids, archive_folder

    async def list_mailboxes(self, pattern: str = "*", reference: str = "") -> list[MailboxInfo]:
        """List available mailboxes with flags and delimiter."""
        return await self.incoming_client.list_mailboxes(pattern, reference)

    async def download_attachment(
        self,
        email_id: str,
        attachment_name: str,
        save_path: str,
        mailbox: str = "INBOX",
    ) -> AttachmentDownloadResponse:
        """Download an email attachment and save it to the specified path.

        Args:
            email_id: The UID of the email containing the attachment.
            attachment_name: The filename of the attachment to download.
            save_path: The local path where the attachment will be saved.
            mailbox: The mailbox to search in (default: "INBOX").

        Returns:
            AttachmentDownloadResponse with download result information.
        """
        allowed_senders = get_settings().allowed_senders
        result = await self.incoming_client.download_attachment(
            email_id, attachment_name, save_path, mailbox, allowed_senders=allowed_senders
        )
        return AttachmentDownloadResponse(
            email_id=result["email_id"],
            attachment_name=result["attachment_name"],
            mime_type=result["mime_type"],
            size=result["size"],
            saved_path=result["saved_path"],
        )
