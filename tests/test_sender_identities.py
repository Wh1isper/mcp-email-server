import tomllib
from dataclasses import replace
from email.mime.text import MIMEText
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_email_server.adapters.authority import UnresolvedLegacySettings
from mcp_email_server.adapters.metadata import LocalMetadataBackend
from mcp_email_server.adapters.mutations import ClassicMutationProvider, LocalMutationBackend
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.mutations import SaveToMailboxCommand, SendCommand
from mcp_email_server.application.senders import SENDER_ENTRIES, SenderPolicyDeniedError, resolve_sender
from mcp_email_server.config import EmailSettings, Settings
from mcp_email_server.emails.classic import ClassicEmailHandler, EmailClient
from tests.test_mutation_application import _account, _services
from tests.test_mutation_provider_outcomes import _imap, _smtp


def test_sender_config_round_trip_preserves_inherit_and_explicit_empty(email_settings):
    account = EmailSettings.model_validate({
        **email_settings.model_dump(),
        "allowed_from_addresses": ["  *@Work.Example ", {"address": "SUPPORT@work.example", "full_name": ""}],
    })
    settings = Settings.model_construct(emails=[account])
    serialized = tomllib.loads(settings._to_toml())["emails"][0]
    assert serialized["allowed_from_addresses"] == [
        {"address": "*@work.example"},
        {"address": "support@work.example", "full_name": ""},
    ]
    assert EmailSettings.model_validate(serialized).allowed_from_addresses == account.allowed_from_addresses


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("SHOP@work.example, *@other.example", ["shop@work.example", "*@other.example"]),
        ("   ", []),
        ("support@acme.example, ", ["support@acme.example"]),
    ],
)
def test_sender_legacy_env(monkeypatch, raw, expected):
    for name, value in {
        "EMAIL_ADDRESS": "me@work.example",
        "IMAP_HOST": "imap.work.example",
        "PASSWORD": "fixture",
        "ALLOWED_FROM_ADDRESSES": raw,
    }.items():
        monkeypatch.setenv("MCP_EMAIL_SERVER_" + name, value)
    account = EmailSettings.from_env()
    assert account is not None
    assert [(e.address, e.full_name) for e in account.allowed_from_addresses] == [
        (address, None) for address in expected
    ]


@pytest.mark.parametrize(
    "entries",
    [
        ["a@example", "A@example"],
        [""],
        ["user"],
        ["x@"],
        ["*@@example"],
        ["s..x@example"],
        ["support @example"],
        ["x@example\n"],
        ["<x@example>"],
        ["x@example,y@example"],
        ["shop[xy@example"],
        ["shop[z-a]@example"],
        [{"address": "a@example", "full_name": "Bad\rName"}],
        ["x" * APPLICATION_LIMITS.address_bytes + "@example"],
        [f"{i}@example" for i in range(APPLICATION_LIMITS.policy_entries + 1)],
    ],
)
def test_invalid_sender_policies(entries):
    with pytest.raises(ValueError):
        SENDER_ENTRIES.validate_python(entries)


@pytest.mark.parametrize(
    "address",
    [
        "Support <a@example>",
        "a@example, b@example",
        "a@example\r\nBcc: x@y",
        "a\0@example",
        "a @example",
        " a@example",
        "*@example",
        "?@example",
        "[ab]@example",
        "user",
        "x@bad..domain",
        "x@-bad",
        ".a@domain",
    ],
)
def test_sender_argument_requires_single_bare_address(address):
    with pytest.raises(ValueError, match="single bare email address without display name"):
        SendCommand("work", ("to@example",), "S", "B", from_address=address).validate()


def test_sender_precedence_names_and_default():
    entries = SENDER_ENTRIES.validate_python([
        {"address": "*@example", "full_name": "First"},
        {"address": "alias*@example", "full_name": "Second"},
        {"address": "named@example", "full_name": ""},
        "inherit@example",
    ])

    def resolve(requested):
        return resolve_sender(requested, "Primary@example", "Primary", entries)

    assert resolve(None) == ("Primary", "Primary@example")
    assert resolve("PRIMARY@example") == ("Primary", "Primary@example")
    assert resolve("ALIAS@example") == ("First", "ALIAS@example")
    assert resolve("named@example") == ("", "named@example")
    assert resolve("inherit@example") == ("Primary", "inherit@example")
    primary_override = SENDER_ENTRIES.validate_python([{"address": "primary@example", "full_name": "Exact"}])
    assert resolve_sender("PRIMARY@example", "primary@example", "Default", primary_override)[0] == "Exact"
    with pytest.raises(SenderPolicyDeniedError):
        resolve("user@other")


