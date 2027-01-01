import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import BlobResourceContents, CallToolResult, EmbeddedResource, TextContent

from mcp_email_server import app as app_module
from mcp_email_server.app import (
    archive_emails,
    delete_emails,
    download_attachment,
    forward_email,
    get_attachment_content,
    get_emails_content,
    list_allowed_recipients,
    list_allowed_senders,
    list_available_accounts,
    list_email_tags,
    list_emails_metadata,
    list_mailboxes,
    mark_emails_as_read,
    move_emails,
    save_to_mailbox,
    send_email,
    set_email_flags,
    set_email_tags,
)
from mcp_email_server.application import limits as limits_module
from mcp_email_server.application.accounts import AvailableAccount, EffectiveConfiguration
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.mutations import (
    AppendMutationOutcome,
    ArchiveMutationOutcome,
    BatchMutationOutcome,
    MoveMutationOutcome,
    MutationStatus,
    RecipientPolicyDeniedError,
    SendMutationOutcome,
    SentCopyMutationOutcome,
    SetEmailFlagsCommand,
    SetEmailTagsCommand,
    TargetMutationOutcome,
)
from mcp_email_server.application.reads import AttachmentPayload
from mcp_email_server.config import EmailServer, EmailSettings, ProviderSettings
from mcp_email_server.emails.models import (
    AttachmentDownloadResponse,
    EmailBodyResponse,
    EmailContentBatchResponse,
    EmailMetadata,
    EmailMetadataPageResponse,
    MailboxInfo,
)
from mcp_email_server.emails.mutation_results import SOURCE_MARK_WARNING, DraftMutationResult, SourceMarkStatus
from mcp_email_server.emails.revision import DraftConflictError
from mcp_email_server.imap_keywords import ImapKeywordTag

# RFC 5322 msg-id shape, as an external journal would look for it in the response.


def _batch_outcome(
    succeeded: tuple[str, ...] = (),
    failed: tuple[str, ...] = (),
    unknown: tuple[str, ...] = (),
) -> BatchMutationOutcome:
    return BatchMutationOutcome((
        *(TargetMutationOutcome(target, "succeeded") for target in succeeded),
        *(TargetMutationOutcome(target, "failed") for target in failed),
        *(TargetMutationOutcome(target, "unknown") for target in unknown),
    ))


