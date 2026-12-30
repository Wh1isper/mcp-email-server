import asyncio
import email
import ssl
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.parser import Parser
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from aiosmtplib.email import flatten_message

from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.metadata import MetadataProviderObservationError
from mcp_email_server.config import EmailServer
from mcp_email_server.emails.classic import (
    EmailClient,
    ImapAuthenticationError,
    _create_smtp_ssl_context,
    _html_links,
    _html_to_text,
    _imap_login,
)


@pytest.mark.parametrize("root_position", [0, 1])
@pytest.mark.parametrize("plain_alternative", [False, True])
def test_body_links_only_use_related_root(email_client, root_position, plain_alternative):
    related = MIMEMultipart("related", **({"start": "<root@example.test>"} if root_position else {}))
    root = MIMEText('<a href="./report">Report</a>', "html")
    root["Content-ID"] = "(Body) <root@example.test> (HTML (root))"
    auxiliary = MIMEText('<a href="https://example.test/help">Help</a>', "html")
    auxiliary["Content-ID"] = "<aux@example.test>"
    for part in [auxiliary, root] if root_position else [root, auxiliary]:
        related.attach(part)
    message = related
    if plain_alternative:
        message = MIMEMultipart("alternative")
        message.attach(MIMEText("Plain body", "plain"))
        message.attach(related)

    result = email_client._parse_email_data(message.as_bytes())
    window = email_client._parse_email_data(message.as_bytes(), max_body_length=1, include_html=True)

    assert "html_body" not in result
    assert window["html_body"] == '<a href="./report">Report</a>'
    assert result["links"] == window["links"] == [{"text": "Report", "url": "./report"}]
    if plain_alternative:
        assert result["body"] == "Plain body"
    else:
        # Link selection must not change the historical HTML-to-text fallback.
        assert "Help (https://example.test/help)" in result["body"]
        assert "Report (./report)" in result["body"]


@pytest.mark.parametrize("plain_alternative", [False, True])
def test_html_body_preserves_decoded_markup_independently_of_plain_text_window(email_client, plain_alternative):
    html = "  <style>p {color: red}</style><p>café &amp; tea</p>  "
    html_part = MIMEText(html, "html", "iso-8859-1")
    message = html_part
    if plain_alternative:
        message = EmailMessage()
        message.set_content("Plain alternative")
        message.make_alternative()
        message.attach(html_part)
    message["Date"] = "Thu, 01 Jan 2026 00:00:00 +0000"
    raw = message.as_bytes()
    baseline = email_client._parse_email_data(raw, body_offset=2, max_body_length=3)
    assert baseline["body"] == ("ain" if plain_alternative else "fé ") + "...[TRUNCATED]"
    assert email_client._parse_email_data(raw, body_offset=2, max_body_length=3, include_html=True) == {
        **baseline,
        "html_body": html,
    }


@pytest.mark.parametrize("part", [MIMEText("Plain", "plain"), MIMEText("", "html"), MIMEText("  \t", "html")])
def test_html_body_omitted_without_nonblank_html(email_client, part):
    assert "html_body" not in email_client._parse_email_data(part.as_bytes(), include_html=True)


def test_html_body_does_not_fall_back_to_auxiliary_related_parts(email_client):
    related = EmailMessage()
    related.make_related()
    related.set_param("start", "<missing@example.test>")
    html_part = MIMEText("<p>Not the root</p>", "html")
    html_part["Content-ID"] = "<aux@example.test>"
    related.attach(html_part)

    result = email_client._parse_email_data(related.as_bytes(), include_html=True)
    assert "html_body" not in result
    assert result["body"] == "Not the root"


def test_html_body_joins_nonblank_unattached_leaves_and_prunes_encapsulated_messages(email_client):
    raw = (
        b"Date: Thu, 01 Jan 2026 00:00:00 +0000\r\n"
        b'Content-Type: multipart/mixed; boundary="mixed"\r\n\r\n'
        b'--mixed\r\nContent-Type: text/html; name="note.html"\r\n\r\n<p>Attached</p>\r\n'
        b'--mixed\r\nContent-Type: multipart/mixed; boundary="attached"\r\nContent-Disposition: attachment\r\n\r\n'
        b"--attached\r\nContent-Type: text/html\r\n\r\n<p>Attached subtree</p>\r\n--attached--\r\n"
        b"--mixed\r\nContent-Type: message/rfc822\r\n\r\nContent-Type: text/html\r\n\r\n<p>Forwarded</p>\r\n"
        b"--mixed\r\nContent-Type: message/global\r\n\r\nContent-Type: text/html\r\n\r\n<p>Encapsulated</p>\r\n"
        b"--mixed\r\nContent-Type: text/html\r\n\r\n  \t\r\n"
        b"--mixed\r\nContent-Type: text/html\r\n\r\n<p>First</p>\r\n"
        b"--mixed\r\nContent-Type: text/html\r\n\r\n<p>Second</p>\r\n--mixed--\r\n"
    )
    baseline = email_client._parse_email_data(raw)
    assert email_client._parse_email_data(raw, include_html=True) == {
        **baseline,
        "html_body": "<p>First</p><p>Second</p>",
    }


@pytest.mark.parametrize("first_html", ["<div><style>b {color: red}</style><br></div>", "  <p>First body</p>  "])
def test_html_body_joins_apple_mail_parts_across_inline_attachment(email_client, first_html):
    last_html = '<b>Body</b><a href="./report">Report</a><img src="cid:document@example.test">  '
    mixed = EmailMessage()
    mixed.make_mixed()
    mixed.attach(MIMEText(first_html, "html"))
    mixed.add_attachment(b"%PDF-1.4\nTEST\n%%EOF", "application", "pdf", disposition="inline", filename="inline.pdf")
    mixed.attach(MIMEText(last_html, "html"))
    message = MIMEMultipart("alternative", _subparts=[MIMEText("Plain body"), mixed])

    result = email_client._parse_email_data(message.as_bytes(), include_html=True)

    assert result["html_body"] == first_html + last_html
    assert result["body"] == "Plain body"
    assert result["links"] == [{"text": "Report", "url": "./report"}]
    assert result["attachments"] == ["inline.pdf"]


def test_html_body_joins_trailing_footer_in_mixed(email_client):
    body, footer = "<!doctype html><html><p>Body</p></html>", "<footer>Footer</footer>"
    message = MIMEMultipart("mixed", _subparts=[MIMEText(body, "html"), MIMEText(footer, "html")])
    message["Date"] = "Thu, 01 Jan 2026 00:00:00 +0000"
    raw = message.as_bytes()
    baseline = email_client._parse_email_data(raw)

    assert email_client._parse_email_data(raw, include_html=True) == {**baseline, "html_body": body + footer}


def test_html_body_selects_last_eligible_alternative(email_client):
    message = MIMEMultipart(
        "alternative",
        _subparts=[
            MIMEText('<a href="./earlier">Earlier</a>', "html"),
            MIMEText("<p>Last eligible</p>", "html"),
            MIMEText("  \t", "html"),
        ],
    )
    message["Date"] = "Thu, 01 Jan 2026 00:00:00 +0000"
    raw = message.as_bytes()
    baseline = email_client._parse_email_data(raw)

    # Non-selected HTML may still supply links through the separate link traversal.
    assert baseline["links"] == [{"text": "Earlier", "url": "./earlier"}]
    assert email_client._parse_email_data(raw, include_html=True) == {**baseline, "html_body": "<p>Last eligible</p>"}


def test_html_body_falls_back_past_related_with_unmatched_start(email_client):
    broken = MIMEMultipart("related", _subparts=[MIMEText("<p>Auxiliary</p>", "html")], start="<missing@example.test>")
    message = MIMEMultipart("alternative", _subparts=[MIMEText("<p>Earlier</p>", "html"), broken])

    assert email_client._parse_email_data(message.as_bytes(), include_html=True)["html_body"] == "<p>Earlier</p>"


@pytest.mark.parametrize(
    ("start", "expected_root"),
    [("<second@example.test>", "<p>Second root</p>"), (None, "<p>First root</p>"), ("<missing@example.test>", "")],
)
def test_html_body_visits_only_related_root_in_mixed(email_client, start, expected_root):
    first = MIMEText("<p>First root</p>", "html")
    second = MIMEText("<p>Second root</p>", "html")
    second["Content-ID"] = "<second@example.test>"
    related = MIMEMultipart("related", _subparts=[first, second])
    if start is not None:
        related.set_param("start", start)
    message = MIMEMultipart(
        "mixed", _subparts=[MIMEText("<p>Before</p>", "html"), related, MIMEText("<p>After</p>", "html")]
    )

    assert email_client._parse_email_data(message.as_bytes(), include_html=True)["html_body"] == (
        "<p>Before</p>" + expected_root + "<p>After</p>"
    )


def test_html_body_prunes_signed_signature_slot_and_encrypted_subtree(email_client):
    signed = MIMEMultipart(
        "signed", _subparts=[MIMEText("<p>Signed content</p>", "html"), MIMEText("<p>Signature slot</p>", "html")]
    )
    encrypted = MIMEMultipart("encrypted", _subparts=[MIMEText("<p>Encrypted subtree</p>", "html")])
    message = MIMEMultipart("mixed", _subparts=[signed, encrypted, MIMEText("<p>Footer</p>", "html")])

    assert email_client._parse_email_data(message.as_bytes(), include_html=True)["html_body"] == (
        "<p>Signed content</p><p>Footer</p>"
    )


def test_html_body_prunes_implicit_encapsulated_messages_in_digest(email_client):
    raw = (
        b'Content-Type: multipart/digest; boundary="digest"\r\n\r\n'
        b"--digest\r\n\r\nContent-Type: text/html\r\n\r\n<p>Digest entry</p>\r\n--digest--\r\n"
    )
    parsed = email.message_from_bytes(raw, policy=policy.default)
    assert [part.get_content_type() for part in parsed.walk()] == ["multipart/digest", "message/rfc822", "text/html"]
    assert "html_body" not in email_client._parse_email_data(raw, parsed=parsed, include_html=True)


