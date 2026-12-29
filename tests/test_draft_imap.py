from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.message import EmailMessage
from email.policy import SMTP, SMTPUTF8
from unittest.mock import AsyncMock, MagicMock

import pytest
from aioimaplib import Response

from mcp_email_server.emails import draft_imap
from mcp_email_server.emails.classic import EmailClient
from mcp_email_server.emails.mime_document import DraftEdits, DraftWriteEvidence, revise_draft
from mcp_email_server.emails.revision import DraftConflictError, observe_revision

_VALIDITY = 23
_OLD_UID = "17"
_NEW_UID = "18"
_OLD_RAW = b"From: owner@example.test\r\nMessage-ID: <old@example.test>\r\n\r\nold\r\n"
_DRAFT_FLAG = r"\Draft"


def _fetch(uid: str, raw: bytes, *, flags: str = _DRAFT_FLAG, section: str = "BODY[]") -> Response:
    return Response(
        "OK", [f"1 FETCH (UID {uid} FLAGS ({flags}) {section} {{{len(raw)}}}".encode(), bytearray(raw), b")"]
    )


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
        "succeeded",
        _NEW_UID,
        _revision(client, mailbox, _NEW_UID, wire),
        replaced=method == "replace",
        cleanup_verified=method == "append",
    )
    assert client.mutation_guard.call_count == 2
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
        "search-new-bytes",
        "old-uid",
        "malformed-mapping",
        "conflicting-mapping",
        "duplicate-mapping",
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
async def test_write_revision_only_exposes_cleanup_uid_on_verified_append(draft_session, observation):  # noqa: C901
    client, imap = draft_session
    message = client.compose_message(["owner@example.test"], "Revised", "body")
    wire = message.as_bytes(policy=SMTP)
    search = {
        "search": Response("OK", [b"18"]),
        "search-no": Response("NO", []),
        "search-empty": Response("OK", []),
        "search-many": Response("OK", [b"18 19"]),
        "search-invalid": Response("OK", [b"junk"]),
        "search-new-bytes": Response("OK", [b"18"]),
    }
    if observation in search:
        imap.append.return_value = Response("OK", [b"APPEND done"])
        imap.uid_search.return_value = search[observation]
    elif observation == "wrong-epoch":
        imap.append.return_value = Response("OK", [b"[APPENDUID 24 18]"])
    elif observation == "replace-mapped-unverified":
        imap.protocol.capabilities.add("REPLACE")
    elif observation == "old-uid":
        imap.append.return_value = Response("OK", [b"[APPENDUID 23 17]"])
    elif observation == "malformed-mapping":
        imap.append.return_value = Response("OK", [b"[APPENDUID 23 18:19]"])
    elif observation == "conflicting-mapping":
        imap.append.return_value = Response("OK", [b"OK [APPENDUID 23 18]", b"[APPENDUID 23 19]"])
    elif observation == "duplicate-mapping":
        imap.append.return_value = Response("OK", [b"[APPENDUID 23 18]", b"[APPENDUID 23 18]"])
    stored = {
        "fetch-no": Response("NO", []),
        "fetch-empty": Response("OK", []),
        "replace-mapped-unverified": Response("OK", []),
        "not-draft": _fetch(_NEW_UID, wire, flags=r"\Seen"),
        "different-id": _fetch(
            _NEW_UID, wire.replace(str(message["Message-ID"]).encode(), b"<different@example.test>")
        ),
        "different-bytes": _fetch(_NEW_UID, wire + b"provider changed bytes\r\n"),
        "search-new-bytes": _fetch(_NEW_UID, wire + b"provider changed bytes\r\n"),
        "fetch-timeout": TimeoutError(),
    }
    imap.uid.side_effect = [_fetch(_OLD_UID, _OLD_RAW), stored.get(observation, _fetch(_NEW_UID, wire))]

    evidence = await draft_imap.write_revision(client, "Drafts", _OLD_UID, _revision(client, "Drafts"), message, ())

    if observation == "search":
        assert evidence == DraftWriteEvidence(
            "succeeded", _NEW_UID, _revision(client, "Drafts", _NEW_UID, wire), cleanup_verified=True
        )
    elif observation == "different-bytes":
        assert evidence == DraftWriteEvidence("succeeded", candidate_email_id=_NEW_UID)
    elif observation == "replace-mapped-unverified":
        assert evidence == DraftWriteEvidence("succeeded", _NEW_UID, replaced=True)
    else:
        assert evidence == DraftWriteEvidence("succeeded")
    if observation in search:
        imap.uid_search.assert_awaited_once_with("HEADER", "Message-ID", f'"{message["Message-ID"]}"', charset=None)
    else:
        imap.uid_search.assert_not_awaited()
    if observation in {"wrong-epoch", "old-uid", "malformed-mapping", "conflicting-mapping", "duplicate-mapping"}:
        assert imap.uid.await_count == 1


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


