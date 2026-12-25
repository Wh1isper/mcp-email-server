from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest

from mcp_email_server.application import limits as limits_module
from mcp_email_server.application import reads as reads_module
from mcp_email_server.application.mutations import APPLICATION_LIMITS, BatchMutationOutcome, TargetMutationOutcome
from mcp_email_server.application.reads import (
    AttachmentContentService,
    AttachmentDownloadService,
    AttachmentPayload,
    DownloadAttachmentCommand,
    EmailContentService,
    GetEmailContentQuery,
    LargeResultReference,
    ListMailboxesQuery,
    MailboxDiscoveryService,
    ReadAccountSnapshot,
    ReadProviderAccess,
    ReadProviderError,
)
from mcp_email_server.emails.models import (
    AttachmentDetail,
    CalendarEvent,
    EmailBodyResponse,
    EmailContentBatchResponse,
    EmailHeaderObservation,
    MailboxInfo,
)
from mcp_email_server.imap_keywords import ImapKeywordRegistry, ImapKeywordTag


def _account(
    *,
    downloads: bool = False,
    content: bool = False,
    tag_registry: ImapKeywordRegistry | None = None,
) -> ReadAccountSnapshot:
    return ReadAccountSnapshot(
        account_name="work",
        mode="managed",
        allowed_senders=("allowed@example.test",),
        enable_attachment_download=downloads,
        enable_attachment_content=content,
        tag_registry=tag_registry or ImapKeywordRegistry(),
    )


def _body(uid: str) -> EmailBodyResponse:
    return EmailBodyResponse(
        email_id=uid,
        message_id=None,
        subject="Subject",
        sender="allowed@example.test",
        to=["work@example.test"],
        date=datetime.now(UTC),
        body="body",
        attachments=[],
    )


def _ports(*, initial: ReadAccountSnapshot | None = None, fresh: ReadAccountSnapshot | None = None):
    authority = Mock()
    authority.resolve.return_value = initial or _account()
    provider = Mock()
    factory = Mock()
    factory.open.return_value = ReadProviderAccess(fresh or initial or _account(), provider)
    return authority, factory, provider


@pytest.mark.asyncio
async def test_content_service_deduplicates_and_chunks_best_effort_marking() -> None:
    authority, factory, provider = _ports()
    bodies = [_body(str(uid)) for uid in range(1, 102)]
    bodies.append(bodies[0])
    provider.get_content = AsyncMock(
        return_value=EmailContentBatchResponse(
            emails=bodies,
            requested_count=len(bodies),
            retrieved_count=len(bodies),
            failed_ids=[],
        )
    )

    async def mark(command):
        return BatchMutationOutcome(tuple(TargetMutationOutcome(uid, "succeeded") for uid in command.email_ids))

    mark_read = Mock()
    mark_read.execute = AsyncMock(side_effect=mark)
    service = EmailContentService(authority, factory, mark_read)

    response = await service.execute(
        GetEmailContentQuery(
            account_name="work",
            email_ids=tuple(body.email_id for body in bodies),
            mark_as_read=True,
        )
    )

    assert response.retrieved_count == 102
    assert mark_read.execute.await_count == 2
    assert len(mark_read.execute.await_args_list[0].args[0].email_ids) == 100
    assert mark_read.execute.await_args_list[1].args[0].email_ids == ("101",)


@pytest.mark.asyncio
async def test_content_service_stops_mark_chunks_after_unknown_or_reconciliation() -> None:
    authority, factory, provider = _ports()
    bodies = [_body(str(uid)) for uid in range(1, 102)]
    provider.get_content = AsyncMock(
        return_value=EmailContentBatchResponse(
            emails=bodies,
            requested_count=len(bodies),
            retrieved_count=len(bodies),
            failed_ids=[],
        )
    )
    mark_read = Mock()
    mark_read.execute = AsyncMock(
        return_value=BatchMutationOutcome(
            (
                *(TargetMutationOutcome(str(uid), "succeeded") for uid in range(1, 100)),
                TargetMutationOutcome("100", "unknown"),
            ),
            reconciliation_needed=True,
        )
    )

    await EmailContentService(authority, factory, mark_read).execute(
        GetEmailContentQuery(
            account_name="work",
            email_ids=tuple(body.email_id for body in bodies),
            mark_as_read=True,
        )
    )

    assert mark_read.execute.await_count == 1