def test_html_body_omitted_for_empty_or_malformed_multipart(email_client):
    malformed = b"Content-Type: multipart/mixed\r\n\r\n<p>No MIME boundary</p>"
    assert "html_body" not in email_client._parse_email_data(malformed, include_html=True)
    assert "html_body" not in email_client._parse_email_data(b"", parsed=MIMEMultipart("mixed"), include_html=True)


@pytest.mark.parametrize("excess", ["", "x"])
def test_html_body_uses_combined_utf8_byte_ceiling(email_client, excess):
    html = "é" * (APPLICATION_LIMITS.body_bytes // 2 - 1)
    last_html = "é" + excess
    message = MIMEMultipart(
        "mixed",
        _subparts=[MIMEText("Plain body"), MIMEText(html, "html", "iso-8859-1"), MIMEText(last_html, "html", "utf-8")],
    )
    result = email_client._parse_email_data(message.as_bytes(), include_html=True)

    assert result["body"] == "Plain body"
    if excess:
        assert "html_body" not in result
    else:
        assert result["html_body"] == html + last_html


def _invalid_unicode_html() -> MIMEText:
    part = MIMEText(r"<p>\ud800</p>", "html")
    part.set_param("charset", "unicode_escape")
    return part


@pytest.mark.parametrize("failure", ["oversize", "encoding"])
def test_html_body_omits_failed_alternative_without_falling_back(email_client, failure):
    failing_part = (
        MIMEText("x" * (APPLICATION_LIMITS.body_bytes + 1), "html")
        if failure == "oversize"
        else _invalid_unicode_html()
    )
    message = MIMEMultipart(
        "alternative", _subparts=[MIMEText("Plain body"), MIMEText("<p>Earlier HTML</p>", "html"), failing_part]
    )
    result = email_client._parse_email_data(message.as_bytes(), include_html=True)

    assert result["body"] == "Plain body"
    assert "html_body" not in result


def test_html_body_with_invalid_unicode_in_selected_subtree_does_not_hide_plain_text(email_client):
    mixed = MIMEMultipart("mixed", _subparts=[MIMEText("<p>Selected HTML</p>", "html"), _invalid_unicode_html()])
    message = MIMEMultipart(
        "alternative", _subparts=[MIMEText("Plain body"), MIMEText("<p>Earlier HTML</p>", "html"), mixed]
    )
    message["Date"] = "Thu, 01 Jan 2026 00:00:00 +0000"
    raw = message.as_bytes()
    baseline = email_client._parse_email_data(raw)

    assert baseline["body"] == "Plain body"
    assert email_client._parse_email_data(raw, include_html=True) == baseline


def test_html_selector_stops_decoding_on_budget_failure(email_client, monkeypatch):
    earlier = MIMEText("Earlier alternative", "html")
    oversize = MIMEText("Oversize HTML", "html")
    trailing = MIMEText("Selected but past budget", "html")
    mixed = MIMEMultipart("mixed", _subparts=[oversize, trailing])
    message = MIMEMultipart("alternative", _subparts=[earlier, mixed])
    decode = MagicMock(return_value="x" * (APPLICATION_LIMITS.body_bytes + 1))
    monkeypatch.setattr(email_client, "_decode_text_part", decode)

    # The legacy body and link traversals are independent of the HTML selector.
    assert email_client._extract_html_body(message) is None
    decode.assert_called_once_with(oversize)


@pytest.mark.asyncio
async def test_forward_source_still_uses_plain_text_fallback(email_client, mock_imap, monkeypatch):
    raw = MIMEText('<p>Read <a href="https://example.test/report">the report</a></p>', "html").as_bytes()
    fetch = AsyncMock(return_value=[f"1 FETCH (BODY[] {{{len(raw)}}}".encode(), raw, b")"])
    monkeypatch.setattr(email_client, "_connect_imap", AsyncMock(return_value=mock_imap))
    monkeypatch.setattr(email_client, "_fetch_email_with_formats", fetch)

    source = await email_client.fetch_forward_source("1")

    assert source["body"].endswith("Read the report (https://example.test/report)")
    assert "html_body" not in source
    assert source["parts"] == []


@pytest.fixture
def email_server():
    return EmailServer(
        user_name="test_user",
        password="test_password",
        host="imap.example.com",
        port=993,
        use_ssl=True,
    )


@pytest.fixture
def email_client(email_server):
    return EmailClient(email_server, sender="Test User <test@example.com>")


@pytest.mark.asyncio
async def test_prepare_imap_connection_closes_transport_on_greeting_failure() -> None:
    imap = MagicMock()
    imap._client_task = asyncio.Future()
    imap._client_task.set_result(None)
    imap.wait_hello_from_server = AsyncMock(side_effect=OSError("greeting failed"))
    imap.protocol = MagicMock()
    imap.protocol.transport = MagicMock()
    server = EmailServer(
        user_name="user",
        password="secret",
        host="imap.example.com",
        port=143,
        use_ssl=False,
    )

    with pytest.raises(OSError, match="greeting failed"):
        await EmailClient._prepare_imap_connection(imap, server)

    imap.protocol.transport.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_prepare_imap_connection_closes_transport_on_starttls_failure() -> None:
    imap = MagicMock()
    imap._client_task = asyncio.Future()
    imap._client_task.set_result(None)
    imap.wait_hello_from_server = AsyncMock()
    imap.protocol = MagicMock()
    imap.protocol.transport = MagicMock()
    server = EmailServer(
        user_name="user",
        password="secret",
        host="imap.example.com",
        port=143,
        use_ssl=False,
        start_ssl=True,
    )

    with (
        patch("mcp_email_server.emails.classic._imap_starttls", AsyncMock(side_effect=OSError("TLS rejected"))),
        pytest.raises(OSError, match="TLS rejected"),
    ):
        await EmailClient._prepare_imap_connection(imap, server)

    imap.protocol.transport.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_prepare_imap_connection_closes_transport_on_cancellation() -> None:
    imap = MagicMock()
    imap._client_task = asyncio.create_task(asyncio.sleep(60))
    imap.wait_hello_from_server = AsyncMock()
    imap.protocol = MagicMock()
    imap.protocol.transport = MagicMock()
    server = EmailServer(
        user_name="user",
        password="secret",
        host="imap.example.com",
        port=143,
        use_ssl=False,
    )

    operation = asyncio.create_task(EmailClient._prepare_imap_connection(imap, server))
    await asyncio.sleep(0)
    operation.cancel()
    with pytest.raises(asyncio.CancelledError):
        await operation

    imap.protocol.transport.close.assert_called_once_with()
    assert imap._client_task.cancelled()


class TestImapLogin:
    @pytest.mark.asyncio
    async def test_imap_login_ok_returns_none(self):
        imap = AsyncMock()
        imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))

        await _imap_login(imap, "user@example.com", "secret")

        imap.login.assert_awaited_once_with("user@example.com", "secret")

    @pytest.mark.asyncio
    async def test_imap_login_no_raises_sanitized_connection_error(self):
        imap = AsyncMock()
        imap.login = AsyncMock(return_value=MagicMock(result="NO", lines=[b"Incorrect login credentials"]))

        with pytest.raises(ImapAuthenticationError) as exc_info:
            await _imap_login(imap, "user@example.com", "secret")

        message = str(exc_info.value)
        assert message == "IMAP login failed (NO)"
        assert "user@example.com" not in message
        assert "Incorrect login credentials" not in message

    @pytest.mark.asyncio
    async def test_imap_login_bad_does_not_expose_non_utf8_provider_detail(self):
        imap = AsyncMock()
        imap.login = AsyncMock(return_value=MagicMock(result="BAD", lines=[b"bad byte: \xff"]))

        with pytest.raises(ImapAuthenticationError) as exc_info:
            await _imap_login(imap, "user@example.com", "secret")

        assert str(exc_info.value) == "IMAP login failed (BAD)"


@pytest.mark.asyncio
async def test_imap_login_timeout_preserves_timeout_category() -> None:
    imap = AsyncMock()
    imap.login = AsyncMock(side_effect=TimeoutError("provider detail"))

    with pytest.raises(TimeoutError, match="provider detail"):
        await _imap_login(imap, "user@example.com", "secret")


@pytest.mark.asyncio
@pytest.mark.parametrize("email_id", ["1\r\nNOOP", "1 2", "1:*", "1,2", "0", "01", str(2**32), "\u0661"])
async def test_low_level_read_uid_sinks_reject_before_imap_io(email_client: EmailClient, email_id: str) -> None:
    connect = AsyncMock(side_effect=AssertionError("invalid UID must not open IMAP"))

    with patch.object(email_client, "_connect_imap", connect):
        with pytest.raises(ValueError, match=r"canonical|maximum"):
            await email_client.get_email_body_by_id(email_id)
        with pytest.raises(ValueError, match=r"canonical|maximum"):
            await email_client.fetch_attachment(email_id, "file.txt")

    connect.assert_not_awaited()


@pytest.mark.asyncio
async def test_low_level_mutation_uid_sinks_reject_before_imap_io(email_client: EmailClient) -> None:
    connect = AsyncMock(side_effect=AssertionError("invalid UID must not open IMAP"))

    with patch.object(email_client, "_connect_imap", connect):
        for operation in (
            email_client.delete_emails_with_outcome,
            email_client.mark_emails_as_read_with_outcome,
        ):
            with pytest.raises(ValueError, match="canonical"):
                await operation(["1:*"])
        with pytest.raises(ValueError, match="canonical"):
            await email_client.move_emails_with_outcome(["1:*"], "INBOX", "Archive")

    connect.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload_type", [bytes, bytearray])
