"""Tests for the save_to_sent feature."""

import asyncio
import json
from dataclasses import replace
from email.headerregistry import Address, AddressHeader
from email.mime.text import MIMEText
from email.parser import BytesParser
from email.policy import default
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosmtplib.email import flatten_message

from mcp_email_server.adapters.mutations import ClassicMutationProvider
from mcp_email_server.application.mutations import MutationAccountSnapshot, SendCommand
from mcp_email_server.config import EmailServer, EmailSettings
from mcp_email_server.emails.classic import ClassicEmailHandler, EmailClient


@pytest.fixture
def email_settings_with_save_to_sent():
    """EmailSettings with save_to_sent enabled."""
    return EmailSettings(
        account_name="test_account",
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
        save_to_sent=True,
        sent_folder_name="INBOX.Sent",
    )


@pytest.fixture
def email_settings_without_save_to_sent():
    """EmailSettings with save_to_sent disabled."""
    return EmailSettings(
        account_name="test_account",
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
        save_to_sent=False,
    )


@pytest.fixture
def email_settings_default_sent_folder():
    """EmailSettings with default (auto-detect) sent folder."""
    return EmailSettings(
        account_name="test_account",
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
        save_to_sent=True,
        sent_folder_name=None,  # Auto-detect
    )


class TestEmailSettingsSaveToSent:
    """Tests for save_to_sent config options."""

    def test_save_to_sent_defaults_to_automatic(self):
        """Unknown providers keep an application copy by default."""
        settings = EmailSettings(
            account_name="test",
            full_name="Test",
            email_address="test@example.com",
            incoming=EmailServer(user_name="test", password="pass", host="imap.test.com", port=993),
            outgoing=EmailServer(user_name="test", password="pass", host="smtp.test.com", port=465),
        )
        assert settings.save_to_sent is None
        assert settings.sent_copy == (True, True, "app_default")

    def test_sent_folder_name_default_none(self):
        """Test that sent_folder_name defaults to None."""
        settings = EmailSettings(
            account_name="test",
            full_name="Test",
            email_address="test@example.com",
            incoming=EmailServer(user_name="test", password="pass", host="imap.test.com", port=993),
            outgoing=EmailServer(user_name="test", password="pass", host="smtp.test.com", port=465),
        )
        assert settings.sent_folder_name is None

    def test_save_to_sent_can_be_disabled(self):
        """Test that save_to_sent can be set to False."""
        settings = EmailSettings(
            account_name="test",
            full_name="Test",
            email_address="test@example.com",
            incoming=EmailServer(user_name="test", password="pass", host="imap.test.com", port=993),
            outgoing=EmailServer(user_name="test", password="pass", host="smtp.test.com", port=465),
            save_to_sent=False,
        )
        assert settings.save_to_sent is False

    def test_sent_folder_name_can_be_set(self):
        """Test that sent_folder_name can be set."""
        settings = EmailSettings(
            account_name="test",
            full_name="Test",
            email_address="test@example.com",
            incoming=EmailServer(user_name="test", password="pass", host="imap.test.com", port=993),
            outgoing=EmailServer(user_name="test", password="pass", host="smtp.test.com", port=465),
            sent_folder_name="[Gmail]/Sent Mail",
        )
        assert settings.sent_folder_name == "[Gmail]/Sent Mail"


