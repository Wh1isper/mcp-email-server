"""Tests for the save_to_mailbox feature — IMAP APPEND to arbitrary folders."""

import re
from email.header import Header, decode_header, make_header
from email.headerregistry import Address, AddressHeader
from email.message import EmailMessage
from email.mime.text import MIMEText
from email.parser import BytesParser, Parser
from email.policy import SMTP, SMTPUTF8, compat32, default
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_email_server.adapters.mutations import ClassicMutationProvider
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.mutations import (
    AppendMutationOutcome,
    DraftAppendCommand,
    MutationAccountSnapshot,
    SaveToMailboxCommand,
)
from mcp_email_server.config import EmailServer, EmailSettings
from mcp_email_server.emails.classic import (
    ClassicEmailHandler,
    EmailClient,
    _serialize_message_for_imap_append,
    _validate_flags,
)

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

_OUTGOING_SERVER = {
    "user_name": "test_user",
    "password": "test_password",
    "host": "smtp.example.com",
    "port": 465,
    "use_ssl": True,
}

_INCOMING_SERVER = {
    "user_name": "test_user",
    "password": "test_password",
    "host": "imap.example.com",
    "port": 993,
    "use_ssl": True,
}


@pytest.fixture
def outgoing_server():
    return EmailServer(**_OUTGOING_SERVER)


@pytest.fixture
def incoming_server():
    return EmailServer(**_INCOMING_SERVER)


@pytest.fixture
def email_client(outgoing_server):
    return EmailClient(outgoing_server, sender="Test User <test@example.com>")


@pytest.fixture
def email_settings():
    return EmailSettings(
        account_name="test_account",
        full_name="Test User",
        email_address="test@example.com",
        incoming=EmailServer(**_INCOMING_SERVER),
        outgoing=EmailServer(**_OUTGOING_SERVER),
    )


def test_saved_message_quotes_sender_display_name_that_contains_at_sign(
    email_settings: EmailSettings,
) -> None:
    address = "test@example.com"
    settings = email_settings.model_copy(update={"full_name": address, "email_address": address})
    client = ClassicEmailHandler(settings).incoming_client

    message = client.compose_message(["recipient@example.com"], "Draft", "body", include_bcc_header=True)

    assert message["From"] == '"test@example.com" <test@example.com>'
    assert b'From: "test@example.com" <test@example.com>' in message.as_bytes(policy=SMTP)


@pytest.fixture
def mock_imap(completed_awaitable):
    mock = AsyncMock()
    mock._client_task = completed_awaitable
    mock.wait_hello_from_server = AsyncMock()
    mock.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
    mock.select = AsyncMock(return_value=("OK", []))
    mock.append = AsyncMock(return_value=("OK", []))
    mock.logout = AsyncMock()
    return mock


# ---------------------------------------------------------------------------
# Flag validation
# ---------------------------------------------------------------------------


class TestValidateFlags:
    """Tests for _validate_flags — IMAP flag injection prevention."""

    def test_valid_system_flags(self):
        result = _validate_flags([r"\Draft", r"\Seen"])
        assert result == r"(\Draft \Seen)"

    def test_valid_custom_keyword(self):
        result = _validate_flags(["MyLabel", r"\Flagged"])
        assert result == r"(MyLabel \Flagged)"

    def test_empty_list(self):
        assert _validate_flags([]) == "()"

    def test_rejects_parentheses(self):
        with pytest.raises(ValueError, match="Invalid IMAP flag"):
            _validate_flags([r"\Seen) 25-Dec-2025 {99999}"])

    def test_rejects_spaces(self):
        with pytest.raises(ValueError, match="Invalid IMAP flag"):
            _validate_flags([r"\Seen \Deleted"])

    def test_rejects_braces(self):
        with pytest.raises(ValueError, match="Invalid IMAP flag"):
            _validate_flags(["{literal}"])

    def test_rejects_asterisk(self):
        with pytest.raises(ValueError, match="Invalid IMAP flag"):
            _validate_flags(["*"])

    def test_rejects_empty_string(self):
        with pytest.raises(ValueError, match="Invalid IMAP flag"):
            _validate_flags([""])

    def test_accepts_all_legal_keyword_atom_forms(self):
        assert _validate_flags(["123flag", "$Forwarded", "project.name"]) == "(123flag $Forwarded project.name)"