async def test_get_email_body_accepts_short_fetch_literal(
    email_client: EmailClient,
    mock_imap: AsyncMock,
    payload_type: type[bytes] | type[bytearray],
) -> None:
    raw_email = b"Date: Thu, 1 Jan 2026 00:00:00 +0000\r\nFrom: a@example.test\r\nSubject: Hi\r\n\r\nOK\r\n"
    assert len(raw_email) == 79
    fetch_data = [b"1 FETCH (UID 1 BODY[] {79}", payload_type(raw_email), b")"]
    mock_imap.uid = AsyncMock(return_value=("OK", fetch_data))

    with patch.object(email_client, "_connect_imap", AsyncMock(return_value=mock_imap)):
        result = await email_client.get_email_body_by_id("1")

    assert result is not None
    assert result["email_id"] == "1"
    assert result["subject"] == "Hi"
    assert result["body"] == "OK\r\n"
    mock_imap.uid.assert_awaited_once_with("fetch", "1", "(FLAGS BODY.PEEK[])")


@pytest.mark.asyncio
async def test_get_email_flags_fetches_current_keywords_without_message_content(
    email_client: EmailClient,
    mock_imap: AsyncMock,
) -> None:
    mock_imap.uid = AsyncMock(
        return_value=(
            "OK",
            [
                b"1 FETCH (UID 7 FLAGS (\\Seen $label4))",
                b"2 FETCH (UID 8 FLAGS (custom))",
            ],
        )
    )

    with patch.object(email_client, "_connect_imap", AsyncMock(return_value=mock_imap)):
        result = await email_client.get_email_flags(["7", "8"], "Archive")

    assert result == {"7": [r"\Seen", "$label4"], "8": ["custom"]}
    mock_imap.uid.assert_awaited_once_with("fetch", "7,8", "(FLAGS)")


@pytest.mark.parametrize("payload_type", [bytes, bytearray])
def test_extract_raw_email_rejects_literal_length_mismatch(
    email_client: EmailClient,
    payload_type: type[bytes] | type[bytearray],
) -> None:
    payload = payload_type(b"short")
    data = [b"1 FETCH (UID 1 BODY[] {6}", payload, b")"]

    assert email_client._extract_raw_email(data) is None
    assert email_client._check_email_content(data) is False


@pytest.mark.parametrize(
    ("marker", "payload"),
    [
        (b"FETCH BODY[]", None),
        (b"FETCH BODY[]", b"raw email without a literal declaration"),
    ],
)
def test_extract_raw_email_rejects_non_literal_payload(
    email_client: EmailClient,
    marker: bytes,
    payload: bytes | None,
) -> None:
    data = [marker, payload]

    assert email_client._extract_raw_email(data) is None
    assert email_client._check_email_content(data) is False


@pytest.mark.asyncio
async def test_fetch_email_rejects_protocol_metadata_without_literal(email_client: EmailClient) -> None:
    metadata = [b"1 FETCH (UID 1 FLAGS (" + b"custom-flag " * 10 + b") RFC822.SIZE 123456)"]
    assert len(metadata[0]) > 100
    imap = AsyncMock()
    imap.uid = AsyncMock(return_value=("OK", metadata))

    result = await email_client._fetch_email_with_formats(imap, "1")

    assert result is None
    imap.uid.assert_awaited_once_with("fetch", "1", "(FLAGS BODY.PEEK[])")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [("OK", [b"UID FETCH completed"]), ("BAD", [b"FETCH rejected"])],
    ids=["missing-uid", "rejected"],
)
async def test_get_email_body_does_not_retry_failed_fetch(
    email_client: EmailClient,
    mock_imap: AsyncMock,
    response: tuple[str, list[bytes]],
) -> None:
    """An unparenthesized retry is invalid IMAP and can hang until the timeout (#350)."""
    mock_imap.uid = AsyncMock(return_value=response)

    with patch.object(email_client, "_connect_imap", AsyncMock(return_value=mock_imap)):
        result = await email_client.get_email_body_by_id("999999")

    assert result is None
    mock_imap.uid.assert_awaited_once_with("fetch", "999999", "(FLAGS BODY.PEEK[])")