class TestMcpTools:
    @pytest.mark.asyncio
    async def test_list_available_accounts(self):
        """Test list_available_accounts MCP tool."""
        # Create test accounts
        email_settings = EmailSettings(
            account_name="test_email",
            full_name="Test User",
            email_address="test@example.com",
            incoming=EmailServer(
                user_name="test_user",
                password="test_password",
                host="imap.example.com",
                port=993,
                use_ssl=True,
            ),
            outgoing=EmailServer(
                user_name="test_user",
                password="test_password",
                host="smtp.example.com",
                port=465,
                use_ssl=True,
            ),
        )

        provider_settings = ProviderSettings(
            account_name="test_provider",
            provider_name="test",
            api_key="test_key",
        )

        with patch(
            "mcp_email_server.app.list_effective_accounts",
            return_value=[
                AvailableAccount(
                    account_name=email_settings.account_name,
                    account_type="email",
                    description=email_settings.description,
                    email_address=email_settings.email_address,
                    can_receive=True,
                    can_send=True,
                    allowed_mutations=["append", "delete", "draft", "organize", "send"],
                ),
                AvailableAccount(
                    account_name=provider_settings.account_name,
                    account_type="provider",
                    description=provider_settings.description,
                    can_receive=False,
                    can_send=False,
                ),
            ],
        ) as list_accounts:
            result = await list_available_accounts()

        assert [account.model_dump(mode="json") for account in result] == [
            {
                "account_name": "test_email",
                "account_type": "email",
                "description": "",
                "email_address": "test@example.com",
                "allowed_from_addresses": [],
                "can_receive": True,
                "can_send": True,
                "allowed_mutations": ["append", "delete", "draft", "organize", "send"],
            },
            {
                "account_name": "test_provider",
                "account_type": "provider",
                "description": "",
                "email_address": None,
                "allowed_from_addresses": [],
                "can_receive": False,
                "can_send": False,
                "allowed_mutations": [],
            },
        ]
        list_accounts.assert_called_once_with()

    @pytest.mark.asyncio
    async def test_list_emails_metadata(self):
        """Test list_emails_metadata MCP tool."""
        # Create test data
        now = datetime.now(UTC)
        email_metadata = EmailMetadata(
            email_id="12345",
            subject="Test Subject",
            sender="sender@example.com",
            to=["recipient@example.com"],
            date=now,
        )

        email_metadata_page = EmailMetadataPageResponse(
            page=1,
            page_size=10,
            before=now,
            since=None,
            subject="Test",
            emails=[email_metadata],
            total=1,
        )

        mock_query = AsyncMock(return_value=email_metadata_page)

        with patch("mcp_email_server.app.list_email_metadata", mock_query):
            # Call the function
            result = await list_emails_metadata(
                account_name="test_account",
                page=1,
                page_size=10,
                before=now,
                since=None,
                subject="Test",
                from_address="sender@example.com",
                to_address=None,
            )

            # Verify the result
            assert result == email_metadata_page
            assert result.page == 1
            assert result.page_size == 10
            assert result.before == now
            assert result.subject == "Test"
            assert len(result.emails) == 1
            assert result.emails[0].subject == "Test Subject"
            assert result.emails[0].email_id == "12345"

            mock_query.assert_awaited_once()
            query = mock_query.await_args.args[0]
            assert query.account_name == "test_account"
            assert query.page == 1
            assert query.page_size == 10
            assert query.before == now
            assert query.subject == "Test"
            assert query.from_address == "sender@example.com"
            assert query.mailbox == "INBOX"

    @pytest.mark.asyncio
    async def test_list_emails_metadata_with_mailbox(self):
        """Test list_emails_metadata MCP tool with custom mailbox."""
        now = datetime.now(UTC)
        email_metadata = EmailMetadata(
            email_id="12345",
            subject="Sent Subject",
            sender="me@example.com",
            to=["recipient@example.com"],
            date=now,
        )

        email_metadata_page = EmailMetadataPageResponse(
            page=1,
            page_size=10,
            before=None,
            since=None,
            subject=None,
            emails=[email_metadata],
            total=1,
        )

        mock_query = AsyncMock(return_value=email_metadata_page)

        with patch("mcp_email_server.app.list_email_metadata", mock_query):
            result = await list_emails_metadata(
                account_name="test_account",
                mailbox="Sent",
            )

            assert result == email_metadata_page
            mock_query.assert_awaited_once()
            assert mock_query.await_args.args[0].mailbox == "Sent"

    @pytest.mark.asyncio
    async def test_get_emails_content_single(self):
        """Test get_emails_content MCP tool with single email."""
        # Create test data
        now = datetime.now(UTC)
        email_body = EmailBodyResponse(
            email_id="12345",
            subject="Test Subject",
            sender="sender@example.com",
            to=["recipient@example.com"],
            date=now,
            body="This is the test email body content.",
            attachments=["attachment1.pdf"],
        )

        batch_response = EmailContentBatchResponse(
            emails=[email_body],
            requested_count=1,
            retrieved_count=1,
            failed_ids=[],
        )

        query_handler = AsyncMock(return_value=batch_response)

        with patch("mcp_email_server.app.get_email_content_query", query_handler):
            # Call the function
            result = await get_emails_content(
                account_name="test_account",
                email_ids=["12345"],
            )

            # Verify the result
            assert result == batch_response
            assert result.requested_count == 1
            assert result.retrieved_count == 1
            assert len(result.failed_ids) == 0
            assert len(result.emails) == 1
            assert result.emails[0].email_id == "12345"
            assert result.emails[0].subject == "Test Subject"

            query_handler.assert_awaited_once()
            query = query_handler.await_args.args[0]
            assert query.email_ids == ("12345",)
            assert query.mailbox == "INBOX"
            assert query.mark_as_read is False

    @pytest.mark.asyncio
    async def test_get_emails_content_batch(self):
        """Test get_emails_content MCP tool with multiple emails."""
        # Create test data
        now = datetime.now(UTC)
        email1 = EmailBodyResponse(
            email_id="12345",
            subject="Test Subject 1",
            sender="sender1@example.com",
            to=["recipient@example.com"],
            date=now,
            body="This is the first test email body content.",
            attachments=[],
        )

        email2 = EmailBodyResponse(
            email_id="12346",
            subject="Test Subject 2",
            sender="sender2@example.com",
            to=["recipient@example.com"],
            date=now,
            body="This is the second test email body content.",
            attachments=["attachment1.pdf"],
        )

        batch_response = EmailContentBatchResponse(
            emails=[email1, email2],
            requested_count=3,
            retrieved_count=2,
            failed_ids=["12347"],
        )

        query_handler = AsyncMock(return_value=batch_response)

        with patch("mcp_email_server.app.get_email_content_query", query_handler):
            # Call the function
            result = await get_emails_content(
                account_name="test_account",
                email_ids=["12345", "12346", "12347"],
            )

            # Verify the result
            assert result == batch_response
            assert result.requested_count == 3
            assert result.retrieved_count == 2
            assert len(result.failed_ids) == 1
            assert result.failed_ids[0] == "12347"
            assert len(result.emails) == 2
            assert result.emails[0].email_id == "12345"
            assert result.emails[1].email_id == "12346"

            query = query_handler.await_args.args[0]
            assert query.email_ids == ("12345", "12346", "12347")
            assert query.mailbox == "INBOX"

    @pytest.mark.asyncio
    async def test_get_emails_content_with_mailbox(self):
        """Test get_emails_content MCP tool with custom mailbox."""
        now = datetime.now(UTC)
        email_body = EmailBodyResponse(
            email_id="12345",
            subject="Sent Subject",
            sender="me@example.com",
            to=["recipient@example.com"],
            date=now,
            body="This is a sent email.",
            attachments=[],
        )

        batch_response = EmailContentBatchResponse(
            emails=[email_body],
            requested_count=1,
            retrieved_count=1,
            failed_ids=[],
        )

        query_handler = AsyncMock(return_value=batch_response)

        with patch("mcp_email_server.app.get_email_content_query", query_handler):
            result = await get_emails_content(
                account_name="test_account",
                email_ids=["12345"],
                mailbox="Sent",
            )

            assert result == batch_response
            assert query_handler.await_args.args[0].mailbox == "Sent"

    @pytest.mark.asyncio
    async def test_complete_mcp_catalog_matches_exact_fixture(self):
        """Names, descriptions, schemas, annotations, prompts, and resources stay explicit."""
        actual = {
            "tools": [tool.model_dump(mode="json", exclude_none=True) for tool in await app_module.mcp.list_tools()],
            "resources": [
                resource.model_dump(mode="json", exclude_none=True)
                for resource in await app_module.mcp.list_resources()
            ],
            "resource_templates": [
                template.model_dump(mode="json", exclude_none=True)
                for template in await app_module.mcp.list_resource_templates()
            ],
            "prompts": [
                prompt.model_dump(mode="json", exclude_none=True) for prompt in await app_module.mcp.list_prompts()
            ],
        }
        expected = json.loads((Path(__file__).parent / "fixtures" / "mcp_catalog.json").read_text(encoding="utf-8"))

        assert actual == expected
        assert "add_email_account" not in {tool["name"] for tool in actual["tools"]}

    @pytest.mark.asyncio
    async def test_mcp_schemas_advertise_central_string_and_collection_limits(self):
        tools = {tool.name: tool.inputSchema["properties"] for tool in await app_module.mcp.list_tools()}
        for properties in tools.values():
            account_name = properties.get("account_name")
            if account_name is not None:
                if "anyOf" in account_name:
                    account_name = next(item for item in account_name["anyOf"] if item.get("type") == "string")
                assert account_name["maxLength"] == APPLICATION_LIMITS.account_name_bytes

        content_ids = tools["get_emails_content"]["email_ids"]
        assert content_ids["maxItems"] == APPLICATION_LIMITS.content_email_ids
        assert content_ids["items"]["maxLength"] == len(str(APPLICATION_LIMITS.maximum_imap_uid))
        for tool_name in (
            "delete_emails",
            "set_email_flags",
            "mark_emails_as_read",
            "move_emails",
            "archive_emails",
        ):
            ids = tools[tool_name]["email_ids"]
            assert ids["maxItems"] == APPLICATION_LIMITS.mutation_uids
            assert ids["items"]["maxLength"] == len(str(APPLICATION_LIMITS.maximum_imap_uid))

        send = tools["send_email"]
        assert send["to"]["maxItems"] == APPLICATION_LIMITS.recipients
        assert send["to"]["items"]["maxLength"] == APPLICATION_LIMITS.address_bytes
        assert send["attachments"]["anyOf"][0]["maxItems"] == APPLICATION_LIMITS.attachments
        assert send["attachments"]["anyOf"][0]["items"]["maxLength"] == APPLICATION_LIMITS.attachment_path_bytes
        assert send["subject"]["maxLength"] == APPLICATION_LIMITS.subject_bytes
        assert send["body"]["anyOf"][0]["maxLength"] == APPLICATION_LIMITS.body_bytes
        assert send["html_body"]["anyOf"][0]["maxLength"] == APPLICATION_LIMITS.body_bytes
        assert "html" not in send
        forward = tools["forward_email"]
        assert forward["email_id"]["maxLength"] == len(str(APPLICATION_LIMITS.maximum_imap_uid))
        assert forward["to"]["maxItems"] == APPLICATION_LIMITS.recipients
        assert forward["to"]["items"]["maxLength"] == APPLICATION_LIMITS.address_bytes
        for addresses in ("cc", "bcc"):
            assert forward[addresses]["anyOf"][0]["maxItems"] == APPLICATION_LIMITS.recipients
            assert forward[addresses]["anyOf"][0]["items"]["maxLength"] == APPLICATION_LIMITS.address_bytes
        assert forward["source_mailbox"]["maxLength"] == APPLICATION_LIMITS.mailbox_bytes
        assert forward["body"]["maxLength"] == APPLICATION_LIMITS.body_bytes
        # The subject is derived from the source message, so the tool exposes no subject input.
        assert "subject" not in forward
        flags = tools["save_to_mailbox"]["flags"]["anyOf"][0]
        assert flags["maxItems"] == APPLICATION_LIMITS.flags
        assert flags["items"]["maxLength"] == APPLICATION_LIMITS.flag_bytes
        mutable_flags = tools["set_email_flags"]["flags"]
        assert mutable_flags["minItems"] == 1
        assert mutable_flags["maxItems"] == 4
        assert mutable_flags["items"]["enum"] == [r"\Seen", r"\Flagged", r"\Answered", r"\Draft"]
        assert tools["set_email_flags"]["operation"]["enum"] == ["add", "remove"]
        metadata = tools["list_emails_metadata"]
        assert "semantic_tags" in metadata
        assert "provider_keywords" not in metadata
        mutable_tags = tools["set_email_tags"]
        assert mutable_tags["operation"]["enum"] == ["add", "remove"]
        assert mutable_tags["tags"]["minItems"] == 1

    @pytest.mark.asyncio
    async def test_send_email(self):
        """Test send_email MCP tool."""
        command_handler = AsyncMock(
            return_value=SendMutationOutcome(
                delivery=tuple(
                    TargetMutationOutcome(address, "succeeded")
                    for address in ("recipient@example.com", "cc@example.com", "bcc@example.com")
                ),
                sent_copy=SentCopyMutationOutcome("skipped"),
            )
        )
        with patch("mcp_email_server.app.send_email_command", command_handler):
            result = await send_email(
                account_name="test_account",
                to=["recipient@example.com"],
                subject="Test Subject",
                body="Test Body",
                cc=["cc@example.com"],
                bcc=["bcc@example.com"],
            )

        assert [(item.target, item.status) for item in result.delivery] == [
            ("recipient@example.com", "succeeded"),
            ("cc@example.com", "succeeded"),
            ("bcc@example.com", "succeeded"),
        ]
        command = command_handler.await_args.args[0]
        assert command.recipients == ("recipient@example.com",)
        assert command.cc == ("cc@example.com",)
        assert command.bcc == ("bcc@example.com",)

    @pytest.mark.asyncio
    async def test_delete_emails(self):
        command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("12345", "12346")))
        with patch("mcp_email_server.app.delete_emails_command", command_handler):
            result = await delete_emails("test_account", ["12345", "12346"])
        assert result == "Successfully deleted 2 email(s)"
        assert command_handler.await_args.args[0].mailbox == "INBOX"

    @pytest.mark.asyncio
    async def test_delete_emails_with_failures(self):
        command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("12345",), failed=("12346", "12347")))
        with patch("mcp_email_server.app.delete_emails_command", command_handler):
            result = await delete_emails("test_account", ["12345", "12346", "12347"])
        assert result == "Delete result [succeeded: 12345; failed: 12346, 12347]"

    @pytest.mark.asyncio
    async def test_delete_emails_with_mailbox(self):
        command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("12345",)))
        with patch("mcp_email_server.app.delete_emails_command", command_handler):
            result = await delete_emails("test_account", ["12345"], "Trash")
        assert result == "Successfully deleted 1 email(s)"
        assert command_handler.await_args.args[0].mailbox == "Trash"

    @pytest.mark.asyncio
    async def test_mark_emails_as_read(self):
        command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("12345", "12346")))
        with patch("mcp_email_server.app.mark_read_command", command_handler):
            result = await mark_emails_as_read("test_account", ["12345", "12346"])
        assert result == "Successfully marked 2 email(s) as read"

    @pytest.mark.asyncio
    async def test_mark_emails_as_read_with_failures(self):
        command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("12345",), failed=("12346",)))
        with patch("mcp_email_server.app.mark_read_command", command_handler):
            result = await mark_emails_as_read("test_account", ["12345", "12346"])
        assert result == "Mark-read result [succeeded: 12345; failed: 12346]"

    @pytest.mark.asyncio
    async def test_mark_emails_as_read_with_mailbox(self):
        command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("12345",)))
        with patch("mcp_email_server.app.mark_read_command", command_handler):
            result = await mark_emails_as_read("test_account", ["12345"], "Sent")
        assert result == "Successfully marked 1 email(s) as read"
        assert command_handler.await_args.args[0].mailbox == "Sent"

    @pytest.mark.asyncio
    async def test_download_attachment_maps_application_command(self):
        attachment_response = AttachmentDownloadResponse(
            email_id="12345",
            attachment_name="document.pdf",
            mime_type="application/pdf",
            size=1024,
            saved_path="/var/downloads/document.pdf",
        )
        command_handler = AsyncMock(return_value=attachment_response)

        with patch("mcp_email_server.app.download_attachment_command", command_handler):
            result = await download_attachment(
                account_name="test_account",
                email_id="12345",
                attachment_name="document.pdf",
                save_path="/var/downloads/document.pdf",
            )

        assert result == attachment_response
        command = command_handler.await_args.args[0]
        assert command.email_id == "12345"
        assert command.attachment_name == "document.pdf"
        assert command.save_path == "/var/downloads/document.pdf"
        assert command.mailbox is None

    @pytest.mark.asyncio
    async def test_download_attachment_allows_default_destination(self):
        attachment_response = AttachmentDownloadResponse(
            email_id="12345",
            attachment_name="document.pdf",
            mime_type="application/pdf",
            size=1024,
            saved_path="/home/user/Downloads/mcp-email-server/document-abcd.pdf",
        )
        command_handler = AsyncMock(return_value=attachment_response)

        with patch("mcp_email_server.app.download_attachment_command", command_handler):
            result = await download_attachment(
                account_name="test_account",
                email_id="12345",
                attachment_name="document.pdf",
            )

        assert result == attachment_response
        command = command_handler.await_args.args[0]
        assert command.save_path is None
        assert command.mailbox is None

    @pytest.mark.asyncio
    async def test_send_email_with_reply_headers(self):
        command_handler = AsyncMock(
            return_value=SendMutationOutcome(
                (TargetMutationOutcome("recipient@example.com", "succeeded"),),
                SentCopyMutationOutcome("skipped"),
            )
        )
        with patch("mcp_email_server.app.send_email_command", command_handler):
            result = await send_email(
                account_name="test",
                to=["recipient@example.com"],
                subject="Re: Test",
                body="Reply body",
                in_reply_to="<original@example.com>",
                references="<original@example.com>",
            )

        command = command_handler.await_args.args[0]
        assert command.in_reply_to == "<original@example.com>"
        assert command.references == "<original@example.com>"
        assert result.delivery[0].target == "recipient@example.com"

    @pytest.mark.asyncio
    async def test_get_emails_content_maps_application_query_and_preserves_thread_headers(self):
        response = EmailContentBatchResponse(
            emails=[
                EmailBodyResponse(
                    email_id="123",
                    message_id="<test@example.com>",
                    in_reply_to="<parent@example.com>",
                    references="<root@example.com> <parent@example.com>",
                    subject="Test",
                    sender="sender@example.com",
                    to=["recipient@example.com"],
                    date=datetime.now(UTC),
                    body="Test body",
                    attachments=[],
                )
            ],
            requested_count=1,
            retrieved_count=1,
            failed_ids=[],
        )
        query_handler = AsyncMock(return_value=response)

        with patch("mcp_email_server.app.get_email_content_query", query_handler):
            result = await get_emails_content(
                account_name="test",
                email_ids=["123"],
                mark_as_read=True,
            )

        assert result.emails[0].message_id == "<test@example.com>"
        assert result.emails[0].in_reply_to == "<parent@example.com>"
        assert result.emails[0].references == "<root@example.com> <parent@example.com>"
        query = query_handler.await_args.args[0]
        assert query.account_name == "test"
        assert query.email_ids == ("123",)
        assert query.mark_as_read is True
        assert query.mailbox == "INBOX"

    @pytest.mark.asyncio
    async def test_get_emails_content_adapter_preserves_large_compatible_batch(self):
        email_ids = [str(index) for index in range(1, 103)]
        response = EmailContentBatchResponse(
            emails=[], requested_count=len(email_ids), retrieved_count=0, failed_ids=email_ids
        )
        query_handler = AsyncMock(return_value=response)

        with patch("mcp_email_server.app.get_email_content_query", query_handler):
            await get_emails_content("test", email_ids, mark_as_read=True)

        assert query_handler.await_args.args[0].email_ids == tuple(email_ids)

    @pytest.mark.asyncio
    async def test_get_emails_content_body_offset_and_max_body_length(self):
        response = EmailContentBatchResponse(emails=[], requested_count=1, retrieved_count=0, failed_ids=["123"])
        query_handler = AsyncMock(return_value=response)

        with patch("mcp_email_server.app.get_email_content_query", query_handler):
            await get_emails_content(
                account_name="test",
                email_ids=["123"],
                body_offset=4000,
                max_body_length=2000,
            )

        query = query_handler.await_args.args[0]
        assert query.body_offset == 4000
        assert query.max_body_length == 2000

    @pytest.mark.asyncio
    async def test_move_emails(self):
        command_handler = AsyncMock(
            return_value=MoveMutationOutcome(_batch_outcome(succeeded=("12345", "12346")), "Archive")
        )
        with patch("mcp_email_server.app.move_emails_command", command_handler):
            result = await move_emails("test_account", ["12345", "12346"], "Archive")
        assert result == "Successfully moved 2 email(s) to Archive"
        assert command_handler.await_args.args[0].source_mailbox == "INBOX"

    @pytest.mark.asyncio
    async def test_archive_emails(self):
        command_handler = AsyncMock(
            return_value=ArchiveMutationOutcome(_batch_outcome(succeeded=("12345", "12346")), "Archive")
        )
        with patch("mcp_email_server.app.archive_emails_command", command_handler):
            result = await archive_emails("test_account", ["12345", "12346"])
        assert result == "Successfully archived 2 email(s) to Archive"

    @pytest.mark.asyncio
    async def test_archive_emails_with_failures(self):
        command_handler = AsyncMock(
            return_value=ArchiveMutationOutcome(
                _batch_outcome(succeeded=("12345",), failed=("12346",)),
                "[Gmail]/All Mail",
            )
        )
        with patch("mcp_email_server.app.archive_emails_command", command_handler):
            result = await archive_emails("test_account", ["12345", "12346"])
        assert result == ("Archive result [succeeded: 12345; failed: 12346; mailbox: [Gmail]/All Mail]")

    @pytest.mark.asyncio
    async def test_move_emails_with_source_mailbox(self):
        command_handler = AsyncMock(return_value=MoveMutationOutcome(_batch_outcome(succeeded=("12345",)), "INBOX"))
        with patch("mcp_email_server.app.move_emails_command", command_handler):
            result = await move_emails("test_account", ["12345"], "INBOX", "Trash")
        assert result == "Successfully moved 1 email(s) to INBOX"
        assert command_handler.await_args.args[0].source_mailbox == "Trash"

    @pytest.mark.asyncio
    async def test_move_emails_with_failures(self):
        command_handler = AsyncMock(
            return_value=MoveMutationOutcome(_batch_outcome(succeeded=("12345",), failed=("12346", "12347")), "Archive")
        )
        with patch("mcp_email_server.app.move_emails_command", command_handler):
            result = await move_emails("test_account", ["12345", "12346", "12347"], "Archive")
        assert result == "Move result [succeeded: 12345; failed: 12346, 12347]"

    @pytest.mark.asyncio
    async def test_list_mailboxes(self):
        mailboxes = [
            MailboxInfo(name="INBOX", delimiter="/", flags=["\\HasChildren"]),
            MailboxInfo(name="Sent", delimiter="/", flags=["\\Sent", "\\HasNoChildren"]),
            MailboxInfo(name="Drafts", delimiter="/", flags=["\\Drafts", "\\HasNoChildren"]),
            MailboxInfo(name="Trash", delimiter="/", flags=["\\Trash", "\\HasNoChildren"]),
            MailboxInfo(name="Archive", delimiter="/", flags=["\\HasNoChildren"]),
        ]
        query_handler = AsyncMock(return_value=mailboxes)

        with patch("mcp_email_server.app.list_mailboxes_query", query_handler):
            result = await list_mailboxes(account_name="test_account")

        assert result == mailboxes
        query = query_handler.await_args.args[0]
        assert query.account_name == "test_account"
        assert query.pattern == "*"
        assert query.reference == ""

    @pytest.mark.asyncio
    async def test_list_mailboxes_with_pattern(self):
        mailboxes = [
            MailboxInfo(name="INBOX.Clients", delimiter=".", flags=["\\HasNoChildren"]),
            MailboxInfo(name="INBOX.Projects", delimiter=".", flags=["\\HasNoChildren"]),
        ]
        query_handler = AsyncMock(return_value=mailboxes)

        with patch("mcp_email_server.app.list_mailboxes_query", query_handler):
            result = await list_mailboxes(account_name="test_account", pattern="INBOX.*")

        assert result == mailboxes
        assert query_handler.await_args.args[0].pattern == "INBOX.*"

    @pytest.mark.asyncio
    async def test_list_allowed_recipients_returns_selected_authority_policy(self):
        configuration = EffectiveConfiguration(
            accounts=(),
            allowed_recipients=("alice@example.com", "bob@example.com"),
            allowed_senders=(),
        )
        with patch("mcp_email_server.app.effective_configuration", return_value=configuration):
            result = await list_allowed_recipients()
        assert result == ["alice@example.com", "bob@example.com"]

    @pytest.mark.asyncio
    async def test_send_email_no_allowlist_allows_any_recipient(self):
        command_handler = AsyncMock(
            return_value=SendMutationOutcome(
                (TargetMutationOutcome("anyone@example.com", "succeeded"),),
                SentCopyMutationOutcome("skipped"),
            )
        )
        with (
            patch("mcp_email_server.app.send_email_command", command_handler),
        ):
            result = await send_email(account_name="test", to=["anyone@example.com"], subject="S", body="B")
        assert result.delivery[0].target == "anyone@example.com"
        command_handler.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_send_email_maps_application_recipient_denial(self):
        command_handler = AsyncMock(
            side_effect=RecipientPolicyDeniedError("recipient policy denied one or more addresses")
        )
        with patch("mcp_email_server.app.send_email_command", command_handler):
            with pytest.raises(ValueError, match="not in allowlist"):
                await send_email(account_name="test", to=["mallory@evil.com"], subject="S", body="B")
        command_handler.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_send_email_does_not_mislabel_unrelated_permission_failure(self):
        command_handler = AsyncMock(side_effect=PermissionError("attachment access denied"))
        with patch("mcp_email_server.app.send_email_command", command_handler):
            with pytest.raises(PermissionError, match="attachment access denied"):
                await send_email(account_name="test", to=["allowed@example.com"], subject="S", body="B")

    @pytest.mark.asyncio
    async def test_send_email_maps_application_bcc_denial(self):
        command_handler = AsyncMock(
            side_effect=RecipientPolicyDeniedError("recipient policy denied one or more addresses")
        )
        with patch("mcp_email_server.app.send_email_command", command_handler):
            with pytest.raises(ValueError, match="not in allowlist"):
                await send_email(
                    account_name="test",
                    to=["alice@example.com"],
                    subject="S",
                    body="B",
                    bcc=["mallory@evil.com"],
                )
        command_handler.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_send_email_allows_listed_recipient_with_display_name(self):
        command_handler = AsyncMock(
            return_value=SendMutationOutcome(
                (TargetMutationOutcome("Alice <Alice@Example.com>", "succeeded"),),
                SentCopyMutationOutcome("skipped"),
            )
        )
        with (
            patch("mcp_email_server.app.send_email_command", command_handler),
        ):
            await send_email(
                account_name="test",
                to=["Alice <Alice@Example.com>"],
                subject="S",
                body="B",
            )
        command_handler.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_save_to_mailbox_maps_application_recipient_denial(self):
        command_handler = AsyncMock(
            side_effect=RecipientPolicyDeniedError("recipient policy denied one or more addresses")
        )
        with patch("mcp_email_server.app.save_to_mailbox_command", command_handler):
            with pytest.raises(ValueError, match="not in allowlist"):
                await save_to_mailbox(account_name="test", to=["mallory@evil.com"], subject="S", body="B")
        command_handler.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_save_to_mailbox_allows_listed_recipient(self):
        command_handler = AsyncMock(
            return_value=AppendMutationOutcome("succeeded", "<mid@example.com>", uid="42", mailbox="Drafts")
        )
        with (
            patch("mcp_email_server.app.save_to_mailbox_command", command_handler),
        ):
            result = await save_to_mailbox(account_name="test", to=["alice@example.com"], subject="S", body="B")
        command_handler.assert_awaited_once()
        assert result.status == "succeeded"

    @pytest.mark.asyncio
    async def test_send_email_propagates_application_packed_address_validation(self):
        command_handler = AsyncMock(
            side_effect=ValueError("each recipient value must contain exactly one email address")
        )
        with patch("mcp_email_server.app.send_email_command", command_handler):
            with pytest.raises(ValueError, match="exactly one email address"):
                await send_email(
                    account_name="test",
                    to=["alice@example.com, mallory@evil.com"],
                    subject="S",
                    body="B",
                )
        command_handler.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_save_to_mailbox_propagates_application_packed_address_validation(self):
        command_handler = AsyncMock(
            side_effect=ValueError("each recipient value must contain exactly one email address")
        )
        with patch("mcp_email_server.app.save_to_mailbox_command", command_handler):
            with pytest.raises(ValueError, match="exactly one email address"):
                await save_to_mailbox(
                    account_name="test",
                    to=["alice@example.com, mallory@evil.com"],
                    subject="S",
                    body="B",
                )
        command_handler.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_list_allowed_senders_returns_selected_authority_policy(self):
        configuration = EffectiveConfiguration(
            accounts=(),
            allowed_recipients=(),
            allowed_senders=("*@example.com", "bob@example.com"),
        )
        with patch("mcp_email_server.app.effective_configuration", return_value=configuration):
            result = await list_allowed_senders()
        assert result == ["*@example.com", "bob@example.com"]