# ---------------------------------------------------------------------------
# Cycle 1: compose_message
# ---------------------------------------------------------------------------


class TestComposeMessage:
    """Tests for EmailClient.compose_message — extracted message composition."""

    def test_plain_text_message(self, email_client):
        msg = email_client.compose_message(
            recipients=["recipient@example.com"],
            subject="Test Subject",
            body="Hello world",
        )
        assert msg["Subject"] == "Test Subject"
        assert "recipient@example.com" in msg["To"]
        assert msg["From"] == "Test User <test@example.com>"
        assert msg["Date"] is not None
        assert msg["Message-Id"] is not None
        assert msg.get_all("MIME-Version") == ["1.0"]
        assert msg["User-Agent"] == "mcp-email-server"
        assert msg["X-Mailer"] == "mcp-email-server"

    def test_html_message(self, email_client):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="HTML",
            body="<b>bold</b>",
            html=True,
        )
        assert msg.get_content_type() == "text/html"

    def test_cc_header(self, email_client):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="CC",
            body="body",
            cc=["cc1@example.com", "cc2@example.com"],
        )
        assert "cc1@example.com" in msg["Cc"]
        assert "cc2@example.com" in msg["Cc"]

    def test_bcc_not_in_headers(self, email_client):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="BCC",
            body="body",
            bcc=["secret@example.com"],
        )
        assert msg["Bcc"] is None  # BCC must not appear in headers

    def test_threading_headers(self, email_client):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="Re: Thread",
            body="reply",
            in_reply_to="<original@example.com>",
            references="<original@example.com>",
        )
        assert msg["In-Reply-To"] == "<original@example.com>"
        assert msg["References"] == "<original@example.com>"

    def test_bare_threading_message_ids_gain_rfc_delimiters(self, email_client):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="Re: Thread",
            body="reply",
            in_reply_to="parent@example.com",
            references="root@example.com <parent@example.com>",
        )

        assert msg["In-Reply-To"] == "<parent@example.com>"
        assert msg["References"] == "<root@example.com> <parent@example.com>"
        headers = msg.as_bytes(policy=SMTP).partition(b"\r\n\r\n")[0]
        assert b"In-Reply-To: <parent@example.com>" in headers
        assert b"References: <root@example.com> <parent@example.com>" in headers

    @pytest.mark.parametrize(
        "historical_message_ids",
        [
            '<"legacy id"@example.com>',
            "first@example.com, second@example.com",
            "first(comment)@example.com second@example.com",
            "first..last@example.com second@example.com",
            "<first@example.com><second@example.com>",
        ],
    )
    def test_non_simple_threading_syntax_is_preserved(self, email_client, historical_message_ids):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="Re: Thread",
            body="reply",
            in_reply_to=historical_message_ids,
            references=historical_message_ids,
        )

        assert msg["In-Reply-To"] == historical_message_ids
        assert msg["References"] == historical_message_ids

    def test_bare_domain_literal_message_id_gains_rfc_delimiters(self, email_client):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="Re: Thread",
            body="reply",
            in_reply_to="parent@[IPv6:2001:db8::1]",
        )

        assert msg["In-Reply-To"] == "<parent@[IPv6:2001:db8::1]>"

    def test_threading_normalization_cannot_exceed_header_limit(self):
        bare_message_id = "a@" + "b" * (APPLICATION_LIMITS.header_bytes - 2)
        command = SaveToMailboxCommand(
            account_name="test",
            recipients=("recipient@example.com",),
            subject="Draft",
            body="body",
            in_reply_to=bare_message_id,
        )

        with pytest.raises(ValueError, match=rf"in_reply_to exceeds {APPLICATION_LIMITS.header_bytes} bytes"):
            command.validate()

    def test_unicode_subject(self, email_client):
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="Tesüöä",
            body="body",
        )
        # Should not raise; subject is encoded via Header
        assert msg["Subject"] is not None

    def test_with_attachments(self, email_client, tmp_path):
        test_file = tmp_path / "doc.txt"
        test_file.write_text("file content")
        msg = email_client.compose_message(
            recipients=["r@example.com"],
            subject="Attach",
            body="see attached",
            attachments=[str(test_file)],
        )
        assert msg.get_content_type() == "multipart/mixed"


