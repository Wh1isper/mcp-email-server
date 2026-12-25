from __future__ import annotations

import asyncio
from email.policy import SMTP, SMTPUTF8
from unittest.mock import AsyncMock, MagicMock

import pytest
from aioimaplib import Response

from mcp_email_server.emails import draft_imap
from mcp_email_server.emails.classic import EmailClient
from mcp_email_server.emails.mime_document import DraftWriteEvidence
from mcp_email_server.emails.revision import DraftConflictError, observe_revision

_VALIDITY = 23
_OLD_UID = "17"
_NEW_UID = "18"
_OLD_RAW = b"From: owner@example.test\r\nMessage-ID: <old@example.test>\r\n\r\nold\r\n"
_DRAFT_FLAG = r"\Draft"


def _fetch(uid: str, raw: bytes, *, flags: str = _DRAFT_FLAG) -> Response:
    return Response("OK", [f"1 FETCH (UID {uid} FLAGS ({flags}) BODY[] {{{len(raw)}}}".encode(), bytearray(raw), b")"])


def _revision(client: EmailClient, mailbox: str, uid: str = _OLD_UID, raw: bytes = _OLD_RAW) -> str:
    observation = observe_revision(client.account_fingerprint, mailbox, _VALIDITY, uid, [_DRAFT_FLAG], raw)
    assert observation is not None
    return observation.token()


@pytest.fixture
def draft_session(email_settings, monkeypatch):
    client = EmailClient(email_settings.incoming, account_name="work")
    client.mutation_guard = MagicMock()
    imap = AsyncMock()
    imap.timeout = 1
    imap.protocol = MagicMock()
    imap.protocol.capabilities = {"IMAP4REV1", "UIDPLUS"}
    imap.protocol.capability = AsyncMock()
    imap.protocol.transport = MagicMock(spec=asyncio.WriteTransport)
    imap.protocol.new_tag.return_value = "A1"
    imap.protocol.execute = AsyncMock(return_value=Response("OK", [b"[APPENDUID 23 18]"]))
    imap.select.return_value = Response("OK", [b"[UIDVALIDITY 23] UIDs valid"])
    imap.enable.return_value = Response("OK", [b"ENABLED UTF8=ACCEPT"])
    imap.login.return_value = Response("OK", [])
    imap.append.return_value = Response("OK", [b"[APPENDUID 23 18]"])
    imap.uid.return_value = _fetch(_OLD_UID, _OLD_RAW)
    monkeypatch.setattr(client, "_connect_imap", AsyncMock(return_value=imap))
    monkeypatch.setattr(client, "_batch_fetch_senders", AsyncMock(return_value={_OLD_UID: "owner@example.test"}))
    return client, imap