@pytest.mark.asyncio
async def test_set_email_flags_command_dispatches_to_runtime_service() -> None:
    outcome = _batch_outcome(succeeded=("1",))
    runtime = MagicMock()
    runtime.mutations.set_flags.execute = AsyncMock(return_value=outcome)
    command = SetEmailFlagsCommand("test", ("1",), "add", (r"\Seen",))

    with patch("mcp_email_server.app.get_application_runtime", return_value=runtime):
        assert await app_module.set_email_flags_command(command) is outcome

    runtime.mutations.set_flags.execute.assert_awaited_once_with(command)


@pytest.mark.asyncio
async def test_set_email_flags_maps_command_and_formats_success() -> None:
    command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("1", "2")))
    with patch("mcp_email_server.app.set_email_flags_command", command_handler):
        result = await set_email_flags(
            "test",
            ["1", "2"],
            "remove",
            [r"\Seen", r"\Flagged"],
            "Archive",
        )

    assert result == r"Successfully removed \Seen, \Flagged from 2 email(s)"
    command = command_handler.await_args.args[0]
    assert command.account_name == "test"
    assert command.email_ids == ("1", "2")
    assert command.operation == "remove"
    assert command.flags == (r"\Seen", r"\Flagged")
    assert command.mailbox == "Archive"


