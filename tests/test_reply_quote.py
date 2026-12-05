from __future__ import annotations

from dataclasses import replace
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.mutations import (
    AppendMutationOutcome,
    MutationProviderAccess,
    SaveDraftCommand,
    SaveToMailboxCommand,
    SendCommand,
    _validate_content,
)
from mcp_email_server.application.replies import ReplyOriginal, attribution_line, quoted_reply_body
from tests.test_mutation_application import _account, _services
from tests.test_sender_identity import _client, _reply_imap

DATE = "Sun, 25 Oct 2026 08:21:00 +0000"
ORIGINAL = ReplyOriginal(sender="Jörg Bob <bob@example.test>", date=DATE, body="Hallo,\n\n> earlier\nBob\n")
GERMAN = "Am {date:%d.%m.%y} um {date:%H:%M} schrieb {name}:"


@pytest.fixture(autouse=True)
def _default_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", raising=False)
    monkeypatch.delenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES", raising=False)


def test_reply_body_quotes_original_below_the_text_in_local_time() -> None:
    local = parsedate_to_datetime(DATE).astimezone()
    assert quoted_reply_body("Danke!\n", ORIGINAL) == (
        f"Danke!\n\nOn {local:%Y-%m-%d %H:%M}, Jörg Bob wrote:\n> Hallo,\n>\n>> earlier\n> Bob\n"
    )


@pytest.mark.parametrize(
    "date",
    ["", "garbage", "Fri, 31 Dec 9999 23:59:59 -1200", "Mon, 1 Jan 0001 00:00:00 +1400"],
)
def test_unusable_or_extreme_date_never_fails_and_never_invents_a_time(
    monkeypatch: pytest.MonkeyPatch, date: str
) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", GERMAN)
    line = attribution_line(replace(ORIGINAL, date=date))
    assert line.endswith("schrieb Jörg Bob:")
    if date in ("", "garbage", "Fri, 31 Dec 9999 23:59:59 -1200"):
        assert line == "schrieb Jörg Bob:"
    monkeypatch.delenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION")
    assert attribution_line(replace(ORIGINAL, date="garbage")) == "Jörg Bob wrote:"


def test_configured_attribution_uses_name_or_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", GERMAN)
    local = parsedate_to_datetime(DATE).astimezone()
    assert attribution_line(ORIGINAL) == f"Am {local:%d.%m.%y} um {local:%H:%M} schrieb Jörg Bob:"
    assert attribution_line(replace(ORIGINAL, sender="bob@example.test", date="")) == "schrieb bob@example.test:"


@pytest.mark.parametrize("template", ["{date.year}", "{sender}", "{name!r}", "{name:>9}", "{date:{name}}"])
def test_attribution_template_rejects_other_fields(monkeypatch: pytest.MonkeyPatch, template: str) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_REPLY_ATTRIBUTION", template)
    with pytest.raises(ValueError, match="MCP_EMAIL_SERVER_REPLY_ATTRIBUTION"):
        attribution_line(ORIGINAL)


def _limit_case(extra: int) -> tuple[str, int]:
    """A reply whose last quoted line would end exactly ``extra`` bytes past the body limit."""
    head = quoted_reply_body("", replace(ORIGINAL, body=""))
    filler = APPLICATION_LIMITS.body_bytes - len(head.encode()) - len("> a\n") - len("> \n") + extra
    return f"a\n{'x' * filler}", filler


def test_quote_ending_exactly_at_the_body_limit_is_kept_whole() -> None:
    text, filler = _limit_case(0)
    body = quoted_reply_body("", replace(ORIGINAL, body=text))
    assert len(body.encode()) == APPLICATION_LIMITS.body_bytes
    assert body.endswith(f"> {'x' * filler}\n")
    _validate_content("", body, ())


def test_quote_one_byte_over_the_limit_is_cut_with_a_marker() -> None:
    text, _ = _limit_case(1)
    body = quoted_reply_body("", replace(ORIGINAL, body=text))
    assert len(body.encode()) <= APPLICATION_LIMITS.body_bytes
    assert body.endswith("> a\n> [...]\n")
    _validate_content("", body, ())


@pytest.mark.asyncio
async def test_html_only_original_is_quoted_readably_with_table_cells(email_server) -> None:
    message = EmailMessage()
    message["Message-ID"] = "<a@b>"
    message["From"] = "Shop <shop@example.test>"
    message["Date"] = DATE
    message.set_content(
        "<html><head><title>T</title></head><body>\n  <p>Hallo <b>Lukas</b>,\n  deine <a href='https://e.test/r'>"
        "Rechnung</a></p>\n  <table>\n    <tr><th>Position</th><th>Betrag</th></tr>\n    <tr>\n      <td>\n"
        "        Hosting   </td>\n      <td><span>12,00&nbsp;EUR</span></td>\n    </tr>\n  </table>\n"
        "  <div>Gr&uuml;&szlig;e<br>Team</div><pre>a\n  b</pre></body></html>",
        subtype="html",
    )
    client = _client(email_server)
    imap = _reply_imap({"INBOX": [b"7"]}, {"7": message.as_string()})
    with patch.object(client, "_connect_imap", AsyncMock(return_value=imap)):
        original = await client.find_reply_original("<a@b>", [])
    assert original is not None
    assert original.sender == "Shop <shop@example.test>"
    assert original.identity is None
    assert original.body == (
        "Hallo Lukas, deine Rechnung (https://e.test/r)\n\nPosition | Betrag\nHosting | 12,00 EUR\n\nGrüße\nTeam\n\na\nb"
    )