class TestEmailClient:
    def test_init(self, email_server):
        """Test initialization of EmailClient."""
        client = EmailClient(email_server)
        assert client.email_server == email_server
        assert client.sender == email_server.user_name
        assert client.smtp_use_tls is True
        assert client.smtp_start_tls is False

        # Test with custom sender
        custom_sender = "Custom <custom@example.com>"
        client = EmailClient(email_server, sender=custom_sender)
        assert client.sender == custom_sender

    def test_parse_email_data_plain(self):
        """Test parsing plain text email."""
        # Create a simple plain text email
        msg = MIMEText("This is a test email body")
        msg["Subject"] = "Test Subject"
        msg["From"] = "sender@example.com"
        msg["To"] = "recipient@example.com"
        msg["Date"] = email.utils.formatdate()

        raw_email = msg.as_bytes()

        client = EmailClient(MagicMock())
        result = client._parse_email_data(raw_email)

        assert result["subject"] == "Test Subject"
        assert result["from"] == "sender@example.com"
        assert result["body"] == "This is a test email body"
        assert isinstance(result["date"], datetime)
        assert result["attachments"] == []

    def _make_raw_email(self, body: str) -> bytes:
        msg = MIMEText(body)
        msg["Subject"] = "Long"
        msg["From"] = "sender@example.com"
        msg["To"] = "recipient@example.com"
        msg["Date"] = email.utils.formatdate()
        return msg.as_bytes()

    def test_parse_email_data_truncates_to_max_body_length(self):
        """A body longer than max_body_length is truncated with the ...[TRUNCATED] marker."""
        raw_email = self._make_raw_email("x" * 100)
        client = EmailClient(MagicMock())

        result = client._parse_email_data(raw_email, max_body_length=10)
        assert result["body"] == "x" * 10 + "...[TRUNCATED]"

    def test_parse_email_data_no_marker_when_body_fits(self):
        """A body within the window is returned verbatim, with no marker appended."""
        raw_email = self._make_raw_email("x" * 10)
        client = EmailClient(MagicMock())

        result = client._parse_email_data(raw_email, max_body_length=10)
        assert result["body"] == "x" * 10

    def test_parse_email_data_body_offset_paging(self):
        """body_offset returns a contiguous, non-overlapping window for paging long bodies."""
        body = "abcdefghij"  # 10 chars
        raw_email = self._make_raw_email(body)
        client = EmailClient(MagicMock())

        # First page: chars [0:4], more remains -> marker appended.
        first = client._parse_email_data(raw_email, body_offset=0, max_body_length=4)
        assert first["body"] == "abcd...[TRUNCATED]"

        # Second page: chars [4:8], more remains -> marker appended.
        second = client._parse_email_data(raw_email, body_offset=4, max_body_length=4)
        assert second["body"] == "efgh...[TRUNCATED]"

        # Final page: chars [8:10], nothing remains -> no marker.
        third = client._parse_email_data(raw_email, body_offset=8, max_body_length=4)
        assert third["body"] == "ij"

        # Reassembling the un-marked chunks reproduces the original body.
        assert body == "abcd" + "efgh" + "ij"

    def test_parse_email_data_offset_past_end_returns_empty(self):
        """An offset at or beyond the body length yields an empty body and no marker."""
        raw_email = self._make_raw_email("abc")
        client = EmailClient(MagicMock())

        result = client._parse_email_data(raw_email, body_offset=10, max_body_length=20000)
        assert result["body"] == ""

    def test_parse_email_data_rejects_negative_body_offset(self):
        """body_offset must be non-negative, matching the public tool constraint."""
        raw_email = self._make_raw_email("abc")
        client = EmailClient(MagicMock())

        with pytest.raises(ValueError, match="body_offset must be >= 0"):
            client._parse_email_data(raw_email, body_offset=-1, max_body_length=10)

    def test_parse_email_data_rejects_non_positive_max_body_length(self):
        """max_body_length must be positive, matching the public tool constraint."""
        raw_email = self._make_raw_email("abc")
        client = EmailClient(MagicMock())

        with pytest.raises(ValueError, match="max_body_length must be >= 1"):
            client._parse_email_data(raw_email, body_offset=0, max_body_length=0)

    def test_html_to_text_removes_scripts_and_preserves_readable_text(self):
        """HTML fallback extraction uses an HTML parser for readable plain text."""
        html = """
        <html>
          <head><style>.hidden { display: none; }</style><script>alert('x')</script></head>
          <body>
            <h1>Title &amp; Updates</h1>
            <p>Hello&nbsp;<strong>there</strong></p>
            <div>Line<br>Break</div>
            <ul><li>One</li><li>Two</li></ul>
          </body>
        </html>
        """

        result = _html_to_text(html)

        assert "alert" not in result
        assert "display" not in result
        assert "Title & Updates" in result
        assert "Hello" in result
        assert "there" in result
        assert "Line" in result
        assert "Break" in result
        assert "One" in result
        assert "Two" in result

    def test_html_to_text_preserves_useful_link_urls(self):
        """HTML fallback preserves useful anchor hrefs in readable text."""
        html = """
        <p>Click <a href="https://example.com/verify">here</a> to verify.</p>
        <p>Visit <a href="https://example.com/help">https://example.com/help</a>.</p>
        <p>Textless <a href="https://example.com/textless"></a></p>
        """

        result = _html_to_text(html)

        assert "here (https://example.com/verify)" in result
        assert "https://example.com/help (https://example.com/help)" not in result
        assert "https://example.com/help" in result
        assert "https://example.com/textless" in result

    def test_html_to_text_skips_unsafe_or_non_content_links(self):
        """HTML fallback skips hrefs that should not be exposed as useful content links."""
        html = """
        <p><a href="#section">section</a></p>
        <p><a href="mailto:help@example.com">email us</a></p>
        <p><a href="javascript:alert('x')">click</a></p>
        <p><a href="java&#10;script:alert('x')">obfuscated</a></p>
        <p><a href="">empty</a></p>
        """

        result = _html_to_text(html)

        assert "section" in result
        assert "email us" in result
        assert "click" in result
        assert "obfuscated" in result
        assert "empty" in result
        assert "#section" not in result
        assert "mailto:" not in result
        assert "javascript:" not in result
        assert "alert" not in result

    def test_parse_email_data_html_single_part_falls_back_to_text(self):
        """Single-part HTML emails are converted to plain text."""
        msg = MIMEText("<html><body><p>Hello&nbsp;<b>world</b></p><script>x()</script></body></html>", "html", "utf-8")
        msg["Subject"] = "HTML Subject"
        msg["From"] = "sender@example.com"
        msg["To"] = "recipient@example.com"
        msg["Date"] = email.utils.formatdate()

        client = EmailClient(MagicMock())
        result = client._parse_email_data(msg.as_bytes())

        assert result["subject"] == "HTML Subject"
        assert "Hello" in result["body"]
        assert "world" in result["body"]
        assert "script" not in result["body"]
        assert "x()" not in result["body"]

    def test_parse_email_data_html_fallback_when_plain_text_missing(self):
        """Multipart emails use HTML fallback when text/plain is absent."""
        from email.mime.multipart import MIMEMultipart

        msg = MIMEMultipart("alternative")
        msg["Subject"] = "HTML Only"
        msg["From"] = "sender@example.com"
        msg["To"] = "recipient@example.com"
        msg["Date"] = email.utils.formatdate()
        msg.attach(MIMEText("<div>First</div><div>Second &amp; third</div>", "html", "utf-8"))

        client = EmailClient(MagicMock())
        result = client._parse_email_data(msg.as_bytes())

        assert "First" in result["body"]
        assert "Second & third" in result["body"]

    def test_parse_email_data_returns_html_links_when_plain_text_present(self):
        """A text/plain part does not hide the HTML part's link targets."""
        from email.mime.multipart import MIMEMultipart

        msg = MIMEMultipart("alternative")
        msg["Subject"] = "Headcount open"
        msg["From"] = "sender@example.com"
        msg["To"] = "recipient@example.com"
        msg["Date"] = email.utils.formatdate()
        msg.attach(MIMEText("Report headcount.\n\nSIGN IN\n", "plain", "utf-8"))
        msg.attach(
            MIMEText(
                '<p>Report headcount.</p><a href="https://example.com/signin?x=1&amp;y=2">SIGN IN</a>'
                '<a href="mailto:help@example.com">help</a><a href="#top">top</a>',
                "html",
                "utf-8",
            )
        )

        client = EmailClient(MagicMock())
        result = client._parse_email_data(msg.as_bytes())

        assert "SIGN IN" in result["body"]
        assert "https://" not in result["body"]
        assert result["links"] == [{"text": "SIGN IN", "url": "https://example.com/signin?x=1&y=2"}]

    def test_parse_email_data_links_empty_without_html(self):
        """A plain-text-only email returns no links."""
        msg = MIMEText("Just text, see https://example.com/inline", "plain", "utf-8")
        msg["Subject"] = "Plain"
        msg["From"] = "sender@example.com"
        msg["To"] = "recipient@example.com"
        msg["Date"] = email.utils.formatdate()

        client = EmailClient(MagicMock())
        result = client._parse_email_data(msg.as_bytes())

        assert result["links"] == []

    def test_html_links_dedupes_and_skips_unsafe(self):
        """Link extraction keeps document order, drops unsafe and repeated targets."""
        html = (
            '<a href="https://a.example/x">First</a>'
            '<a href=" https://a.example/x ">Again</a>'
            '<a href="java&#10;script:alert(1)">bad</a>'
            '<a href="">empty</a>'
            '<a href="https://b.example/y"><img alt="logo"></a>'
        )

        assert _html_links(html) == [
            {"text": "First", "url": "https://a.example/x"},
            {"text": "", "url": "https://b.example/y"},
        ]

    def test_parse_email_data_with_attachments(self):
        """Test parsing a real multipart message with an attachment."""
        message = EmailMessage()
        message["Subject"] = "Test Subject"
        message["From"] = "sender@example.com"
        message["To"] = "recipient@example.com"
        message["Date"] = email.utils.formatdate()
        message.set_content("This is the email body")
        message.add_attachment(b"pdf", maintype="application", subtype="pdf", filename="test.pdf")

        client = EmailClient(MagicMock())
        result = client._parse_email_data(message.as_bytes())

        assert result["subject"] == "Test Subject"
        assert result["from"] == "sender@example.com"
        assert result["body"].strip() == "This is the email body"
        assert isinstance(result["date"], datetime)
        assert result["attachments"] == ["test.pdf"]

    def test_build_search_criteria(self):
        """Test building search criteria for IMAP."""
        # Test with no criteria (should return ["ALL"])
        criteria = EmailClient._build_search_criteria()
        assert criteria == ["ALL"]

    def test_build_search_criteria_tag_all_and_any(self):
        assert EmailClient._build_search_criteria(tag_keywords=["$label4", "$label1"], tag_match="all") == [
            "KEYWORD",
            "$label4",
            "KEYWORD",
            "$label1",
        ]
        assert EmailClient._build_search_criteria(tag_keywords=["$label4", "$label1", "custom"], tag_match="any") == [
            "OR",
            "OR",
            "KEYWORD",
            "$label4",
            "KEYWORD",
            "$label1",
            "KEYWORD",
            "custom",
        ]

        # Date-only IMAP criteria are widened before exact INTERNALDATE filtering.
        before_date = datetime(2023, 1, 1, tzinfo=UTC)
        criteria = EmailClient._build_search_criteria(before=before_date)
        assert criteria == ["BEFORE", "03-Jan-2023"]

        since_date = datetime(2023, 1, 1, tzinfo=UTC)
        criteria = EmailClient._build_search_criteria(since=since_date)
        assert criteria == ["SINCE", "31-Dec-2022"]

        # Test with subject
        criteria = EmailClient._build_search_criteria(subject="Test")
        assert criteria == ["SUBJECT", "Test"]

        # Test with body
        criteria = EmailClient._build_search_criteria(body="Test")
        assert criteria == ["BODY", "Test"]

        # Test with text
        criteria = EmailClient._build_search_criteria(text="Test")
        assert criteria == ["TEXT", "Test"]

        # Test with from_address
        criteria = EmailClient._build_search_criteria(from_address="test@example.com")
        assert criteria == ["FROM", "test@example.com"]

        # Test with to_address
        criteria = EmailClient._build_search_criteria(to_address="test@example.com")
        assert criteria == ["TO", "test@example.com"]

        # Test with multiple criteria
        criteria = EmailClient._build_search_criteria(
            subject="Test", from_address="test@example.com", since=datetime(2023, 1, 1, tzinfo=UTC)
        )
        assert criteria == ["SINCE", "31-Dec-2022", "SUBJECT", "Test", "FROM", "test@example.com"]

        # Test with seen=True (read emails)
        criteria = EmailClient._build_search_criteria(seen=True)
        assert criteria == ["SEEN"]

        # Test with seen=False (unread emails)
        criteria = EmailClient._build_search_criteria(seen=False)
        assert criteria == ["UNSEEN"]

        # Test with seen=None (all emails - no criteria added)
        criteria = EmailClient._build_search_criteria(seen=None)
        assert criteria == ["ALL"]

        # Test with flagged=True (starred emails)
        criteria = EmailClient._build_search_criteria(flagged=True)
        assert criteria == ["FLAGGED"]

        # Test with flagged=False (non-starred emails)
        criteria = EmailClient._build_search_criteria(flagged=False)
        assert criteria == ["UNFLAGGED"]

        # Test with answered=True (replied emails)
        criteria = EmailClient._build_search_criteria(answered=True)
        assert criteria == ["ANSWERED"]

        # Test with answered=False (not replied emails)
        criteria = EmailClient._build_search_criteria(answered=False)
        assert criteria == ["UNANSWERED"]

        # Test compound criteria: unread emails from a specific sender
        criteria = EmailClient._build_search_criteria(seen=False, from_address="sender@example.com")
        assert "UNSEEN" in criteria
        assert "FROM" in criteria
        assert "sender@example.com" in criteria

        # Test compound criteria: flagged and answered
        criteria = EmailClient._build_search_criteria(flagged=True, answered=True)
        assert "FLAGGED" in criteria
        assert "ANSWERED" in criteria

        # Test has_attachment=True (multipart/mixed heuristic)
        criteria = EmailClient._build_search_criteria(has_attachment=True)
        assert criteria == ["HEADER", "Content-Type", "multipart/mixed"]

        # Test has_attachment=False (negated heuristic)
        criteria = EmailClient._build_search_criteria(has_attachment=False)
        assert criteria == ["NOT", "HEADER", "Content-Type", "multipart/mixed"]

        # Test has_attachment=None (no criteria added)
        criteria = EmailClient._build_search_criteria(has_attachment=None)
        assert criteria == ["ALL"]

        # Test compound criteria: unread, flagged, from specific sender, with subject
        criteria = EmailClient._build_search_criteria(
            seen=False, flagged=True, from_address="test@example.com", subject="Important"
        )
        assert "UNSEEN" in criteria
        assert "FLAGGED" in criteria
        assert "FROM" in criteria
        assert "test@example.com" in criteria
        assert "SUBJECT" in criteria
        assert "Important" in criteria

    def test_build_search_criteria_multiword_subject(self):
        """Multi-word subjects must be quoted for IMAP."""
        criteria = EmailClient._build_search_criteria(subject="Meeting Notes")
        assert criteria == ["SUBJECT", '"Meeting Notes"']

    def test_build_search_criteria_multiword_from(self):
        """Multi-word from_address must be quoted for IMAP."""
        criteria = EmailClient._build_search_criteria(from_address="Alice Example")
        assert criteria == ["FROM", '"Alice Example"']

    def test_build_search_criteria_multiword_to(self):
        """Multi-word to_address must be quoted for IMAP."""
        criteria = EmailClient._build_search_criteria(to_address="Bob Smith")
        assert criteria == ["TO", '"Bob Smith"']

    def test_build_search_criteria_subject_with_embedded_quotes(self):
        """Embedded quotes are escaped without changing the search text."""
        criteria = EmailClient._build_search_criteria(subject='He said "hello"')
        assert criteria == ["SUBJECT", '"He said \\"hello\\""']

    @pytest.mark.asyncio
    async def test_get_emails_metadata(self, email_client):
        """Test getting emails metadata returns total and sorted, paginated results."""
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b"1 2 3"]))
        mock_imap.logout = AsyncMock()

        # Mock at the helper level - test behavior, not implementation
        mock_dates = {
            "1": datetime(2024, 1, 1, tzinfo=UTC),
            "2": datetime(2024, 1, 2, tzinfo=UTC),
            "3": datetime(2024, 1, 3, tzinfo=UTC),
        }
        mock_metadata = {
            "1": {
                "email_id": "1",
                "subject": "Subject 1",
                "from": "a@test.com",
                "to": [],
                "date": datetime(2024, 1, 1, tzinfo=UTC),
                "attachments": [],
            },
            "2": {
                "email_id": "2",
                "subject": "Subject 2",
                "from": "b@test.com",
                "to": [],
                "date": datetime(2024, 1, 2, tzinfo=UTC),
                "attachments": [],
            },
            "3": {
                "email_id": "3",
                "subject": "Subject 3",
                "from": "c@test.com",
                "to": [],
                "date": datetime(2024, 1, 3, tzinfo=UTC),
                "attachments": [],
            },
        }

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch.object(email_client, "_batch_fetch_dates", return_value=mock_dates) as mock_fetch_dates:
                with patch.object(
                    email_client, "_batch_fetch_headers", return_value=mock_metadata
                ) as mock_fetch_headers:
                    total, emails = await email_client.get_emails_metadata(page=1, page_size=10)

                    # Behavior: returns total count and emails sorted by date desc (newest first)
                    assert total == 3
                    assert len(emails) == 3
                    assert emails[0]["subject"] == "Subject 3"
                    assert emails[1]["subject"] == "Subject 2"
                    assert emails[2]["subject"] == "Subject 1"

                    mock_imap.login.assert_called_once()
                    mock_imap.logout.assert_called_once()

                    # Verify helpers called with correct arguments
                    mock_fetch_dates.assert_called_once_with(mock_imap, ["1", "2", "3"])
                    # Headers fetched for page UIDs in sorted order (desc by date)
                    mock_fetch_headers.assert_called_once_with(
                        mock_imap,
                        ["3", "2", "1"],
                        include_flags=True,
                        header_budget=ANY,
                    )

    @pytest.mark.asyncio
    async def test_get_emails_metadata_encodes_unicode_mailbox(self, email_client):
        """Unicode mailbox names should be encoded before IMAP SELECT."""
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b""]))
        mock_imap.logout = AsyncMock()

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            total, emails = await email_client.get_emails_metadata(mailbox="Entwürfe")

        assert total == 0
        assert emails == []
        mock_imap.select.assert_called_once_with('"Entw&APw-rfe"')

    @pytest.mark.asyncio
    async def test_get_emails_metadata_search_omits_charset(self, email_client):
        """ASCII-only UID SEARCH must not send 'CHARSET utf-8'.

        aioimaplib defaults to charset='utf-8'; Microsoft Exchange rejects that
        with `NO [BADCHARSET (US-ASCII)]`, breaking all search/list operations.
        For ASCII-only criteria we must pass charset=None so no CHARSET token
        is sent.
        """
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b""]))
        mock_imap.logout = AsyncMock()

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            await email_client.get_emails_metadata(mailbox="INBOX")

        mock_imap.uid_search.assert_called_once()
        assert mock_imap.uid_search.call_args.kwargs.get("charset") is None

    @pytest.mark.asyncio
    async def test_get_emails_metadata_search_declares_utf8_for_non_ascii(self, email_client):
        """Non-ASCII (e.g. CJK) UID SEARCH must declare 'CHARSET utf-8'.

        RFC 3501 requires a charset declaration for non-ASCII search values;
        without it, servers such as Coremail interpret the raw UTF-8 bytes as
        US-ASCII and silently return zero matches. ASCII-only searches keep
        charset=None for Exchange compatibility (see the companion test above).
        """
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b""]))
        mock_imap.logout = AsyncMock()

        literal_search = AsyncMock(return_value=("OK", [b""]))
        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch("mcp_email_server.emails.classic._uid_search", literal_search):
                await email_client.get_emails_metadata(mailbox="INBOX", subject="会议")

        literal_search.assert_awaited_once()
        criteria = literal_search.await_args.args[1]
        assert criteria[0] == "SUBJECT"
        assert criteria[1].data == "会议".encode()
        mock_imap.uid_search.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_emails_metadata_search_uses_ascii_generated_criteria_without_charset(self, email_client):
        """Generated IMAP dates remain on the Exchange-compatible ASCII path."""
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b""]))
        mock_imap.logout = AsyncMock()

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch.object(EmailClient, "_build_search_criteria", return_value=["SINCE", "01-Mar-2026"]):
                await email_client.get_emails_metadata(mailbox="INBOX")

        mock_imap.uid_search.assert_called_once()
        assert mock_imap.uid_search.call_args.kwargs.get("charset") is None
        assert mock_imap.uid_search.call_args.args == ("SINCE", "01-Mar-2026")

    @pytest.mark.asyncio
    async def test_get_emails_metadata_rejects_missing_internaldate_ordering_evidence(self, email_client):
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", [b"3 EXISTS"]))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b"1 2 3"]))
        mock_imap.logout = AsyncMock()

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch.object(email_client, "_batch_fetch_dates", return_value={}) as mock_fetch_dates:
                with patch.object(email_client, "_batch_fetch_headers") as mock_fetch_headers:
                    with pytest.raises(RuntimeError, match="incomplete INTERNALDATE metadata for 3 UIDs"):
                        await email_client.get_emails_metadata(page=1, page_size=2)

        mock_fetch_dates.assert_called_once_with(mock_imap, ["1", "2", "3"])
        mock_fetch_headers.assert_not_called()
        mock_imap.logout.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_emails_metadata_raises_on_select_failure(self, email_client):
        """Test mailbox selection failures are surfaced before SEARCH."""
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("NO", [b"[NONEXISTENT] Unknown Mailbox: Archive"]))
        mock_imap.uid_search = AsyncMock()
        mock_imap.logout = AsyncMock()

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with pytest.raises(RuntimeError) as exc_info:
                await email_client.get_emails_metadata(mailbox="Archive")

        message = str(exc_info.value)
        assert "SELECT mailbox Archive failed" in message
        assert "NO" in message
        assert "[NONEXISTENT] Unknown Mailbox: Archive" not in message
        mock_imap.uid_search.assert_not_called()
        mock_imap.logout.assert_called_once()

    @pytest.mark.asyncio
    async def test_delete_emails_raises_on_select_failure(self, email_client):
        """Test delete stops when mailbox selection fails."""
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("NO", [b"[NONEXISTENT] Unknown Mailbox: Archive"]))
        mock_imap.uid = AsyncMock()
        mock_imap.expunge = AsyncMock()
        mock_imap.logout = AsyncMock()

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with pytest.raises(RuntimeError, match="SELECT mailbox Archive failed"):
                await email_client.delete_emails(["123"], mailbox="Archive")

        mock_imap.uid.assert_not_called()
        mock_imap.expunge.assert_not_called()
        mock_imap.logout.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_email(self, email_client):
        """Test sending email."""
        # Mock SMTP client
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp):
            await email_client.send_email(
                recipients=["recipient@example.com"],
                subject="Test Subject",
                body="Test Body",
                cc=["cc@example.com"],
                bcc=["bcc@example.com"],
            )

            # Verify SMTP methods were called correctly
            mock_smtp.login.assert_called_once_with(
                email_client.email_server.user_name, email_client.email_server.password.get_secret_value()
            )
            mock_smtp.send_message.assert_called_once()

            # Check that the message was constructed correctly
            call_args = mock_smtp.send_message.call_args
            msg = call_args[0][0]
            recipients = call_args[1]["recipients"]

            assert call_args[1]["sender"] == "test@example.com"
            assert msg["Subject"] == "Test Subject"
            assert msg["From"] == email_client.sender
            assert msg["To"] == "recipient@example.com"
            assert msg["Cc"] == "cc@example.com"
            assert "Bcc" not in msg  # BCC should not be in headers

            # Check that all recipients are included in the SMTP call
            assert "recipient@example.com" in recipients
            assert "cc@example.com" in recipients
            assert "bcc@example.com" in recipients