@pytest.mark.asyncio
@pytest.mark.parametrize("utf8_only", [False, True])
async def test_read_draft_verifies_content_after_policy_and_select(draft_session, utf8_only):
    client, imap = draft_session
    mailbox = "Drafts"
    if utf8_only:
        imap.protocol.capabilities |= {"ENABLE", "UTF8=ONLY"}
        mailbox = "草稿"

    result = await draft_imap.read_draft(client, mailbox, _OLD_UID, _revision(client, mailbox), ("owner@example.test",))

    assert result == _OLD_RAW
    assert imap.enable.await_count == int(utf8_only)
    imap.select.assert_awaited_once_with(f'"{mailbox}"')
    client._batch_fetch_senders.assert_awaited_once_with(imap, [_OLD_UID])
    imap.uid.assert_awaited_once_with("fetch", _OLD_UID, "(UID FLAGS BODY.PEEK[])")
    imap.logout.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", ["sender", "select", "no_epoch", "fetch", "missing", "malformed", "flags", "revision", "size"]
)
async def test_read_draft_refuses_unverified_content(draft_session, monkeypatch, failure):
    client, imap = draft_session
    expected = _revision(client, "Drafts")
    if failure == "sender":
        client._batch_fetch_senders.return_value = {}
    elif failure == "select":
        imap.select.return_value = Response("NO", [])
    elif failure == "no_epoch":
        imap.select.return_value = Response("OK", [])
    elif failure == "fetch":
        imap.uid.return_value = Response("NO", [])
    elif failure == "missing":
        imap.uid.return_value = Response("OK", [])
    elif failure == "malformed":
        imap.uid.return_value = Response("OK", [b"1 FETCH (UID unexpected)"])
    elif failure == "flags":
        imap.uid.return_value = _fetch(_OLD_UID, _OLD_RAW, flags=r"\Draft \Deleted")
    elif failure == "revision":
        imap.uid.return_value = _fetch(_OLD_UID, _OLD_RAW + b"changed\r\n")
    else:
        monkeypatch.setattr(draft_imap, "MAX_RAW_EMAIL_BYTES", len(_OLD_RAW) - 1)

    error = ValueError if failure == "size" else DraftConflictError
    with pytest.raises(error, match="limit_exceeded" if failure == "size" else "conflict"):
        await draft_imap.read_draft(client, "Drafts", _OLD_UID, expected, ("owner@example.test",))

    if failure in {"sender", "select", "no_epoch"}:
        imap.uid.assert_not_awaited()
    imap.logout.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "utf8"), [("replace", None), ("replace", "UTF8=ONLY"), ("append", None), ("append", "UTF8=ACCEPT")]
)
async def test_write_revision_uses_one_provider_effect_and_returns_verified_revision(draft_session, method, utf8):
    client, imap = draft_session
    if method == "replace":
        imap.protocol.capabilities.add("REPLACE")
    if utf8:
        imap.protocol.capabilities |= {"ENABLE", utf8}
    mailbox = "草稿" if utf8 == "UTF8=ONLY" else "Drafts"
    message = client.compose_message(["用户@example.test" if utf8 else "owner@example.test"], "Revised", "body")
    wire = message.as_bytes(policy=SMTPUTF8 if utf8 else SMTP)
    imap.uid.side_effect = [_fetch(_OLD_UID, _OLD_RAW), _fetch(_NEW_UID, wire)]

    result = await draft_imap.write_revision(client, mailbox, _OLD_UID, _revision(client, mailbox), message, ())

    assert result == DraftWriteEvidence(
        "succeeded", _NEW_UID, _revision(client, mailbox, _NEW_UID, wire), method == "replace"
    )
    client.mutation_guard.assert_called_once()
    imap.uid_search.assert_not_awaited()
    if method == "append" and not utf8:
        imap.append.assert_awaited_once_with(wire, mailbox='"Drafts"', flags=r"(\Draft)")
        imap.protocol.execute.assert_not_awaited()
    else:
        imap.protocol.execute.assert_awaited_once()
        command = imap.protocol.execute.await_args.args[0]
        assert command.name == method.upper()
        imap.append.assert_not_awaited()
    if utf8:
        calls = [call[0] for call in imap.mock_calls]
        assert calls.index("enable") < calls.index("select")
    imap.logout.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "observation",
    [
        "search",
        "search-no",
        "search-empty",
        "search-many",
        "search-invalid",
        "wrong-epoch",
        "fetch-no",
        "fetch-empty",
        "not-draft",
        "different-id",
        "different-bytes",
        "fetch-timeout",
        "replace-mapped-unverified",
    ],
)
async def test_write_revision_only_exposes_cleanup_uid_on_verified_append(draft_session, observation):
    client, imap = draft_session
    message = client.compose_message(["owner@example.test"], "Revised", "body")
    wire = message.as_bytes(policy=SMTP)
    search = {
        "search": Response("OK", [b"18"]),
        "search-no": Response("NO", []),
        "search-empty": Response("OK", []),
        "search-many": Response("OK", [b"18 19"]),
        "search-invalid": Response("OK", [b"junk"]),
    }
    if observation in search:
        imap.append.return_value = Response("OK", [b"APPEND done"])
        imap.uid_search.return_value = search[observation]
    elif observation == "wrong-epoch":
        imap.append.return_value = Response("OK", [b"[APPENDUID 24 18]"])
    elif observation == "replace-mapped-unverified":
        imap.protocol.capabilities.add("REPLACE")
    stored = {
        "fetch-no": Response("NO", []),
        "fetch-empty": Response("OK", []),
        "replace-mapped-unverified": Response("OK", []),
        "not-draft": _fetch(_NEW_UID, wire, flags=r"\Seen"),
        "different-id": _fetch(
            _NEW_UID, wire.replace(str(message["Message-ID"]).encode(), b"<different@example.test>")
        ),
        "different-bytes": _fetch(_NEW_UID, wire + b"provider changed bytes\r\n"),
        "fetch-timeout": TimeoutError(),
    }
    imap.uid.side_effect = [_fetch(_OLD_UID, _OLD_RAW), stored.get(observation, _fetch(_NEW_UID, wire))]

    evidence = await draft_imap.write_revision(client, "Drafts", _OLD_UID, _revision(client, "Drafts"), message, ())

    if observation == "search":
        assert evidence == DraftWriteEvidence("succeeded", _NEW_UID, _revision(client, "Drafts", _NEW_UID, wire))
    elif observation == "replace-mapped-unverified":
        assert evidence == DraftWriteEvidence("succeeded", _NEW_UID, replaced=True)
    else:
        assert evidence == DraftWriteEvidence("succeeded")
    if observation in search:
        imap.uid_search.assert_awaited_once_with("HEADER", "Message-ID", f'"{message["Message-ID"]}"', charset=None)
    else:
        imap.uid_search.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["rejected", "disconnected", "timeout", "replace-timeout", "too-large"])