class TestEmailSettingsFromEnv:
    """Tests for save_to_sent environment variable configuration."""

    def test_save_to_sent_from_env_true(self, monkeypatch):
        """Test MCP_EMAIL_SERVER_SAVE_TO_SENT=true."""
        monkeypatch.setenv("MCP_EMAIL_SERVER_EMAIL_ADDRESS", "test@example.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_PASSWORD", "pass")
        monkeypatch.setenv("MCP_EMAIL_SERVER_IMAP_HOST", "imap.test.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_SMTP_HOST", "smtp.test.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_SAVE_TO_SENT", "true")

        result = EmailSettings.from_env()
        assert result is not None
        assert result.save_to_sent is True

    def test_save_to_sent_from_env_false(self, monkeypatch):
        """Test MCP_EMAIL_SERVER_SAVE_TO_SENT=false."""
        monkeypatch.setenv("MCP_EMAIL_SERVER_EMAIL_ADDRESS", "test@example.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_PASSWORD", "pass")
        monkeypatch.setenv("MCP_EMAIL_SERVER_IMAP_HOST", "imap.test.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_SMTP_HOST", "smtp.test.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_SAVE_TO_SENT", "false")

        result = EmailSettings.from_env()
        assert result is not None
        assert result.save_to_sent is False

    def test_sent_folder_name_from_env(self, monkeypatch):
        """Test MCP_EMAIL_SERVER_SENT_FOLDER_NAME."""
        monkeypatch.setenv("MCP_EMAIL_SERVER_EMAIL_ADDRESS", "test@example.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_PASSWORD", "pass")
        monkeypatch.setenv("MCP_EMAIL_SERVER_IMAP_HOST", "imap.test.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_SMTP_HOST", "smtp.test.com")
        monkeypatch.setenv("MCP_EMAIL_SERVER_SENT_FOLDER_NAME", "INBOX.Sent")

        result = EmailSettings.from_env()
        assert result is not None
        assert result.sent_folder_name == "INBOX.Sent"


class TestClassicEmailHandlerSaveToSent:
    """Tests for ClassicEmailHandler save_to_sent functionality."""

    def test_handler_init_with_save_to_sent(self, email_settings_with_save_to_sent):
        """Test handler initialization with save_to_sent enabled."""
        handler = ClassicEmailHandler(email_settings_with_save_to_sent)
        assert handler.save_to_sent is True
        assert handler.sent_folder_name == "INBOX.Sent"

    def test_handler_init_without_save_to_sent(self, email_settings_without_save_to_sent):
        """Test handler initialization with save_to_sent disabled."""
        handler = ClassicEmailHandler(email_settings_without_save_to_sent)
        assert handler.save_to_sent is False

    @pytest.mark.asyncio
    async def test_send_email_calls_append_to_sent(self, email_settings_with_save_to_sent):
        """Test that send_email calls append_to_sent when enabled."""
        handler = ClassicEmailHandler(email_settings_with_save_to_sent)

        mock_msg = MIMEText("Test body")
        mock_send = AsyncMock(return_value=mock_msg)
        mock_append = AsyncMock(return_value=True)

        with patch.object(handler.outgoing_client, "send_email", mock_send):
            with patch.object(handler.outgoing_client, "append_to_sent", mock_append):
                await handler.send_email(
                    recipients=["recipient@example.com"],
                    subject="Test",
                    body="Test body",
                )

                mock_send.assert_called_once()
                mock_append.assert_called_once_with(
                    mock_msg,
                    email_settings_with_save_to_sent.incoming,
                    "INBOX.Sent",
                )

    @pytest.mark.asyncio
    async def test_send_email_skips_append_when_disabled(self, email_settings_without_save_to_sent):
        """Test that send_email skips append_to_sent when disabled."""
        handler = ClassicEmailHandler(email_settings_without_save_to_sent)

        mock_msg = MIMEText("Test body")
        mock_send = AsyncMock(return_value=mock_msg)
        mock_append = AsyncMock()

        with patch.object(handler.outgoing_client, "send_email", mock_send):
            with patch.object(handler.outgoing_client, "append_to_sent", mock_append):
                await handler.send_email(
                    recipients=["recipient@example.com"],
                    subject="Test",
                    body="Test body",
                )

                mock_send.assert_called_once()
                mock_append.assert_not_called()