@pytest.mark.asyncio
async def test_content_service_preserves_bodies_when_marking_fails() -> None:
    authority, factory, provider = _ports()
    response = EmailContentBatchResponse(emails=[_body("1")], requested_count=1, retrieved_count=1, failed_ids=[])
    provider.get_content = AsyncMock(return_value=response)
    mark_read = Mock()
    mark_read.execute = AsyncMock(side_effect=RuntimeError("provider details"))

    result = await EmailContentService(authority, factory, mark_read).execute(
        GetEmailContentQuery(account_name="work", email_ids=("1",), mark_as_read=True)
    )

    assert result == response


@pytest.mark.asyncio
async def test_content_service_maps_snapshot_provider_keywords_to_semantic_tags() -> None:
    registry = ImapKeywordRegistry.from_tags((ImapKeywordTag(name="todo", keyword="$label4"),))
    account = _account(tag_registry=registry)
    authority, factory, provider = _ports(initial=account, fresh=account)
    body = _body("1").model_copy(update={"provider_keywords": ["$label4", "provider-keyword"]})
    provider.get_content = AsyncMock(
        return_value=EmailContentBatchResponse(emails=[body], requested_count=1, retrieved_count=1, failed_ids=[])
    )

    result = await EmailContentService(authority, factory, Mock()).execute(
        GetEmailContentQuery(account_name="work", email_ids=("1",))
    )

    assert result.emails[0].provider_keywords == ["$label4", "provider-keyword"]
    assert result.emails[0].semantic_tags == ["todo"]


@pytest.mark.asyncio
async def test_attachment_details_count_toward_content_header_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reads_module, "APPLICATION_LIMITS", replace(APPLICATION_LIMITS, aggregate_header_bytes=256))
    authority, factory, provider = _ports()
    email = _body("1")
    email.attachments = ["image.png"]
    response = EmailContentBatchResponse(emails=[email], requested_count=1, retrieved_count=1, failed_ids=[])
    provider.get_content = AsyncMock(return_value=response)
    service = EmailContentService(authority, factory, Mock())
    assert (await service.execute(GetEmailContentQuery("work", ("1",)))).retrieved_count == 1

    email.attachment_details = [
        AttachmentDetail(attachment_id="outer:1", filename="image.png", mime_type="image/png", content_id="é" * 128)
    ]
    with pytest.raises(ReadProviderError, match="email headers exceed"):
        await service.execute(GetEmailContentQuery("work", ("1",), include_attachment_details=True))


@pytest.mark.parametrize("attachment_id", ["", "0", "outer:0", "outer:02", "OUTER:2", "outer:2\n", "outer:123456789"])
@pytest.mark.asyncio
async def test_malformed_attachment_selector_fails_before_authority_or_filesystem(attachment_id: str) -> None:
    authority, factory, _provider = _ports(initial=_account(downloads=True, content=True))
    artifacts = Mock()
    command = DownloadAttachmentCommand("work", "1", "image.png", attachment_id=attachment_id)

    with pytest.raises(ValueError, match="Invalid attachment_id"):
        await AttachmentContentService(authority, factory).execute(command)
    with pytest.raises(ValueError, match="Invalid attachment_id"):
        await AttachmentDownloadService(authority, factory, artifacts).execute(command)

    authority.resolve.assert_not_called()
    factory.open.assert_not_called()
    artifacts.preflight.assert_not_called()
    artifacts.write.assert_not_called()


@pytest.mark.asyncio
async def test_attachment_content_uses_independent_policy_without_attachment_byte_limit(monkeypatch) -> None:
    monkeypatch.setattr(
        reads_module,
        "APPLICATION_LIMITS",
        replace(reads_module.APPLICATION_LIMITS, attachment_bytes=3),
    )
    account = _account(downloads=False, content=True)
    authority, factory, provider = _ports(initial=account, fresh=account)
    authority.resolve.side_effect = [account, account]
    payload = AttachmentPayload("1", "document.pdf", "application/pdf", b"1234")
    provider.fetch_attachment = AsyncMock(return_value=payload)

    result = await AttachmentContentService(authority, factory).execute(
        DownloadAttachmentCommand("work", "1", "document.pdf")
    )

    assert result is payload
    assert authority.resolve.call_count == 2