@pytest.mark.asyncio
async def test_set_email_flags_formats_add_success() -> None:
    command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("1",)))
    with patch("mcp_email_server.app.set_email_flags_command", command_handler):
        result = await set_email_flags("test", ["1"], "add", [r"\Flagged"])

    assert result == r"Successfully added \Flagged to 1 email(s)"


@pytest.mark.asyncio
async def test_set_email_flags_formats_partial_and_ambiguous_outcomes() -> None:
    command_handler = AsyncMock(
        return_value=BatchMutationOutcome((
            TargetMutationOutcome("1", "succeeded"),
            TargetMutationOutcome("2", "unknown", "store-unknown"),
        ))
    )
    with patch("mcp_email_server.app.set_email_flags_command", command_handler):
        result = await set_email_flags("test", ["1", "2"], "add", [r"\Flagged"])

    assert result == "Set-flags result [succeeded: 1; unknown: 2 (store-unknown); warning: reconciliation needed]"


@pytest.mark.asyncio
async def test_mutation_tool_formats_unknown_and_reconciliation_status() -> None:
    command_handler = AsyncMock(
        return_value=BatchMutationOutcome(
            (
                TargetMutationOutcome("1", "succeeded"),
                TargetMutationOutcome("2", "unknown", "store"),
            ),
            reconciliation_needed=True,
        )
    )
    with patch("mcp_email_server.app.mark_read_command", command_handler):
        result = await mark_emails_as_read("test", ["1", "2"])

    assert result == "Mark-read result [succeeded: 1; unknown: 2 (store); warning: reconciliation needed]"