@pytest.mark.asyncio
async def test_legacy_send_email_preserves_smtputf8_from_header_on_wire(email_server: EmailServer) -> None:
    address = "用户@example.test"
    client = EmailClient(email_server, sender_name="Alice", sender_address=address)
    smtp = AsyncMock()
    smtp.__aenter__.return_value = smtp
    smtp.__aexit__.return_value = None

    with patch("aiosmtplib.SMTP", return_value=smtp):
        await client.send_email(
            recipients=["recipient@example.test"],
            subject="SMTPUTF8 sender",
            body="Body",
        )

    submitted = smtp.send_message.await_args.args[0]
    assert isinstance(submitted, EmailMessage)
    wire = flatten_message(submitted, utf8=True)
    parsed = Parser(policy=policy.SMTPUTF8).parsestr(wire.decode("utf-8"))
    sender = parsed["From"]
    assert sender is not None
    assert [(mailbox.display_name, mailbox.addr_spec) for mailbox in sender.addresses] == [("Alice", address)]
    assert address.encode("utf-8") in wire


class TestSendEmailMessageIdAndDate:
    def test_compose_message_encodes_only_non_ascii_sender_display_name(self, email_server):
        """Non-ASCII display names must not encode the addr-spec in the From header."""
        client = EmailClient(email_server, sender="刘滨瑞 <lbr1@mails.tsinghua.edu.cn>")

        msg = client.compose_message(
            recipients=["recipient@example.com"],
            subject="Test Subject",
            body="Test Body",
        )

        serialized = msg.as_string()
        from_header = next(line for line in serialized.splitlines() if line.startswith("From:"))
        assert from_header.startswith("From: =?utf-8?")
        assert "<lbr1@mails.tsinghua.edu.cn>" in from_header
        assert "@mails.tsinghua.edu.cn>" in msg["Message-Id"]

    @pytest.mark.asyncio
    async def test_send_email_sets_message_id_and_date(self, email_client):
        """Test that send_email sets Message-Id and Date headers."""
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp):
            msg = await email_client.send_email(
                recipients=["recipient@example.com"],
                subject="Test Subject",
                body="Test Body",
            )

            assert msg["Message-Id"] is not None
            assert "@example.com>" in msg["Message-Id"]
            assert msg["Date"] is not None

    @pytest.mark.asyncio
    async def test_send_email_message_id_uses_sender_domain(self, email_server):
        """Test that Message-Id domain is extracted from the sender address."""
        client = EmailClient(email_server, sender="user@getsequel.app")
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp):
            msg = await client.send_email(
                recipients=["recipient@example.com"],
                subject="Test",
                body="Body",
            )

            assert "@getsequel.app>" in msg["Message-Id"]

    @pytest.mark.asyncio
    async def test_send_email_same_message_on_smtp_and_return(self, email_client):
        """Test that the same msg object (with Message-Id) is sent and returned."""
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp):
            returned_msg = await email_client.send_email(
                recipients=["recipient@example.com"],
                subject="Test",
                body="Body",
            )

            sent_msg = mock_smtp.send_message.call_args[0][0]
            assert sent_msg["Message-Id"] == returned_msg["Message-Id"]
            assert sent_msg["Date"] == returned_msg["Date"]