@pytest.mark.asyncio
async def test_attachment_content_rejects_disabled_policy_even_when_download_is_enabled() -> None:
    authority, factory, _provider = _ports(initial=_account(downloads=True, content=False))

    with pytest.raises(PermissionError, match="disabled"):
        await AttachmentContentService(authority, factory).execute(
            DownloadAttachmentCommand("work", "1", "document.pdf")
        )

    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_attachment_content_rechecks_fresh_policy_after_fetch() -> None:
    enabled = _account(content=True)
    authority, factory, provider = _ports(initial=enabled, fresh=enabled)
    authority.resolve.side_effect = [enabled, _account(content=False)]
    provider.fetch_attachment = AsyncMock(
        return_value=AttachmentPayload("1", "document.pdf", "application/pdf", b"content")
    )

    with pytest.raises(PermissionError, match="disabled"):
        await AttachmentContentService(authority, factory).execute(
            DownloadAttachmentCommand("work", "1", "document.pdf")
        )

    provider.fetch_attachment.assert_awaited_once()


@pytest.mark.asyncio
async def test_attachment_service_rechecks_fresh_policy_before_provider_write() -> None:
    authority, factory, provider = _ports(initial=_account(downloads=True), fresh=_account(downloads=False))
    provider.fetch_attachment = AsyncMock()
    artifacts = Mock()
    artifacts.preflight = AsyncMock()
    artifacts.write = AsyncMock()
    command = DownloadAttachmentCommand("work", "1", "document.pdf", "downloads/document.pdf")

    with pytest.raises(PermissionError, match="disabled"):
        await AttachmentDownloadService(authority, factory, artifacts).execute(command)

    provider.fetch_attachment.assert_not_awaited()
    artifacts.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_attachment_service_preflights_filesystem_before_provider_or_credential_effect() -> None:
    authority, factory, provider = _ports(initial=_account(downloads=True), fresh=_account(downloads=True))
    provider.fetch_attachment = AsyncMock()
    artifacts = Mock()
    artifacts.preflight = AsyncMock(side_effect=PermissionError("unsupported local storage"))
    artifacts.write = AsyncMock()
    command = DownloadAttachmentCommand("work", "1", "document.pdf", "downloads/document.pdf")

    with pytest.raises(PermissionError, match="unsupported local storage"):
        await AttachmentDownloadService(authority, factory, artifacts).execute(command)

    artifacts.preflight.assert_awaited_once_with(command.save_path, command.attachment_name)
    factory.open.assert_not_called()
    provider.fetch_attachment.assert_not_awaited()
    artifacts.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_attachment_service_rechecks_authority_after_fetch_before_artifact_write() -> None:
    authority, factory, provider = _ports(initial=_account(downloads=True), fresh=_account(downloads=True))
    authority.resolve.side_effect = [_account(downloads=True), _account(downloads=False)]
    payload = AttachmentPayload("1", "document.pdf", "application/pdf", b"content")
    provider.fetch_attachment = AsyncMock(return_value=payload)
    artifacts = Mock()
    artifacts.preflight = AsyncMock()
    artifacts.write = AsyncMock()
    command = DownloadAttachmentCommand("work", "1", "document.pdf", "downloads/document.pdf")

    with pytest.raises(PermissionError, match="disabled"):
        await AttachmentDownloadService(authority, factory, artifacts).execute(command)

    provider.fetch_attachment.assert_awaited_once_with(
        replace(command, mailbox="INBOX"), factory.open.return_value.account
    )
    authority.resolve.assert_called_with("work", expected_mode="managed")
    artifacts.write.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("download", [True, False])
@pytest.mark.parametrize("changed_field", ["allowed_senders", "incoming_fingerprint"])
@pytest.mark.parametrize("during_fetch", [False, True])
async def test_attachment_role_rechecks_authority_after_discovery_and_fetch(download, changed_field, during_fetch):
    account = _account(downloads=True, content=True)
    updated = replace(
        account, **{changed_field: ("new@example.test",) if changed_field == "allowed_senders" else "new"}
    )
    authority, factory, provider = _ports(initial=account)
    authority.resolve.side_effect = [account, account, updated] if during_fetch else [account, updated]
    provider.list_mailboxes = AsyncMock(return_value=[MailboxInfo(name="Drafts", delimiter="/", flags=[r"\Drafts"])])
    provider.fetch_attachment = AsyncMock(
        return_value=AttachmentPayload("1", "document.pdf", "application/pdf", b"content")
    )
    artifacts = Mock(preflight=AsyncMock(), write=AsyncMock())
    service = (
        AttachmentDownloadService(authority, factory, artifacts)
        if download
        else AttachmentContentService(authority, factory)
    )
    command = DownloadAttachmentCommand("work", "1", "document.pdf", mailbox_role="drafts")

    with pytest.raises(PermissionError, match="Attachment authority changed"):
        await service.execute(command)

    provider.list_mailboxes.assert_awaited_once()
    if during_fetch:
        provider.fetch_attachment.assert_awaited_once()
    else:
        provider.fetch_attachment.assert_not_awaited()
    artifacts.write.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("download", [True, False])
