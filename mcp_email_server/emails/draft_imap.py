"""One-message IMAP effects for revision-bound draft operations."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from email.message import Message
from email.parser import BytesHeaderParser
from email.policy import default
from typing import Literal

import aioimaplib
from aioimaplib.aioimaplib import SELECTED, Cmd, Commands, Exec

from mcp_email_server.config import sender_allowed
from mcp_email_server.emails.classic import (
    MAX_IMAP_UID,
    MAX_RAW_EMAIL_BYTES,
    EmailClient,
    MetadataProviderObservationError,
    _append_message,
    _best_effort_imap_logout,
    _discard_imap_after_sync_failure,
    _discard_metadata_imap,
    _enable_imap_utf8_accept,
    _imap_capabilities,
    _imap_effect_status,
    _imap_login,
    _imap_status,
    _metadata_fetch_rows,
    _metadata_fetch_uid,
    _prepare_imap_append,
    _quote_imap_search_text,
    _quote_mailbox,
    _refresh_imap_capabilities,
    _serialize_message_for_imap_append,
    _SynchronizingLiteralCommand,
    _uid_expunge,
)
from mcp_email_server.emails.mime_document import DraftWriteEvidence, parse_document
from mcp_email_server.emails.revision import (
    DraftConflictError,
    has_draft_flag,
    observe_revision,
    require_revision,
    selected_uidvalidity,
)
from mcp_email_server.log import logger

Imap = aioimaplib.IMAP4 | aioimaplib.IMAP4_SSL
Commands.setdefault("REPLACE", Cmd("REPLACE", (SELECTED,), Exec.is_sync))


@asynccontextmanager
async def _connection(client: EmailClient) -> AsyncIterator[Imap]:
    imap = await client._connect_imap()
    try:
        await _imap_login(imap, client.email_server.user_name, client.email_server.password.get_secret_value())
        yield imap
    finally:
        await _best_effort_imap_logout(imap)


async def _select(imap: Imap, mailbox: str, *, utf8: bool) -> int:
    result = await imap.select(_quote_mailbox(mailbox, utf8=utf8))
    uidvalidity = selected_uidvalidity(result)
    if _imap_status(result) != "OK" or uidvalidity is None:
        raise DraftConflictError()
    return uidvalidity


async def _verify(
    client: EmailClient,
    imap: Imap,
    mailbox: str,
    validity: int,
    uid: str,
    expected: str,
    allowed_senders: tuple[str, ...],
) -> bytes:
    if allowed_senders:
        observed_senders = await client._batch_fetch_senders(imap, [uid])
        if not sender_allowed(observed_senders.get(uid, ""), list(allowed_senders)):
            raise DraftConflictError()
    response = await imap.uid("fetch", uid, "(UID FLAGS BODY.PEEK[])")
    if _imap_status(response) != "OK":
        raise DraftConflictError()
    try:
        observed = client._observe_raw_message(response.lines, uid)
    except MetadataProviderObservationError as exc:
        raise DraftConflictError() from exc
    if observed is None:
        raise DraftConflictError()
    flags, raw = observed
    if len(raw) > MAX_RAW_EMAIL_BYTES:
        raise ValueError(f"limit_exceeded: draft exceeds {MAX_RAW_EMAIL_BYTES} raw bytes")
    require_revision(expected, observe_revision(client.account_fingerprint, mailbox, validity, uid, flags, raw))
    return raw


async def read_draft(
    client: EmailClient, mailbox: str, uid: str, expected: str, allowed_senders: tuple[str, ...]
) -> bytes:
    async with _connection(client) as imap:
        capabilities = await _refresh_imap_capabilities(imap)
        utf8 = "UTF8=ONLY" in capabilities
        if utf8:
            await _enable_imap_utf8_accept(imap, capabilities)
        validity = await _select(imap, mailbox, utf8=utf8)
        return await _verify(client, imap, mailbox, validity, uid, expected, allowed_senders)


async def _replace(imap: Imap, uid: str, mailbox: str, payload: bytes, *, utf8: bool) -> object:
    protocol = imap.protocol
    if protocol is None or not isinstance(protocol.transport, asyncio.WriteTransport):
        raise ConnectionError("IMAP REPLACE session is unavailable")
    tag = protocol.new_tag()
    marker = f"UTF8 (~{{{len(payload)}}}" if utf8 else f"{{{len(payload)}}}"
    line = f"{tag} UID REPLACE {uid} {mailbox} (\\Draft) {marker}".encode()
    command = _SynchronizingLiteralCommand(
        tag,
        line,
        [(payload, b")" if utf8 else b"")],
        writer=protocol.transport.write,
        on_write_failure=lambda failed: _discard_imap_after_sync_failure(imap, failed),
        timeout=imap.timeout,
        command_name="REPLACE",
    )
    try:
        response = await protocol.execute(command)
    except (Exception, asyncio.CancelledError):
        _discard_imap_after_sync_failure(imap, command)
        raise
    if command.write_error is not None:
        raise ConnectionError("IMAP REPLACE literal write failed")
    return response


_APPENDUID_START = re.compile(rb"(?:\* )?(?:OK )?(?:\[)?APPENDUID\b", re.I)
_APPENDUID = re.compile(rb"(?:\* )?(?:OK )?\[APPENDUID ([1-9][0-9]{0,9}) ([1-9][0-9]{0,9})\](?: |$)", re.I)
_UID = re.compile(rb"[1-9][0-9]{0,9}")
_QQ_MID = re.compile(rb"X-QQ-mid: [!-~](?:[ -~]*[!-~])?")
# RFC 2046 boundary: 1-70 bchars, with no trailing whitespace.
_MIME_BOUNDARY = re.compile(r"[A-Za-z0-9'()+_,./:=? -]{0,69}[A-Za-z0-9'()+_,./:=?-]")
_QQ_HEADER = re.compile(rb"(?:\A|(?<=\r\n))X-QQ-mid:[^\r\n]*(?:\r\n[ \t][^\r\n]*)*", re.I)


def draft_append_mapping(response: object, *, allow_untagged: bool = False) -> tuple[tuple[int, str] | None, bool]:
    """Return one direct mapping and whether the response attempted to supply one."""
    if not isinstance(response, tuple) or len(response) != 2 or not isinstance(response[1], list | tuple):
        return None, False
    codes = []
    for index, line in enumerate(response[1]):
        if isinstance(line, str):
            line = line.encode()
        if isinstance(line, bytes) and _APPENDUID_START.match(line):
            codes.append((index, line))
    # The IMAP client appends the tagged completion text as the last line.
    # REPLACE may instead report its mapping in an untagged OK (RFC 8508).
    if len(codes) != 1:
        return None, bool(codes)
    index, code = codes[0]
    if not allow_untagged and (index != len(response[1]) - 1 or not code.startswith(b"[")):
        return None, True
    if (match := _APPENDUID.match(code)) is not None:
        validity, uid = match.groups()
        if int(validity) <= MAX_IMAP_UID and int(uid) <= MAX_IMAP_UID:
            return (int(validity), uid.decode("ascii")), True
    return None, bool(codes)


async def _find_exact_match_candidate(imap: Imap, message_id: str) -> str | None:
    try:
        response = await imap.uid_search("HEADER", "Message-ID", _quote_imap_search_text(message_id), charset=None)
        if _imap_status(response) != "OK" or not response.lines:
            return None
        uids = response.lines[0].split()
        if len(uids) != 1 or _UID.fullmatch(uids[0]) is None or int(uids[0]) > MAX_IMAP_UID:
            return None
        return uids[0].decode("ascii")
    except (TimeoutError, aioimaplib.CommandTimeout, asyncio.CancelledError):
        _discard_metadata_imap(imap)
    except Exception:
        logger.debug("Could not locate the acknowledged draft by Message-ID")
    return None


async def _observe_written_copy(
    client: EmailClient,
    imap: Imap,
    uid: str,
    message_id: str,
    allowed_senders: tuple[str, ...],
) -> bytes | None:
    """Observe identity and live Draft state without accepting payload integrity."""
    client._check_mutation_authority()
    if allowed_senders:
        observed_senders = await client._batch_fetch_senders(imap, [uid])
        if not sender_allowed(observed_senders.get(uid, ""), list(allowed_senders)):
            return None
    response = await imap.uid("fetch", uid, f"(UID FLAGS BODY.PEEK[]<0.{MAX_RAW_EMAIL_BYTES + 1}>)")
    if _imap_status(response) != "OK":
        return None
    observed = client._observe_raw_message(response.lines, uid, allow_zero_origin=True)
    if observed is None:
        return None
    flags, raw = observed
    if not has_draft_flag(flags) or len(raw) > MAX_RAW_EMAIL_BYTES:
        return None
    ids = BytesHeaderParser(policy=default).parsebytes(raw).get_all("Message-ID", [])
    return raw if ids == [message_id] else None


def _matches_qq_delta(payload: bytes, stored: bytes, *, creating: bool) -> bool:
    first_line, _, remainder = stored.partition(b"\r\n")
    if len(first_line) > 998 or _QQ_MID.fullmatch(first_line) is None:
        return False
    headers, separator, _ = payload.partition(b"\r\n\r\n")
    if not separator:
        return False
    previous = list(_QQ_HEADER.finditer(headers))
    if not previous:
        return creating and remainder == payload
    if creating or len(previous) != 1:
        return False
    old = previous[0]
    if old.start() != 0 or len(old[0]) > 998 or _QQ_MID.fullmatch(old[0]) is None:
        return False
    return remainder == b"X-BQ-mid" + payload[len(b"X-QQ-mid") :]


def _matches_payload(
    payload: bytes, stored: bytes, message: Message, *, host: str, direct: bool, creating: bool = False
) -> bool:
    if stored == payload:
        return True
    if not direct:
        return False
    if (
        message.get_content_maintype() == "multipart"
        and len(stored) == len(payload) + 4
        and stored.startswith(payload)
        and stored.endswith(b"\r\n\r\n")
    ):
        # Validate the submitted MIME, not the location of the final CRLF.
        # Prior writes may already have left a multipart epilogue.
        try:
            parsed = parse_document(payload)
        except ValueError:
            return False
        boundary = parsed.get_param("boundary")
        return (
            parsed.is_multipart()
            and len(parsed.get_all("Content-Type", [])) == 1
            and isinstance(boundary, str)
            and _MIME_BOUNDARY.fullmatch(boundary) is not None
        )
    return host.casefold() == "imap.qq.com" and _matches_qq_delta(payload, stored, creating=creating)


async def _verify_written_copy(
    client: EmailClient,
    imap: Imap,
    mailbox: str,
    validity: int,
    uid: str,
    message: Message,
    payload: bytes,
    allowed_senders: tuple[str, ...],
    *,
    direct: bool,
    replaced: bool = False,
    creating: bool = False,
) -> DraftWriteEvidence:
    """An acknowledged write keeps its status even when observation fails."""
    try:
        raw = await _observe_written_copy(client, imap, uid, str(message["Message-ID"]), allowed_senders)
        if raw is None:
            return DraftWriteEvidence(
                "succeeded", uid if direct and (replaced or creating) else None, replaced=replaced
            )
        intact = replaced or _matches_payload(
            payload, raw, message, host=client.email_server.host, direct=direct, creating=creating
        )
        if not intact:
            return DraftWriteEvidence(
                "succeeded", uid if creating else None, candidate_email_id=uid if direct and not creating else None
            )
        observation = observe_revision(client.account_fingerprint, mailbox, validity, uid, [r"\Draft"], raw)
        return DraftWriteEvidence(
            "succeeded",
            uid,
            observation.token() if observation else None,
            replaced=replaced,
            cleanup_verified=not (creating or replaced),
        )
    except (TimeoutError, aioimaplib.CommandTimeout, asyncio.CancelledError):
        _discard_metadata_imap(imap)
    except Exception:
        logger.debug("Could not verify the acknowledged draft")
    return DraftWriteEvidence("succeeded", uid if direct and (replaced or creating) else None, replaced=replaced)


async def verify_created_draft(
    client: EmailClient,
    imap: Imap,
    mailbox: str,
    validity: int | None,
    result: object,
    message: Message,
    payload: bytes,
    allowed_senders: tuple[str, ...],
) -> DraftWriteEvidence:
    mapping, _ = draft_append_mapping(result)
    if mapping is None or (validity is not None and mapping[0] != validity):
        return DraftWriteEvidence("succeeded")
    if validity is None:
        return DraftWriteEvidence("succeeded", mapping[1])
    return await _verify_written_copy(
        client, imap, mailbox, validity, mapping[1], message, payload, allowed_senders, direct=True, creating=True
    )


async def write_revision(
    client: EmailClient, mailbox: str, old_uid: str, expected: str, message: Message, allowed_senders: tuple[str, ...]
) -> DraftWriteEvidence:
    async with _connection(client) as imap:
        mode = await _prepare_imap_append(imap, message)
        capabilities = _imap_capabilities(imap)
        replace_supported = "REPLACE" in capabilities
        if not replace_supported and "UIDPLUS" not in capabilities:
            raise ValueError("capability_unavailable: updating a draft requires IMAP REPLACE or UIDPLUS")
        quoted = _quote_mailbox(mailbox, utf8=mode.session_utf8_enabled)
        validity = await _select(imap, mailbox, utf8=mode.session_utf8_enabled)
        await _verify(client, imap, mailbox, validity, old_uid, expected, allowed_senders)
        payload = _serialize_message_for_imap_append(message, utf8=mode.message_requires_utf8)
        if len(payload) > MAX_RAW_EMAIL_BYTES:
            raise ValueError(f"limit_exceeded: revised draft exceeds {MAX_RAW_EMAIL_BYTES} raw bytes")
        client._check_mutation_authority()
        try:
            if replace_supported:
                result = await _replace(imap, old_uid, quoted, payload, utf8=mode.message_requires_utf8)
            else:
                result = await _append_message(
                    imap, message, mailbox=quoted, flags=r"(\Draft)", mode=mode, payload=payload
                )
        except (Exception, asyncio.CancelledError):
            return DraftWriteEvidence("unknown")
        status = _imap_effect_status(result)
        if status == "failed":
            raise ValueError("draft_update_failed: provider rejected the draft write")
        if status == "unknown":
            return DraftWriteEvidence("unknown")
        mapping, mapping_present = draft_append_mapping(result, allow_untagged=replace_supported)
        direct = mapping is not None and mapping[0] == validity
        uid = mapping[1] if direct and mapping is not None else None
        if not mapping_present:
            uid = await _find_exact_match_candidate(imap, str(message["Message-ID"]))
        if uid is None or uid == old_uid:
            return DraftWriteEvidence("succeeded", replaced=replace_supported)
        return await _verify_written_copy(
            client,
            imap,
            mailbox,
            validity,
            uid,
            message,
            payload,
            allowed_senders,
            direct=direct,
            replaced=replace_supported,
        )


async def clean_original(
    client: EmailClient, mailbox: str, uid: str, expected: str, allowed_senders: tuple[str, ...]
) -> Literal["deleted", "skipped_conflict", "failed", "unknown"]:
    async with _connection(client) as imap:
        capabilities = await _refresh_imap_capabilities(imap)
        if "UIDPLUS" not in capabilities:
            return "failed"
        utf8 = "UTF8=ONLY" in capabilities
        if utf8:
            await _enable_imap_utf8_accept(imap, capabilities)
        try:
            validity = await _select(imap, mailbox, utf8=utf8)
            await _verify(client, imap, mailbox, validity, uid, expected, allowed_senders)
        except DraftConflictError:
            return "skipped_conflict"
        client._check_mutation_authority()
        try:
            result = await imap.uid("store", uid, "+FLAGS.SILENT", r"(\Deleted)")
            status = _imap_effect_status(result)
            if status != "succeeded":
                return status
            client._check_mutation_authority()
            await _uid_expunge(imap, [uid], "UID EXPUNGE")
            response = await imap.uid("fetch", uid, "(UID)")
            if _imap_status(response) != "OK":
                return "unknown"
            error = "invalid draft cleanup FETCH observation"
            for _, attributes in _metadata_fetch_rows(response.lines, error, legacy_inventory=True):
                if _metadata_fetch_uid(attributes, error) == uid:
                    return "skipped_conflict"
        except (Exception, asyncio.CancelledError):
            return "unknown"
        return "deleted"
