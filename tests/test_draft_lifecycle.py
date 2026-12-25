from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from email.message import EmailMessage
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.policy import SMTP
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import aioimaplib
import pytest
from aioimaplib.aioimaplib import SELECTED, IMAP4ClientProtocol, Response

from mcp_email_server.application import limits as limits_module
from mcp_email_server.application.mutations import (
    DraftLifecycleService,
    DraftTarget,
    MutationAccountSnapshot,
    MutationProviderAccess,
    UpdateDraftCommand,
)
from mcp_email_server.emails import draft_imap, mime_document
from mcp_email_server.emails.classic import EmailClient, MetadataProviderObservationError, _append_uid, _ImapAppendMode
from mcp_email_server.emails.mailbox_roles import resolve_mailbox_role
from mcp_email_server.emails.mime_document import (
    DraftEdits,
    compose_body,
    draft_summary,
    parse_document,
    revise_draft,
    submission_bytes,
    submission_message_id,
)
from mcp_email_server.emails.models import MailboxInfo
from mcp_email_server.emails.revision import (
    DraftConflictError,
    account_fingerprint,
    observe_revision,
    require_revision,
    selected_uidvalidity,
)

NOW = datetime(2026, 12, 25, tzinfo=UTC)


def _revise(raw, **edits):
    return revise_draft(raw, DraftEdits(**edits), now=NOW, message_id="test-revision")


def _webmail(topology):
    plain = MIMEText("old plain")
    html = MIMEText('<img src="cid:picture">', "html")
    alt = MIMEMultipart("alternative", _subparts=[plain, html])
    image = MIMEApplication(b"\x00\xffimage", "octet-stream")
    image["Content-ID"] = "<picture>"
    image.add_header("Content-Disposition", "inline", filename="picture.bin")
    related = MIMEMultipart("related", _subparts=[alt, image])
    nested = MIMEMultipart("alternative", _subparts=[plain, MIMEMultipart("related", _subparts=[html, image])])
    pdf = MIMEApplication(b"%PDF-1.4", "pdf")
    pdf.add_header("Content-Disposition", "attachment", filename="original.pdf")
    return {
        "plain": plain,
        "html": html,
        "alt": alt,
        "related": related,
        "nested": nested,
        "mixed": MIMEMultipart("mixed", _subparts=[nested, pdf]),
    }[topology]


def _raw(message, *, policy=SMTP):
    message["From"] = "original@example.test"
    message["To"] = "old@example.test"
    message["Bcc"] = "hidden@example.test"
    message["References"] = "<parent@example.test>"
    message["In-Reply-To"] = "<parent@example.test>"
    message["X-Client"] = "preserve"
    message["Message-ID"] = "<original@example.test>"
    return message.as_bytes(policy=policy)


@pytest.mark.parametrize("topology", ["plain", "html", "alt", "related", "nested", "mixed"])
def test_revision_preserves_webmail_topologies(topology):
    raw = _raw(_webmail(topology))
    edits = {"body": "new plain", "html_body": '<p>new</p><img src="cid:picture">'}
    if topology == "plain":
        del edits["html_body"]
    elif topology == "html":
        del edits["body"]
    revised = _revise(raw, subject="新しい件名", **edits)
    old = parse_document(raw)
    message = parse_document(revised.raw)
    assert [part.get_content_type() for part in message.walk()] == [part.get_content_type() for part in old.walk()]
    assert message["X-Client"] == "preserve"
    assert message["References"] == message["In-Reply-To"] == "<parent@example.test>"
    assert message["Message-ID"] == "<test-revision@example.test>"
    assert str(message["Date"]) == "Fri, 25 Dec 2026 00:00:00 +0000"
    for part in message.walk():
        if part.get_content_type() == "text/plain":
            assert part.get_payload(decode=True) == b"new plain"
        if part.get_content_type() == "text/html":
            assert b"<p>new</p>" in part.get_payload(decode=True)
        if part.get_filename() == "picture.bin":
            assert part["Content-ID"] == "<picture>"
            assert part.get_content_disposition() == "inline"
            assert part.get_payload(decode=True) == b"\x00\xffimage"
        if part.get_filename() == "original.pdf":
            assert part.get_payload(decode=True) == b"%PDF-1.4"


@pytest.mark.parametrize(
    ("topology", "edits", "error"),
    [
        ("alt", {"body": "changed"}, "include_html=true"),
        ("alt", {"html_body": "changed"}, "include_html=true"),
        ("html", {"body": "changed"}, "clear_html=true"),
        ("plain", {"html_body": "changed"}, "pass body"),
        ("related", {"clear_html": True}, "inline media"),
        ("nested", {"clear_html": True}, "inline media"),
        ("plain", {"body": "old plain"}, "effective"),
    ],
)
def test_revision_rejects_desync_and_noops(topology, edits, error):
    with pytest.raises(ValueError, match=error):
        _revise(_raw(_webmail(topology)), **edits)


