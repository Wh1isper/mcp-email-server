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
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import aioimaplib
import pytest
from aioimaplib.aioimaplib import SELECTED, IMAP4ClientProtocol, Response

from mcp_email_server.adapters import mutations as adapter_module
from mcp_email_server.application import limits as limits_module
from mcp_email_server.application import mutations as mutations_module
from mcp_email_server.application.mutations import (
    DeliveryMutationOutcome,
    DraftLifecycleService,
    DraftTarget,
    MutationAccountSnapshot,
    MutationProviderAccess,
    SentCopyMutationOutcome,
    TargetMutationOutcome,
    UpdateDraftCommand,
)
from mcp_email_server.attachment_sources import AttachmentSourcePolicy
from mcp_email_server.config import EmailSettings
from mcp_email_server.emails import draft_imap, mime_document
from mcp_email_server.emails.classic import (
    ClassicEmailHandler,
    EmailClient,
    MetadataProviderObservationError,
    _append_uid,
    _ImapAppendMode,
)
from mcp_email_server.emails.mailbox_roles import resolve_mailbox_role
from mcp_email_server.emails.mime_document import (
    DraftEdits,
    DraftWriteEvidence,
    compose_body,
    draft_addresses,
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
        ("html", {"clear_html": True}, "pass body with clear_html"),
        ("plain", {"clear_html": True, "html_body": "changed"}, "mutually exclusive"),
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


@pytest.mark.parametrize(
    ("headers", "error"),
    [
        ({"To": "incomplete"}, "To must contain complete email addresses"),
        ({"From": "one@example.test, two@example.test"}, "exactly one sender address"),
        ({"From": "one@example.test", "Sender": "two@example.test"}, "Sender must match"),
    ],
)
def test_draft_address_parsing_rejects_ambiguous_or_incomplete_envelope(headers, error):
    message = EmailMessage()
    if "From" not in headers:
        message["From"] = "one@example.test"
    for field, value in headers.items():
        message[field] = value
    with pytest.raises(ValueError, match=error):
        draft_addresses(message)


def test_draft_body_converts_plain_and_html_without_losing_the_requested_variant():
    plain = _revise(_raw(_webmail("html")), clear_html=True, body="Plain now")
    alternative = _revise(_raw(_webmail("plain")), body="new plain", html_body="<p>new HTML</p>")
    assert parse_document(plain.raw).get_payload(decode=True) == b"Plain now"
    assert [part.get_content_type() for part in parse_document(alternative.raw).walk()] == [
        "multipart/alternative",
        "text/plain",
        "text/html",
    ]


def test_exact_draft_submission_rejects_unreportable_headers():
    with pytest.raises(ValueError, match="CRLF framing"):
        submission_bytes(b"Subject: bad framing\n\nbody")
    message = EmailMessage()
    assert submission_message_id(message) is None
    message["Message-ID"] = "not a message-id"
    with pytest.raises(ValueError, match="Message-ID cannot be reported"):
        submission_message_id(message)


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
    assert await draft_imap._find_exact_match_candidate(imap, str(msg["Message-ID"])) == "18"
    client = MagicMock(_observe_raw_message=EmailClient._observe_raw_message)
    assert await draft_imap._observe_written_copy(client, imap, "18", str(msg["Message-ID"]), ()) == raw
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
    monkeypatch.setattr(draft_imap, "_verify_written_copy", verify_append)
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


@pytest.fixture
def lifecycle_ports(monkeypatch):
    account = MutationAccountSnapshot(
        "primary",
        "managed",
        (),
        ("*@example.test",),
        False,
        can_send=True,
        email_address="original@example.test",
        full_name="Original",
        drafts_mailbox="Drafts",
        allowed_mutations=("draft", "send", "delete"),
    )
    raw = _raw(_webmail("plain"))
    read = AsyncMock(return_value=raw)
    write = AsyncMock(return_value=DraftWriteEvidence("succeeded", "18", "rev1_new", cleanup_verified=True))
    cleanup = AsyncMock(return_value="deleted")
    monkeypatch.setattr(adapter_module, "read_draft", read)
    monkeypatch.setattr(adapter_module, "write_revision", write)
    monkeypatch.setattr(adapter_module, "clean_original", cleanup)
    handler = MagicMock(save_to_sent=True, sent_folder_name="Sent")
    handler.incoming_client.load_attachment_parts.return_value = ()
    sent_copy = AsyncMock(return_value=SentCopyMutationOutcome("succeeded", "Sent", email_id="30"))
    handler.incoming_client.append_to_sent_with_outcome = sent_copy
    submit = AsyncMock()
    handler.outgoing_client.submit_message_with_outcome = submit
    accounts = MagicMock()
    accounts.resolve.return_value = account
    provider = adapter_module.ClassicMutationProvider(handler)
    providers = MagicMock()
    providers.open.return_value = MutationProviderAccess(account, provider)
    invalidate = AsyncMock()
    projections = MagicMock(open=AsyncMock(return_value=SimpleNamespace(invalidate=invalidate)))
    return SimpleNamespace(
        raw=raw,
        account=account,
        accounts=accounts,
        providers=providers,
        provider=provider,
        handler=handler,
        service=DraftLifecycleService(accounts, providers, projections),
        read=read,
        write=write,
        cleanup=cleanup,
        invalidate=invalidate,
        submit=submit,
        sent_copy=sent_copy,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "cleanup_status", "reconcile"),
    [
        ("replace", "replaced", False),
        ("unverified", "skipped_unverified", True),
        ("candidate", "skipped_unverified", True),
        ("uid-without-proof", "skipped_unverified", True),
        ("replaced-without-revision", "replaced", True),
        ("append", "deleted", False),
        ("unknown", None, True),
        ("write-timeout", None, True),
        ("cleanup-timeout", "unknown", True),
        ("cleanup-conflict", "skipped_conflict", True),
        ("revoked-delete", "failed", True),
        ("projection-error", "deleted", True),
    ],
)
async def test_update_draft_reports_independent_write_cleanup_and_projection_outcomes(  # noqa: C901
    lifecycle_ports, monkeypatch, scenario, cleanup_status, reconcile
):
    ports = lifecycle_ports
    if scenario == "replace":
        ports.write.return_value = DraftWriteEvidence("succeeded", "18", "rev1_new", replaced=True)
    elif scenario == "unverified":
        ports.write.return_value = DraftWriteEvidence("succeeded")
    elif scenario == "candidate":
        ports.write.return_value = DraftWriteEvidence("succeeded", candidate_email_id="18")
    elif scenario == "uid-without-proof":
        ports.write.return_value = DraftWriteEvidence("succeeded", "18")
    elif scenario == "replaced-without-revision":
        ports.write.return_value = DraftWriteEvidence("succeeded", "18", replaced=True)
    elif scenario == "unknown":
        ports.write.return_value = DraftWriteEvidence("unknown")
    elif scenario in {"write-timeout", "cleanup-timeout"}:
        # Inject the timeout at the application port; the adapter handles provider-side ambiguity separately.
        name = "write_draft" if scenario == "write-timeout" else "cleanup_draft"
        monkeypatch.setattr(ports.provider, name, AsyncMock(side_effect=TimeoutError))
    elif scenario == "cleanup-conflict":
        ports.cleanup.side_effect = DraftConflictError()
    elif scenario == "revoked-delete":
        access = ports.providers.open.return_value
        changed = replace(ports.account, allowed_mutations=("draft", "send"))
        ports.providers.open.side_effect = [access, access, MutationProviderAccess(changed, ports.provider)]
    elif scenario == "projection-error":
        ports.invalidate.side_effect = RuntimeError("unavailable")
    command = UpdateDraftCommand(
        "primary", "17", "rev1_original", subject="Edited", from_address="original@example.test"
    )

    result = await ports.service.update(command)

    assert (result.status, result.cleanup_status, result.reconciliation_needed) == (
        "unknown" if scenario in {"unknown", "write-timeout"} else "succeeded",
        cleanup_status,
        reconcile,
    )
    assert result.subject == "Edited" and result.previous_email_id == "17"
    assert result.to == ["old@example.test"] and result.bcc == ["hidden@example.test"]
    ports.read.assert_awaited_once_with(ports.handler.incoming_client, "Drafts", "17", "rev1_original", ())
    ports.invalidate.assert_awaited_once_with(("Drafts",))
    assert ports.write.await_count == int(scenario != "write-timeout")
    if scenario in {"append", "cleanup-conflict", "projection-error"}:
        ports.cleanup.assert_awaited_once_with(ports.handler.incoming_client, "Drafts", "17", "rev1_original", ())
    else:
        ports.cleanup.assert_not_awaited()
    if scenario == "candidate":
        assert result.candidate_email_id == "18" and result.email_id is None and result.revision is None
        assert "Do not repeat" in result.warnings[0]
    else:
        assert "candidate_email_id" not in result.model_dump()
    if scenario == "replaced-without-revision":
        assert "The write succeeded. Read the draft" in result.warnings[0]