class TestEmailClientAppendToSent:
    """Tests for EmailClient.append_to_sent method."""

    @pytest.fixture
    def email_client(self):
        """Create an EmailClient for testing."""
        server = EmailServer(
            user_name="test_user",
            password="test_password",
            host="smtp.example.com",
            port=465,
            use_ssl=True,
        )
        return EmailClient(server)

    @pytest.fixture
    def incoming_server(self):
        """Create an incoming EmailServer for testing."""
        return EmailServer(
            user_name="test_user",
            password="test_password",
            host="imap.example.com",
            port=993,
            use_ssl=True,
        )

    @pytest.fixture
    def mock_imap_for_append(self, completed_awaitable):
        """Create a mock IMAP client for append testing."""
        mock = AsyncMock()
        mock._client_task = completed_awaitable
        mock.wait_hello_from_server = AsyncMock()
        mock.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock.select = AsyncMock(return_value=("OK", []))
        mock.append = AsyncMock(return_value=("OK", []))
        mock.logout = AsyncMock()
        return mock

    @pytest.mark.asyncio
    async def test_append_to_sent_success(self, email_client, incoming_server, mock_imap_for_append):
        """Test successful append to sent folder."""
        msg = MIMEText("Test body")
        msg["Subject"] = "Test"
        msg["From"] = "test@example.com"
        msg["To"] = "recipient@example.com"

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4_SSL.return_value = mock_imap_for_append

            result = await email_client.append_to_sent(msg, incoming_server, "INBOX.Sent")

            assert result is True
            mock_imap_for_append.select.assert_called_with('"INBOX.Sent"')
            mock_imap_for_append.append.assert_called_once()

    @pytest.mark.asyncio
    async def test_append_to_sent_auto_detect_folder(self, email_client, incoming_server, mock_imap_for_append):
        """Test auto-detection of sent folder."""
        msg = MIMEText("Test body")
        msg["Subject"] = "Test"

        # First folder fails, second succeeds
        mock_imap_for_append.select = AsyncMock(side_effect=[("NO", []), ("OK", [])])

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4_SSL.return_value = mock_imap_for_append

            result = await email_client.append_to_sent(msg, incoming_server, None)

            assert result is True

    @pytest.mark.asyncio
    async def test_append_to_sent_no_valid_folder(self, email_client, incoming_server, mock_imap_for_append):
        """Test when no valid sent folder is found."""
        msg = MIMEText("Test body")

        # All folders fail
        mock_imap_for_append.select = AsyncMock(return_value=("NO", []))

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4_SSL.return_value = mock_imap_for_append

            result = await email_client.append_to_sent(msg, incoming_server, None)

            assert result is False

    @pytest.mark.asyncio
    async def test_append_to_sent_append_fails(self, email_client, incoming_server, mock_imap_for_append):
        """Test when append command fails."""
        msg = MIMEText("Test body")

        mock_imap_for_append.append = AsyncMock(return_value=("NO", []))

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4_SSL.return_value = mock_imap_for_append

            result = await email_client.append_to_sent(msg, incoming_server, "Sent")

            assert result is False

    @pytest.mark.asyncio
    async def test_append_to_sent_login_error(self, email_client, incoming_server, mock_imap_for_append):
        """Test when login fails."""
        msg = MIMEText("Test body")

        mock_imap_for_append.login = AsyncMock(side_effect=Exception("Login failed"))

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4_SSL.return_value = mock_imap_for_append

            with pytest.raises(ConnectionError, match=r"IMAP login failed \(TRANSPORT\)") as exc_info:
                await email_client.append_to_sent(msg, incoming_server, "Sent")

            assert "Login failed" not in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_append_to_sent_non_ssl(self, incoming_server, mock_imap_for_append):
        """Test append with non-SSL connection."""
        server = EmailServer(
            user_name="test_user",
            password="test_password",
            host="smtp.example.com",
            port=465,
            use_ssl=False,
        )
        client = EmailClient(server)

        incoming_non_ssl = EmailServer(
            user_name="test_user",
            password="test_password",
            host="imap.example.com",
            port=143,
            use_ssl=False,
        )

        msg = MIMEText("Test body")

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4.return_value = mock_imap_for_append

            result = await client.append_to_sent(msg, incoming_non_ssl, "Sent")

            assert result is True
            mock_aioimaplib.IMAP4.assert_called_once()