def _synthetic_multipart(*, qq_mid: str | None = None) -> EmailMessage:
    msg = EmailMessage(policy=SMTP)
    if qq_mid is not None:
        msg["X-QQ-mid"] = qq_mid
    msg["From"] = "owner@example.test"
    msg["To"] = "recipient@example.test"
    msg["Subject"] = "Revised"
    msg["Message-ID"] = "<test-edit@example.test>"
    msg["X-Custom"] = "do not change"
    msg.set_content("plain text")
    msg.add_alternative("<p>rich text</p>", subtype="html")
    msg.add_attachment(b"png", maintype="image", subtype="png", filename="test.png")
    return msg


@pytest.mark.asyncio
@pytest.mark.parametrize("rewrite", ["trailing-crlfs", "qq"])
async def test_created_and_revised_drafts_remain_editable_over_repeated_provider_rewrites(
    draft_session, monkeypatch, rewrite
):
    client, imap = draft_session
    if rewrite == "qq":
        client.email_server = client.email_server.model_copy(update={"host": "imap.qq.com"})
    monkeypatch.setattr(client, "_connect_imap_server", AsyncMock(return_value=imap))
    mailbox = "Drafts"
    messages: dict[str, bytes] = {}
    deleted: set[str] = set()
    next_uid = 17

    async def append(payload, **_kwargs):
        nonlocal next_uid
        uid = str(next_uid)
        next_uid += 1
        if rewrite == "trailing-crlfs":
            messages[uid] = payload + b"\r\n\r\n"
        else:
            messages[uid] = f"X-QQ-mid: webmail-{uid}\r\n".encode() + payload.replace(b"X-QQ-mid:", b"X-BQ-mid:", 1)
        assert messages[uid] != payload
        return Response("OK", [f"[APPENDUID {_VALIDITY} {uid}] stored".encode()])

    async def uid_call(action, uid, *args):
        if action == "store":
            assert args == ("+FLAGS.SILENT", r"(\Deleted)")
            deleted.add(uid)
        elif action == "expunge":
            assert uid in deleted
            del messages[uid]
        elif uid in messages:
            partial = args[0] == f"(UID FLAGS BODY.PEEK[]<0.{draft_imap.MAX_RAW_EMAIL_BYTES + 1}>)"
            return _fetch(uid, messages[uid], section="BODY[]<0>" if partial else "BODY[]")
        return Response("OK", [])

    imap.append.side_effect = append
    imap.uid.side_effect = uid_call
    result = await client.append_to_mailbox_with_outcome(
        _synthetic_multipart(), client.email_server, mailbox, flags=r"(\Draft)", draft_allowed_senders=()
    )
    assert result.status == "succeeded" and not result.reconciliation_needed
    assert result.uid == "17" and result.revision == _revision(client, mailbox, "17", messages["17"])
    current, revision = result.uid, result.revision
    for index in range(5):
        revised = revise_draft(
            messages[current], DraftEdits(subject=f"Edit {index}"), now=datetime.now(UTC), message_id=f"edit-{index}"
        )
        assert revision is not None
        evidence = await draft_imap.write_revision(client, mailbox, current, revision, revised.message, ())
        assert evidence.status == "succeeded" and evidence.cleanup_verified
        uid = evidence.email_id
        assert uid is not None and uid != current and evidence.candidate_email_id is None
        assert evidence.revision == _revision(client, mailbox, uid, messages[uid])
        assert set(messages) == {current, uid}
        assert await draft_imap.clean_original(client, mailbox, current, revision, ()) == "deleted"
        assert set(messages) == {uid}
        current, revision = uid, evidence.revision
        if rewrite == "qq":
            assert messages[uid].count(b"\r\nX-BQ-mid:") == index + 1
        else:
            assert messages[uid].endswith(b"\r\n" * (2 * (index + 2)))
    assert deleted == {"17", "18", "19", "20", "21"}
    assert imap.append.await_count == 6
    imap.uid_search.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "candidate"),
    [
        ("plain-body", True),
        ("html-body", True),
        ("attachment", True),
        ("recipient", True),
        ("duplicate-id", False),
        ("qq-foreign-host", True),
        ("qq-folded-old", True),
        ("qq-folded-new", True),
        ("qq-duplicate", True),
        ("qq-custom-header", True),
        ("qq-stacked", True),
        ("qq-unexpected-insertion", True),
        ("qq-nonleading-old", True),
        ("singlepart-crlfs", True),
        ("sender-blocked", False),
        ("sender-policy-changed", False),
    ],
)
async def test_unverified_rewrites_cannot_authorize_cleanup(draft_session, scenario, candidate):  # noqa: C901
    client, imap = draft_session
    msg = _synthetic_multipart()
    if scenario.startswith("qq-"):
        client.email_server = client.email_server.model_copy(
            update={"host": "imap.qq.com.example.test" if scenario == "qq-foreign-host" else "imap.qq.com"}
        )
        if scenario == "qq-nonleading-old":
            msg["X-QQ-mid"] = "old"
        elif scenario != "qq-unexpected-insertion":
            msg = _synthetic_multipart(qq_mid="long " * 32 + "value" if scenario == "qq-folded-old" else "old")
        if scenario == "qq-duplicate":
            msg["X-QQ-mid"] = "second"
    elif scenario == "singlepart-crlfs":
        msg = client.compose_message([], "Plain", "body")
    if scenario == "sender-blocked":
        client._batch_fetch_senders.side_effect = [{_OLD_UID: "owner@example.test"}, {}]
    if scenario == "sender-policy-changed":
        client.mutation_guard.side_effect = [None, PermissionError("changed sender policy")]
    wire = msg.as_bytes(policy=SMTP)
    if scenario.startswith("qq-"):
        changed = b"X-QQ-mid: new\r\n" + wire.replace(b"X-QQ-mid:", b"X-BQ-mid:", 1)
        if scenario == "qq-custom-header":
            changed = changed.replace(b"X-Custom: do not change", b"X-Custom: changed")
        elif scenario == "qq-stacked":
            changed += b"\r\n\r\n"
        elif scenario == "qq-folded-new":
            changed = changed.replace(b"X-QQ-mid: new\r\n", b"X-QQ-mid: new\r\n more\r\n", 1)
    else:
        changed = {
            "plain-body": wire.replace(b"plain text", b"plain lost"),
            "html-body": wire.replace(b"rich text", b"rich lost"),
            "attachment": wire.replace(b"cG5n", b"cG4n"),
            "recipient": wire.replace(b"recipient@example.test", b"different@example.test"),
            "duplicate-id": b"Message-ID: <test-edit@example.test>\r\n" + wire,
            "singlepart-crlfs": wire + b"\r\n\r\n",
        }.get(scenario, wire)
    imap.uid.side_effect = [_fetch(_OLD_UID, _OLD_RAW), _fetch(_NEW_UID, changed)]
    evidence = await draft_imap.write_revision(
        client,
        "Drafts",
        _OLD_UID,
        _revision(client, "Drafts"),
        msg,
        ("owner@example.test",) if scenario == "sender-blocked" else (),
    )
    assert evidence == DraftWriteEvidence("succeeded", candidate_email_id=_NEW_UID if candidate else None)
    assert imap.uid.await_count == (1 if scenario.startswith("sender-") else 2)
    imap.append.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verification", ["timeout", "task-cancel", "uidvalidity-missing", "uidvalidity-conflict", "blocked", "raw-limit"]
)
async def test_save_draft_does_not_replay_acknowledged_write_when_read_back_is_unavailable(
    draft_session, monkeypatch, verification
):
    client, imap = draft_session
    monkeypatch.setattr(client, "_connect_imap_server", AsyncMock(return_value=imap))
    msg = _synthetic_multipart()
    wire = msg.as_bytes(policy=SMTP)
    imap.uid.return_value = _fetch(_NEW_UID, wire)
    if verification == "timeout":
        imap.uid.side_effect = TimeoutError()
    elif verification == "task-cancel":

        async def canceled(*_args):
            asyncio.get_running_loop().call_soon(asyncio.current_task().cancel)
            await asyncio.sleep(0)

        imap.uid.side_effect = canceled
    elif verification == "uidvalidity-missing":
        imap.select.return_value = Response("OK", [])
    elif verification == "uidvalidity-conflict":
        imap.select.return_value = Response("OK", [b"[UIDVALIDITY 24] UIDs valid"])
    elif verification == "raw-limit":
        monkeypatch.setattr(draft_imap, "MAX_RAW_EMAIL_BYTES", len(wire) - 1)
    result = await client.append_to_mailbox_with_outcome(
        msg,
        client.email_server,
        "Drafts",
        flags=r"(\Draft)",
        draft_allowed_senders=("owner@example.test",) if verification == "blocked" else (),
    )
    assert result.status == "succeeded" and result.reconciliation_needed and result.revision is None
    assert result.uid == (None if verification == "uidvalidity-conflict" else _NEW_UID)
    assert imap.uid.await_count == int(verification in {"timeout", "task-cancel", "raw-limit"})
    imap.append.assert_awaited_once()
    imap.uid_search.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["compact", "duplicate-partial", "different-origin", "full-and-partial"])