@pytest.mark.parametrize("configured", [True, False])
async def test_attachment_roles_resolve_verified_folder_for_exact_uid(download, configured):
    account = replace(_account(downloads=True, content=True), drafts_mailbox="Custom Drafts" if configured else None)
    authority, factory, provider = _ports(initial=account)
    provider.list_mailboxes = AsyncMock(
        return_value=[MailboxInfo(name="Server Drafts", delimiter="/", flags=[r"\Drafts"])]
    )
    payload = AttachmentPayload("1", "document.pdf", "application/pdf", b"pdf")
    provider.fetch_attachment = AsyncMock(return_value=payload)
    artifacts = Mock(
        preflight=AsyncMock(return_value="/out/report.pdf"), write=AsyncMock(return_value="/out/report.pdf")
    )
    service = (
        AttachmentDownloadService(authority, factory, artifacts)
        if download
        else AttachmentContentService(authority, factory)
    )
    command = DownloadAttachmentCommand("work", "1", "document.pdf", mailbox_role="drafts")

    result = await service.execute(command)

    assert provider.list_mailboxes.await_count == int(not configured)
    provider.fetch_attachment.assert_awaited_once_with(
        replace(command, mailbox="Custom Drafts" if configured else "Server Drafts", mailbox_role=None), account
    )
    if download:
        assert result.saved_path == "/out/report.pdf"
        artifacts.write.assert_awaited_once_with("/out/report.pdf", payload)
    else:
        assert result is payload
        artifacts.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_attachment_service_denies_cached_disabled_policy_before_open() -> None:
    authority, factory, _provider = _ports(initial=_account(downloads=False))

    artifacts = Mock()
    artifacts.preflight = AsyncMock()
    artifacts.write = AsyncMock()
    with pytest.raises(PermissionError, match="disabled"):
        await AttachmentDownloadService(authority, factory, artifacts).execute(
            DownloadAttachmentCommand("work", "1", "document.pdf", "downloads/document.pdf")
        )

    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_attachment_service_writes_only_bounded_provider_payload_through_artifact_port() -> None:
    authority, factory, provider = _ports(initial=_account(downloads=True), fresh=_account(downloads=True))
    payload = AttachmentPayload("1", "document.pdf", "application/pdf", b"content")
    provider.fetch_attachment = AsyncMock(return_value=payload)
    artifacts = Mock()
    artifacts.preflight = AsyncMock(return_value="/approved/document.pdf")
    artifacts.write = AsyncMock(return_value="/approved/document.pdf")
    command = DownloadAttachmentCommand("work", "1", "document.pdf", "downloads/document.pdf")

    response = await AttachmentDownloadService(authority, factory, artifacts).execute(command)

    assert response.size == len(payload.content)
    assert response.saved_path == "/approved/document.pdf"
    artifacts.preflight.assert_awaited_once_with(command.save_path, command.attachment_name)
    artifacts.write.assert_awaited_once_with("/approved/document.pdf", payload)


@pytest.mark.asyncio
async def test_attachment_service_uses_resolved_default_path_without_exposing_it_to_provider() -> None:
    authority, factory, provider = _ports(initial=_account(downloads=True), fresh=_account(downloads=True))
    payload = AttachmentPayload("1", "document.pdf", "application/pdf", b"content")
    provider.fetch_attachment = AsyncMock(return_value=payload)
    artifacts = Mock()
    artifacts.preflight = AsyncMock(return_value="/home/user/Downloads/mcp-email-server/document-abcd.pdf")
    artifacts.write = AsyncMock(return_value="/home/user/Downloads/mcp-email-server/document-abcd.pdf")
    command = DownloadAttachmentCommand("work", "1", "document.pdf")

    response = await AttachmentDownloadService(authority, factory, artifacts).execute(command)

    assert response.saved_path == "/home/user/Downloads/mcp-email-server/document-abcd.pdf"
    artifacts.preflight.assert_awaited_once_with(None, "document.pdf")
    provider.fetch_attachment.assert_awaited_once_with(
        replace(command, mailbox="INBOX"), factory.open.return_value.account
    )
    artifacts.write.assert_awaited_once_with(response.saved_path, payload)