def test_revision_clear_html_and_replace_attachment_or_recipient():
    raw = _raw(_webmail("alt"))
    assert parse_document(_revise(raw, clear_html=True, body="replacement").raw).get_content_type() == "text/plain"
    replacement = MIMEApplication(b"replacement", "pdf")
    replacement.add_header("Content-Disposition", "attachment", filename="new.pdf")
    revised = _revise(
        _raw(_webmail("mixed")),
        attachments=[replacement],
        remove_attachment_ids=["outer:2"],
        recipients=[],
        bcc=["new-hidden@example.test"],
    )
    assert revised.addresses.to == () and revised.addresses.bcc == ("new-hidden@example.test",)
    filenames = [part.get_filename() for part in parse_document(revised.raw).walk() if part.get_filename()]
    assert filenames == ["picture.bin", "new.pdf"]
    with pytest.raises(ValueError, match="outer attachment ID"):
        _revise(raw, remove_attachment_ids=["outer:2"])


@pytest.mark.parametrize(
    "raw",
    [
        b"Content-Type: multipart/signed; boundary=x\r\n\r\n--x--\r\n",
        b"Content-Type: multipart/encrypted; boundary=x\r\n\r\n--x--\r\n",
        b"Content-Type: application/pkcs7-mime\r\n\r\nopaque",
        b"Content-Type: multipart/mixed; boundary=missing\r\n\r\nno boundary",
    ],
)
def test_protected_or_defective_mime_rejected(raw):
    with pytest.raises(ValueError, match="unsupported_draft"):
        _revise(raw, subject="updated")


def test_body_composition_and_rfc2045_container():
    assert compose_body("", None).get_content_type() == "text/plain"
    assert compose_body(None, "").get_content_type() == "text/html"
    assert compose_body("p", "h").get_content_type() == "multipart/alternative"
    source = EmailMessage()
    source.set_content("café", cte="8bit")
    container = compose_body("p", "h", [source])
    assert container["Content-Transfer-Encoding"] == "8bit"


def test_raw_size_limit(monkeypatch):
    monkeypatch.setattr(mime_document, "MAX_RAW_EMAIL_BYTES", 500)
    with pytest.raises(ValueError, match="limit_exceeded"):
        _revise(_raw(_webmail("plain")), body="X" * 600)


def test_smtp_wire_removes_only_envelope_bcc_and_normalizes_reported_id():
    raw = (
        b"From: original@example.test\r\nBcc: first@example.test,\r\n second@example.test\r\n"
        b"Message-ID: <original@example.test>\r\n\t(comment)\r\nX-Header: keep\r\n\r\nBcc: body text\r\n"
    )
    expected = raw.replace(b"Bcc: first@example.test,\r\n second@example.test\r\n", b"")
    assert submission_bytes(raw) == expected
    assert submission_message_id(parse_document(raw)) == "<original@example.test>"


def test_revision_binds_every_identity_component_and_omits_missing_observations():
    fp = account_fingerprint("work", "MAIL.example.test", 993, "username")
    args = [fp, "Drafts", 11, "3", [r"\Draft"], b"wire"]
    evidence = observe_revision(*args)
    assert evidence is not None
    token = evidence.token()
    require_revision(token, evidence)
    for index, changed in enumerate(["wrong", "Other", 12, "4", [r"\Draft", r"\Deleted"], b"new"]):
        alternate = args.copy()
        alternate[index] = changed
        with pytest.raises(DraftConflictError, match="conflict:"):
            require_revision(token, observe_revision(*alternate))
    for index in (2, 5):
        alternate = args.copy()
        alternate[index] = None
        assert observe_revision(*alternate) is None
    with pytest.raises(DraftConflictError):
        require_revision(token + "A", evidence)
    assert selected_uidvalidity(Response("OK", [b"OK mentioning UIDVALIDITY 17", b"OK [UIDVALIDITY 23] valid"])) == 23
    assert selected_uidvalidity(Response("OK", [b"OK [UIDVALIDITY 23]", b"OK [UIDVALIDITY 24]"])) is None


def test_mailbox_role_is_deterministic_and_fails_on_ambiguity():
    def folder(name, *flags):
        return MailboxInfo(name=name, delimiter="/", flags=flags)

    assert (
        resolve_mailbox_role("junk", [folder("Spam"), folder("Junk", r"\NoSelect"), folder("Bulk", r"\Junk")]) == "Bulk"
    )
    assert resolve_mailbox_role("archive", [folder("Nested/All Mail")]) == "Nested/All Mail"
    with pytest.raises(ValueError, match="ambiguous"):
        resolve_mailbox_role("sent", [folder("Sent"), folder("Sent Items")])
    with pytest.raises(ValueError, match="drafts_mailbox"):
        resolve_mailbox_role("drafts", [folder("Drafts")])