async def test_write_readback_requires_single_complete_zero_origin_literal(draft_session, shape):
    client, imap = draft_session
    message = client.compose_message([], "Revised", "body")
    stored = message.as_bytes(policy=SMTP)
    size = len(stored)
    first = f"1 FETCH (UID {_NEW_UID} FLAGS (\\Draft) BODY[]<0>".encode()
    incoming = {
        "compact": [first + f"{{{size}}}".encode(), bytearray(stored), b")"],
        "duplicate-partial": [
            first + f" {{{size}}}".encode(),
            bytearray(b"x" * size),
            f" BODY[]<0> {{{size}}}".encode(),
            bytearray(stored),
            b")",
        ],
        "different-origin": [first[:-2] + f"1> {{{size}}}".encode(), bytearray(stored), b")"],
        "full-and-partial": [
            first + f" {{{size}}}".encode(),
            bytearray(stored),
            f" BODY[] {{{size}}}".encode(),
            bytearray(stored),
            b")",
        ],
    }[shape]
    imap.uid.side_effect = [_fetch(_OLD_UID, _OLD_RAW), Response("OK", incoming)]
    evidence = await draft_imap.write_revision(client, "Drafts", _OLD_UID, _revision(client, "Drafts"), message, ())
    if shape == "compact":
        assert evidence == DraftWriteEvidence(
            "succeeded", _NEW_UID, _revision(client, "Drafts", _NEW_UID, stored), cleanup_verified=True
        )
    else:
        assert evidence == DraftWriteEvidence("succeeded")