class TestEmailClientSendEmailReturnsMessage:
    """Tests for EmailClient.send_email returning the message."""

    @pytest.fixture
    def email_client(self):
        """Create an EmailClient for testing."""
        server = EmailServer(
            user_name="test_user",
            password="test_password",
            host="smtp.example.com",
            port=465,
            use_ssl=True,
        )
        return EmailClient(server, sender="Test <test@example.com>")

    @pytest.mark.asyncio
    async def test_send_email_returns_message(self, email_client):
        """Test that send_email returns the message object."""
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__ = AsyncMock(return_value=mock_smtp)
        mock_smtp.__aexit__ = AsyncMock(return_value=None)

        with patch("mcp_email_server.emails.classic.aiosmtplib.SMTP", return_value=mock_smtp):
            result = await email_client.send_email(
                recipients=["recipient@example.com"],
                subject="Test Subject",
                body="Test Body",
            )

            assert result is not None
            assert result["Subject"] == "Test Subject"
            assert "recipient@example.com" in result["To"]


class TestFindSentFolderByFlag:
    """Tests for _find_sent_folder_by_flag method."""

    @pytest.fixture
    def email_client(self):
        """Create an EmailClient for testing."""
        server = EmailServer(
            user_name="test_user",
            password="test_password",
            host="smtp.example.com",
            port=465,
            use_ssl=True,
        )
        return EmailClient(server)

    @pytest.fixture
    def mock_imap_with_sent_flag(self):
        """Create a mock IMAP client with Sent folder."""
        mock = AsyncMock()
        # Simulate IMAP LIST response with \Sent flag
        mock.list = AsyncMock(
            return_value=(
                "OK",
                [
                    b'(\\HasNoChildren) "/" "INBOX"',
                    b'(\\Sent \\HasNoChildren) "/" "Gesendete Objekte"',
                    b'(\\Drafts \\HasNoChildren) "/" "Entwuerfe"',
                ],
            )
        )
        return mock

    @pytest.fixture
    def mock_imap_without_sent_flag(self):
        """Create a mock IMAP client without Sent folder."""
        mock = AsyncMock()
        mock.list = AsyncMock(
            return_value=(
                "OK",
                [
                    b'(\\HasNoChildren) "/" "INBOX"',
                    b'(\\Drafts \\HasNoChildren) "/" "Drafts"',
                ],
            )
        )
        return mock

    @pytest.fixture
    def mock_imap_list_error(self):
        """Create a mock IMAP client that raises error on list."""
        mock = AsyncMock()
        mock.list = AsyncMock(side_effect=Exception("IMAP list failed"))
        return mock

    @pytest.mark.asyncio
    async def test_find_sent_folder_by_flag_success(self, email_client, mock_imap_with_sent_flag):
        """Test successful detection of Sent folder via IMAP flag."""
        result = await email_client._find_sent_folder_by_flag(mock_imap_with_sent_flag)

        assert result == "Gesendete Objekte"
        mock_imap_with_sent_flag.list.assert_called_once_with('""', "*")

    @pytest.mark.asyncio
    async def test_find_sent_folder_by_flag_with_spaces(self, email_client):
        """Test detection with folder name containing spaces (IONOS case)."""
        mock = AsyncMock()
        mock.list = AsyncMock(
            return_value=(
                "OK",
                [b'(\\Sent \\HasNoChildren) "/" "Gesendete Objekte"'],
            )
        )

        result = await email_client._find_sent_folder_by_flag(mock)
        assert result == "Gesendete Objekte"

    @pytest.mark.asyncio
    async def test_find_sent_folder_by_flag_gmail_style(self, email_client):
        """Test detection with Gmail-style folder structure."""
        mock = AsyncMock()
        mock.list = AsyncMock(
            return_value=(
                "OK",
                [b'(\\Sent \\HasNoChildren) "/" "[Gmail]/Gesendet"'],
            )
        )

        result = await email_client._find_sent_folder_by_flag(mock)
        assert result == "[Gmail]/Gesendet"

    @pytest.mark.asyncio
    async def test_find_sent_folder_by_flag_decodes_modified_utf7(self, email_client):
        """Sent folder detection should return decoded Unicode folder names."""
        mock = AsyncMock()
        mock.list = AsyncMock(
            return_value=(
                "OK",
                [b'(\\Sent \\HasNoChildren) "/" "Gesendete &ANw-bjekte"'],
            )
        )

        result = await email_client._find_sent_folder_by_flag(mock)
        assert result == "Gesendete Übjekte"

    @pytest.mark.asyncio
    async def test_find_sent_folder_by_flag_not_found(self, email_client, mock_imap_without_sent_flag):
        """Test when no folder with \\Sent flag exists."""
        result = await email_client._find_sent_folder_by_flag(mock_imap_without_sent_flag)

        assert result is None

    @pytest.mark.asyncio
    async def test_find_sent_folder_by_flag_handles_error(self, email_client, mock_imap_list_error):
        """Test error handling when IMAP list fails."""
        result = await email_client._find_sent_folder_by_flag(mock_imap_list_error)

        assert result is None

    @pytest.mark.asyncio
    async def test_find_sent_folder_by_flag_with_string_response(self, email_client):
        """Test handling of string (non-bytes) folder responses."""
        mock = AsyncMock()
        mock.list = AsyncMock(
            return_value=(
                "OK",
                ['(\\Sent \\HasNoChildren) "/" "Sent Items"'],
            )
        )

        result = await email_client._find_sent_folder_by_flag(mock)
        assert result == "Sent Items"