@pytest.mark.asyncio
async def test_attachment_service_rejects_oversized_payload_before_artifact_write() -> None:
    authority, factory, provider = _ports(initial=_account(downloads=True), fresh=_account(downloads=True))
    provider.fetch_attachment = AsyncMock(
        return_value=AttachmentPayload(
            "1",
            "large.bin",
            "application/octet-stream",
            b"x" * (APPLICATION_LIMITS.attachment_bytes + 1),
        )
    )
    artifacts = Mock()
    artifacts.preflight = AsyncMock()
    artifacts.write = AsyncMock()

    with pytest.raises(ValueError, match="attachment exceeds"):
        await AttachmentDownloadService(authority, factory, artifacts).execute(
            DownloadAttachmentCommand("work", "1", "large.bin", "downloads/large.bin")
        )

    artifacts.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_mailbox_service_maps_query_and_preserves_provider_order() -> None:
    authority, factory, provider = _ports()
    mailboxes = [MailboxInfo(name="INBOX", delimiter="/", flags=[]), MailboxInfo(name="Sent", delimiter="/", flags=[])]
    provider.list_mailboxes = AsyncMock(return_value=mailboxes)

    result = await MailboxDiscoveryService(authority, factory).execute(
        ListMailboxesQuery("work", pattern="INBOX*", reference="")
    )

    assert result == mailboxes
    provider.list_mailboxes.assert_awaited_once()


@pytest.mark.parametrize(
    "query, message",
    [
        (GetEmailContentQuery("work", ("01",)), "canonical positive"),
        (GetEmailContentQuery("work", tuple(str(uid) for uid in range(1, 502))), "between 1 and 500"),
        (GetEmailContentQuery("work", ("1",), max_body_length=100_001), "between 1 and 100000"),
        (GetEmailContentQuery("work", ("1",), include_headers=("Received\r\nSubject",)), "ASCII email field names"),
        (GetEmailContentQuery("work", ("1",), include_headers=("Received:",)), "ASCII email field names"),
        (GetEmailContentQuery("work", ("1",), include_headers=("x" * 129,)), "ASCII email field names"),
        (GetEmailContentQuery("work", ("1",), include_headers=("Received",) * 33), "at most 32 names"),
    ],
)
def test_content_query_rejects_invalid_or_unbounded_input(query: GetEmailContentQuery, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        query.validate()


@pytest.mark.parametrize(
    "query",
    [
        ListMailboxesQuery("work\x7f"),
        ListMailboxesQuery("work", pattern="*\x00"),
        ListMailboxesQuery("work", reference="root\x1f"),
        GetEmailContentQuery("work", ("1",), mailbox="INBOX\x7f"),
        DownloadAttachmentCommand("work", "1", "part\x00.txt", "download.txt"),
        DownloadAttachmentCommand("work", "1", "part.txt", "download\x7f.txt"),
    ],
)
def test_read_controlled_fields_reject_c0_and_del(
    query: ListMailboxesQuery | GetEmailContentQuery | DownloadAttachmentCommand,
) -> None:
    with pytest.raises(ValueError, match="control characters"):
        query.validate()


def test_mailbox_pattern_uses_utf8_byte_limit() -> None:
    ListMailboxesQuery("work", pattern="é" * (APPLICATION_LIMITS.mailbox_bytes // 2)).validate()

    with pytest.raises(ValueError, match="exceeds"):
        ListMailboxesQuery("work", pattern="é" * (APPLICATION_LIMITS.mailbox_bytes // 2) + "a").validate()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "html_body", "valid"),
    [("aaa", None, True), ("éé", None, True), ("ééa", None, False), ("é", "é", True), ("é", "éa", False)],
)
async def test_content_aggregate_body_limit_uses_utf8_bytes_at_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    body: str,
    html_body: str | None,
    valid: bool,
) -> None:
    monkeypatch.setattr(
        reads_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, body_bytes=10, aggregate_body_bytes=4),
    )
    authority, factory, provider = _ports()
    response = EmailContentBatchResponse(
        emails=[_body("1").model_copy(update={"body": body, "html_body": html_body})],
        requested_count=1,
        retrieved_count=1,
        failed_ids=[],
    )
    provider.get_content = AsyncMock(return_value=response)
    service = EmailContentService(authority, factory, Mock())

    query = GetEmailContentQuery("work", ("1",), include_html=html_body is not None)
    if valid:
        assert await service.execute(query) == response
    else:
        with pytest.raises(ReadProviderError, match="bodies exceed"):
            await service.execute(query)


@pytest.mark.asyncio
@pytest.mark.parametrize(("html", "valid"), [("éé", True), ("ééa", False)])
async def test_content_validates_html_limit_independently_of_plain_text(monkeypatch, html, valid) -> None:
    monkeypatch.setattr(reads_module, "APPLICATION_LIMITS", replace(APPLICATION_LIMITS, body_bytes=4))
    authority, factory, provider = _ports()
    email = _body("1")
    email.html_body = html
    response = EmailContentBatchResponse(emails=[email], requested_count=1, retrieved_count=1, failed_ids=[])
    provider.get_content = AsyncMock(return_value=response)
    service = EmailContentService(authority, factory, Mock())
    query = GetEmailContentQuery("work", ("1",), include_html=True)

    if valid:
        assert await service.execute(query) == response  # 4 plain + 4 HTML bytes are valid.
    else:
        with pytest.raises(ReadProviderError, match="limit_exceeded: an email HTML body exceeds 4 bytes"):
            await service.execute(query)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field_name", "value", "valid"),
    [
        ("in_reply_to", "éé", True),
        ("in_reply_to", "ééa", False),
        ("references", "éé", True),
        ("references", "ééa", False),
    ],
)
async def test_content_thread_header_limit_uses_utf8_bytes_at_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    value: str,
    valid: bool,
) -> None:
    monkeypatch.setattr(
        reads_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, header_bytes=4),
    )
    authority, factory, provider = _ports()
    response = EmailContentBatchResponse(
        emails=[_body("1").model_copy(update={field_name: value})],
        requested_count=1,
        retrieved_count=1,
        failed_ids=[],
    )
    provider.get_content = AsyncMock(return_value=response)
    service = EmailContentService(authority, factory, Mock())

    if valid:
        assert await service.execute(GetEmailContentQuery("work", ("1",))) == response
    else:
        with pytest.raises(ReadProviderError, match="thread header exceeds"):
            await service.execute(GetEmailContentQuery("work", ("1",)))