@pytest.mark.parametrize(
    ("display_name", "folded"),
    [
        ("Jan Gęśla", False),
        ("Gęśla, Jan", False),
        ("王小明", False),
        ("Zażółć gęślą jaźń, " * 4 + "Jan", True),
        ("長" * 80 + ", 春", True),
    ],
    ids=["polish", "quoted-comma", "cjk", "folded-polish", "folded-cjk"],
)
def test_compose_display_names_and_ascii_mailboxes_round_trip_on_the_wire(
    outgoing_server, display_name: str, *, folded: bool
) -> None:
    client = EmailClient(outgoing_server, sender=str(Address("Zoë, Sender", "test", "example.com")))
    named = str(Address(display_name, "jan", "example.com"))
    plain = "plain@example.com"
    message = client.compose_message(
        [named, plain],
        "Spotkanie — 會議",
        "Treść — 內容",
        cc=[named, plain],
        bcc=[named, plain],
        reply_to=named,
        include_bcc_header=True,
    )

    message["Sender"] = "王小明 <sender@example.com>"
    wire = _serialize_message_for_imap_append(message)

    assert message.policy is compat32
    assert wire.isascii()
    headers, separator, _ = wire.partition(b"\r\n\r\n")
    assert separator

    parsed = BytesParser(policy=default).parsebytes(wire)
    assert parsed["Subject"] == "Spotkanie — 會議"
    for field, name, username in (("From", "Zoë, Sender", "test"), ("Sender", "王小明", "sender")):
        header = parsed[field]
        assert isinstance(header, AddressHeader)
        assert header.addresses == (Address(name, username, "example.com"),)
    raw_headers = dict(parsed.raw_items())
    for field in ("To", "Cc", "Bcc", "Reply-To"):
        header = parsed[field]
        assert isinstance(header, AddressHeader)
        expected = ["jan@example.com"] if field == "Reply-To" else ["jan@example.com", plain]
        assert [address.addr_spec for address in header.addresses] == expected
        field_wire = re.search(rb"(?m)^" + field.encode() + rb":[^\r\n]*(?:\r\n[ \t][^\r\n]*)*", headers)
        assert field_wire is not None
        assert all(len(line) <= 76 for line in field_wire.group().split(b"\r\n"))

        phrase, delimiter, remainder = raw_headers[field].partition("<jan@example.com>")
        assert delimiter
        assert re.sub(r"\r\n[ \t]+", " ", remainder) == ("" if field == "Reply-To" else f", {plain}")
        words = re.findall(r"=\?[^?]+\?[bBqQ]\?[^?]+\?=", phrase)
        assert words
        assert all(len(word) <= 75 for word in words)
        if folded:
            assert len(words) > 1
            assert "\r\n " in phrase
            # Adjacent encoded-word whitespace is ignored by RFC 2047 decoding.
            # AddressHeader may retain it between words split by the stdlib folder.
            assert str(make_header(decode_header(phrase))).strip() == display_name
        else:
            assert header.addresses[0].display_name == display_name


def test_imap_append_uses_structured_address_folding_for_compat32_input() -> None:
    message = MIMEText("body")
    message["To"] = "Jan Gęśla <jan@example.com>"

    wire = _serialize_message_for_imap_append(message, utf8=False)

    assert b"<jan@example.com>" in wire
    assert b"<jan@example.com>" not in message.as_bytes()