@pytest.mark.asyncio
async def test_mutation_tool_preserves_input_order_across_status_tags() -> None:
    command_handler = AsyncMock(
        return_value=BatchMutationOutcome((
            TargetMutationOutcome("1", "failed"),
            TargetMutationOutcome("2", "succeeded"),
            TargetMutationOutcome("3", "unknown", "store-unknown"),
        ))
    )
    with patch("mcp_email_server.app.mark_read_command", command_handler):
        result = await mark_emails_as_read("test", ["1", "2", "3"])

    assert result == (
        "Mark-read result [failed: 1; succeeded: 2; unknown: 3 (store-unknown); warning: reconciliation needed]"
    )


@pytest.mark.asyncio
async def test_send_tool_preserves_recipient_order_across_status_tags() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (
                TargetMutationOutcome("first@example.test", "failed", "smtp-recipient-rejected"),
                TargetMutationOutcome("second@example.test", "succeeded"),
                TargetMutationOutcome("third@example.test", "unknown", "provider-timeout"),
            ),
            SentCopyMutationOutcome("skipped"),
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email(
            "test",
            ["first@example.test", "second@example.test", "third@example.test"],
            "Subject",
            "body",
        )

    assert [(item.status, item.target, item.detail) for item in result.delivery] == [
        ("failed", "first@example.test", "smtp-recipient-rejected"),
        ("succeeded", "second@example.test", None),
        ("unknown", "third@example.test", "provider-timeout"),
    ]
    assert result.sent_copy.status == "skipped" and result.reconciliation_needed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "detail",
    ("smtp-8bitmime-required", "smtp-binarymime-unsupported", "smtp-mime-transport-invalid"),
)
async def test_send_tool_reports_safe_transport_rejection(detail: str) -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "failed", detail),),
            SentCopyMutationOutcome("skipped"),
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email("test", ["recipient@example.test"], "Subject", "body")

    assert result.delivery[0].status == "failed" and result.delivery[0].detail == detail
    assert result.sent_copy.status == "skipped"


@pytest.mark.asyncio
async def test_forward_tool_dispatches_source_selection_and_reports_success() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (
                TargetMutationOutcome("recipient@example.test", "succeeded"),
                TargetMutationOutcome("cc@example.test", "succeeded"),
            ),
            SentCopyMutationOutcome("succeeded", "Sent", "append"),
        )
    )
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        result = await forward_email(
            account_name="test_account",
            email_id="12345",
            to=["recipient@example.test"],
            source_mailbox="Archive",
            body="please review",
            cc=["cc@example.test"],
            include_attachments=False,
        )

    assert result.delivery[0].status == "succeeded" and result.delivery[0].target == "recipient@example.test"
    command = command_handler.await_args.args[0]
    assert command.account_name == "test_account"
    assert command.source_email_id == "12345"
    assert command.source_mailbox == "Archive"
    assert command.recipients == ("recipient@example.test",)
    assert command.cc == ("cc@example.test",)
    assert command.bcc == ()
    assert command.body == "please review"
    assert command.include_attachments is False
    # The forwarded subject is derived from the source message by the application layer.
    assert command.subject == ""


@pytest.mark.asyncio
async def test_forward_tool_defaults_to_inbox_with_no_note_and_attachments_retained() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            SentCopyMutationOutcome("skipped"),
        )
    )
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        await forward_email("test_account", "12345", ["recipient@example.test"])

    command = command_handler.await_args.args[0]
    assert command.source_mailbox == "INBOX"
    assert command.body == ""
    assert command.include_attachments is True


@pytest.mark.asyncio
async def test_forward_tool_reports_partial_delivery_and_sent_copy_separately() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (
                TargetMutationOutcome("first@example.test", "succeeded"),
                TargetMutationOutcome("second@example.test", "failed", "smtp-recipient-rejected"),
                TargetMutationOutcome("third@example.test", "unknown", "provider-timeout"),
            ),
            SentCopyMutationOutcome("failed", "Sent", "append"),
        )
    )
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        result = await forward_email(
            "test_account",
            "12345",
            ["first@example.test", "second@example.test", "third@example.test"],
        )

    assert [(item.status, item.target, item.detail) for item in result.delivery] == [
        ("succeeded", "first@example.test", None),
        ("failed", "second@example.test", "smtp-recipient-rejected"),
        ("unknown", "third@example.test", "provider-timeout"),
    ]
    assert (result.sent_copy.status, result.sent_copy.mailbox) == ("failed", "Sent")
    assert result.reconciliation_needed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "warned"), [("succeeded", False), ("skipped", False), ("failed", True), ("unknown", True)]
)
async def test_forward_tool_reports_the_source_mark_without_inviting_a_resend(
    status: SourceMarkStatus, warned: bool
) -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            SentCopyMutationOutcome("skipped"),
            source_mark_status=status,
        )
    )
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        result = await forward_email("test_account", "12345", ["recipient@example.test"])

    assert result.delivery[0].status == "succeeded"
    assert result.model_dump()["source_mark_status"] == status
    assert (SOURCE_MARK_WARNING in result.warnings) is warned
    assert result.reconciliation_needed is (status == "unknown")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "status", "params"),
    [
        ("send_email", "succeeded", {"subject": "Subject", "body": "body"}),
        ("forward_email", "failed", {"email_id": "12345"}),
        ("forward_email", "unknown", {"email_id": "12345"}),
    ],
)
async def test_mcp_omits_source_mark_status_outside_an_accepted_forward(
    tool_name: str, status: MutationStatus, params: dict[str, str]
) -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", status),), SentCopyMutationOutcome("skipped")
        )
    )
    with patch(f"mcp_email_server.app.{tool_name}_command", command_handler):
        content, structured = await app_module.mcp.call_tool(
            tool_name, {"account_name": "test_account", "to": ["recipient@example.test"], **params}
        )

    assert structured["delivery"][0]["status"] == status
    assert "source_mark_status" not in structured
    assert len(content) == 1 and isinstance(content[0], TextContent)
    assert json.loads(content[0].text) == structured


