"""One-message IMAP effects for revision-bound draft operations."""

from __future__ import annotations

import asyncio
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
    MAX_RAW_EMAIL_BYTES,
    EmailClient,
    MetadataProviderObservationError,
    _append_message,
    _append_uid,
    _best_effort_imap_logout,
    _discard_imap_after_sync_failure,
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
from mcp_email_server.emails.mime_document import DraftWriteEvidence
from mcp_email_server.emails.revision import (
    DraftConflictError,
    has_draft_flag,
    observe_revision,
    require_revision,
    selected_uidvalidity,
)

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


async def _verify_append(
    imap: Imap, validity: int, mapping: tuple[int, str] | None, message: Message
) -> tuple[str, bytes] | None:
    """Require one exact Message-Id and a live Draft flag before any cleanup."""
    message_id = str(message["Message-ID"])
    if mapping is not None:
        if mapping[0] != validity:
            return None
        uid = mapping[1]
    else:
        response = await imap.uid_search("HEADER", "Message-ID", _quote_imap_search_text(message_id), charset=None)
        if _imap_status(response) != "OK" or not response.lines:
            return None
        uids = response.lines[0].split()
        if len(uids) != 1 or not uids[0].isdigit():
            return None
        uid = uids[0].decode("ascii")
    response = await imap.uid("fetch", uid, "(UID FLAGS BODY.PEEK[])")
    if _imap_status(response) != "OK":
        return None
    observed = EmailClient._observe_raw_message(response.lines, uid)
    if observed is None:
        return None
    flags, raw = observed
    if not has_draft_flag(flags) or len(raw) > MAX_RAW_EMAIL_BYTES:
        return None
    ids = BytesHeaderParser(policy=default).parsebytes(raw).get_all("Message-ID", [])
    return (uid, raw) if ids == [message_id] else None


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
        mapping = _append_uid(result)
        try:
            verified = await _verify_append(imap, validity, mapping, message)
        except (Exception, asyncio.CancelledError):
            verified = None
        if verified is None or (not replace_supported and verified[1] != payload):
            uid = mapping[1] if replace_supported and mapping is not None and mapping[0] == validity else None
            return DraftWriteEvidence("succeeded", uid, replaced=replace_supported)
        uid, stored = verified
        observation = observe_revision(client.account_fingerprint, mailbox, validity, uid, [r"\Draft"], stored)
        return DraftWriteEvidence("succeeded", uid, observation.token() if observation else None, replace_supported)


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