def test_imap_append_preserves_long_ascii_thread_ids(email_client) -> None:
    parent = "<" + "a" * 74 + "@example.org>"
    root = "<" + "b" * 74 + "@example.org>"
    message = email_client.compose_message(
        ["Jan Gęśla <jan@example.com>"],
        "Re: Thread",
        "Body",
        in_reply_to=parent,
        references=f"{root} {parent}",
    )

    wire = _serialize_message_for_imap_append(message)

    assert b"<jan@example.com>" in wire
    headers = wire.partition(b"\r\n\r\n")[0]
    threading = re.findall(rb"(?m)^(?:In-Reply-To|References):[^\r\n]*(?:\r\n[ \t][^\r\n]*)*", headers)
    assert len(threading) == 2
    assert parent.encode() in threading[0]
    assert root.encode() in threading[1]
    assert parent.encode() in threading[1]
    assert all(b"=?" not in field for field in threading)


def test_imap_append_accepts_legacy_header_objects() -> None:
    message = MIMEText("body")
    message["Subject"] = Header("Zażółć", "utf-8")
    message["To"] = "Jan Gęśla <jan@example.com>"

    wire = _serialize_message_for_imap_append(message)

    assert wire.isascii()
    assert b"<jan@example.com>" in wire
    assert BytesParser(policy=default).parsebytes(wire)["Subject"] == "Zażółć"


def test_imap_append_preserves_custom_compat32_transfer_encoding() -> None:
    policy = compat32.clone(cte_type="7bit")
    message = BytesParser(policy=policy).parsebytes(
        b"To: jan@example.com\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"Content-Transfer-Encoding: 8bit\r\n"
        b"\r\nCaf\xc3\xa9\r\n"
    )

    wire = _serialize_message_for_imap_append(message)

    assert wire.isascii()
    assert wire == message.as_bytes(policy=policy.clone(linesep="\r\n"))
    assert BytesParser(policy=default).parsebytes(wire).get_content().strip() == "Café"


def test_imap_append_preserves_custom_modern_policy() -> None:
    policy = default.clone(max_line_length=48, refold_source="all")
    message = EmailMessage(policy=policy)
    message["To"] = "Jan Gęśla <jan@example.com>"
    message["Subject"] = "A subject long enough to fold under the custom policy"
    message.set_content("Body")

    wire = _serialize_message_for_imap_append(message)

    assert wire == message.as_bytes(policy=policy.clone(linesep="\r\n"))
    assert b"\r\n " in wire
    assert wire != message.as_bytes(policy=SMTP)
    assert message.policy is policy


@pytest.mark.parametrize("utf8_address_in", ["to", "reply-to"])
def test_compose_mixed_mailboxes_use_utf8_for_the_entire_header_set(email_client, utf8_address_in: str) -> None:
    named = '"Gęśla, Jan" <jan@example.com>'
    international = "王小明 <用户@例子.example>"
    recipients = [named, international] if utf8_address_in == "to" else [named]
    reply_to = international if utf8_address_in == "reply-to" else named
    message = email_client.compose_message(
        recipients,
        "会議",
        "Body",
        cc=[named],
        bcc=[named],
        reply_to=reply_to,
        include_bcc_header=True,
    )

    assert message.policy is SMTPUTF8
    wire = _serialize_message_for_imap_append(message)
    assert wire == message.as_bytes() == message.as_string().encode("utf-8")
    headers = wire.partition(b"\r\n\r\n")[0]
    assert "<用户@例子.example>".encode() in headers
    assert named.encode() in headers
    assert b"=?" not in headers

    # BytesParser can expose raw RFC 6532 UTF-8 as surrogate escapes. Parse
    # decoded UTF-8 to verify the structured header values independently.
    parsed = Parser(policy=default).parsestr(wire.decode("utf-8"))
    ascii_address = Address("Gęśla, Jan", "jan", "example.com")
    utf8_address = Address("王小明", "用户", "例子.example")
    for field, expected in {
        "To": (ascii_address, utf8_address) if utf8_address_in == "to" else (ascii_address,),
        "Cc": (ascii_address,),
        "Bcc": (ascii_address,),
        "Reply-To": (utf8_address,) if utf8_address_in == "reply-to" else (ascii_address,),
    }.items():
        header = parsed[field]
        assert isinstance(header, AddressHeader)
        assert header.addresses == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("recipientless_draft", [False, True], ids=["save-to-mailbox", "save-draft"])