@pytest.mark.asyncio
async def test_update_draft_rechecks_attachment_sources_after_refresh(
    lifecycle_ports, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ports = lifecycle_ports
    attachment = tmp_path / "append.txt"
    attachment.write_bytes(b"synthetic attachment")
    changed = replace(ports.account, attachment_source_policy=AttachmentSourcePolicy(account_directories=()))
    load = mutations_module.load_local_attachments

    def load_then_revoke(*args, **kwargs):
        loaded = load(*args, **kwargs)
        assert ports.read.await_count == 1
        assert loaded[0].content == b"synthetic attachment"
        ports.accounts.resolve.return_value = changed
        ports.providers.open.return_value = MutationProviderAccess(changed, ports.provider)
        return loaded

    ports.handler.incoming_client.make_attachment_parts.side_effect = EmailClient.make_attachment_parts
    monkeypatch.setattr(mutations_module, "load_local_attachments", load_then_revoke)

    with pytest.raises(PermissionError, match="source policy changed"):
        await ports.service.update(
            UpdateDraftCommand("primary", "17", "rev1_original", add_attachments=(str(attachment),))
        )

    assert ports.providers.open.call_count == 2
    ports.write.assert_not_awaited()
    ports.cleanup.assert_not_awaited()
    ports.invalidate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "exception"),
    [
        ("read-conflict", DraftConflictError),
        ("changed-binding", DraftConflictError),
        ("revoked-delete", PermissionError),
        ("busy", ValueError),
    ],
)
async def test_update_draft_stops_before_write_on_conflict_or_changed_authority(lifecycle_ports, scenario, exception):
    ports = lifecycle_ports
    command = UpdateDraftCommand("primary", "17", "rev1_original", subject="Edited")
    if scenario == "read-conflict":
        ports.read.side_effect = DraftConflictError()
    elif scenario in {"changed-binding", "revoked-delete"}:
        access = ports.providers.open.return_value
        changed = (
            replace(ports.account, incoming_fingerprint="different")
            if scenario == "changed-binding"
            else replace(ports.account, allowed_mutations=("draft",))
        )
        ports.providers.open.side_effect = [access, MutationProviderAccess(changed, ports.provider)]
    if scenario == "busy":
        async with ports.service._lock(command):
            with pytest.raises(exception, match="draft_busy"):
                await ports.service.update(command)
    else:
        with pytest.raises(exception):
            await ports.service.update(command)

    ports.write.assert_not_awaited()
    ports.cleanup.assert_not_awaited()
    ports.invalidate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("deliveries", "sent_status", "cleanup_outcome"),
    [
        (("succeeded", "succeeded"), "succeeded", "deleted"),
        (("succeeded", "succeeded"), "unknown", "skipped_conflict"),
        (("succeeded", "failed"), "succeeded", None),
        (("failed", "failed"), "skipped", None),
    ],
)
async def test_send_draft_keeps_bcc_off_wire_and_reports_delivery_copy_and_cleanup_separately(
    lifecycle_ports, deliveries, sent_status, cleanup_outcome
):
    ports = lifecycle_ports
    addresses = ["old@example.test", "hidden@example.test"]
    accepted = "succeeded" in deliveries
    ports.submit.return_value = DeliveryMutationOutcome(
        tuple(TargetMutationOutcome(target, status) for target, status in zip(addresses, deliveries, strict=True)),
        parse_document(ports.raw) if accepted else None,
        "<original@example.test>" if accepted else None,
    )
    if sent_status == "unknown":
        ports.sent_copy.return_value = SentCopyMutationOutcome("unknown", "Sent")
    ports.cleanup.return_value = cleanup_outcome

    result = await ports.service.send(DraftTarget("primary", "17", "rev1_original"))

    assert [entry.status for entry in result.delivery] == list(deliveries)
    assert (result.sent_copy.status, result.draft_cleanup_status) == (sent_status, cleanup_outcome)
    assert result.reconciliation_needed is (accepted and cleanup_outcome != "deleted")
    args, kwargs = ports.submit.await_args
    assert args[1:] == ("original@example.test", addresses, addresses)
    assert b"Bcc:" not in kwargs["wire_bytes"]
    assert ports.sent_copy.await_count == int(accepted)
    if accepted:
        assert ports.sent_copy.await_args.args[0]["Bcc"] == addresses[1]
    if sent_status == "succeeded":
        assert result.sent_copy.email_id == "30"
    assert ports.cleanup.await_count == int(cleanup_outcome is not None)
    assert [call.args[0] for call in ports.invalidate.await_args_list] == (
        [("Sent",)] * int(accepted) + [("Drafts",)] * int(cleanup_outcome is not None)
    )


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