class TestParseEmailData:
    def test_parse_email_extracts_message_id(self, email_client):
        """Test that Message-ID header is extracted during parsing."""
        raw_email = b"""Message-ID: <test123@example.com>
From: sender@example.com
To: recipient@example.com
Subject: Test Subject
Date: Mon, 1 Jan 2024 12:00:00 +0000

Test body content
"""
        result = email_client._parse_email_data(raw_email, email_id="1")
        assert result["message_id"] == "<test123@example.com>"

    def test_parse_email_handles_missing_message_id(self, email_client):
        """Test graceful handling when Message-ID is missing."""
        raw_email = b"""From: sender@example.com
To: recipient@example.com
Subject: Test Subject
Date: Mon, 1 Jan 2024 12:00:00 +0000

Test body content
"""
        result = email_client._parse_email_data(raw_email, email_id="1")
        assert result["message_id"] is None


def test_parse_email_extracts_unfolded_reply_thread_headers(email_client) -> None:
    raw_email = b"""Message-ID: <current@example.test>\r
In-Reply-To: <parent@example.test>\r
References: <root@example.test>\r
\t<parent@example.test>\r
From: sender@example.test\r
To: recipient@example.test\r
Subject: Re: Thread\r
Date: Mon, 1 Jan 2024 12:00:00 +0000\r
\r
Reply body\r
"""

    result = email_client._parse_email_data(raw_email, email_id="1")

    assert result["in_reply_to"] == "<parent@example.test>"
    assert result["references"] == "<root@example.test> <parent@example.test>"
    assert "\r" not in result["references"]
    assert "\n" not in result["references"]
    assert "\t" not in result["references"]


def test_parse_email_returns_none_for_missing_reply_thread_headers(email_client) -> None:
    raw_email = b"""From: sender@example.test\r
To: recipient@example.test\r
Subject: New thread\r
Date: Mon, 1 Jan 2024 12:00:00 +0000\r
\r
Body\r
"""

    result = email_client._parse_email_data(raw_email, email_id="1")

    assert result["in_reply_to"] is None
    assert result["references"] is None


def test_parse_email_returns_none_for_whitespace_only_reply_thread_headers(email_client) -> None:
    raw_email = b"""In-Reply-To:   \r
References:\t \r
From: sender@example.test\r
To: recipient@example.test\r
Subject: Invalid empty thread\r
Date: Mon, 1 Jan 2024 12:00:00 +0000\r
\r
Body\r
"""

    result = email_client._parse_email_data(raw_email, email_id="1")

    assert result["in_reply_to"] is None
    assert result["references"] is None


def test_parse_email_uses_first_duplicate_thread_header_and_preserves_malformed_observation(email_client) -> None:
    raw_email = b"""In-Reply-To: <first@example.test>\r
In-Reply-To: <ignored@example.test>\r
References: <root@example.test>\x00broken\r
References: <ignored@example.test>\r
From: sender@example.test\r
To: recipient@example.test\r
Subject: Invalid duplicate thread\r
Date: Mon, 1 Jan 2024 12:00:00 +0000\r
\r
Body\r
"""

    result = email_client._parse_email_data(raw_email, email_id="1")

    assert result["in_reply_to"] == "<first@example.test>"
    assert result["references"] == "<root@example.test>\x00broken"


class TestSendEmailReplyHeaders:
    @pytest.mark.asyncio
    async def test_send_email_sets_in_reply_to_header(self, email_client):
        """Test that In-Reply-To header is set when provided."""
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp):
            await email_client.send_email(
                recipients=["recipient@example.com"],
                subject="Re: Test",
                body="Reply body",
                in_reply_to="<original123@example.com>",
            )

            call_args = mock_smtp.send_message.call_args
            msg = call_args[0][0]
            assert msg["In-Reply-To"] == "<original123@example.com>"

    @pytest.mark.asyncio
    async def test_send_email_sets_references_header(self, email_client):
        """Test that References header is set when provided."""
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp):
            await email_client.send_email(
                recipients=["recipient@example.com"],
                subject="Re: Test",
                body="Reply body",
                references="<first@example.com> <second@example.com>",
            )

            call_args = mock_smtp.send_message.call_args
            msg = call_args[0][0]
            assert msg["References"] == "<first@example.com> <second@example.com>"

    @pytest.mark.asyncio
    async def test_send_email_without_reply_headers(self, email_client):
        """Test that send works without reply headers (backward compatibility)."""
        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp):
            await email_client.send_email(
                recipients=["recipient@example.com"],
                subject="Test",
                body="Body",
            )

            call_args = mock_smtp.send_message.call_args
            msg = call_args[0][0]
            assert "In-Reply-To" not in msg
            assert "References" not in msg


class TestSmtpSslContext:
    """Tests for SMTP SSL context creation."""

    def test_create_smtp_ssl_context_with_verification(self):
        """When verify_ssl=True, should return None (use default verification)."""
        result = _create_smtp_ssl_context(verify_ssl=True)
        assert result is None

    def test_create_smtp_ssl_context_without_verification(self):
        """When verify_ssl=False, should return permissive SSL context."""
        result = _create_smtp_ssl_context(verify_ssl=False)

        assert result is not None
        assert isinstance(result, ssl.SSLContext)
        assert result.check_hostname is False
        assert result.verify_mode == ssl.CERT_NONE

    def test_email_client_get_smtp_ssl_context_default(self):
        """EmailClient should use verify_ssl from EmailServer (default True)."""
        server = EmailServer(
            user_name="test",
            password="test",
            host="smtp.example.com",
            port=587,
        )
        client = EmailClient(server)

        # Default verify_ssl is True, so should return None
        assert client.smtp_verify_ssl is True
        assert client._get_smtp_ssl_context() is None

    def test_email_client_get_smtp_ssl_context_disabled(self):
        """EmailClient should return permissive context when verify_ssl=False."""
        server = EmailServer(
            user_name="test",
            password="test",
            host="smtp.example.com",
            port=587,
            verify_ssl=False,
        )
        client = EmailClient(server)

        assert client.smtp_verify_ssl is False
        ctx = client._get_smtp_ssl_context()
        assert ctx is not None
        assert ctx.check_hostname is False
        assert ctx.verify_mode == ssl.CERT_NONE

    @pytest.mark.asyncio
    async def test_send_email_passes_tls_context(self):
        """send_email should pass tls_context to SMTP connection."""
        server = EmailServer(
            user_name="test",
            password="test",
            host="smtp.example.com",
            port=587,
            verify_ssl=False,
        )
        client = EmailClient(server, sender="test@example.com")

        mock_smtp = AsyncMock()
        mock_smtp.__aenter__.return_value = mock_smtp
        mock_smtp.__aexit__.return_value = None
        mock_smtp.login = AsyncMock()
        mock_smtp.send_message = AsyncMock()

        with patch("aiosmtplib.SMTP", return_value=mock_smtp) as mock_smtp_class:
            await client.send_email(
                recipients=["recipient@example.com"],
                subject="Test",
                body="Body",
            )

            # Verify SMTP was called with tls_context
            call_kwargs = mock_smtp_class.call_args.kwargs
            assert "tls_context" in call_kwargs
            ctx = call_kwargs["tls_context"]
            assert ctx is not None
            assert ctx.check_hostname is False
            assert ctx.verify_mode == ssl.CERT_NONE


class TestParseHeaders:
    def test_parse_headers_extracts_metadata(self, email_client):
        """Test that _parse_headers correctly extracts email metadata."""
        raw_headers = b"""From: sender@example.com
To: recipient@example.com, other@example.com
Cc: cc@example.com
Subject: Test Subject
Date: Mon, 1 Jan 2024 12:00:00 +0000

"""
        result = email_client._parse_headers("123", raw_headers)

        assert result["email_id"] == "123"
        assert result["subject"] == "Test Subject"
        assert result["from"] == "sender@example.com"
        assert "recipient@example.com" in result["to"]
        assert "cc@example.com" in result["to"]
        assert result["attachments"] == []

    def test_parse_headers_handles_missing_fields(self, email_client):
        """Test that _parse_headers handles emails with missing headers."""
        raw_headers = b"""Subject: Minimal Email

"""
        result = email_client._parse_headers("456", raw_headers)

        assert result["email_id"] == "456"
        assert result["subject"] == "Minimal Email"
        assert result["from"] == ""
        assert result["to"] == []