async def test_mutation_append_keeps_ascii_mailboxes_and_allows_an_empty_draft(
    email_settings, mock_imap, *, recipientless_draft: bool
) -> None:
    handler = ClassicEmailHandler(email_settings)
    provider = ClassicMutationProvider(handler)
    account = MutationAccountSnapshot(
        account_name=email_settings.account_name,
        email_address=email_settings.email_address,
        full_name=email_settings.full_name,
        mode="legacy",
        allowed_senders=(),
        allowed_recipients=(),
        report_blocked_mutations=False,
        can_send=True,
        allowed_mutations=("append", "draft", "organize"),
    )
    if recipientless_draft:
        command = DraftAppendCommand(account.account_name, (), "未完成", "Body", flags=(r"\Draft",))
    else:
        command = SaveToMailboxCommand(
            account.account_name,
            ("Jan Gęśla <jan@example.com>",),
            "未完成",
            "Body",
            cc=("王小明 <cc@example.com>",),
            bcc=('"Gęśla, Jan" <bcc@example.com>',),
            flags=(),
        )
    mock_imap.append.return_value = ("OK", [b"[APPENDUID 7 42]"])

    with patch.object(handler.incoming_client, "_connect_imap_server", AsyncMock(return_value=mock_imap)):
        result = await provider.save_to_mailbox(command, account)

    assert result.status == "succeeded"
    assert mock_imap.append.await_count == 1
    payload = mock_imap.append.await_args.args[0]
    assert payload.isascii()
    parsed = BytesParser(policy=default).parsebytes(payload)
    assert parsed["Subject"] == "未完成"
    assert parsed["Message-Id"] == result.message_id
    if recipientless_draft:
        assert parsed["To"] == ""
        assert parsed["Cc"] is parsed["Bcc"] is None
        assert mock_imap.append.await_args.kwargs["flags"] == r"(\Draft)"
    else:
        for field, name, address in (
            ("To", "Jan Gęśla", "jan"),
            ("Cc", "王小明", "cc"),
            ("Bcc", "Gęśla, Jan", "bcc"),
        ):
            header = parsed[field]
            assert isinstance(header, AddressHeader)
            assert header.addresses == (Address(name, address, "example.com"),)


@pytest.mark.parametrize(
    ("html", "with_attachment"),
    [(False, False), (True, False), (False, True)],
    ids=["plain", "html", "attachment"],
)
def test_compose_message_serializes_compatibility_headers_once(
    email_client, tmp_path, *, html: bool, with_attachment: bool
) -> None:
    attachments: list[str] | None = None
    if with_attachment:
        attachment = tmp_path / "document.txt"
        attachment.write_text("attachment content")
        attachments = [str(attachment)]

    message = email_client.compose_message(
        recipients=["recipient@example.com"],
        subject="Compatibility",
        body="message body",
        html=html,
        attachments=attachments,
    )
    serialized_headers = message.as_bytes(policy=SMTP).partition(b"\r\n\r\n")[0].split(b"\r\n")

    assert message.get_all("MIME-Version") == ["1.0"]
    assert serialized_headers.count(b"MIME-Version: 1.0") == 1
    assert serialized_headers.count(b"User-Agent: mcp-email-server") == 1
    assert serialized_headers.count(b"X-Mailer: mcp-email-server") == 1


def test_compose_message_preserves_attachment_mime_main_type(email_client, tmp_path) -> None:
    image = tmp_path / "pixel.png"
    payload = b"\x89PNG\r\n\x1a\ncontent"
    image.write_bytes(payload)

    message = email_client.compose_message(
        recipients=["r@example.com"],
        subject="Image",
        body="see attached",
        attachments=[str(image)],
    )
    attachment = next(part for part in message.walk() if part.get_filename() == "pixel.png")

    assert attachment.get_content_type() == "image/png"
    assert attachment.get_payload(decode=True) == payload