class TestAppendToSentWithFlagDetection:
    """Tests for append_to_sent integration with flag detection."""

    @pytest.fixture
    def email_client(self):
        """Create an EmailClient for testing."""
        server = EmailServer(
            user_name="test_user",
            password="test_password",
            host="smtp.example.com",
            port=465,
            use_ssl=True,
        )
        return EmailClient(server)

    @pytest.fixture
    def incoming_server(self):
        """Create an incoming EmailServer for testing."""
        return EmailServer(
            user_name="test_user",
            password="test_password",
            host="imap.example.com",
            port=993,
            use_ssl=True,
        )

    @pytest.mark.asyncio
    async def test_append_uses_flag_detected_folder(self, email_client, incoming_server):
        """Test that append_to_sent uses flag-detected folder when auto-detecting."""
        msg = MIMEText("Test body")

        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.list = AsyncMock(
            return_value=(
                "OK",
                [b'(\\Sent \\HasNoChildren) "/" "Gesendete Objekte"'],
            )
        )
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.append = AsyncMock(return_value=("OK", []))
        mock_imap.logout = AsyncMock()

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4_SSL.return_value = mock_imap

            result = await email_client.append_to_sent(msg, incoming_server, None)

            assert result is True
            # Verify it used the flag-detected folder with proper quoting
            mock_imap.select.assert_called_with('"Gesendete Objekte"')

    @pytest.mark.asyncio
    async def test_append_prefers_flag_over_explicit(self, email_client, incoming_server):
        """Test that IMAP flag detection has highest priority, even with explicit folder."""
        msg = MIMEText("Test body")

        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.list = AsyncMock(
            return_value=(
                "OK",
                [b'(\\Sent \\HasNoChildren) "/" "Flag Detected"'],
            )
        )
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.append = AsyncMock(return_value=("OK", []))
        mock_imap.logout = AsyncMock()

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_aioimaplib:
            mock_aioimaplib.IMAP4_SSL.return_value = mock_imap

            # Even with explicit folder, flag-detected should be preferred (most reliable)
            result = await email_client.append_to_sent(msg, incoming_server, "INBOX.Sent")

            assert result is True
            # Should use flag-detected folder (highest priority)
            mock_imap.select.assert_called_with('"Flag Detected"')