@pytest.mark.asyncio
async def test_denied_sender_never_opens_provider():
    services, _, factory, _ = _services(provider=MagicMock())
    with pytest.raises(SenderPolicyDeniedError):
        await services.send.execute(
            SendCommand("primary", ("recipient@example.test",), "S", "B", from_address="someone@example.test")
        )
    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_smtp_wire_identity_is_per_call_and_selects_utf8(email_server):
    client = EmailClient(email_server, sender="Primary <me@primary.example>")
    smtp = _smtp()
    smtp.supports_extension = MagicMock(side_effect=lambda name: name.lower() in {"8bitmime", "smtputf8"})
    with patch("mcp_email_server.emails.classic.aiosmtplib.SMTP", return_value=smtp):
        result = await client.send_email_with_outcome(
            ["to@example"], "Subject", "Body", sender_override=("", "客服@alias.example")
        )
    assert result.has_accepted_recipient
    assert result.message_id and result.message_id.endswith("@alias.example>")
    assert smtp.mail.await_args.args == ("客服@alias.example",)
    assert "SMTPUTF8" in smtp.mail.await_args.kwargs["options"]
    assert "From: 客服@alias.example\r\n".encode() in smtp.data.await_args.args[0]
    assert client.compose_message(["to@example"], "S", "B")["From"] == "Primary <me@primary.example>"


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["mail", "data", "append", "sent-copy"])
async def test_revocation_after_provider_setup_prevents_effect(email_settings, operation):
    handler = ClassicEmailHandler(email_settings)
    account = _account(
        allowed_recipients=("*",), allowed_from_addresses=SENDER_ENTRIES.validate_python(["alias@example"])
    )
    fresh = MagicMock(
        side_effect=[account] * (2 if operation == "data" else 1) + [replace(account, allowed_from_addresses=())]
    )
    provider = ClassicMutationProvider(handler, fresh)
    command = SendCommand("primary", ("to@example",), "S", "B", from_address="alias@example")
    if operation in ("mail", "data"):
        smtp = _smtp()
        with patch("mcp_email_server.emails.classic.aiosmtplib.SMTP", return_value=smtp):
            with pytest.raises(SenderPolicyDeniedError):
                await provider.send(command, account)
        if operation == "mail":
            smtp.mail.assert_not_awaited()
        else:
            smtp.mail.assert_awaited_once()
        smtp.data.assert_not_awaited()
    else:
        imap = _imap()
        with patch.object(handler.incoming_client, "_connect_imap_server", AsyncMock(return_value=imap)):
            if operation == "append":
                with pytest.raises(SenderPolicyDeniedError):
                    await provider.save_to_mailbox(
                        SaveToMailboxCommand(
                            command.account_name,
                            command.recipients,
                            command.subject,
                            command.body,
                            from_address=command.from_address,
                        ),
                        account,
                    )
            else:
                copy = await provider.save_sent_copy(MIMEText("Body"), command, account)
                assert copy.status == "failed" and copy.detail == "mutation-policy"
        imap.append.assert_not_awaited()


def test_legacy_mutation_guard_reads_changed_toml(tmp_path, monkeypatch, email_settings):
    path = tmp_path / "legacy.toml"
    monkeypatch.setitem(UnresolvedLegacySettings.model_config, "toml_file", path)
    account = email_settings.model_copy(
        update={"allowed_from_addresses": SENDER_ENTRIES.validate_python(["alias@example"])}
    )
    settings = Settings.model_construct(emails=[account], allowed_recipients=["*@example"])
    path.write_text(settings._to_toml())
    assert LocalMetadataBackend().list_effective_accounts()[0] == account.masked()
    backend = LocalMutationBackend()
    access = backend.open(account.account_name, expected_mode="legacy", purpose="outgoing")
    assert isinstance(access.provider, ClassicMutationProvider)
    command = SendCommand(account.account_name, ("to@example",), "S", "B", from_address="alias@example")
    access.provider._guard(access.account, "send", command)
    path.write_text(Settings.model_construct(emails=[email_settings], allowed_recipients=["*@example"])._to_toml())
    current = LocalMetadataBackend().list_effective_accounts()[0]
    assert isinstance(current, EmailSettings) and current.allowed_from_addresses == ()
    with pytest.raises(SenderPolicyDeniedError):
        access.provider._guard(access.account, "send", command)


@pytest.mark.parametrize("raw", ["invalid", "support@acme.example, \t", "\n"])
def test_invalid_environment_alias_never_falls_back_to_toml(monkeypatch, tmp_path, email_settings, raw):
    path = tmp_path / "legacy.toml"
    path.write_text(Settings.model_construct(emails=[email_settings])._to_toml())
    monkeypatch.setitem(Settings.model_config, "toml_file", path)
    for key, value in {
        "ACCOUNT_NAME": email_settings.account_name,
        "EMAIL_ADDRESS": "work@example",
        "IMAP_HOST": "imap.example",
        "PASSWORD": "fixture",
        "ALLOWED_FROM_ADDRESSES": raw,
    }.items():
        monkeypatch.setenv("MCP_EMAIL_SERVER_" + key, value)
    with pytest.raises(ValueError):
        Settings()