@pytest.mark.asyncio
async def test_forward_tool_maps_application_recipient_denial() -> None:
    command_handler = AsyncMock(side_effect=RecipientPolicyDeniedError("recipient denied"))
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        with pytest.raises(ValueError, match="Recipient\\(s\\) not in allowlist"):
            await forward_email("test_account", "12345", ["mallory@evil.test"])


@pytest.mark.asyncio
async def test_forward_tool_does_not_expose_unrecognized_provider_detail() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "failed", "private provider response"),),
            SentCopyMutationOutcome("skipped"),
        )
    )
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        result = await forward_email("test_account", "12345", ["recipient@example.test"])

    assert result.delivery[0].status == "failed" and result.delivery[0].detail is None
    assert result.sent_copy.status == "skipped"
    assert "private provider response" not in result.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [send_email, forward_email])
async def test_send_tools_surface_the_8bitmime_rejection_cause(tool) -> None:
    """A forwarded 8-bit part refused before MAIL must not read as a causeless failure."""
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "failed", "smtp-8bitmime-required"),),
            SentCopyMutationOutcome("skipped"),
        )
    )
    arguments = (
        ("test_account", ["recipient@example.test"], "Subject", "body")
        if tool is send_email
        else ("test_account", "12345", ["recipient@example.test"])
    )
    command_name = "send_email_command" if tool is send_email else "forward_email_command"
    with patch(f"mcp_email_server.app.{command_name}", command_handler):
        result = await tool(*arguments)

    assert result.delivery[0].detail == "smtp-8bitmime-required"
    assert result.delivery[0].status == "failed" and result.sent_copy.status == "skipped"


@pytest.mark.asyncio
async def test_send_tool_does_not_expose_unrecognized_provider_detail() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "failed", "private provider response"),),
            SentCopyMutationOutcome("skipped"),
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email("test", ["recipient@example.test"], "Subject", "body")

    assert result.delivery[0].status == "failed" and result.delivery[0].detail is None
    assert result.sent_copy.status == "skipped"
    assert "private provider response" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_send_tool_keeps_delivery_success_when_sent_copy_fails() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            SentCopyMutationOutcome("failed", "Sent", "append"),
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email("test", ["recipient@example.test"], "Subject", "body")

    assert result.delivery[0].status == "succeeded"
    assert (result.sent_copy.status, result.sent_copy.mailbox) == ("failed", "Sent")


@pytest.mark.asyncio
async def test_send_tool_reports_safe_internationalized_sent_copy_failure() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            SentCopyMutationOutcome("failed", detail="utf8-append-unsupported"),
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email("test", ["recipient@example.test"], "Subject", "body")

    assert result.delivery[0].status == "succeeded"
    assert (result.sent_copy.status, result.sent_copy.detail) == ("failed", "utf8-append-unsupported")


@pytest.mark.asyncio
async def test_send_tool_names_the_delivered_message_id() -> None:
    """A caller that journals the send can only cite an identifier the tool actually reports."""
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            SentCopyMutationOutcome("succeeded", "Sent"),
            message_id="<delivered.1@example.test>",
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email("test", ["recipient@example.test"], "Subject", "body")

    assert result.delivery[0].status == "succeeded"
    assert result.message_id == "<delivered.1@example.test>"


@pytest.mark.asyncio
async def test_send_tool_names_the_message_id_of_a_partially_delivered_message() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (
                TargetMutationOutcome("accepted@example.test", "succeeded"),
                TargetMutationOutcome("rejected@example.test", "failed", "smtp-recipient-rejected"),
            ),
            SentCopyMutationOutcome("succeeded", "Sent"),
            message_id="<delivered.2@example.test>",
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email(
            "test",
            ["accepted@example.test", "rejected@example.test"],
            "Subject",
            "body",
        )

    assert [(item.target, item.status, item.detail) for item in result.delivery] == [
        ("accepted@example.test", "succeeded", None),
        ("rejected@example.test", "failed", "smtp-recipient-rejected"),
    ]
    assert result.message_id == "<delivered.2@example.test>"
    assert (result.sent_copy.status, result.sent_copy.mailbox) == ("succeeded", "Sent")


@pytest.mark.asyncio
async def test_send_tool_does_not_invent_a_message_id_for_an_ambiguous_delivery() -> None:
    """An unknown SMTP outcome must leave the journal empty rather than fabricate an identifier."""
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "unknown", "smtp-data-unknown"),),
            SentCopyMutationOutcome("skipped"),
        )
    )
    with patch("mcp_email_server.app.send_email_command", command_handler):
        result = await send_email("test", ["recipient@example.test"], "Subject", "body")

    assert result.delivery[0].status == "unknown" and result.delivery[0].detail == "smtp-data-unknown"
    assert result.sent_copy.status == "skipped" and result.reconciliation_needed
    assert result.message_id is None


@pytest.mark.asyncio
async def test_forward_tool_names_the_delivered_message_id() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            SentCopyMutationOutcome("succeeded", "Sent"),
            message_id="<forwarded.1@example.test>",
        )
    )
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        result = await forward_email("test_account", "12345", ["recipient@example.test"])

    assert result.delivery[0].status == "succeeded" and result.message_id == "<forwarded.1@example.test>"


@pytest.mark.asyncio
async def test_forward_tool_does_not_invent_a_message_id_for_an_ambiguous_delivery() -> None:
    command_handler = AsyncMock(
        return_value=SendMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "unknown", "provider-timeout"),),
            SentCopyMutationOutcome("skipped"),
        )
    )
    with patch("mcp_email_server.app.forward_email_command", command_handler):
        result = await forward_email("test_account", "12345", ["recipient@example.test"])

    assert result.delivery[0].status == "unknown" and result.delivery[0].detail == "provider-timeout"
    assert result.sent_copy.status == "skipped" and result.reconciliation_needed
    assert result.message_id is None


@pytest.mark.asyncio
async def test_save_tool_does_not_claim_success_for_ambiguous_append() -> None:
    command_handler = AsyncMock(
        return_value=AppendMutationOutcome(
            "unknown",
            "<draft@example.test>",
            mailbox="Drafts",
            detail="append-unknown",
        )
    )
    with patch("mcp_email_server.app.save_to_mailbox_command", command_handler):
        result = await save_to_mailbox("test", ["recipient@example.test"], "Draft", "body")

    assert (result.status, result.detail, result.mailbox) == ("unknown", "append-unknown", "Drafts")
    assert result.message_id == "<draft@example.test>" and result.reconciliation_needed


@pytest.mark.asyncio
async def test_save_tool_hides_unrecognized_provider_detail() -> None:
    command_handler = AsyncMock(
        return_value=AppendMutationOutcome(
            "unknown",
            "<draft@example.test>",
            mailbox="Drafts",
            detail="private provider response",
        )
    )
    with patch("mcp_email_server.app.save_to_mailbox_command", command_handler):
        result = await save_to_mailbox("test", ["recipient@example.test"], "Draft", "body")

    assert (result.status, result.detail, result.mailbox) == ("unknown", None, "Drafts")
    assert result.message_id == "<draft@example.test>" and result.reconciliation_needed
    assert "private provider response" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_save_tool_reports_safe_internationalized_append_failure() -> None:
    command_handler = AsyncMock(
        return_value=AppendMutationOutcome(
            "failed",
            "<draft@example.test>",
            mailbox="Drafts",
            detail="utf8-append-unsupported",
        )
    )
    with patch("mcp_email_server.app.save_to_mailbox_command", command_handler):
        result = await save_to_mailbox("test", ["recipient@example.test"], "Draft", "body")

    assert (result.status, result.detail) == ("failed", "utf8-append-unsupported")
    assert result.mailbox == "Drafts" and result.message_id == "<draft@example.test>"