@pytest.mark.asyncio
@pytest.mark.parametrize("use_mutation_provider", [False, True], ids=["classic-handler", "mutation-provider"])
async def test_sent_copy_encodes_bcc_display_name_without_sending_bcc_header(
    email_settings_with_save_to_sent, *, use_mutation_provider: bool
) -> None:
    settings = email_settings_with_save_to_sent
    handler = ClassicEmailHandler(settings)
    outgoing = handler.outgoing_client
    assert outgoing is not None
    imap = AsyncMock()
    imap.login.return_value = MagicMock(result="OK", lines=[])
    imap.list.return_value = ("OK", [])
    imap.select.return_value = ("OK", [])
    imap.append.return_value = ("OK", [])
    smtp = AsyncMock()
    smtp.__aenter__.return_value = smtp
    smtp.supports_extension = MagicMock(return_value=False)
    recipients = ('"Gęśla, Jan" <to@example.com>',)
    cc = ("王小明 <cc@example.com>",)
    bcc = ('"Żółć, Zoë" <bcc@example.com>',)
    addr_specs = ("to@example.com", "cc@example.com", "bcc@example.com")

    append_client = handler.incoming_client if use_mutation_provider else outgoing
    with (
        patch("mcp_email_server.emails.classic.aiosmtplib.SMTP", return_value=smtp),
        patch.object(append_client, "_connect_imap_server", AsyncMock(return_value=imap)),
    ):
        if use_mutation_provider:
            account = MutationAccountSnapshot(
                settings.account_name,
                "legacy",
                (),
                addr_specs,
                False,
                True,
                email_address=settings.email_address,
                full_name=settings.full_name,
            )
            current = account
            provider = ClassicMutationProvider(handler, lambda: current)
            command = SendCommand(settings.account_name, recipients, "Subject", "Body", cc=cc, bcc=bcc)
            delivered = await provider.send(command, account)
            assert delivered.sent_message is not None
            assert [call.args[0] for call in smtp.rcpt.await_args_list] == list(addr_specs)
            submitted_wire = smtp.data.await_args.args[0]

            # The newly parsed To/Cc values still feed the fresh allowlist, not
            # just the original envelope or Bcc arguments.
            current = replace(account, allowed_recipients=(addr_specs[0], addr_specs[2]))
            with pytest.raises(PermissionError, match="recipient"):
                await provider.save_sent_copy(delivered.sent_message, command, account)
            imap.append.assert_not_awaited()
            current = account
            copied = await provider.save_sent_copy(delivered.sent_message, command, account)
            assert copied.status == "succeeded"
        else:
            await handler.send_email(list(recipients), "Subject", "Body", list(cc), list(bcc))
            sent_message = smtp.send_message.await_args.args[0]
            assert sent_message["Bcc"] is None
            assert smtp.send_message.await_args.kwargs["recipients"] == [*recipients, *cc, *bcc]
            submitted_wire = flatten_message(sent_message, utf8=False)

    assert BytesParser(policy=default).parsebytes(submitted_wire)["Bcc"] is None
    imap.append.assert_awaited_once()
    copied_wire = imap.append.await_args.args[0]
    assert copied_wire.isascii()
    assert b"<bcc@example.com>" in copied_wire
    parsed = BytesParser(policy=default).parsebytes(copied_wire)
    for field, name, addr_spec in zip(
        ("To", "Cc", "Bcc"), ("Gęśla, Jan", "王小明", "Żółć, Zoë"), addr_specs, strict=True
    ):
        header = parsed[field]
        assert isinstance(header, AddressHeader)
        assert header.addresses == (Address(name, addr_spec=addr_spec),)