@pytest.mark.asyncio
@pytest.mark.parametrize(("value", "valid"), [("éé", True), ("ééa", False)])
async def test_content_thread_headers_count_toward_aggregate_header_limit(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    valid: bool,
) -> None:
    authority, factory, provider = _ports()
    email = _body("1")
    base_header_bytes = sum(
        len(item.encode("utf-8"))
        for item in (
            email.email_id,
            email.message_id or "",
            email.subject,
            email.sender,
            *email.to,
            *email.cc,
            *email.attachments,
        )
    )
    monkeypatch.setattr(
        reads_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, header_bytes=10, aggregate_header_bytes=base_header_bytes + 4),
    )
    response = EmailContentBatchResponse(
        emails=[email.model_copy(update={"references": value})],
        requested_count=1,
        retrieved_count=1,
        failed_ids=[],
    )
    provider.get_content = AsyncMock(return_value=response)
    service = EmailContentService(authority, factory, Mock())

    if valid:
        assert await service.execute(GetEmailContentQuery("work", ("1",))) == response
    else:
        with pytest.raises(ReadProviderError, match="headers exceed"):
            await service.execute(GetEmailContentQuery("work", ("1",)))


@pytest.mark.asyncio
@pytest.mark.parametrize(("value", "valid"), [("é", True), ("éa", False)])
async def test_selected_headers_count_toward_aggregate_limit_before_marking(
    monkeypatch: pytest.MonkeyPatch, value: str, valid: bool
) -> None:
    authority, factory, provider = _ports()
    email = _body("1")
    base_header_bytes = sum(
        len(item.encode("utf-8"))
        for item in (email.email_id, email.subject, email.sender, *email.to, *email.cc, *email.attachments)
    )
    monkeypatch.setattr(
        reads_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, aggregate_header_bytes=base_header_bytes + len("X-Test") + 2),
    )
    email.headers = [EmailHeaderObservation(name="X-Test", value=value)]
    response = EmailContentBatchResponse(emails=[email], requested_count=1, retrieved_count=1, failed_ids=[])
    provider.get_content = AsyncMock(return_value=response)
    mark = Mock(execute=AsyncMock(return_value=BatchMutationOutcome(outcomes=[])))
    service = EmailContentService(authority, factory, mark)
    query = GetEmailContentQuery("work", ("1",), mark_as_read=True, include_headers=("X-Test",))

    if valid:
        assert await service.execute(query) == response
        mark.execute.assert_awaited_once()
    else:
        with pytest.raises(ReadProviderError, match="headers exceed"):
            await service.execute(query)
        mark.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(("failed_count", "valid"), [(1, True), (2, True), (3, False)])
