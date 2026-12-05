from __future__ import annotations

from dataclasses import replace
from email import message_from_bytes
from email import policy as email_policy
from email.header import Header
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest

from mcp_email_server.adapters.mutations import ClassicMutationProvider
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.mutations import (
    AppendMutationOutcome,
    DeliveryMutationOutcome,
    DraftAppendCommand,
    MutationProviderAccess,
    MutationProviderError,
    SaveDraftCommand,
    SaveToMailboxCommand,
    SendCommand,
    SentCopyMutationOutcome,
    TargetMutationOutcome,
)
from mcp_email_server.application.replies import (
    QUOTED_REPLY_REQUIRED_APPEND_MESSAGE,
    QUOTED_REPLY_REQUIRED_MESSAGE,
    ReplyQuoteSettings,
    ReplySource,
    attribution_line,
    derive_reply,
    quote_text,
    quoted_replies_required,
    quoted_reply_body,
    reply_quote_settings,
    reply_references,
    reply_subject,
)
from mcp_email_server.config import EmailServer
from mcp_email_server.emails.classic import EmailClient
from tests.test_mutation_application import _account, _services

GERMAN = ReplyQuoteSettings(
    attribution="Am {date:%d.%m.%y} um {date:%H:%M} schrieb {name}:",
    attribution_no_date="{name} schrieb:",
    timezone=ZoneInfo("Europe/Berlin"),
)


def _source(**changes: object) -> ReplySource:
    source = ReplySource(
        subject="Quarterly report",
        sender="Team Black Sheep <team@example.test>",
        date="Sun, 25 Oct 2026 08:21:00 +0000",
        message_id="<original@example.test>",
        in_reply_to="<parent@example.test>",
        references="<root@example.test> <parent@example.test>",
        body_text="Hello,\n\nthe report is attached.\n",
    )
    return replace(source, **changes)


# --- quote building -----------------------------------------------------------------


def test_plain_quote_puts_caller_text_above_attribution_and_prefixed_original() -> None:
    body = quoted_reply_body("Thanks, received.", _source(), ReplyQuoteSettings())

    assert body == (
        "Thanks, received.\n\nOn 2026-10-25 08:21, Team Black Sheep wrote:\n> Hello,\n>\n> the report is attached.\n"
    )


def test_german_attribution_uses_configured_time_zone() -> None:
    assert attribution_line(_source(), GERMAN) == "Am 25.10.26 um 09:21 schrieb Team Black Sheep:"
    summer = _source(date="Sat, 01 Aug 2026 07:05:00 +0000")
    assert attribution_line(summer, GERMAN) == "Am 01.08.26 um 09:05 schrieb Team Black Sheep:"


def test_attribution_keeps_the_source_offset_without_a_time_zone() -> None:
    source = _source(date="Sun, 25 Oct 2026 09:21:00 -0400")
    assert attribution_line(source, ReplyQuoteSettings()) == "On 2026-10-25 09:21, Team Black Sheep wrote:"


@pytest.mark.parametrize("date", ["", "not a date", "   "])
def test_attribution_without_usable_date_uses_the_date_free_template(date: str) -> None:
    assert attribution_line(_source(date=date), GERMAN) == "Team Black Sheep schrieb:"
    assert attribution_line(_source(date=date), ReplyQuoteSettings()) == "Team Black Sheep wrote:"


@pytest.mark.parametrize(
    ("sender", "expected"),
    [
        ("team@example.test", "team@example.test"),
        ('"Müller, Jörg" <joerg@example.test>', "Müller, Jörg"),
        (str(Header("Jörg Müller", "utf-8")) + " <joerg@example.test>", "Jörg Müller"),
        ("", ""),
    ],
)
def test_attribution_name_falls_back_to_the_address(sender: str, expected: str) -> None:
    settings = ReplyQuoteSettings(attribution="{name}|{address}", attribution_no_date="{name}")
    line = attribution_line(_source(sender=sender), settings)
    assert line.split("|")[0] == expected


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (
            "<p>Hallo <b>Welt</b>,</p><p>zweiter&nbsp;Absatz<br>neue Zeile</p>",
            ["> Hallo Welt,", ">", "> zweiter Absatz", "> neue Zeile"],
        ),
        (
            '<html><head><title>T</title><style>p{}</style></head><body><div>Siehe <a href="https://x.test/r">'
            "Bericht</a></div><ul><li>eins</li><li>zwei</li></ul></body></html>",
            ["> Siehe Bericht (https://x.test/r)", ">", "> eins", ">", "> zwei"],
        ),
    ],
)
def test_html_only_original_is_quoted_by_blocks(html: str, expected: list[str]) -> None:
    from mcp_email_server.emails.classic import _html_to_quote_text

    assert quote_text(_html_to_quote_text(html)) == expected