class TestBatchFetchDates:
    @pytest.mark.asyncio
    async def test_batch_fetch_dates_parses_imap_response(self, email_client):
        """Test that _batch_fetch_dates correctly parses IMAP INTERNALDATE responses."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [
                    b'1 FETCH (UID 100 INTERNALDATE "01-Jan-2024 12:00:00 +0000")',
                    b'2 FETCH (UID 200 INTERNALDATE "02-Jan-2024 12:00:00 +0000")',
                    b"FETCH completed",
                ],
            )
        )

        result = await email_client._batch_fetch_dates(mock_imap, [b"100", b"200"])

        assert len(result) == 2
        assert "100" in result
        assert "200" in result
        assert result["100"].day == 1
        assert result["200"].day == 2

    @pytest.mark.asyncio
    async def test_batch_fetch_dates_empty_input(self, email_client):
        """Test that _batch_fetch_dates returns empty dict for empty input."""
        mock_imap = AsyncMock()
        result = await email_client._batch_fetch_dates(mock_imap, [])
        assert result == {}
        mock_imap.uid.assert_not_called()

    @pytest.mark.asyncio
    async def test_batch_fetch_dates_handles_fastmail_format(self, email_client):
        """Test that _batch_fetch_dates handles space-padded dates (Fastmail)."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [
                    b'1 FETCH (UID 100 INTERNALDATE " 1-Jan-2024 12:00:00 +0000")',
                    b"FETCH completed",
                ],
            )
        )

        result = await email_client._batch_fetch_dates(mock_imap, [b"100"])

        assert result["100"] == datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)

    @pytest.mark.asyncio
    async def test_batch_fetch_dates_chunks_large_uid_lists(self, email_client):
        """Test that _batch_fetch_dates splits large UID lists into sequential chunks.

        Regression test for recursion overflow in aioimaplib when processing
        responses for thousands of UIDs in a single FETCH command.
        aioimaplib's _handle_responses uses recursion to parse response lines;
        with >1000 responses in a single buffer, this exceeds Python's default
        recursion limit and causes a RecursionError / infinite hang.

        See: https://github.com/Wh1isper/mcp-email-server/pull/155
        """
        # Simulate a mailbox with 1500 UIDs — must result in multiple chunks
        num_uids = 1500
        uid_list = [str(i).encode() for i in range(1, num_uids + 1)]

        call_count = 0

        async def mock_uid_fetch(cmd, uid_csv, fields):
            nonlocal call_count
            call_count += 1
            uids = uid_csv.split(",")
            data = [
                f'{i} FETCH (UID {uid} INTERNALDATE "01-Jan-2024 12:00:00 +0000")'.encode()
                for i, uid in enumerate(uids, 1)
            ]
            data.append(b"FETCH completed")
            return ("OK", data)

        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(side_effect=mock_uid_fetch)

        result = await email_client._batch_fetch_dates(mock_imap, uid_list, chunk_size=500)

        # Must have chunked into 3 calls (500 + 500 + 500)
        assert call_count == 3, f"Expected 3 sequential chunks, got {call_count} calls"
        assert len(result) == num_uids

    @pytest.mark.asyncio
    async def test_batch_fetch_dates_sequential_not_parallel(self, email_client):
        """Test that chunks are fetched sequentially, not in parallel.

        IMAP is a sequential protocol — parallel FETCH commands on a single
        connection cause undefined behaviour. Verify that chunks execute serially.
        """
        execution_order = []
        chunk_counter = 0

        async def mock_uid_fetch(cmd, uid_csv, fields):
            nonlocal chunk_counter
            chunk_counter += 1
            chunk_id = chunk_counter
            execution_order.append(f"start-{chunk_id}")
            await asyncio.sleep(0.01)  # Simulate network latency
            execution_order.append(f"end-{chunk_id}")
            uids = uid_csv.split(",")
            data = [
                f'{i} FETCH (UID {uid} INTERNALDATE "01-Jan-2024 12:00:00 +0000")'.encode()
                for i, uid in enumerate(uids, 1)
            ]
            return ("OK", data)

        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(side_effect=mock_uid_fetch)

        uid_list = [str(i).encode() for i in range(1, 21)]
        await email_client._batch_fetch_dates(mock_imap, uid_list, chunk_size=10)

        # Sequential execution: start-1, end-1, start-2, end-2
        assert execution_order == ["start-1", "end-1", "start-2", "end-2"]


class TestBatchFetchHeaders:
    @pytest.mark.asyncio
    async def test_batch_fetch_headers_parses_imap_response(self, email_client):
        """Test that _batch_fetch_headers correctly parses IMAP header responses."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [
                    b"1 FETCH (UID 100 BODY[HEADER] {50}",
                    bytearray(b"From: a@test.com\r\nSubject: Test\r\n\r\n"),
                    b")",
                    b"FETCH completed",
                ],
            )
        )

        result = await email_client._batch_fetch_headers(mock_imap, ["100"])

        assert "100" in result
        assert result["100"]["subject"] == "Test"
        assert result["100"]["from"] == "a@test.com"

    @pytest.mark.asyncio
    async def test_batch_fetch_headers_empty_input(self, email_client):
        """Test that _batch_fetch_headers returns empty dict for empty input."""
        mock_imap = AsyncMock()
        result = await email_client._batch_fetch_headers(mock_imap, [])
        assert result == {}
        mock_imap.uid.assert_not_called()

    @pytest.mark.asyncio
    async def test_batch_fetch_headers_preserves_uid_mapping(self, email_client):
        """Test that _batch_fetch_headers returns dict keyed by UID."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [
                    b"1 FETCH (UID 100 BODY[HEADER] {50}",
                    bytearray(b"From: a@test.com\r\nSubject: First\r\n\r\n"),
                    b")",
                    b"2 FETCH (UID 200 BODY[HEADER] {50}",
                    bytearray(b"From: b@test.com\r\nSubject: Second\r\n\r\n"),
                    b")",
                    b"FETCH completed",
                ],
            )
        )

        result = await email_client._batch_fetch_headers(mock_imap, ["100", "200"])

        assert len(result) == 2
        assert result["100"]["subject"] == "First"
        assert result["200"]["subject"] == "Second"


class TestBatchFetchSenders:
    @pytest.mark.asyncio
    async def test_batch_fetch_senders(self, email_client):
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [
                    b"1 FETCH (UID 100 BODY[HEADER.FIELDS (FROM)] {27}",
                    bytearray(b"From: alice@example.com\r\n\r\n"),
                    b")",
                    b"2 FETCH (UID 101 BODY[HEADER.FIELDS (FROM)] {28}",
                    bytearray(b"From: Bob <bob@evil.com>\r\n\r\n"),
                    b")",
                ],
            )
        )
        result = await email_client._batch_fetch_senders(mock_imap, [b"100", b"101"])
        assert result == {"100": "alice@example.com", "101": "Bob <bob@evil.com>"}


class TestGetEmailsMetadataSenderFilter:
    @pytest.mark.asyncio
    async def test_get_emails_metadata_filters_blocked_senders_honest_total(self, email_client):
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b"1 2 3"]))
        mock_imap.logout = AsyncMock()

        mock_senders = {"1": "alice@example.com", "2": "bob@evil.com", "3": "alice@example.com"}
        mock_dates = {
            "1": datetime(2024, 1, 1, tzinfo=UTC),
            "3": datetime(2024, 1, 3, tzinfo=UTC),
        }
        mock_metadata = {
            "3": {
                "email_id": "3",
                "subject": "S3",
                "from": "alice@example.com",
                "to": [],
                "date": datetime(2024, 1, 3, tzinfo=UTC),
                "attachments": [],
            },
            "1": {
                "email_id": "1",
                "subject": "S1",
                "from": "alice@example.com",
                "to": [],
                "date": datetime(2024, 1, 1, tzinfo=UTC),
                "attachments": [],
            },
        }

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch.object(email_client, "_batch_fetch_senders", return_value=mock_senders) as mock_fs:
                with patch.object(email_client, "_batch_fetch_dates", return_value=mock_dates) as mock_fd:
                    with patch.object(email_client, "_batch_fetch_headers", return_value=mock_metadata):
                        total, emails = await email_client.get_emails_metadata(
                            page=1, page_size=10, allowed_senders=["alice@example.com"]
                        )

        assert total == 2  # honest: allowed count, NOT the raw 3
        assert len(emails) == 2
        assert all(e["from"] == "alice@example.com" for e in emails)
        mock_fs.assert_called_once_with(
            mock_imap,
            ["1", "2", "3"],
            header_budget=ANY,
        )  # senders fetched for ALL matches
        mock_fd.assert_called_once_with(mock_imap, ["1", "3"])  # dates only for allowed

    @pytest.mark.asyncio
    async def test_get_emails_metadata_full_page_despite_blocked(self, email_client):
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b"1 2 3 4"]))
        mock_imap.logout = AsyncMock()

        mock_senders = {
            "1": "alice@example.com",
            "2": "bob@evil.com",
            "3": "alice@example.com",
            "4": "alice@example.com",
        }
        mock_dates = {
            "1": datetime(2024, 1, 1, tzinfo=UTC),
            "3": datetime(2024, 1, 3, tzinfo=UTC),
            "4": datetime(2024, 1, 4, tzinfo=UTC),
        }
        mock_metadata = {
            "4": {
                "email_id": "4",
                "subject": "S4",
                "from": "alice@example.com",
                "to": [],
                "date": datetime(2024, 1, 4, tzinfo=UTC),
                "attachments": [],
            },
            "3": {
                "email_id": "3",
                "subject": "S3",
                "from": "alice@example.com",
                "to": [],
                "date": datetime(2024, 1, 3, tzinfo=UTC),
                "attachments": [],
            },
        }

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch.object(email_client, "_batch_fetch_senders", return_value=mock_senders):
                with patch.object(email_client, "_batch_fetch_dates", return_value=mock_dates):
                    with patch.object(email_client, "_batch_fetch_headers", return_value=mock_metadata):
                        total, emails = await email_client.get_emails_metadata(
                            page=1, page_size=2, allowed_senders=["alice@example.com"]
                        )

        assert total == 3  # 3 allowed (4 matched, 1 blocked)
        assert len(emails) == 2  # full page, not short

    @pytest.mark.asyncio
    async def test_get_emails_metadata_no_allowlist_skips_sender_fetch(self, email_client):
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b"1 2 3"]))
        mock_imap.logout = AsyncMock()

        mock_dates = {
            "1": datetime(2024, 1, 1, tzinfo=UTC),
            "2": datetime(2024, 1, 2, tzinfo=UTC),
            "3": datetime(2024, 1, 3, tzinfo=UTC),
        }
        mock_metadata = {
            "3": {
                "email_id": "3",
                "subject": "S3",
                "from": "c@test.com",
                "to": [],
                "date": datetime(2024, 1, 3, tzinfo=UTC),
                "attachments": [],
            },
            "2": {
                "email_id": "2",
                "subject": "S2",
                "from": "b@test.com",
                "to": [],
                "date": datetime(2024, 1, 2, tzinfo=UTC),
                "attachments": [],
            },
            "1": {
                "email_id": "1",
                "subject": "S1",
                "from": "a@test.com",
                "to": [],
                "date": datetime(2024, 1, 1, tzinfo=UTC),
                "attachments": [],
            },
        }

        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch.object(email_client, "_batch_fetch_senders") as mock_fs:
                with patch.object(email_client, "_batch_fetch_dates", return_value=mock_dates):
                    with patch.object(email_client, "_batch_fetch_headers", return_value=mock_metadata):
                        total, emails = await email_client.get_emails_metadata(page=1, page_size=10)

        assert total == 3
        assert len(emails) == 3
        mock_fs.assert_not_called()  # zero overhead when no allowlist