@pytest.mark.asyncio
async def test_account_discovery_text_and_structured_content_are_consistent() -> None:
    accounts = [
        AvailableAccount(
            account_name="work",
            account_type="email",
            description="Primary account",
            email_address="user@example.test",
            can_receive=True,
            can_send=True,
        ),
        AvailableAccount(
            account_name="legacy-provider",
            account_type="provider",
            description="Unsupported provider",
            can_receive=False,
            can_send=False,
        ),
    ]
    with patch("mcp_email_server.app.list_effective_accounts", return_value=accounts):
        content, structured = await app_module.mcp.call_tool("list_available_accounts", {})

    assert structured == {"result": [account.model_dump(mode="json") for account in accounts]}
    assert all(isinstance(block, TextContent) for block in content)
    assert [json.loads(block.text) for block in content if isinstance(block, TextContent)] == structured["result"]


@pytest.mark.asyncio
async def test_tool_annotations_expose_agent_safety_and_retry_hints() -> None:
    tools = {tool.name: tool for tool in await app_module.mcp.list_tools()}

    assert tools["list_available_accounts"].annotations is not None
    assert tools["list_available_accounts"].annotations.model_dump(exclude_none=True) == {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    }
    assert tools["send_email"].annotations is not None
    assert tools["send_email"].annotations.model_dump(exclude_none=True) == {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    }
    assert tools["forward_email"].annotations is not None
    assert tools["forward_email"].annotations.model_dump(exclude_none=True) == {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    }
    assert tools["delete_emails"].annotations is not None
    assert tools["delete_emails"].annotations.model_dump(exclude_none=True) == {
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": True,
    }
    assert all(tool.annotations is not None for tool in tools.values())


@pytest.mark.asyncio
async def test_list_email_tags_returns_account_scoped_semantic_config() -> None:
    tags = (
        ImapKeywordTag(name="todo", keyword="$label4"),
        ImapKeywordTag(name="review", keyword="Review", description="Needs review", writable=True),
    )
    runtime = MagicMock()
    runtime.metadata.list_tags.return_value = tags

    with patch("mcp_email_server.app.get_application_runtime", return_value=runtime):
        result = await list_email_tags("work")

    assert result == list(tags)
    runtime.metadata.list_tags.assert_called_once_with("work")


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["add", "remove"])
async def test_set_email_tags_maps_semantic_add_remove_command(operation: str) -> None:
    command_handler = AsyncMock(return_value=_batch_outcome(succeeded=("1",)))
    with patch("mcp_email_server.app.set_email_tags_command", command_handler):
        result = await set_email_tags("work", ["1"], operation, ["todo"], mailbox="Archive")

    action = "added" if operation == "add" else "removed"
    assert result == f"Successfully {action} configured tags on 1 email(s)"
    assert command_handler.await_args.args[0] == SetEmailTagsCommand(
        account_name="work",
        email_ids=("1",),
        operation=operation,
        tags=("todo",),
        mailbox="Archive",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ["get_attachment_content", "download_attachment"])
@pytest.mark.parametrize("attachment_id", ["null", "  null "])
async def test_mcp_rejects_strings_that_would_coerce_to_an_omitted_attachment_id(
    tool_name: str, attachment_id: str
) -> None:
    with patch.object(app_module, f"{tool_name}_command", AsyncMock()) as handler:
        with pytest.raises(ValueError, match="Invalid attachment_id"):
            await app_module.mcp.call_tool(
                tool_name,
                {
                    "account_name": "work",
                    "email_id": "7",
                    "attachment_name": "image.png",
                    "attachment_id": attachment_id,
                },
            )
    handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["get_attachment_content", "download_attachment"])
@pytest.mark.parametrize("mailbox", ["null", "[]"])
async def test_attachment_tools_preserve_exact_mailbox_and_reject_role_with_it(tool, mailbox):
    result = (
        AttachmentPayload("7", "report.pdf", "application/pdf", b"pdf")
        if tool == "get_attachment_content"
        else AttachmentDownloadResponse(
            email_id="7",
            attachment_name="report.pdf",
            mime_type="application/pdf",
            size=3,
            saved_path="/out/report.pdf",
        )
    )
    arguments = {"account_name": "work", "email_id": "7", "attachment_name": "report.pdf", "mailbox": mailbox}
    with patch.object(app_module, f"{tool}_command", AsyncMock(return_value=result)) as handler:
        with pytest.raises(ValueError, match="Specify mailbox or mailbox_role, not both"):
            await app_module.mcp.call_tool(tool, {**arguments, "mailbox_role": "drafts"})
        handler.assert_not_awaited()
        await app_module.mcp.call_tool(tool, arguments)
    assert handler.await_args.args[0].mailbox == mailbox


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["get_attachment_content", "download_attachment"])
async def test_attachment_mcp_passes_mailbox_role_to_application(tool):
    arguments = {"account_name": "work", "email_id": "7", "attachment_name": "report.pdf", "mailbox_role": "drafts"}
    with patch.object(app_module, "get_application_runtime") as runtime:
        service = (
            runtime.return_value.reads.attachment_content
            if tool == "get_attachment_content"
            else runtime.return_value.reads.attachments
        )
        service.execute = AsyncMock(
            return_value=(
                AttachmentPayload("7", "report.pdf", "application/pdf", b"pdf")
                if tool == "get_attachment_content"
                else AttachmentDownloadResponse(
                    email_id="7",
                    attachment_name="report.pdf",
                    mime_type="application/pdf",
                    size=3,
                    saved_path="/out/report.pdf",
                )
            )
        )
        await app_module.mcp.call_tool(tool, arguments)
    service.execute.assert_awaited_once()
    command = service.execute.await_args.args[0]
    assert command.mailbox_role == "drafts" and command.mailbox is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "extra", "error"),
    [
        ("update_draft", {"mailbox": "INBOX"}, "resolved Drafts mailbox"),
        ("update_draft", {"mailbox_role": "sent"}, "resolved Drafts mailbox"),
        ("update_draft", {"flags": []}, "fixed Draft flag"),
        ("update_draft", {"remove_attachment_ids": ["decrypted:1"]}, "outer"),
        ("update_draft", {"remove_attachment_ids": ["outer:0"]}, "outer"),
        ("send_draft", {"body": "do not override"}, "accepts only"),
    ],
)
async def test_draft_mcp_rejects_unsupported_overrides_before_running_service(tool, extra, error):
    with patch.object(app_module, "get_application_runtime") as runtime:
        exception = ToolError if "remove_attachment_ids" in extra else ValueError
        with pytest.raises(exception, match=error):
            await app_module.mcp.call_tool(
                tool, {"account_name": "work", "email_id": "7", "expected_revision": "rev1_original", **extra}
            )
        runtime.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "service"), [("update_draft", "update"), ("send_draft", "send")])
async def test_draft_mcp_conflict_reports_original_uid_and_how_to_recover(tool, service):
    invoke = AsyncMock(side_effect=DraftConflictError())
    options = {"body": "Edited"} if tool == "update_draft" else {}
    with patch.object(app_module, "get_application_runtime") as runtime:
        setattr(runtime.return_value.mutations.draft_lifecycle, service, invoke)
        with pytest.raises(DraftConflictError, match="conflict: draft UID 7") as error:
            await getattr(app_module, tool)("work", "7", "rev1_original", **options)
    assert "no changes made" in str(error.value)
    assert "get_emails_content(mailbox_role='drafts', include_html=true)" in str(error.value)
    invoke.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed", "unknown"])