class TestComposeMessageBccHeader:
    """Tests for BCC header inclusion in compose_message."""

    def test_bcc_header_included_when_flag_true(self, email_client):
        msg = email_client.compose_message(
            ["r@example.com"],
            "Sub",
            "Body",
            bcc=["secret@example.com"],
            include_bcc_header=True,
        )
        assert msg["Bcc"] == "secret@example.com"

    def test_bcc_header_multiple_recipients(self, email_client):
        msg = email_client.compose_message(
            ["r@example.com"],
            "Sub",
            "Body",
            bcc=["a@example.com", "b@example.com"],
            include_bcc_header=True,
        )
        assert msg["Bcc"] == "a@example.com, b@example.com"

    def test_bcc_header_omitted_when_empty_list(self, email_client):
        msg = email_client.compose_message(
            ["r@example.com"],
            "Sub",
            "Body",
            bcc=[],
            include_bcc_header=True,
        )
        assert msg["Bcc"] is None

    def test_bcc_header_omitted_when_none(self, email_client):
        msg = email_client.compose_message(
            ["r@example.com"],
            "Sub",
            "Body",
            bcc=None,
            include_bcc_header=True,
        )
        assert msg["Bcc"] is None


# ---------------------------------------------------------------------------
# Cycle 2: append_to_mailbox
# ---------------------------------------------------------------------------