class TestSendEmailSentCopyBcc:
    """Tests that send_email includes BCC in the Sent folder copy."""

    @pytest.mark.asyncio
    async def test_sent_copy_includes_bcc_header(self, email_settings_with_save_to_sent):
        handler = ClassicEmailHandler(email_settings_with_save_to_sent)

        mock_msg = MIMEText("Test body")
        mock_send = AsyncMock(return_value=mock_msg)
        mock_append = AsyncMock(return_value=True)

        with patch.object(handler.outgoing_client, "send_email", mock_send):
            with patch.object(handler.outgoing_client, "append_to_sent", mock_append):
                await handler.send_email(
                    recipients=["r@example.com"],
                    subject="Test",
                    body="Test body",
                    bcc=["secret@example.com"],
                )

        appended_msg = mock_append.call_args[0][0]
        assert appended_msg["Bcc"] == "secret@example.com"

    @pytest.mark.asyncio
    async def test_sent_copy_no_bcc_when_none(self, email_settings_with_save_to_sent):
        handler = ClassicEmailHandler(email_settings_with_save_to_sent)

        mock_msg = MIMEText("Test body")
        mock_send = AsyncMock(return_value=mock_msg)
        mock_append = AsyncMock(return_value=True)

        with patch.object(handler.outgoing_client, "send_email", mock_send):
            with patch.object(handler.outgoing_client, "append_to_sent", mock_append):
                await handler.send_email(
                    recipients=["r@example.com"],
                    subject="Test",
                    body="Test body",
                )

        appended_msg = mock_append.call_args[0][0]
        assert appended_msg["Bcc"] is None


class TestHandlerErrorHandling:
    """Tests for error handling in ClassicEmailHandler.send_email."""

    @pytest.mark.asyncio
    async def test_send_email_continues_on_append_error(self):
        """Test that send_email continues even if append_to_sent fails."""
        settings = EmailSettings(
            account_name="test",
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
            save_to_sent=True,
            sent_folder_name="Sent",
        )
        handler = ClassicEmailHandler(settings)

        mock_msg = MIMEText("Test body")
        mock_send = AsyncMock(return_value=mock_msg)
        mock_append = AsyncMock(side_effect=Exception("IMAP connection failed"))

        with patch.object(handler.outgoing_client, "send_email", mock_send):
            with patch.object(handler.outgoing_client, "append_to_sent", mock_append):
                # Should not raise exception even though append fails
                await handler.send_email(
                    recipients=["recipient@example.com"],
                    subject="Test",
                    body="Test body",
                )

                # Email should still be sent
                mock_send.assert_called_once()
                # Append was attempted
                mock_append.assert_called_once()


@pytest.mark.parametrize(
    "case", json.loads((Path(__file__).parents[1] / "frontend/src/test/sentCopyCases.json").read_text(encoding="utf-8"))
)
@pytest.mark.parametrize("override", [None, True, False])
def test_sent_copy_matches_editor_preview(case, override):
    settings = EmailSettings.init(
        account_name="primary",
        full_name="Alice",
        email_address="alice@example.test",
        user_name="alice",
        password="fixture",
        imap_host=case.get("imap", "imap.example.test"),
        smtp_host=case["smtp"],
        smtp_user_name=case.get("user"),
        sent_folder_name=case.get("folder"),
        save_to_sent=override,
    )
    default_enabled = case["reason"] != "provider_auto_saves"
    effective = default_enabled if override is None else override
    assert settings.sent_copy == (effective, default_enabled, case["reason"])
    assert ClassicEmailHandler(settings).save_to_sent is effective


@pytest.mark.asyncio
@pytest.mark.parametrize("override,expected", [(None, False), (False, False), (True, True)])
async def test_netease_send_email_appends_only_with_override(email_settings_with_save_to_sent, override, expected):
    settings = email_settings_with_save_to_sent
    settings.outgoing.host = "smtp.163.com"
    settings.sent_folder_name = None
    settings.save_to_sent = override
    handler = ClassicEmailHandler(settings)
    handler.outgoing_client.send_email = AsyncMock(return_value=MIMEText("Test body"))
    handler.outgoing_client.append_to_sent = AsyncMock()
    await handler.send_email(recipients=["recipient@example.test"], subject="Test", body="Test body")
    handler.outgoing_client.send_email.assert_awaited_once()
    assert handler.outgoing_client.append_to_sent.await_count == int(expected)