async def test_save_draft_returns_only_authoritative_effect_evidence(status):
    outcome = AppendMutationOutcome(
        status, "", mailbox="Drafts", detail="provider-timeout" if status == "unknown" else "rejected"
    )
    with patch.object(app_module, "get_application_runtime") as runtime:
        runtime.return_value.mutations.save_draft.execute = AsyncMock(return_value=outcome)
        if status == "failed":
            with pytest.raises(ValueError, match="draft_save_failed: rejected"):
                await app_module.save_draft("work", "New draft", body="text")
        else:
            result = await app_module.save_draft("work", "New draft", body="text")
            assert (result.status, result.email_id, result.revision, result.reconciliation_needed) == (
                "unknown",
                None,
                None,
                True,
            )
            assert result.subject == "New draft" and result.warnings


@pytest.mark.asyncio
async def test_draft_update_passes_literal_json_text_through_fastmcp():
    preview = DraftMutationResult(
        status="succeeded",
        mailbox="Drafts",
        email_id="18",
        message_id="<new@example.test>",
        revision=None,
        subject="[]",
        to=[],
        reconciliation_needed=False,
    )
    with patch.object(app_module, "get_application_runtime") as runtime:
        update = AsyncMock(return_value=preview)
        runtime.return_value.mutations.draft_lifecycle.update = update
        await app_module.mcp.call_tool(
            "update_draft",
            {
                "account_name": "work",
                "email_id": "7",
                "expected_revision": "rev1_original",
                "subject": "[]",
                "body": "null",
            },
        )
    command = update.await_args.args[0]
    assert (command.subject, command.body) == ("[]", "null")


@pytest.mark.asyncio
async def test_get_attachment_content_returns_one_content_only_opaque_blob_resource() -> None:
    payload = AttachmentPayload("7", "report.pdf", "application/pdf", b"pdf-bytes")
    command_handler = AsyncMock(return_value=payload)
    with (
        patch("mcp_email_server.app.get_attachment_content_command", command_handler),
        patch("mcp_email_server.app.secrets.token_urlsafe", return_value="opaque-token"),
    ):
        result = await get_attachment_content("work", "7", "report.pdf", mailbox="Archive")

    assert isinstance(result, CallToolResult)
    assert result.structuredContent is None
    assert len(result.content) == 1
    embedded = result.content[0]
    assert isinstance(embedded, EmbeddedResource)
    assert isinstance(embedded.resource, BlobResourceContents)
    assert str(embedded.resource.uri) == "email-attachment://content/opaque-token"
    assert all(value not in str(embedded.resource.uri) for value in ("work", "Archive", "report.pdf"))
    assert embedded.resource.mimeType == "application/pdf"
    assert embedded.resource.blob == "cGRmLWJ5dGVz"
    assert embedded.meta == {"filename": "report.pdf", "size": 9}
    command = command_handler.await_args.args[0]
    assert command.save_path is None
    assert command.mailbox == "Archive"


@pytest.mark.asyncio
@pytest.mark.parametrize(("ceiling_delta", "valid"), [(0, True), (-1, False)])
async def test_get_attachment_content_enforces_global_serialized_result_limit(
    monkeypatch: pytest.MonkeyPatch,
    ceiling_delta: int,
    valid: bool,
) -> None:
    payload = AttachmentPayload("7", "report.pdf", "application/pdf", b"pdf-bytes")
    resource = BlobResourceContents.model_validate({
        "uri": "email-attachment://content/opaque-token",
        "mimeType": payload.mime_type,
        "blob": "cGRmLWJ5dGVz",
    })
    expected = CallToolResult(
        content=[
            EmbeddedResource.model_validate({
                "type": "resource",
                "resource": resource,
                "_meta": {"filename": payload.attachment_name, "size": len(payload.content)},
            })
        ]
    )
    serialized_size = len(expected.model_dump_json(by_alias=True, exclude_none=True).encode("utf-8"))
    monkeypatch.setattr(
        limits_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, serialized_response_bytes=serialized_size + ceiling_delta),
    )

    with (
        patch("mcp_email_server.app.get_attachment_content_command", AsyncMock(return_value=payload)),
        patch("mcp_email_server.app.secrets.token_urlsafe", return_value="opaque-token"),
    ):
        if valid:
            assert await get_attachment_content("work", "7", "report.pdf") == expected
        else:
            with pytest.raises(ValueError, match="global result limit"):
                await get_attachment_content("work", "7", "report.pdf")


@pytest.mark.asyncio
@pytest.mark.parametrize(("ceiling", "should_encode"), [(7, False), (8, True), (9, True)])
async def test_get_attachment_content_checks_base64_length_before_encoding(
    monkeypatch: pytest.MonkeyPatch,
    ceiling: int,
    should_encode: bool,
) -> None:
    # Four raw bytes encode to eight Base64 bytes; the complete JSON is larger.
    payload = AttachmentPayload("7", "report.pdf", "application/pdf", b"pdf!")
    monkeypatch.setattr(
        limits_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, serialized_response_bytes=ceiling),
    )

    with (
        patch("mcp_email_server.app.get_attachment_content_command", AsyncMock(return_value=payload)),
        patch.object(app_module, "base64", wraps=app_module.base64) as encoder,
        pytest.raises(ValueError, match=r"^serialized attachment content exceeds the global result limit$"),
    ):
        await get_attachment_content("work", "7", "report.pdf")

    if should_encode:
        encoder.b64encode.assert_called_once_with(payload.content)
    else:
        encoder.b64encode.assert_not_called()


@pytest.mark.asyncio
async def test_attachment_blob_survives_fastmcp_tool_adapter_without_structured_content() -> None:
    payload = AttachmentPayload("7", "photo.png", "image/png", b"png")
    with patch(
        "mcp_email_server.app.get_attachment_content_command",
        AsyncMock(return_value=payload),
    ):
        result = await app_module.mcp.call_tool(
            "get_attachment_content",
            {
                "account_name": "work",
                "email_id": "7",
                "attachment_name": "photo.png",
                "mailbox": "INBOX",
            },
        )

    assert isinstance(result, CallToolResult)
    assert result.structuredContent is None
    assert len(result.content) == 1
    embedded = result.content[0]
    assert isinstance(embedded, EmbeddedResource)
    assert isinstance(embedded.resource, BlobResourceContents)
    assert embedded.resource.blob == "cG5n"
    assert embedded.meta == {"filename": "photo.png", "size": 3}


@pytest.mark.asyncio
@pytest.mark.parametrize("options", [{}, {"include_html": True}])
async def test_get_emails_content_maps_optional_html_flag_to_query(options):
    query_handler = AsyncMock()
    with patch("mcp_email_server.app.get_email_content_query", query_handler):
        await get_emails_content("test", ["123"], **options)

    assert query_handler.await_args.args[0].include_html is options.get("include_html", False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "legacy", "current"),
    [
        ("save_draft", {"recipients": ["old@example.test"]}, {}),
        ("update_draft", {"recipients": ["old@example.test"]}, {"email_id": "17", "expected_revision": "rev1_old"}),
        ("save_draft", {"recipients": ["old@example.test"]}, {"to": ["new@example.test"]}),
        ("forward_email", {"recipients": None}, {"to": ["new@example.test"]}),
        ("send_email", {"recipients": []}, {}),
        ("save_to_mailbox", {"recipients": None}, {}),
        *[
            (name, {"html": True}, {"html_body": "<p>New</p>"})
            for name in ("send_email", "save_to_mailbox", "save_draft", "update_draft")
        ],
    ],
)
async def test_removed_compose_args_fail_before_fastmcp(tool, legacy, current):
    key = next(iter(legacy))
    message = (
        "invalid_input: recipients was renamed to to; no changes made"
        if key == "recipients"
        else "invalid_input: html was replaced by html_body; no changes made"
    )
    with patch.object(app_module.FastMCP, "call_tool", AsyncMock()) as dispatch:
        with pytest.raises(ValueError) as error:
            await app_module.mcp.call_tool(tool, {"account_name": "primary", "body": "New body", **legacy, **current})
        assert str(error.value) == message
    dispatch.assert_not_awaited()