async def test_content_warning_count_limit_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    failed_count: int,
    valid: bool,
) -> None:
    monkeypatch.setattr(
        reads_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, warning_items=2),
    )
    authority, factory, provider = _ports()
    response = EmailContentBatchResponse(
        emails=[],
        requested_count=failed_count,
        retrieved_count=0,
        failed_ids=[str(uid) for uid in range(1, failed_count + 1)],
    )
    provider.get_content = AsyncMock(return_value=response)
    service = EmailContentService(authority, factory, Mock())
    query = GetEmailContentQuery("work", tuple(response.failed_ids))

    if valid:
        assert await service.execute(query) == response
    else:
        with pytest.raises(ReadProviderError, match="failed ID count"):
            await service.execute(query)


@pytest.mark.asyncio
@pytest.mark.parametrize(("ceiling_delta", "valid"), [(1, True), (0, True), (-1, False)])
async def test_content_serialized_result_limit_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    ceiling_delta: int,
    valid: bool,
) -> None:
    authority, factory, provider = _ports()
    response = EmailContentBatchResponse(
        emails=[],
        requested_count=1,
        retrieved_count=0,
        failed_ids=["1"],
    )
    provider.get_content = AsyncMock(return_value=response)
    serialized_size = len(response.model_dump_json().encode("utf-8"))
    monkeypatch.setattr(
        limits_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, serialized_response_bytes=serialized_size + ceiling_delta),
    )
    service = EmailContentService(authority, factory, Mock())

    if valid:
        assert await service.execute(GetEmailContentQuery("work", ("1",))) == response
    else:
        with pytest.raises(ReadProviderError, match="serialized content"):
            await service.execute(GetEmailContentQuery("work", ("1",)))


@pytest.mark.asyncio
@pytest.mark.parametrize("workflow", ["mailboxes", "content", "attachment"])
async def test_read_provider_calls_have_application_deadline(monkeypatch, workflow: str) -> None:
    monkeypatch.setattr(
        reads_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, provider_timeout_seconds=0.001),
    )
    authority, factory, provider = _ports(initial=_account(downloads=True), fresh=_account(downloads=True))

    async def hang(*_args, **_kwargs):
        await asyncio.Event().wait()

    if workflow == "mailboxes":
        provider.list_mailboxes = hang
        operation = MailboxDiscoveryService(authority, factory).execute(ListMailboxesQuery("work"))
    elif workflow == "content":
        provider.get_content = hang
        mark_read = Mock()
        mark_read.execute = AsyncMock()
        operation = EmailContentService(authority, factory, mark_read).execute(GetEmailContentQuery("work", ("1",)))
    else:
        provider.fetch_attachment = hang
        artifacts = Mock()
        artifacts.preflight = AsyncMock()
        artifacts.write = AsyncMock()
        operation = AttachmentDownloadService(authority, factory, artifacts).execute(
            DownloadAttachmentCommand("work", "1", "document.pdf", "downloads/document.pdf")
        )

    with pytest.raises(ReadProviderError, match="timed out"):
        await operation


@pytest.mark.asyncio
async def test_oversized_mixed_batch_with_decrypted_content_never_spills_or_marks(monkeypatch) -> None:
    enabled = replace(_account(), enable_pgp_decryption=True)
    authority, factory, provider = _ports(initial=enabled)
    provider.get_content = AsyncMock(
        return_value=EmailContentBatchResponse(
            emails=[_body("1"), _body("2").model_copy(update={"pgp_status": "decrypted"})],
            requested_count=2,
            retrieved_count=2,
            failed_ids=[],
        )
    )
    monkeypatch.setattr(limits_module, "APPLICATION_LIMITS", replace(APPLICATION_LIMITS, serialized_response_bytes=100))
    spills = Mock(write=AsyncMock())
    mark = Mock(execute=AsyncMock())
    service = EmailContentService(authority, factory, mark, spills)
    with pytest.raises(ReadProviderError, match="limit_exceeded: reduce the batch or body window"):
        await service.execute(GetEmailContentQuery("work", ("1", "2"), mark_as_read=True))
    spills.write.assert_not_awaited()
    mark.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("decrypted", [False, True])