@pytest.mark.parametrize("override,expected", [(None, "skipped"), (False, "skipped"), (True, "succeeded")])
async def test_netease_send_draft_obeys_sent_copy_setting(lifecycle_ports, override, expected):
    ports = lifecycle_ports
    settings = EmailSettings.init(
        account_name="primary",
        full_name="Original",
        email_address="original@example.test",
        user_name="original@example.test",
        password="fixture",
        imap_host="imap.qiye.163.com",
        smtp_host="smtp.qiye.163.com",
        save_to_sent=override,
    )
    handler = ClassicEmailHandler(settings)
    handler.incoming_client = ports.handler.incoming_client
    handler.outgoing_client = ports.handler.outgoing_client
    ports.providers.open.return_value = MutationProviderAccess(
        ports.account, adapter_module.ClassicMutationProvider(handler)
    )
    ports.submit.return_value = DeliveryMutationOutcome(
        tuple(TargetMutationOutcome(address, "succeeded") for address in ("old@example.test", "hidden@example.test")),
        parse_document(ports.raw),
        "<original@example.test>",
    )
    result = await ports.service.send(DraftTarget("primary", "17", "rev1_original"))
    assert result.sent_copy.status == expected
    assert ports.sent_copy.await_count == int(expected == "succeeded")
    ports.submit.assert_awaited_once()
    ports.cleanup.assert_awaited_once()