@pytest.mark.asyncio
@pytest.mark.parametrize("utf8", [False, True])
async def test_uid_replace_sends_synchronized_literal_after_continuation(utf8):
    loop = asyncio.get_running_loop()
    protocol = IMAP4ClientProtocol(loop)
    protocol.state = SELECTED
    outgoing = []
    transport = MagicMock(spec=asyncio.WriteTransport)
    transport.write.side_effect = outgoing.append
    protocol.transport = transport
    imap = cast(aioimaplib.IMAP4, MagicMock(protocol=protocol, timeout=1))
    payload = b"test\r\n"
    task = asyncio.create_task(draft_imap._replace(imap, "17", '"Drafts"', payload, utf8=utf8))
    await asyncio.sleep(0)
    tag = outgoing[0].split(b" ")[0]
    marker = b"UTF8 (~{6}" if utf8 else b"{6}"
    assert outgoing == [tag + b' UID REPLACE 17 "Drafts" (\\Draft) ' + marker + b"\r\n"]
    protocol.data_received(b"+ Ready for literal\r\n")
    assert b"".join(outgoing[1:]) == payload + (b")\r\n" if utf8 else b"\r\n")
    protocol.data_received(b"* OK [APPENDUID 23 18] stored\r\n" + tag + b" OK replaced\r\n")
    assert _append_uid(await task) == (23, "18")


@pytest.mark.asyncio
async def test_fallback_search_verifies_exact_message_and_draft_flag():
    msg = parse_document(_raw(_webmail("plain")))
    raw = msg.as_bytes(policy=SMTP)
    imap = MagicMock()
    imap.uid_search = AsyncMock(return_value=Response("OK", [b"18", b"SEARCH done"]))
    imap.uid = AsyncMock(
        return_value=Response(
            "OK",
            [
                f"1 FETCH (UID 18 FLAGS (\\Draft) BODY[] {{{len(raw)}}}".encode(),
                bytearray(raw),
                b")",
                b"FETCH done",
            ],
        )
    )
    assert await draft_imap._verify_append(imap, 23, None, msg) == ("18", raw)
    imap.uid_search.assert_awaited_once_with("HEADER", "Message-ID", '"<original@example.test>"', charset=None)
    imap.uid.return_value.lines.insert(-1, b"1 FETCH (FLAGS ())")
    with pytest.raises(MetadataProviderObservationError):
        EmailClient._observe_raw_message(imap.uid.return_value.lines, "18")


@pytest.mark.asyncio
@pytest.mark.parametrize("capabilities", [{"REPLACE", "UIDPLUS"}, {"UIDPLUS"}, set()])
async def test_draft_write_timeout_never_replays_and_missing_capabilities_never_write(monkeypatch, capabilities):
    client = MagicMock(spec=EmailClient)
    imap = MagicMock(spec=aioimaplib.IMAP4)

    @asynccontextmanager
    async def connection(_client):
        yield imap

    verify = AsyncMock()
    verify_append = AsyncMock()
    append = AsyncMock(side_effect=TimeoutError)
    replace_command = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(draft_imap, "_connection", connection)
    monkeypatch.setattr(draft_imap, "_prepare_imap_append", AsyncMock(return_value=_ImapAppendMode(False, False)))
    monkeypatch.setattr(draft_imap, "_imap_capabilities", lambda _: capabilities)
    monkeypatch.setattr(draft_imap, "_select", AsyncMock(return_value=23))
    monkeypatch.setattr(draft_imap, "_verify", verify)
    monkeypatch.setattr(draft_imap, "_verify_append", verify_append)
    monkeypatch.setattr(draft_imap, "_append_message", append)
    monkeypatch.setattr(draft_imap, "_replace", replace_command)
    message = parse_document(_raw(_webmail("plain")))

    if capabilities:
        evidence = await draft_imap.write_revision(client, "Drafts", "17", "rev1_original", message, ())
        assert evidence.status == "unknown" and evidence.email_id is None
        verify.assert_awaited_once()
        client._check_mutation_authority.assert_called_once()
    else:
        with pytest.raises(ValueError, match="requires IMAP REPLACE or UIDPLUS"):
            await draft_imap.write_revision(client, "Drafts", "17", "rev1_original", message, ())
        verify.assert_not_awaited()
        client._check_mutation_authority.assert_not_called()
    assert replace_command.await_count == int("REPLACE" in capabilities)
    assert append.await_count == int(capabilities == {"UIDPLUS"})
    verify_append.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("revoke_send", [True, False])