def _draft_services(original: ReplyOriginal | None = ORIGINAL, **changes: object) -> tuple[object, MagicMock]:
    provider = MagicMock()
    provider.save_to_mailbox = AsyncMock(return_value=AppendMutationOutcome("succeeded", "id", mailbox="Drafts"))
    provider.find_reply_original = AsyncMock(return_value=original)
    services, _, _, _ = _services(account=_account(drafts_mailbox="Drafts", **changes), provider=provider)
    return services, provider


@pytest.mark.asyncio
async def test_reply_draft_quotes_the_original_and_keeps_the_threading_headers() -> None:
    services, provider = _draft_services()
    await services.save_draft.execute(
        SaveDraftCommand("primary", (), "Re: x", "Danke!", in_reply_to="<a@b>", references="<r@b> <a@b>")
    )
    saved = provider.save_to_mailbox.await_args.args[0]
    assert saved.body == quoted_reply_body("Danke!", ORIGINAL)
    assert (saved.in_reply_to, saved.references) == ("<a@b>", "<r@b> <a@b>")


@pytest.mark.asyncio
async def test_original_not_found_saves_plain_draft_unless_quotes_are_required(monkeypatch: pytest.MonkeyPatch) -> None:
    services, provider = _draft_services(original=None)
    await services.save_draft.execute(SaveDraftCommand("primary", (), "Re: x", "Danke!", in_reply_to="<a@b>"))
    assert provider.save_to_mailbox.await_args.args[0].body == "Danke!"

    monkeypatch.setenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES", "true")
    provider.save_to_mailbox.reset_mock()
    with pytest.raises(ValueError, match="requires replies to quote the original"):
        await services.save_draft.execute(SaveDraftCommand("primary", (), "Re: x", "Danke!", in_reply_to="<a@b>"))
    provider.save_to_mailbox.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        SaveDraftCommand("primary", (), "Re: x", "<p>Hi</p>", html=True, in_reply_to="<a@b>"),
        SaveDraftCommand("primary", (), "Re: x", "Hi", references="<a@b>"),
        SaveToMailboxCommand("primary", ("recipient@example.test",), "Re: x", "Hi", in_reply_to="<a@b>"),
    ],
    ids=["html", "references-only", "save-to-mailbox"],
)
async def test_required_quotes_reject_replies_that_cannot_quote(
    monkeypatch: pytest.MonkeyPatch, command: SaveDraftCommand | SaveToMailboxCommand
) -> None:
    services, provider = _draft_services()
    monkeypatch.setenv("MCP_EMAIL_SERVER_REQUIRE_QUOTED_REPLIES", "true")
    workflow = services.save_draft if isinstance(command, SaveDraftCommand) else services.save_to_mailbox
    with pytest.raises(ValueError, match="requires replies to quote the original"):
        await workflow.execute(command)
    provider.save_to_mailbox.assert_not_awaited()


@pytest.mark.asyncio
async def test_sender_policy_change_after_the_lookup_stops_the_quoted_draft() -> None:
    _, provider = _draft_services()
    account = _account(drafts_mailbox="Drafts")
    services, _, factory, _ = _services(account=account, provider=provider)
    factory.open.side_effect = [
        MutationProviderAccess(account, provider),
        MutationProviderAccess(replace(account, allowed_senders=("friend@example.test",)), provider),
    ]
    with pytest.raises(PermissionError, match="sender policy changed"):
        await services.save_draft.execute(SaveDraftCommand("primary", (), "Re: x", "Hi", in_reply_to="<a@b>"))
    provider.save_to_mailbox.assert_not_awaited()


@pytest.mark.asyncio
async def test_reply_send_quotes_through_the_incoming_lookup() -> None:
    provider = MagicMock()
    provider.find_reply_original = AsyncMock(return_value=ORIGINAL)
    provider.send = AsyncMock(side_effect=RuntimeError("stop after capture"))
    services, _, factory, _ = _services(provider=provider)
    with pytest.raises(RuntimeError, match="stop after capture"):
        await services.send.execute(
            SendCommand("primary", ("recipient@example.test",), "Re: x", "Danke!", in_reply_to="<a@b>")
        )
    assert [call.kwargs["purpose"] for call in factory.open.call_args_list] == ["incoming", "outgoing"]
    assert provider.send.await_args.args[0].body == quoted_reply_body("Danke!", ORIGINAL)