def test_multipart_original_quotes_the_plain_alternative(email_client: EmailClient) -> None:
    message = MIMEMultipart("alternative")
    message.attach(MIMEText("Plain version", "plain", "utf-8"))
    message.attach(MIMEText("<p>HTML version</p>", "html", "utf-8"))
    text = email_client._parse_email_data(message.as_bytes())["body"]
    assert quote_text(text) == ["> Plain version"]


def test_non_ascii_original_keeps_its_characters(email_client: EmailClient) -> None:
    raw = MIMEText("Grüße aus Köln, €100", "plain", "iso-8859-15").as_bytes()
    text = email_client._parse_email_data(raw)["body"]
    body = quoted_reply_body("Danke!", _source(body_text=text, sender="Jörg <j@example.test>"), GERMAN)
    assert body == "Danke!\n\nAm 25.10.26 um 09:21 schrieb Jörg:\n> Grüße aus Köln, €100\n"


def test_existing_quotes_nest_without_a_space_and_crlf_is_normalized() -> None:
    original = "Sure.\r\n\r\nOn Monday, Bob wrote:\r\n> first level\r\n>> second level\r\n\r\n\r\n"
    assert quote_text(original) == [
        "> Sure.",
        ">",
        "> On Monday, Bob wrote:",
        ">> first level",
        ">>> second level",
    ]


def test_long_thread_quote_is_cut_at_the_body_limit_with_a_marker() -> None:
    line = "> " + "x" * 98
    original = "\n".join([line] * (APPLICATION_LIMITS.body_bytes // 100 + 50))
    body = quoted_reply_body("Reply on top.", _source(body_text=original), ReplyQuoteSettings())
    assert len(body.encode("utf-8")) <= APPLICATION_LIMITS.body_bytes
    assert body.startswith("Reply on top.\n\nOn 2026-10-25 08:21, Team Black Sheep wrote:\n>> xxx")
    assert body.endswith("\n> [...]\n")


def test_empty_caller_text_starts_with_the_attribution() -> None:
    assert quoted_reply_body("  \n", _source(body_text="Hi"), ReplyQuoteSettings()).startswith("On 2026-10-25")


# --- subject and threading headers ---------------------------------------------------


@pytest.mark.parametrize(
    ("original", "expected"),
    [
        ("Quarterly report", "Re: Quarterly report"),
        ("Re: Quarterly report", "Re: Quarterly report"),
        ("RE: Quarterly report", "RE: Quarterly report"),
        ("re : spaced", "re : spaced"),
        ("Folded\r\n\tsubject", "Re: Folded subject"),
        ("", "Re:"),
        ("Rechnung 42", "Re: Rechnung 42"),
    ],
)
def test_reply_subject_is_not_stacked(original: str, expected: str) -> None:
    assert reply_subject(original) == expected


def test_references_extend_the_parent_chain() -> None:
    assert reply_references(_source()) == "<root@example.test> <parent@example.test> <original@example.test>"


def test_references_fall_back_to_a_single_in_reply_to() -> None:
    assert reply_references(_source(references=None)) == "<parent@example.test> <original@example.test>"
    assert reply_references(_source(references=None, in_reply_to="<a@x> <b@x>")) == "<original@example.test>"


def test_references_without_any_message_id() -> None:
    assert reply_references(_source(references=None, in_reply_to=None, message_id=None)) is None
    derived = derive_reply(
        subject="",
        body="ok",
        source=_source(references=None, in_reply_to=None, message_id=None),
        settings=ReplyQuoteSettings(),
    )
    assert derived.in_reply_to is None
    assert derived.references is None


def test_overlong_references_keep_the_root_and_the_newest_ancestors() -> None:
    ancestors = [f"<{index:05d}-{'a' * 60}@example.test>" for index in range(2000)]
    references = reply_references(_source(references=" ".join(ancestors)))
    assert references is not None
    assert len(references.encode("utf-8")) <= APPLICATION_LIMITS.header_bytes
    chain = references.split()
    assert chain[0] == ancestors[0]
    assert chain[-2] == ancestors[-1]
    assert chain[-1] == "<original@example.test>"


def test_caller_subject_is_kept_in_reply_mode() -> None:
    derived = derive_reply(subject="Other topic", body="", source=_source(), settings=ReplyQuoteSettings())
    assert derived.subject == "Other topic"
    assert derived.in_reply_to == "<original@example.test>"


# --- settings ------------------------------------------------------------------------


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "MCP_EMAIL_SERVER_REPLY_ATTRIBUTION",
        "MCP_EMAIL_SERVER_REPLY_ATTRIBUTION_NO_DATE",
        "MCP_EMAIL_SERVER_REPLY_TIMEZONE",
        "MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES",
    ):
        monkeypatch.delenv(name, raising=False)
    assert reply_quote_settings() == ReplyQuoteSettings()
    assert quoted_replies_required() is False


def test_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", GERMAN.attribution)
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION_NO_DATE", GERMAN.attribution_no_date)
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_TIMEZONE", "Europe/Berlin")
    monkeypatch.setenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES", "true")
    assert reply_quote_settings() == GERMAN
    assert quoted_replies_required() is True


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", "On {when} wrote:", "may only use the fields"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", "{date.year}", "may only use the fields"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", "{name!r}", "conversions"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", "{name:>20}", "format spec only on"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", "{date:{name}}", "format spec only on"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", "{name", "not a valid template"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", " ", "must not be empty"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", "a\nb", "control characters"),
        ("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION_NO_DATE", "{date} {name}", "must not use {date}"),
        ("MCP_EMAIL_SERVER_REPLY_TIMEZONE", "Mars/Olympus", "IANA time zone"),
    ],
)
def test_invalid_settings_are_rejected(monkeypatch: pytest.MonkeyPatch, name: str, value: str, message: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=message):
        reply_quote_settings()