@pytest.mark.parametrize("prefix", [b"OK ", b"* OK "])
def test_untagged_appenduid_does_not_prove_append_placement(prefix):
    response = Response("OK", [prefix + b"[APPENDUID 23 18] stored", b"operation done"])
    assert draft_imap.draft_append_mapping(response) == (None, True)
    assert draft_imap.draft_append_mapping(response, allow_untagged=True) == ((23, "18"), True)


@pytest.mark.parametrize("line_length", [998, 999])
def test_qq_rename_requires_a_valid_length_for_the_original_first_header(line_length):
    name = b"X-QQ-mid: "
    payload = name + b"v" * (line_length - len(name)) + b"\r\nFrom: owner@example.test\r\n\r\nbody\r\n"
    stored = b"X-QQ-mid: new\r\n" + payload.replace(b"X-QQ-mid:", b"X-BQ-mid:", 1)
    assert draft_imap._matches_qq_delta(payload, stored, creating=False) is (line_length == 998)


@pytest.mark.parametrize(("boundary", "valid"), [("a" * 70, True), ("a" * 71, False), ("ab*", False), ("ab ", False)])
def test_trailing_crlf_delta_requires_valid_multipart_boundary(boundary, valid):
    msg = _synthetic_multipart()
    msg.set_boundary(boundary)
    submitted = msg.as_bytes()
    assert (
        draft_imap._matches_payload(submitted, submitted + b"\r\n\r\n", msg, host="imap.example.test", direct=True)
        is valid
    )