async def test_send_draft_rechecks_authority_and_never_cleans_up_after_smtp_timeout(revoke_send):
    account = MutationAccountSnapshot(
        "primary",
        "managed",
        (),
        ("*@example.test",),
        False,
        can_send=True,
        email_address="original@example.test",
        full_name="Original",
        allowed_mutations=("send", "delete"),
        drafts_mailbox="Drafts",
    )
    fresh = replace(account, allowed_mutations=("delete",)) if revoke_send else account
    provider = MagicMock(
        read_draft=AsyncMock(return_value=_raw(_webmail("plain"))),
        submit_draft=AsyncMock(side_effect=TimeoutError),
        cleanup_draft=AsyncMock(),
    )
    accounts = MagicMock()
    accounts.resolve.return_value = account
    providers = MagicMock()
    providers.open.side_effect = [MutationProviderAccess(account, provider), MutationProviderAccess(fresh, provider)]
    projections = MagicMock()
    service = DraftLifecycleService(accounts, providers, projections)
    target = DraftTarget("primary", "17", "rev1_original")

    if revoke_send:
        with pytest.raises(PermissionError, match="send"):
            await service.send(target)
        provider.submit_draft.assert_not_awaited()
    else:
        outcome = await service.send(target)
        assert [(item.target, item.status) for item in outcome.delivery] == [
            ("old@example.test", "unknown"),
            ("hidden@example.test", "unknown"),
        ]
        assert outcome.message_id is None and outcome.reconciliation_needed
        assert outcome.sent_copy.status == "skipped" and outcome.draft_cleanup_status is None
        provider.submit_draft.assert_awaited_once()
    provider.read_draft.assert_awaited_once_with(target, "Drafts", account)
    provider.cleanup_draft.assert_not_awaited()
    assert providers.open.call_count == 2
    projections.open.assert_not_called()


@pytest.mark.asyncio
async def test_update_draft_rejects_oversized_summary_before_any_write(monkeypatch):
    monkeypatch.setattr(
        limits_module, "APPLICATION_LIMITS", replace(limits_module.APPLICATION_LIMITS, serialized_response_bytes=10_000)
    )
    message = _webmail("mixed")
    message.get_payload()[-1]["Content-ID"] = "<" + "x" * 4_000 + ">"
    raw = _raw(message)
    account = MutationAccountSnapshot(
        "primary",
        "managed",
        (),
        ("*@example.test",),
        False,
        can_send=False,
        email_address="original@example.test",
        full_name="Original",
        allowed_mutations=("draft", "delete"),
        drafts_mailbox="Drafts",
    )
    provider = MagicMock(
        read_draft=AsyncMock(return_value=raw),
        revise_draft=MagicMock(return_value=_revise(raw, subject="Revised")),
        write_draft=AsyncMock(),
        cleanup_draft=AsyncMock(),
    )
    accounts = MagicMock()
    accounts.resolve.return_value = account
    providers = MagicMock()
    providers.open.return_value = MutationProviderAccess(account, provider)
    service = DraftLifecycleService(accounts, providers, MagicMock())

    with pytest.raises(ValueError, match="draft summary is too large to return; no changes made"):
        await service.update(UpdateDraftCommand("primary", "17", "rev1_original", subject="Revised"))

    provider.read_draft.assert_awaited_once()
    provider.write_draft.assert_not_awaited()
    provider.cleanup_draft.assert_not_awaited()


@pytest.mark.parametrize("field", ["body", "html_body"])
def test_inline_alternative_recommends_both_bodies_not_clear_html(field):
    with pytest.raises(ValueError) as error:
        _revise(_raw(_webmail("nested")), **{field: "new"})
    assert "both plain-text and HTML parts with inline media" in str(error.value)
    assert "clear_html is unavailable" in str(error.value) and "clear_html=true" not in str(error.value)
    assert str(error.value).endswith("(no changes made)")


def test_draft_summary_lists_preserved_inline_parts_and_renumbers_removed_attachment():
    new = _revise(_raw(_webmail("mixed")), subject="Updated", remove_attachment_ids=("outer:2",))
    summary = draft_summary(new.message)
    assert summary.subject == "Updated" and summary.has_html
    assert summary.to == ["old@example.test"] and summary.cc == [] and summary.bcc == ["hidden@example.test"]
    assert [item.model_dump() for item in summary.attachment_details] == [
        {
            "attachment_id": "outer:1",
            "filename": "picture.bin",
            "mime_type": "application/octet-stream",
            "content_id": "<picture>",
        }
    ]