# --- application workflows -----------------------------------------------------------


def _reply_provider(source: ReplySource | None = None) -> MagicMock:
    provider = MagicMock()
    provider.fetch_reply_source = AsyncMock(return_value=source if source is not None else _source())
    provider.find_drafts_mailbox = AsyncMock(return_value="Drafts")
    provider.save_to_mailbox = AsyncMock(return_value=AppendMutationOutcome("succeeded", "<draft@x>", mailbox="Drafts"))
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome((TargetMutationOutcome("recipient@example.test", "succeeded"),), object())
    )
    provider.save_sent_copy = AsyncMock(return_value=SentCopyMutationOutcome("succeeded", "Sent"))
    return provider


@pytest.fixture(autouse=True)
def _reply_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "MCP_EMAIL_SERVER_REPLY_ATTRIBUTION",
        "MCP_EMAIL_SERVER_REPLY_ATTRIBUTION_NO_DATE",
        "MCP_EMAIL_SERVER_REPLY_TIMEZONE",
        "MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.asyncio
async def test_save_draft_reply_mode_derives_headers_subject_and_quote() -> None:
    provider = _reply_provider()
    services, _, _, _ = _services(provider=provider)

    await services.save_draft.execute(
        SaveDraftCommand(
            "primary", ("recipient@example.test",), "", "Thanks!", reply_email_id="42", reply_mailbox="Archive"
        )
    )

    request = provider.fetch_reply_source.await_args.args[0]
    assert (request.reply_email_id, request.reply_mailbox) == ("42", "Archive")
    append = provider.save_to_mailbox.await_args.args[0]
    assert isinstance(append, DraftAppendCommand)
    assert append.quotes_reply is True
    assert append.subject == "Re: Quarterly report"
    assert append.in_reply_to == "<original@example.test>"
    assert append.references == "<root@example.test> <parent@example.test> <original@example.test>"
    assert append.body.startswith("Thanks!\n\nOn 2026-10-25 08:21, Team Black Sheep wrote:\n> Hello,\n")


@pytest.mark.asyncio
async def test_save_draft_reply_mode_uses_the_configured_attribution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", GERMAN.attribution)
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_TIMEZONE", "Europe/Berlin")
    provider = _reply_provider()
    services, _, _, _ = _services(provider=provider)

    await services.save_draft.execute(SaveDraftCommand("primary", (), "", "Danke", reply_email_id="42"))

    append = provider.save_to_mailbox.await_args.args[0]
    assert "\nAm 25.10.26 um 09:21 schrieb Team Black Sheep:\n" in append.body


@pytest.mark.asyncio
async def test_plain_draft_does_not_read_a_source() -> None:
    provider = _reply_provider()
    services, _, _, _ = _services(provider=provider)

    await services.save_draft.execute(SaveDraftCommand("primary", (), "subject", "body"))

    provider.fetch_reply_source.assert_not_called()
    assert provider.save_to_mailbox.await_args.args[0].quotes_reply is False


