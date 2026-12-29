"""Pure MIME composition and revision of an observed draft document."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from email.errors import NonASCIILocalPartDefect
from email.headerregistry import Address, AddressHeader, BaseHeader
from email.message import EmailMessage, Message
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.parser import BytesParser
from email.policy import SMTP, SMTPUTF8, default
from email.utils import format_datetime
from typing import Literal

from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.emails.models import AttachmentDetail
from mcp_email_server.emails.mutation_results import DraftSummary

MAX_RAW_EMAIL_BYTES = APPLICATION_LIMITS.total_attachment_bytes
SmtpDataTransport = Literal["7bit", "8bit", "binary", "invalid"]


def _addresses_for_header(message: Message, field_name: str) -> list[Address]:
    """Parse every instance of one RFC 5322 address field structurally."""
    addresses: list[Address] = []
    for raw_header in message.get_all(field_name, []):
        header = raw_header
        if not isinstance(header, AddressHeader):
            parsed = EmailMessage(policy=default)
            parsed[field_name] = str(raw_header)
            header = parsed[field_name]
        if isinstance(header, AddressHeader):
            addresses.extend(header.addresses)
    return addresses


def _message_requires_smtputf8(message: Message) -> bool:
    """Return whether message headers require RFC 6532 UTF-8 syntax."""
    address_fields = ("From", "Sender", "To", "Cc", "Bcc", "Reply-To")
    if any(
        not address.addr_spec.isascii() for name in address_fields for address in _addresses_for_header(message, name)
    ):
        return True
    return any(
        any(ord(char) > 0x7F for char in str(value))
        for name in ("Message-Id", "In-Reply-To", "References")
        for value in message.get_all(name, [])
    )


def _normalized_content_transfer_encoding(part: Message) -> str:
    """Return one MIME transfer-encoding token with ordinary comments removed."""
    value = str(part.get("Content-Transfer-Encoding", "7bit"))
    while True:
        without_comments = re.sub(r"\([^()]*\)", "", value)
        if without_comments == value:
            return value.strip().casefold()
        value = without_comments


def _leaf_payload_has_high_bit(part: Message) -> bool:
    """Return whether one unencoded leaf payload contains non-ASCII data."""
    payload = part.get_payload()
    if isinstance(payload, str):
        return not payload.isascii()
    if isinstance(payload, bytes):
        return not payload.isascii()
    return False


def _classify_mime_entity_transport(part: Message) -> SmtpDataTransport:
    """Classify one MIME entity while enforcing its recursive CTE domain."""
    transfer_encoding = _normalized_content_transfer_encoding(part)
    if transfer_encoding == "binary":
        return "binary"
    if part.get_content_maintype() in ("multipart", "message") and transfer_encoding not in (
        "7bit",
        "8bit",
        "binary",
    ):
        return "invalid"
    if part.is_multipart():
        child_transports = tuple(
            _classify_mime_entity_transport(child) for child in part.get_payload() if isinstance(child, Message)
        )
        if "binary" in child_transports:
            return "binary"
        if "invalid" in child_transports:
            return "invalid"
        if "8bit" in child_transports:
            return "8bit" if transfer_encoding == "8bit" else "invalid"
        return "7bit"
    if _leaf_payload_has_high_bit(part):
        return "8bit" if transfer_encoding == "8bit" else "invalid"
    return "7bit"


def _skip_mime_cfws(value: str, offset: int = 0) -> int:
    """Skip folding whitespace and balanced comments at a MIME token boundary."""
    depth = 0
    while offset < len(value):
        char = value[offset]
        if depth and char == "\\":
            offset += 2
            continue
        if char == "(":
            depth += 1
        elif depth and char == ")":
            depth -= 1
        elif not depth and char not in " \t\r\n":
            break
        offset += 1
    return -1 if depth else offset


def _matches_related_start(content_id: str, start: str) -> bool:
    """Compare a MIME Content-ID to start, ignoring surrounding comments and whitespace."""
    if not start or not content_id:
        return False
    offset = _skip_mime_cfws(content_id)
    return (
        offset >= 0
        and content_id.startswith(start, offset)
        and _skip_mime_cfws(content_id, offset + len(start)) == len(content_id)
    )


def _related_root_parts(part: Message, payload: Sequence[object]) -> list[Message]:
    """Select the related root without falling back if an explicit start does not match."""
    start = part.get_param("start")
    if start is None:
        return [first] if payload and isinstance(first := payload[0], Message) else []
    if isinstance(start, str):
        for child in payload:
            if isinstance(child, Message) and _matches_related_start(str(child.get("Content-ID", "")), start):
                return [child]
    return []


def is_attachment_part(part: Message) -> bool:
    disposition = str(part.get("Content-Disposition", "")).lower()
    filename = part.get_filename()
    return (
        "attachment" in disposition
        or part.get_content_type() == "message/rfc822"
        or (isinstance(filename, str) and bool(filename))
    )


def compose_body(body: str | None, html_body: str | None, attachments: Sequence[Message] = ()) -> Message:
    """Build the MIME entity from already loaded parts without I/O."""
    if body is not None and html_body is not None:
        root: Message = MIMEMultipart(
            "alternative", _subparts=[MIMEText(body, "plain", "utf-8"), MIMEText(html_body, "html", "utf-8")]
        )
    elif html_body is not None:
        root = MIMEText(html_body, "html", "utf-8")
    elif body is not None:
        root = MIMEText(body, "plain", "utf-8")
    else:
        raise ValueError("invalid_body: provide body, html_body, or both")
    if attachments:
        root = MIMEMultipart("mixed", _subparts=[root, *attachments])
        _label_8bit(root)
    return root


def _children(part: Message) -> list[Message]:
    payload = part.get_payload()
    return [child for child in payload if isinstance(child, Message)] if isinstance(payload, list) else []


def _label_8bit(part: Message) -> None:
    children = _children(part)
    if _normalized_content_transfer_encoding(part) == "7bit" and any(
        _classify_mime_entity_transport(child) == "8bit" for child in children
    ):
        del part["Content-Transfer-Encoding"]
        part["Content-Transfer-Encoding"] = "8bit"


_PROTECTED_TYPES = {"multipart/signed", "multipart/encrypted", "application/pkcs7-mime", "application/x-pkcs7-mime"}


def _check_document(message: Message, *, for_revision: bool) -> None:
    for part in message.walk():
        if for_revision and part.get_content_type() in _PROTECTED_TYPES:
            raise ValueError("unsupported_draft: signed or encrypted MIME cannot be revised")
        if not part.is_multipart():
            part.get_payload(decode=True)  # The decoder records malformed transfer encoding as defects.
        defects = [*part.defects]
        for _, value in part.items():
            # The stdlib reports valid RFC 6532 local-parts as RFC 5322 defects.
            if isinstance(value, BaseHeader):
                defects.extend(
                    d
                    for d in value.defects
                    if not (isinstance(value, AddressHeader) and isinstance(d, NonASCIILocalPartDefect))
                )
        if defects:
            raise ValueError("unsupported_draft: malformed MIME cannot be revised")


def parse_document(raw: bytes, *, for_revision: bool = True) -> Message:
    if len(raw) > MAX_RAW_EMAIL_BYTES:
        raise ValueError(f"limit_exceeded: draft exceeds {MAX_RAW_EMAIL_BYTES} raw bytes")
    try:
        message = BytesParser(policy=default.clone(refold_source="none")).parsebytes(raw)
        _check_document(message, for_revision=for_revision)
        return message
    except (RecursionError, UnicodeError, IndexError) as exc:
        raise ValueError("unsupported_draft: malformed MIME cannot be revised") from exc


@dataclass(frozen=True)
class DraftAddresses:
    sender: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    bcc: tuple[str, ...]

    @property
    def recipients(self) -> tuple[str, ...]:
        return (*self.to, *self.cc, *self.bcc)


def draft_addresses(message: Message) -> DraftAddresses:
    def addresses(field: str) -> tuple[str, ...]:
        parsed = _addresses_for_header(message, field)
        if any(not address.username or not address.domain for address in parsed):
            raise ValueError(f"invalid_draft: {field} must contain complete email addresses")
        return tuple(address.addr_spec for address in parsed)

    senders = addresses("From")
    if len(senders) != 1 or len(message.get_all("From", [])) != 1:
        raise ValueError("invalid_draft: From must contain exactly one sender address")
    sender = senders[0]
    # A different Sender would leave a second originator exposed to recipients.
    if message.get_all("Sender", []) and addresses("Sender") != (sender,):
        raise ValueError("invalid_draft: Sender must match the From address")
    return DraftAddresses(sender, addresses("To"), addresses("Cc"), addresses("Bcc"))


@dataclass(frozen=True)
class DraftEdits:
    subject: str | None = None
    body: str | None = None
    html_body: str | None = None
    clear_html: bool = False
    recipients: Sequence[str] | None = None
    cc: Sequence[str] | None = None
    bcc: Sequence[str] | None = None
    reply_to: str | None = None
    from_header: str | None = None
    attachments: Sequence[Message] = ()
    remove_attachment_ids: Sequence[str] = ()


@dataclass(frozen=True)
class DraftWriteEvidence:
    status: Literal["succeeded", "unknown"]
    email_id: str | None = None
    revision: str | None = None
    replaced: bool = False
    cleanup_verified: bool = False
    candidate_email_id: str | None = None


@dataclass(frozen=True)
class RevisedDraft:
    message: Message
    addresses: DraftAddresses
    raw: bytes


def _editable_parts(part: Message) -> Iterator[Message]:
    if is_attachment_part(part):
        return
    kind = part.get_content_type()
    if kind in ("text/plain", "text/html"):
        yield part
        return
    children = _children(part)
    if kind == "multipart/related":
        children = _related_root_parts(part, children)
        if not children:
            raise ValueError("unsupported_draft: multipart/related has no identifiable root")
    elif kind not in ("multipart/mixed", "multipart/alternative"):
        return
    for child in children:
        yield from _editable_parts(child)


def _listed_parts(part: Message) -> Iterator[Message]:
    if is_attachment_part(part):
        if part.get_filename():
            yield part
        return
    for child in _children(part):
        yield from _listed_parts(child)


def draft_summary(message: Message) -> DraftSummary:
    """Summarize the assembled outer MIME without fetching or decoding attachments."""
    details: list[AttachmentDetail] = []
    for ordinal, part in enumerate(_listed_parts(message), start=1):
        filename = part.get_filename()
        if isinstance(filename, str):
            details.append(
                AttachmentDetail(
                    attachment_id=f"outer:{ordinal}",
                    filename=filename,
                    mime_type=part.get_content_type(),
                    content_id=str(part.get("Content-ID", "")) or None,
                )
            )
    return DraftSummary(
        subject=str(message.get("Subject", "")),
        to=[str(address) for address in _addresses_for_header(message, "To")],
        cc=[str(address) for address in _addresses_for_header(message, "Cc")],
        bcc=[str(address) for address in _addresses_for_header(message, "Bcc")],
        has_html=any(part.get_content_type() == "text/html" for part in _editable_parts(message)),
        attachment_details=details,
    )


def _set_header(part: Message, name: str, value: str | None) -> None:
    del part[name]
    if value is not None:
        part[name] = value


def _replace_content(target: Message, source: Message) -> None:
    for name in ("Content-Type", "Content-Transfer-Encoding"):
        value = source.get(name)
        _set_header(target, name, str(value) if value is not None else None)
    target.set_payload(source.get_payload())
    target.preamble = source.preamble
    target.epilogue = source.epilogue


def _text(part: Message) -> str | None:
    payload = part.get_payload(decode=True)
    if isinstance(payload, bytes):
        try:
            return payload.decode(part.get_content_charset() or "ascii")
        except (UnicodeError, LookupError):
            pass
    return None


def _edit_leaf(target: Message, body: str, subtype: str) -> bool:
    if _text(target) == body:
        return False
    _replace_content(target, MIMEText(body, subtype, "utf-8"))
    return True


def _add_plain_alternative(html: Message, plain: str) -> None:
    existing = Message(policy=html.policy)
    _replace_content(existing, html)
    _replace_content(html, MIMEMultipart("alternative", _subparts=[MIMEText(plain, "plain", "utf-8"), existing]))


def _remove_parts(part: Message, removed: set[Message], *, plain_only: bool) -> bool:
    """Remove selected parts, collapsing empty or redundant HTML body wrappers."""
    if part in removed:
        return False
    children = _children(part)
    if not children or is_attachment_part(part):
        return True
    kind = part.get_content_type()
    kept = [child for child in children if _remove_parts(child, removed, plain_only=plain_only)]
    if not kept:
        if plain_only and kind in ("multipart/alternative", "multipart/related"):
            return False
        raise ValueError("unsupported_draft: edit would leave an empty MIME container")
    if plain_only and len(kept) == 1 and kind in ("multipart/alternative", "multipart/related"):
        _replace_content(part, kept[0])
    else:
        part.set_payload([*kept])
        if kind == "multipart/related":
            root = _related_root_parts(part, kept)
            if not root:
                raise ValueError("unsupported_draft: edit would remove the related root")
            if part.get_param("type") != root[0].get_content_type():
                part.set_param("type", root[0].get_content_type())
        _label_8bit(part)
    return True


def _edit_bodies(message: Message, edits: DraftEdits, removed: set[Message]) -> bool:  # noqa: C901
    parts: dict[str, Message] = {}
    for leaf in _editable_parts(message):
        kind = leaf.get_content_subtype()
        if kind in parts:
            raise ValueError("unsupported_draft: multiple editable MIME parts of the same type")
        parts[kind] = leaf
    plain, html = parts.get("plain"), parts.get("html")
    inline_media = any(
        part.get_content_type() == "multipart/related" and len(_children(part)) > 1 for part in _document_parts(message)
    )
    if edits.clear_html and inline_media:
        raise ValueError(
            "unsupported_draft: clear_html would drop multipart/related inline media; "
            "read with include_html=true and pass both body and html_body instead (no changes made)"
        )
    if edits.clear_html and edits.html_body is not None:
        raise ValueError("invalid_body: clear_html and html_body are mutually exclusive (no changes made)")
    if edits.clear_html and html is not None:
        if plain is not None:
            removed.add(html)
            if edits.body is not None:
                _edit_leaf(plain, edits.body, "plain")
        else:
            if edits.body is None:
                raise ValueError(
                    "invalid_body: pass body with clear_html to replace an HTML-only draft (no changes made)"
                )
            _replace_content(html, MIMEText(edits.body, "plain", "utf-8"))
        return True
    if edits.body is None and edits.html_body is None:
        return False
    if html is not None and (
        (edits.body is not None and edits.html_body is None)
        or (plain is not None and edits.html_body is not None and edits.body is None)
    ):
        if inline_media:
            body_parts = "both plain-text and HTML parts" if plain is not None else "an HTML part"
            raise ValueError(
                f"invalid_body: draft has {body_parts} with inline media (e.g. cid:...), so clear_html is unavailable; "
                "read with include_html=true and pass both body and html_body to preserve inline images (no changes made)"
            )
        raise ValueError(
            "invalid_body: read with include_html=true and pass both body and html_body, "
            "or pass clear_html=true (no changes made)"
        )
    if plain is not None and html is None and edits.html_body is not None and edits.body is None:
        raise ValueError(
            "invalid_body: pass body too to add HTML without leaving a stale plain-text body (no changes made)"
        )
    if plain is None and html is None:
        raise ValueError("unsupported_draft: no editable plain-text or HTML body")
    if plain is not None and html is None and edits.html_body is not None and edits.body is not None:
        _replace_content(plain, compose_body(edits.body, edits.html_body))
        return True
    if plain is None and html is not None and edits.body is not None and edits.html_body is not None:
        _edit_leaf(html, edits.html_body, "html")
        _add_plain_alternative(html, edits.body)
        return True
    changed = False
    if plain is not None and edits.body is not None:
        changed = _edit_leaf(plain, edits.body, "plain")
    if html is not None and edits.html_body is not None:
        changed = _edit_leaf(html, edits.html_body, "html") or changed
    return changed


def _document_parts(part: Message) -> Iterator[Message]:
    if not is_attachment_part(part):
        yield part
        for child in _children(part):
            yield from _document_parts(child)


def _edit_headers(message: Message, edits: DraftEdits) -> bool:
    changed = False
    for name, value in (
        ("Subject", edits.subject),
        ("From", edits.from_header),
        ("Reply-To", edits.reply_to),
        ("To", edits.recipients),
        ("Cc", edits.cc),
        ("Bcc", edits.bcc),
    ):
        if value is None:
            continue
        new = value if isinstance(value, str) else ", ".join(value)
        old = [str(item) for item in message.get_all(name, [])]
        clear = not new and name in ("To", "Cc", "Bcc", "Reply-To")
        if old != ([] if clear else [new]):
            _set_header(message, name, None if clear else new)
            changed = True
    return changed


def _append_parts(message: Message, attachments: Sequence[Message]) -> None:
    if message.get_content_type() == "multipart/mixed":
        message.set_payload([*_children(message), *attachments])
    else:
        content = Message(policy=message.policy)
        _replace_content(content, message)
        for name in tuple(message.keys()):
            if name.lower().startswith("content-") and name.lower() not in (
                "content-type",
                "content-transfer-encoding",
            ):
                for value in message.get_all(name, []):
                    content[name] = value
                del message[name]
        _replace_content(message, MIMEMultipart("mixed", _subparts=[content, *attachments]))
    _label_8bit(message)


def revise_draft(raw: bytes, edits: DraftEdits, *, now: datetime, message_id: str) -> RevisedDraft:
    """Patch the editable leaves and headers and reuse untouched MIME entities."""
    message = parse_document(raw)
    original_sender = draft_addresses(message).sender
    available = {f"outer:{i}": part for i, part in enumerate(_listed_parts(message), start=1)}
    try:
        removed = {available[selector] for selector in edits.remove_attachment_ids}
    except KeyError as exc:
        raise ValueError("invalid_attachment: use an outer attachment ID from the current draft read") from exc
    body_changed = _edit_bodies(message, edits, removed)
    headers_changed = _edit_headers(message, edits)
    if not (body_changed or headers_changed or removed or edits.attachments):
        raise ValueError("invalid_edit: provide at least one effective draft change")
    if (removed or (edits.clear_html and body_changed)) and not _remove_parts(
        message, removed, plain_only=edits.clear_html and body_changed
    ):
        raise ValueError("unsupported_draft: edit would leave no message body")
    if edits.attachments:
        _append_parts(message, edits.attachments)
    addresses = draft_addresses(message)
    _set_header(message, "Date", format_datetime(now))
    _set_header(message, "Message-Id", f"<{message_id}@{original_sender.rsplit('@', 1)[1]}>")
    if message.get("MIME-Version") is None:
        message["MIME-Version"] = "1.0"
    policy = SMTPUTF8 if _message_requires_smtputf8(message) else SMTP
    serialized = message.as_bytes(policy=policy.clone(refold_source="none"))
    parse_document(serialized)
    return RevisedDraft(message, addresses, serialized)


def submission_bytes(raw: bytes) -> bytes:
    """Remove Bcc and its folded continuation lines without rewriting the draft."""
    headers, separator, body = raw.partition(b"\r\n\r\n")
    if not separator:
        raise ValueError("invalid_draft: exact submission requires RFC 5322 CRLF framing")
    fields = re.split(rb"\r\n(?![ \t])", headers)
    visible = [field for field in fields if not field.lower().startswith((b"bcc:", b"resent-bcc:"))]
    return b"\r\n".join(visible) + separator + body


def submission_message_id(message: Message) -> str | None:
    """Report a bounded msg-id while leaving the original header on the wire."""
    ids = message.get_all("Message-ID", [])
    if not ids:
        return None
    match = re.match(r"\s*(<[^<>\s]+@[^<>\s]+>)", str(ids[0]))
    if len(ids) != 1 or match is None or len(match[1].encode("utf-8")) > APPLICATION_LIMITS.header_bytes:
        raise ValueError("invalid_draft: Message-ID cannot be reported; update the draft first")
    return match[1]