class TestAppendToMailbox:
    """Tests for EmailClient.append_to_mailbox — IMAP APPEND to a specific folder."""

    @pytest.mark.asyncio
    async def test_append_success(self, email_client, incoming_server, mock_imap):
        msg = MIMEText("Draft body")
        msg["Subject"] = "Draft"
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            result = await email_client.append_to_mailbox(msg, incoming_server, "Drafts")
        assert result == "unknown"  # no APPENDUID in mock response
        mock_imap.select.assert_called_with('"Drafts"')
        mock_imap.append.assert_called_once()

    @pytest.mark.asyncio
    async def test_append_encodes_unicode_mailbox(self, email_client, incoming_server, mock_imap):
        msg = MIMEText("body")
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            result = await email_client.append_to_mailbox(msg, incoming_server, "Entwürfe")

        assert result == "unknown"
        mock_imap.select.assert_called_with('"Entw&APw-rfe"')
        _, kwargs = mock_imap.append.call_args
        assert kwargs["mailbox"] == '"Entw&APw-rfe"'

    @pytest.mark.asyncio
    async def test_append_returns_uid_from_appenduid(self, email_client, incoming_server, mock_imap):
        mock_imap.append = AsyncMock(return_value=("OK", [b"[APPENDUID 1234567890 42] APPEND completed"]))
        msg = MIMEText("body")
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            result = await email_client.append_to_mailbox(msg, incoming_server, "Drafts")
        assert result == "42"

    @pytest.mark.asyncio
    async def test_append_with_custom_flags(self, email_client, incoming_server, mock_imap):
        msg = MIMEText("body")
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            await email_client.append_to_mailbox(msg, incoming_server, "Templates", flags=r"(\Seen \Flagged)")
        _, kwargs = mock_imap.append.call_args
        assert kwargs["flags"] == r"(\Seen \Flagged)"

    @pytest.mark.asyncio
    async def test_append_folder_not_found(self, email_client, incoming_server, mock_imap):
        mock_imap.select = AsyncMock(return_value=("NO", []))
        msg = MIMEText("body")
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            result = await email_client.append_to_mailbox(msg, incoming_server, "Nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_append_login_failure(self, email_client, incoming_server, mock_imap):
        mock_imap.login = AsyncMock(side_effect=Exception("Auth failed"))
        msg = MIMEText("body")
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            with pytest.raises(ConnectionError, match=r"IMAP login failed \(TRANSPORT\)") as exc_info:
                await email_client.append_to_mailbox(msg, incoming_server, "Drafts")
        assert "Auth failed" not in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_append_imap_append_fails(self, email_client, incoming_server, mock_imap):
        mock_imap.append = AsyncMock(return_value=("NO", [b"APPEND failed"]))
        msg = MIMEText("body")
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            result = await email_client.append_to_mailbox(msg, incoming_server, "Drafts")
        assert result is None

    @pytest.mark.asyncio
    async def test_append_non_ssl(self, mock_imap):
        server = EmailServer(
            user_name="test_user",
            password="test_password",
            host="smtp.example.com",
            port=25,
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
        msg = MIMEText("body")
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4.return_value = mock_imap
            result = await client.append_to_mailbox(msg, incoming_non_ssl, "Drafts")
        assert result == "unknown"
        mock_lib.IMAP4.assert_called_once()


# ---------------------------------------------------------------------------
# Cycle 3: ClassicEmailHandler.save_to_mailbox
# ---------------------------------------------------------------------------


class TestClassicEmailHandlerSaveToMailbox:
    """Tests for ClassicEmailHandler.save_to_mailbox — end-to-end orchestration."""

    @pytest.mark.asyncio
    async def test_bare_threading_ids_are_bracketed_in_append_payload(self, email_settings, mock_imap):
        handler = ClassicEmailHandler(email_settings)

        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            await handler.save_to_mailbox(
                recipients=["r@example.com"],
                subject="Re: Thread",
                body="reply",
                in_reply_to="parent@example.com",
                references="root@example.com parent@example.com",
            )

        payload = mock_imap.append.call_args.args[0]
        assert b"In-Reply-To: <parent@example.com>\r\n" in payload
        assert b"References: <root@example.com> <parent@example.com>\r\n" in payload

    @pytest.mark.asyncio
    async def test_save_to_drafts_default_flags(self, email_settings):
        handler = ClassicEmailHandler(email_settings)
        mock_compose = MIMEText("body")
        mock_compose["Message-Id"] = "<test-id@example.com>"
        mock_append = AsyncMock(return_value="42")

        with patch.object(handler.incoming_client, "compose_message", return_value=mock_compose):
            with patch.object(handler.incoming_client, "append_to_mailbox", mock_append):
                result = await handler.save_to_mailbox(
                    recipients=["r@example.com"],
                    subject="Draft",
                    body="draft body",
                )

        assert "<test-id@example.com>" in result
        assert "uid:42" in result
        mock_append.assert_called_once_with(
            mock_compose,
            email_settings.incoming,
            "Drafts",
            r"(\Draft \Seen)",
        )

    @pytest.mark.asyncio
    async def test_save_to_custom_folder_custom_flags(self, email_settings):
        handler = ClassicEmailHandler(email_settings)
        mock_compose = MIMEText("body")
        mock_compose["Message-Id"] = "<test-id@example.com>"
        mock_append = AsyncMock(return_value="99")

        with patch.object(handler.incoming_client, "compose_message", return_value=mock_compose):
            with patch.object(handler.incoming_client, "append_to_mailbox", mock_append):
                await handler.save_to_mailbox(
                    recipients=["r@example.com"],
                    subject="Template",
                    body="body",
                    mailbox="Templates",
                    flags=[r"\Seen", r"\Flagged"],
                )

        mock_append.assert_called_once_with(
            mock_compose,
            email_settings.incoming,
            "Templates",
            r"(\Seen \Flagged)",
        )

    @pytest.mark.asyncio
    async def test_save_raises_on_failure(self, email_settings):
        handler = ClassicEmailHandler(email_settings)
        mock_compose = MIMEText("body")
        mock_append = AsyncMock(return_value=None)

        with patch.object(handler.incoming_client, "compose_message", return_value=mock_compose):
            with patch.object(handler.incoming_client, "append_to_mailbox", mock_append):
                with pytest.raises(RuntimeError, match="Failed to save email"):
                    await handler.save_to_mailbox(
                        recipients=["r@example.com"],
                        subject="Fail",
                        body="body",
                        mailbox="Nonexistent",
                    )

    @pytest.mark.asyncio
    async def test_save_rejects_invalid_flags(self, email_settings):
        handler = ClassicEmailHandler(email_settings)
        with pytest.raises(ValueError, match="Invalid IMAP flag"):
            await handler.save_to_mailbox(
                recipients=["r@example.com"],
                subject="Bad flags",
                body="body",
                flags=[r"\Seen) {9999}"],
            )


class TestSaveToMailboxWithoutSmtp:
    """save_to_mailbox is a pure IMAP operation — no SMTP configuration required."""

    @pytest.mark.asyncio
    async def test_imap_only_account_saves_successfully(self, mock_imap):
        imap_only_settings = EmailSettings(
            account_name="imap_only",
            full_name="Imap Only",
            email_address="imap-only@example.com",
            incoming=EmailServer(**_INCOMING_SERVER),
        )
        handler = ClassicEmailHandler(imap_only_settings)
        assert handler.outgoing_client is None

        mock_imap.append = AsyncMock(return_value=("OK", [b"[APPENDUID 1234567890 7] APPEND completed"]))
        with patch("mcp_email_server.emails.classic.aioimaplib") as mock_lib:
            mock_lib.IMAP4_SSL.return_value = mock_imap
            result = await handler.save_to_mailbox(
                recipients=["r@example.com"],
                subject="Draft",
                body="draft body",
            )

        assert "uid:7" in result
        mock_imap.select.assert_called_with('"Drafts"')


class TestSaveToMailboxBcc:
    """Tests that save_to_mailbox preserves BCC in the saved message."""

    @pytest.mark.asyncio
    async def test_save_to_mailbox_includes_bcc_header(self, email_settings):
        handler = ClassicEmailHandler(email_settings)
        mock_append = AsyncMock(return_value="42")

        # Don't mock compose_message — let it run for real so we verify
        # include_bcc_header=True is actually passed and produces a Bcc header
        with patch.object(handler.incoming_client, "append_to_mailbox", mock_append):
            await handler.save_to_mailbox(
                recipients=["r@example.com"],
                subject="Draft",
                body="draft body",
                bcc=["secret@example.com"],
            )

        appended_msg = mock_append.call_args[0][0]
        assert appended_msg["Bcc"] == "secret@example.com"


# ---------------------------------------------------------------------------
# Cycle 4: MCP tool
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_save_to_mailbox_tool_success(monkeypatch):
    command_handler = AsyncMock(
        return_value=AppendMutationOutcome("succeeded", "<msg-id@example.com>", uid="42", mailbox="Drafts")
    )
    monkeypatch.setattr("mcp_email_server.app.save_to_mailbox_command", command_handler)

    from mcp_email_server.app import save_to_mailbox

    result = await save_to_mailbox("test", ["r@example.com"], "Draft", "body")
    assert result.mailbox == "Drafts"
    assert result.message_id == "<msg-id@example.com>"
    assert result.email_id == "42"


@pytest.mark.asyncio
async def test_save_to_mailbox_tool_imap_only_account(monkeypatch):
    """Saving through the application contract does not require SMTP."""
    command_handler = AsyncMock(
        return_value=AppendMutationOutcome("succeeded", "<msg-id@example.com>", uid="7", mailbox="Drafts")
    )
    monkeypatch.setattr("mcp_email_server.app.save_to_mailbox_command", command_handler)

    from mcp_email_server.app import save_to_mailbox

    result = await save_to_mailbox("imap_only", ["r@example.com"], "Draft", "body")
    assert result.mailbox == "Drafts"
    assert result.email_id == "7"


@pytest.mark.asyncio
async def test_save_to_mailbox_tool_custom_folder(monkeypatch):
    command_handler = AsyncMock(
        return_value=AppendMutationOutcome("succeeded", "<msg-id@example.com>", uid="99", mailbox="INBOX.Drafts")
    )
    monkeypatch.setattr("mcp_email_server.app.save_to_mailbox_command", command_handler)

    from mcp_email_server.app import save_to_mailbox

    result = await save_to_mailbox(
        "test",
        ["r@example.com"],
        "Draft",
        "body",
        mailbox="INBOX.Drafts",
        flags=[r"\Draft", r"\Seen"],
    )
    assert result.mailbox == "INBOX.Drafts"
    command = command_handler.await_args.args[0]
    assert command.mailbox == "INBOX.Drafts"
    assert command.flags == (r"\Draft", r"\Seen")