async def test_write_revision_distinguishes_rejection_from_ambiguous_effect(draft_session, monkeypatch, failure):
    client, imap = draft_session
    message = client.compose_message(["owner@example.test"], "Revised", "body")
    if failure in {"rejected", "disconnected"}:
        imap.append.return_value = Response("NO" if failure == "rejected" else "BYE", [b"opaque provider response"])
    elif failure == "timeout":
        imap.append.side_effect = TimeoutError()
    elif failure == "replace-timeout":
        imap.protocol.capabilities.add("REPLACE")
        imap.protocol.execute.side_effect = TimeoutError()
        monkeypatch.setattr(draft_imap, "_discard_imap_after_sync_failure", MagicMock())
    else:
        monkeypatch.setattr(draft_imap, "MAX_RAW_EMAIL_BYTES", len(_OLD_RAW))

    pending = draft_imap.write_revision(client, "Drafts", _OLD_UID, _revision(client, "Drafts"), message, ())
    if failure in {"rejected", "too-large"}:
        with pytest.raises(
            ValueError, match="draft_update_failed" if failure == "rejected" else "revised draft exceeds"
        ):
            await pending
    else:
        assert await pending == DraftWriteEvidence("unknown")

    assert imap.append.await_count == int(failure not in {"replace-timeout", "too-large"})
    assert imap.protocol.execute.await_count == int(failure == "replace-timeout")
    imap.uid.assert_awaited_once_with("fetch", _OLD_UID, "(UID FLAGS BODY.PEEK[])")
    imap.uid_search.assert_not_awaited()
    if failure == "replace-timeout":
        draft_imap._discard_imap_after_sync_failure.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "status", "command_count"),
    [
        ("removed", "deleted", 4),
        ("utf8", "deleted", 4),
        ("conflict", "skipped_conflict", 1),
        ("still-present", "skipped_conflict", 4),
        ("no-uidplus", "failed", 0),
        ("store-rejected", "failed", 2),
        ("store-disconnected", "unknown", 2),
        ("expunge-timeout", "unknown", 3),
        ("post-fetch-failed", "unknown", 4),
    ],
)
async def test_clean_original_never_expunge_without_fresh_verification(draft_session, scenario, status, command_count):
    client, imap = draft_session
    mailbox = "Drafts"
    if scenario == "utf8":
        mailbox = "草稿"
        imap.protocol.capabilities |= {"ENABLE", "UTF8=ONLY"}
    elif scenario == "no-uidplus":
        imap.protocol.capabilities.remove("UIDPLUS")
    ok = Response("OK", [])
    reply = {
        "conflict": (0, _fetch(_OLD_UID, _OLD_RAW + b"changed\r\n")),
        "store-rejected": (1, Response("NO", [])),
        "store-disconnected": (1, Response("BYE", [])),
        "expunge-timeout": (2, TimeoutError()),
        "post-fetch-failed": (3, Response("NO", [])),
        "still-present": (3, Response("OK", [b"1 FETCH (UID 17)"])),
    }
    responses = [_fetch(_OLD_UID, _OLD_RAW), ok, ok, ok]
    if scenario in reply:
        index, response = reply[scenario]
        responses[index] = response
    imap.uid.side_effect = responses

    assert await draft_imap.clean_original(client, mailbox, _OLD_UID, _revision(client, mailbox), ()) == status

    commands = [entry.args for entry in imap.uid.await_args_list]
    assert (
        commands
        == [
            ("fetch", _OLD_UID, "(UID FLAGS BODY.PEEK[])"),
            ("store", _OLD_UID, "+FLAGS.SILENT", r"(\Deleted)"),
            ("expunge", _OLD_UID),
            ("fetch", _OLD_UID, "(UID)"),
        ][:command_count]
    )
    imap.logout.assert_awaited_once()