class TestSenderFilterCoverage:
    @pytest.mark.asyncio
    async def test_batch_fetch_senders_empty_returns_empty(self, email_client):
        mock_imap = AsyncMock()
        result = await email_client._batch_fetch_senders(mock_imap, [])
        assert result == {}
        mock_imap.uid.assert_not_called()

    @pytest.mark.asyncio
    async def test_batch_fetch_senders_rejects_unparseable_header(self, email_client):
        """A returned header block must be parseable."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [b"1 FETCH (UID 100 BODY[HEADER.FIELDS (FROM)] {1}", bytearray(b"x"), b")"],
            )
        )
        with (
            patch.object(email_client, "_parse_headers", return_value=None),
            pytest.raises(MetadataProviderObservationError, match="invalid sender metadata"),
        ):
            await email_client._batch_fetch_senders(mock_imap, [b"100"])

    @pytest.mark.asyncio
    async def test_batch_fetch_senders_proton_bridge_format(self, email_client):
        """Proton Bridge returns the UID in a trailing item after the header payload."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [
                    b"1 FETCH (BODY[HEADER.FIELDS (FROM)] {25}",
                    bytearray(b"From: bob@example.com\r\n\r\n"),
                    b" UID 200)",
                ],
            )
        )
        result = await email_client._batch_fetch_senders(mock_imap, [b"200"])
        assert result == {"200": "bob@example.com"}

    @pytest.mark.asyncio
    async def test_get_emails_metadata_all_blocked_returns_empty(self, email_client):
        """When every match is filtered out, total is 0 and the date fetch is skipped."""
        mock_imap = AsyncMock()
        mock_imap._client_task = asyncio.Future()
        mock_imap._client_task.set_result(None)
        mock_imap.wait_hello_from_server = AsyncMock()
        mock_imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
        mock_imap.select = AsyncMock(return_value=("OK", []))
        mock_imap.uid_search = AsyncMock(return_value=("OK", [b"1 2"]))
        mock_imap.logout = AsyncMock()
        mock_senders = {"1": "bob@evil.com", "2": "carol@evil.com"}
        with patch.object(email_client, "imap_class", return_value=mock_imap):
            with patch.object(email_client, "_batch_fetch_senders", return_value=mock_senders):
                with patch.object(email_client, "_batch_fetch_dates") as mock_fd:
                    total, emails = await email_client.get_emails_metadata(
                        page=1, page_size=10, allowed_senders=["alice@example.com"]
                    )
        assert total == 0
        assert emails == []
        mock_fd.assert_not_called()  # early return before the date fetch

    @pytest.mark.asyncio
    async def test_batch_fetch_senders_rejects_nonliteral_payload(self, email_client):
        """An advertised literal must be returned as a bytearray."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=("OK", [b"1 FETCH (UID 100 BODY[HEADER.FIELDS (FROM)] {0}", b"not-bytearray", b")"])
        )
        with pytest.raises(MetadataProviderObservationError, match="invalid sender metadata"):
            await email_client._batch_fetch_senders(mock_imap, [b"100"])

    @pytest.mark.asyncio
    async def test_batch_fetch_senders_rejects_literal_with_no_uid(self, email_client):
        """A returned header literal needs a UID before or after it."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=(
                "OK",
                [b"1 FETCH (BODY[HEADER.FIELDS (FROM)] {17}", bytearray(b"From: a@b.com\r\n\r\n"), b")"],
            )
        )
        with pytest.raises(MetadataProviderObservationError, match="invalid sender metadata"):
            await email_client._batch_fetch_senders(mock_imap, [b"100"])

    @pytest.mark.asyncio
    async def test_batch_fetch_senders_rejects_unparseable_header_with_trailing_uid(self, email_client):
        """A returned header block must be parseable even with a trailing UID."""
        mock_imap = AsyncMock()
        mock_imap.uid = AsyncMock(
            return_value=("OK", [b"1 FETCH (BODY[HEADER.FIELDS (FROM)] {1}", bytearray(b"x"), b" UID 300)"])
        )
        with (
            patch.object(email_client, "_parse_headers", return_value=None),
            pytest.raises(MetadataProviderObservationError, match="invalid sender metadata"),
        ):
            await email_client._batch_fetch_senders(mock_imap, [b"300"])


def _metadata_imap(search_uids: bytes) -> AsyncMock:
    imap = AsyncMock()
    imap._client_task = asyncio.Future()
    imap._client_task.set_result(None)
    imap.wait_hello_from_server = AsyncMock()
    imap.login = AsyncMock(return_value=MagicMock(result="OK", lines=[]))
    imap.select = AsyncMock(return_value=("OK", []))
    imap.uid_search = AsyncMock(return_value=("OK", [search_uids]))
    imap.logout = AsyncMock()
    return imap


def test_datetime_search_criteria_are_conservative_utc_supersets() -> None:
    since = datetime.fromisoformat("2026-09-02T00:30:00+14:00")
    before = datetime.fromisoformat("2026-09-02T23:30:00-12:00")

    assert EmailClient._build_search_criteria(before=before, since=since) == [
        "BEFORE",
        "05-Sep-2026",
        "SINCE",
        "31-Aug-2026",
    ]
    assert EmailClient._build_search_criteria(since=datetime.min.replace(tzinfo=UTC)) == ["ALL"]
    assert EmailClient._build_search_criteria(before=datetime.max.replace(tzinfo=UTC)) == ["ALL"]


@pytest.mark.asyncio
async def test_get_emails_metadata_filters_exact_internaldate_before_total_and_pagination(email_client) -> None:
    imap = _metadata_imap(b"1 2 3 4 5")
    since = datetime.fromisoformat("2026-09-02T02:30:00+02:00")
    before = datetime.fromisoformat("2026-09-03T01:30:00+02:00")
    internal_dates = {
        "1": datetime.fromisoformat("2026-09-01T22:29:59-02:00"),
        "2": datetime.fromisoformat("2026-09-01T22:30:00-02:00"),
        "3": datetime.fromisoformat("2026-09-03T07:00:00+14:00"),
        "4": datetime.fromisoformat("2026-09-03T13:29:59+14:00"),
        "5": datetime.fromisoformat("2026-09-03T13:30:00+14:00"),
    }

    def page_headers(_imap, uids, **_kwargs):
        return {
            uid: {
                "email_id": uid,
                "subject": f"Subject {uid}",
                "from": "allowed@example.test",
                "to": ["user@example.test"],
                # The RFC 5322 Date header is deliberately outside the query;
                # filtering is authoritative against provider INTERNALDATE.
                "date": datetime(1999, 1, int(uid), tzinfo=UTC),
                "attachments": [],
            }
            for uid in uids
        }

    with (
        patch.object(email_client, "imap_class", return_value=imap),
        patch.object(email_client, "_batch_fetch_dates", return_value=internal_dates),
        patch.object(email_client, "_batch_fetch_headers", side_effect=page_headers),
    ):
        first_total, first_page = await email_client.get_emails_metadata(
            page=1,
            page_size=2,
            since=since,
            before=before,
        )
        second_total, second_page = await email_client.get_emails_metadata(
            page=2,
            page_size=2,
            since=since,
            before=before,
        )

    assert first_total == second_total == 3
    assert [email["email_id"] for email in first_page] == ["4", "3"]
    assert [email["email_id"] for email in second_page] == ["2"]
    assert all(email["date"].year == 1999 for email in first_page + second_page)
    imap.uid_search.assert_awaited_with(
        "BEFORE",
        "04-Sep-2026",
        "SINCE",
        "01-Sep-2026",
        charset=None,
    )


@pytest.mark.asyncio
async def test_get_emails_metadata_rejects_naive_datetime_before_provider_access(email_client) -> None:
    connect = AsyncMock()
    with patch.object(email_client, "_connect_imap", connect):
        with pytest.raises(ValueError, match="since must include a timezone offset"):
            await email_client.get_emails_metadata(since=datetime(2026, 9, 2, 0, 30))

    connect.assert_not_awaited()