async def test_calendar_events_count_against_batch_spill_budget(monkeypatch, decrypted) -> None:
    account = replace(_account(), enable_pgp_decryption=decrypted)
    authority, factory, provider = _ports(initial=account)
    email = _body("1").model_copy(update={"pgp_status": "decrypted" if decrypted else None})
    response = EmailContentBatchResponse(emails=[email], requested_count=1, retrieved_count=1, failed_ids=[])
    assert "calendar_events" not in email.model_dump(mode="json")
    original_size = len(response.model_dump_json().encode("utf-8"))
    event = CalendarEvent(description="d" * APPLICATION_LIMITS.calendar_description_chars)
    email.calendar_events = [event]
    data = response.model_dump_json().encode("utf-8")
    ceiling = original_size + 512
    assert original_size < ceiling < len(data)
    monkeypatch.setattr(
        limits_module, "APPLICATION_LIMITS", replace(APPLICATION_LIMITS, serialized_response_bytes=ceiling)
    )
    provider.get_content = AsyncMock(return_value=response)
    spill = Mock(write=AsyncMock(return_value=LargeResultReference("/private/content.json", len(data), "test-digest")))
    mark = Mock(execute=AsyncMock())
    service = EmailContentService(authority, factory, mark, spill)
    if decrypted:
        with pytest.raises(ReadProviderError, match="limit_exceeded: reduce the batch or body window"):
            await service.execute(GetEmailContentQuery("work", ("1",), mark_as_read=True))
        spill.write.assert_not_awaited()
    else:
        result = await service.execute(GetEmailContentQuery("work", ("1",)))
        assert result.content_omitted and result.output_bytes == len(data)
        spill.write.assert_awaited_once_with(prefix="email-content", content=data)
    mark.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("decrypted", [False, True])
async def test_html_can_trigger_spill_but_a_mixed_batch_with_decrypted_content_never_spills(
    monkeypatch, decrypted
) -> None:
    account = replace(_account(), enable_pgp_decryption=decrypted)
    authority, factory, provider = _ports(initial=account)
    ordinary, other = _body("1"), _body("2")
    if decrypted:
        other.pgp_status = "decrypted"
    response = EmailContentBatchResponse(emails=[ordinary, other], requested_count=2, retrieved_count=2, failed_ids=[])
    inline_limit = len(response.model_dump_json().encode("utf-8"))
    ordinary.html_body = "<p>Formatted</p>"
    serialized = response.model_dump_json().encode("utf-8")
    monkeypatch.setattr(
        limits_module, "APPLICATION_LIMITS", replace(APPLICATION_LIMITS, serialized_response_bytes=inline_limit)
    )
    provider.get_content = AsyncMock(return_value=response)
    spill = Mock(write=AsyncMock(return_value=LargeResultReference("/private/content.json", len(serialized), "digest")))
    mark = Mock(execute=AsyncMock())
    service = EmailContentService(authority, factory, mark, spill)
    query = GetEmailContentQuery("work", ("1", "2"), include_html=True, mark_as_read=decrypted)

    if decrypted:
        with pytest.raises(ReadProviderError, match="limit_exceeded: reduce the batch or body window"):
            await service.execute(query)
        spill.write.assert_not_awaited()
    else:
        result = await service.execute(query)
        assert result.content_omitted and result.emails == []
        spill.write.assert_awaited_once_with(prefix="email-content", content=serialized)
    mark.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_unavailable_decryption_keeps_explicit_mark_read_semantics() -> None:
    authority, factory, provider = _ports()
    provider.get_content = AsyncMock(
        return_value=EmailContentBatchResponse(
            emails=[_body("1").model_copy(update={"pgp_status": "unavailable", "body": ""})],
            requested_count=1,
            retrieved_count=1,
            failed_ids=[],
        )
    )
    mark = Mock(execute=AsyncMock(return_value=BatchMutationOutcome((TargetMutationOutcome("1", "succeeded"),))))
    response = await EmailContentService(authority, factory, mark).execute(
        GetEmailContentQuery("work", ("1",), mark_as_read=True)
    )
    assert response.retrieved_count == 1
    assert mark.execute.await_args.args[0].email_ids == ("1",)
    assert "pgp_status" not in _body("2").model_dump()