@pytest.mark.parametrize(
    "command",
    [
        SaveDraftCommand("primary", (), "Re: x", "body", in_reply_to="<original@example.test>"),
        SaveDraftCommand("primary", (), "Re: x", "body", references="<original@example.test>"),
        SendCommand("primary", ("recipient@example.test",), "Re: x", "body", in_reply_to="<original@example.test>"),
    ],
    ids=["draft-in-reply-to", "draft-references", "send"],
)
@pytest.mark.asyncio
async def test_unquoted_reply_is_rejected_when_quotes_are_required(
    monkeypatch: pytest.MonkeyPatch, command: SaveDraftCommand | SendCommand
) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES", "true")
    provider = _reply_provider()
    services, authority, factory, _ = _services(provider=provider)
    service = services.save_draft if isinstance(command, SaveDraftCommand) else services.send

    with pytest.raises(ValueError, match="reply_email_id") as error:
        await service.execute(command)  # type: ignore[arg-type]

    assert str(error.value) == QUOTED_REPLY_REQUIRED_MESSAGE
    authority.resolve.assert_not_called()
    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_save_to_mailbox_thread_headers_are_rejected_when_quotes_are_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES", "1")
    services, _, factory, _ = _services(provider=_reply_provider())
    command = SaveToMailboxCommand("primary", ("recipient@example.test",), "Re: x", "b", in_reply_to="<a@x>")

    with pytest.raises(ValueError) as error:
        await services.save_to_mailbox.execute(command)

    assert str(error.value) == QUOTED_REPLY_REQUIRED_APPEND_MESSAGE
    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_unquoted_reply_is_accepted_by_default() -> None:
    provider = _reply_provider()
    services, _, _, _ = _services(provider=provider)

    await services.save_draft.execute(SaveDraftCommand("primary", (), "Re: x", "body", in_reply_to="<a@x>"))

    assert provider.save_to_mailbox.await_args.args[0].in_reply_to == "<a@x>"


@pytest.mark.asyncio
async def test_quoted_reply_is_accepted_when_quotes_are_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES", "true")
    provider = _reply_provider()
    services, _, _, _ = _services(provider=provider)

    result = await services.save_draft.execute(SaveDraftCommand("primary", (), "", "ok", reply_email_id="42"))

    assert result.status == "succeeded"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"in_reply_to": "<a@x>"}, "derived from reply_email_id"),
        ({"references": "<a@x>"}, "derived from reply_email_id"),
        ({"html": True}, "plain text"),
        ({"reply_email_id": "0"}, "reply_email_id must be a canonical"),
        ({"reply_mailbox": "IN\nBOX"}, "control characters"),
        ({"reply_email_id": None, "reply_mailbox": "Archive"}, "reply_mailbox requires reply_email_id"),
    ],
)
@pytest.mark.asyncio
async def test_invalid_reply_mode_input_fails_before_provider_access(changes: dict[str, object], message: str) -> None:
    services, _, factory, _ = _services(provider=_reply_provider())
    command = replace(SaveDraftCommand("primary", (), "", "body", reply_email_id="42"), **changes)

    with pytest.raises(ValueError, match=message):
        await services.save_draft.execute(command)

    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_blocked_reply_source_is_not_found_shaped_and_never_appended() -> None:
    provider = _reply_provider(_source(sender="blocked@evil.test"))
    services, _, _, _ = _services(account=_account(allowed_senders=("*@example.test",)), provider=provider)

    with pytest.raises(ValueError, match=r"^Failed to fetch email with UID 42$"):
        await services.save_draft.execute(SaveDraftCommand("primary", (), "", "x", reply_email_id="42"))

    provider.save_to_mailbox.assert_not_called()


@pytest.mark.asyncio
async def test_sender_policy_tightened_after_the_read_aborts_the_draft() -> None:
    provider = _reply_provider()
    account = _account()
    services, _, factory, _ = _services(account=account, provider=provider)
    factory.open.side_effect = [
        MutationProviderAccess(account, provider),
        MutationProviderAccess(replace(account, allowed_senders=("*@other.test",)), provider),
    ]

    with pytest.raises(ValueError, match="Failed to fetch email with UID 42"):
        await services.save_draft.execute(SaveDraftCommand("primary", (), "", "x", reply_email_id="42"))

    provider.save_to_mailbox.assert_not_called()


@pytest.mark.asyncio
async def test_reply_source_timeout_fails_without_an_append(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(*_args: object) -> ReplySource:
        raise TimeoutError

    provider = _reply_provider()
    provider.fetch_reply_source = never
    services, _, _, _ = _services(provider=provider)

    with pytest.raises(MutationProviderError, match="reply source retrieval timed out"):
        await services.save_draft.execute(SaveDraftCommand("primary", (), "", "x", reply_email_id="42"))

    provider.save_to_mailbox.assert_not_called()


@pytest.mark.asyncio
async def test_send_reply_mode_reads_incoming_then_submits_the_quoted_reply() -> None:
    provider = _reply_provider()
    services, _, factory, _ = _services(provider=provider)

    await services.send.execute(SendCommand("primary", ("recipient@example.test",), "", "Thanks!", reply_email_id="42"))

    assert [call.kwargs["purpose"] for call in factory.open.call_args_list] == ["incoming", "outgoing", "sent-copy"]
    sent = provider.send.await_args.args[0]
    assert sent.subject == "Re: Quarterly report"
    assert sent.in_reply_to == "<original@example.test>"
    assert sent.reply_email_id == "42"
    assert "\n> the report is attached.\n" in sent.body


@pytest.mark.asyncio
async def test_send_without_reply_mode_does_not_open_incoming() -> None:
    provider = _reply_provider()
    services, _, factory, _ = _services(provider=provider)

    await services.send.execute(SendCommand("primary", ("recipient@example.test",), "s", "b"))

    assert [call.kwargs["purpose"] for call in factory.open.call_args_list] == ["outgoing", "sent-copy"]
    provider.fetch_reply_source.assert_not_called()


# --- provider -----------------------------------------------------------------------


@pytest.fixture
def email_client() -> EmailClient:
    server = EmailServer(user_name="u", password="p", host="imap.example.com", port=993, use_ssl=True)
    return EmailClient(server, sender="Lukas <me@example.test>")


@pytest.mark.asyncio
async def test_client_reply_source_converts_html_only_originals(
    email_client: EmailClient, mock_imap: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = MIMEText("<p>Hallo <b>Lukas</b></p>", "html", "utf-8")
    original["Subject"] = str(Header("Grüße", "utf-8"))
    original["From"] = "Team <team@example.test>"
    original["Date"] = "Sun, 25 Oct 2026 08:21:00 +0000"
    original["Message-ID"] = "<original@example.test>"
    original["References"] = "<root@example.test>"
    raw = original.as_bytes()
    fetch = AsyncMock(return_value=[f"1 FETCH (BODY[] {{{len(raw)}}}".encode(), raw, b")"])
    monkeypatch.setattr(email_client, "_connect_imap", AsyncMock(return_value=mock_imap))
    monkeypatch.setattr(email_client, "_fetch_email_with_formats", fetch)

    source = await email_client.fetch_reply_source("7", "Archive")

    assert source == {
        "subject": "Grüße",
        "from": "Team <team@example.test>",
        "date": "Sun, 25 Oct 2026 08:21:00 +0000",
        "message_id": "<original@example.test>",
        "in_reply_to": None,
        "references": "<root@example.test>",
        "body": "Hallo Lukas",
    }
    mock_imap.select.assert_awaited_once()
    mock_imap.logout.assert_awaited_once()


@pytest.mark.asyncio
async def test_client_reply_source_hides_blocked_senders(
    email_client: EmailClient, mock_imap: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(email_client, "_connect_imap", AsyncMock(return_value=mock_imap))
    monkeypatch.setattr(
        email_client,
        "_enforce_sender_allowlist",
        AsyncMock(side_effect=ValueError("Failed to fetch email with UID 7")),
    )
    fetch = AsyncMock()
    monkeypatch.setattr(email_client, "_fetch_email_with_formats", fetch)

    with pytest.raises(ValueError, match="Failed to fetch email with UID 7"):
        await email_client.fetch_reply_source("7", allowed_senders=["*@example.test"])

    fetch.assert_not_called()


@pytest.mark.asyncio
async def test_stored_draft_carries_headers_quote_and_utf8_charset(email_client: EmailClient) -> None:
    """The composed MIME draft keeps the quote, thread headers, and characters intact."""

    handler = MagicMock()
    handler.incoming_client = email_client
    handler.outgoing_client = None
    email_client.append_to_mailbox_with_outcome = AsyncMock(  # type: ignore[method-assign]
        return_value=AppendMutationOutcome("succeeded", "<draft@x>", mailbox="Drafts")
    )
    provider = ClassicMutationProvider(handler)
    provider.fetch_reply_source = AsyncMock(  # type: ignore[method-assign]
        return_value=_source(sender="Jörg Müller <j@example.test>", body_text="Grüße\n> älter")
    )
    provider.find_drafts_mailbox = AsyncMock(return_value="Drafts")  # type: ignore[method-assign]
    services, _, _, _ = _services(provider=provider)  # type: ignore[arg-type]

    await services.save_draft.execute(SaveDraftCommand("primary", (), "", "Danke, Jörg!", reply_email_id="42"))

    message = email_client.append_to_mailbox_with_outcome.await_args.args[0]
    parsed = message_from_bytes(message.as_bytes(), policy=email_policy.default)
    assert isinstance(parsed, EmailMessage)
    assert parsed["Subject"] == "Re: Quarterly report"
    assert parsed["In-Reply-To"] == "<original@example.test>"
    assert parsed["References"] == "<root@example.test> <parent@example.test> <original@example.test>"
    assert parsed.get_content_charset() == "utf-8"
    assert parsed.get_content() == ("Danke, Jörg!\n\nOn 2026-10-25 08:21, Jörg Müller wrote:\n> Grüße\n>> älter\n")


def test_unzoned_date_is_read_as_utc_before_conversion() -> None:
    source = _source(date="Sun, 25 Oct 2026 08:21:00 -0000")
    assert attribution_line(source, GERMAN) == "Am 25.10.26 um 09:21 schrieb Team Black Sheep:"


def test_a_single_oversized_ancestor_leaves_only_the_parent() -> None:
    huge = "<" + "a" * APPLICATION_LIMITS.header_bytes + "@example.test>"
    assert reply_references(_source(references=huge)) == "<original@example.test>"


@pytest.mark.parametrize(
    ("changes", "message"),
    [({"body_text": None}, "reply source body_text"), ({"references": 7}, "reply source references")],
)
@pytest.mark.asyncio
async def test_invalid_provider_evidence_fails_before_append(changes: dict[str, object], message: str) -> None:
    provider = _reply_provider(replace(_source(), **changes))
    services, _, _, _ = _services(provider=provider)

    with pytest.raises(ValueError, match=message):
        await services.save_draft.execute(SaveDraftCommand("primary", (), "", "x", reply_email_id="42"))

    provider.save_to_mailbox.assert_not_called()


@pytest.mark.asyncio
async def test_classic_provider_maps_the_client_reply_source() -> None:
    handler = MagicMock()
    handler.incoming_client.fetch_reply_source = AsyncMock(
        return_value={
            "subject": "S",
            "from": "a@example.test",
            "date": "",
            "message_id": "<m@x>",
            "in_reply_to": None,
            "references": None,
            "body": "text",
        }
    )
    provider = ClassicMutationProvider(handler)
    account = _account(allowed_senders=("*@example.test",))

    source = await provider.fetch_reply_source(SaveDraftCommand("primary", (), "", "", reply_email_id="9"), account)

    assert source == ReplySource("S", "a@example.test", "", "<m@x>", None, None, "text")
    handler.incoming_client.fetch_reply_source.assert_awaited_once_with("9", "INBOX", ["*@example.test"])
    with pytest.raises(ValueError, match="reply_email_id is required"):
        await provider.fetch_reply_source(SaveDraftCommand("primary", (), "", ""), account)


@pytest.mark.parametrize(
    ("command", "grant", "guarded"),
    [
        (DraftAppendCommand("primary", (), "s", "b", mailbox="Drafts", quotes_reply=True), "draft", True),
        (DraftAppendCommand("primary", (), "s", "b", mailbox="Drafts"), "draft", False),
        (SendCommand("primary", ("recipient@example.test",), "s", "b", reply_email_id="9"), "send", True),
        (SendCommand("primary", ("recipient@example.test",), "s", "b"), "send", False),
    ],
)
def test_provider_guard_rechecks_sender_policy_for_quoted_replies(
    command: DraftAppendCommand | SendCommand, grant: str, guarded: bool
) -> None:
    account = _account()
    handler = MagicMock()
    provider = ClassicMutationProvider(handler, lambda: replace(account, allowed_senders=("*@other.test",)))

    if guarded:
        with pytest.raises(PermissionError, match="sender policy changed"):
            provider._guard(account, grant, command)  # type: ignore[arg-type]
    else:
        provider._guard(account, grant, command)  # type: ignore[arg-type]
