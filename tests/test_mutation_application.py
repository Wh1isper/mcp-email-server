from __future__ import annotations

import asyncio
from dataclasses import replace
from email.mime.text import MIMEText
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_email_server.adapters.mutations import ClassicMutationProvider
from mcp_email_server.application import mutations as mutations_module
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.mutations import (
    AppendMutationOutcome,
    ArchiveCommand,
    BatchMutationOutcome,
    DeleteCommand,
    DeliveryMutationOutcome,
    FlagOperation,
    ForwardCommand,
    ForwardSource,
    ForwardSourcePart,
    MarkReadCommand,
    MoveCommand,
    MutableEmailFlag,
    MutationAccountSnapshot,
    MutationProjectionError,
    MutationProviderAccess,
    MutationProviderError,
    MutationServices,
    MutationStatus,
    RecipientPolicyDeniedError,
    SaveToMailboxCommand,
    SendCommand,
    SendMutationOutcome,
    SentCopyMutationOutcome,
    SetEmailFlagsCommand,
    SetEmailTagsCommand,
    TargetMutationOutcome,
)
from mcp_email_server.attachment_sources import AttachmentSourcePolicy
from mcp_email_server.emails.classic import ClassicEmailHandler, EmailClient
from mcp_email_server.imap_keywords import ImapKeywordRegistry, ImapKeywordTag


def _account(**changes: object) -> MutationAccountSnapshot:
    account = MutationAccountSnapshot(
        account_name="primary",
        email_address="primary@example.test",
        full_name="Primary",
        mode="managed",
        allowed_senders=(),
        allowed_recipients=(
            "recipient@example.test",
            "accepted@example.test",
            "rejected@example.test",
            "secret@example.test",
            "copied@example.test",
        ),
        report_blocked_mutations=False,
        can_send=True,
    )
    return replace(account, **changes)


def _batch(*outcomes: TargetMutationOutcome) -> BatchMutationOutcome:
    return BatchMutationOutcome(outcomes)


def _services(
    *,
    account: MutationAccountSnapshot | None = None,
    provider: MagicMock | None = None,
    projection: MagicMock | None = None,
) -> tuple[MutationServices, MagicMock, MagicMock, MagicMock]:
    current = account if account is not None else _account()
    authority = MagicMock()
    authority.resolve.return_value = current
    selected_provider = provider if provider is not None else MagicMock()
    factory = MagicMock()
    factory.open.return_value = MutationProviderAccess(current, selected_provider)
    selected_projection = projection if projection is not None else MagicMock()
    if projection is None:
        selected_projection.invalidate = AsyncMock()
    projections = MagicMock()
    projections.open = AsyncMock(return_value=selected_projection)
    return (
        MutationServices.compose(authority, factory, projections),
        authority,
        factory,
        selected_projection,
    )


@pytest.mark.parametrize(
    ("recipient", "allowed", "expected"),
    [
        ("recipient@example.test", (), False),
        ("recipient@example.test", ("recipient@example.test",), True),
        ("Recipient <RECIPIENT@Example.Test>", ("recipient@example.test",), True),
        ("other@example.test", ("recipient@example.test",), False),
        ("recipient@example.test", ("*",), True),
        ("recipient@example.test", ("*@*",), True),
        ("Recipient <RECIPIENT@Example.Test>", ("*@EXAMPLE.TEST",), True),
        ("user7@example.test", ("user?@example.test",), True),
        ("user7@example.test", ("user[0-9]@example.test",), True),
        ("userx@example.test", ("user[0-9]@example.test",), False),
        ("recipient@example.test.evil", ("*@example.test",), False),
        ("recipient@other.test", ("*@example.test",), False),
        ("", ("*",), False),
    ],
)
def test_recipient_policy_requires_explicit_pattern_match(
    recipient: str, allowed: tuple[str, ...], expected: bool
) -> None:
    assert mutations_module._recipient_policy_allows(recipient, allowed) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["managed", "legacy"])
@pytest.mark.parametrize(
    "command",
    [
        SendCommand("primary", ("recipient@example.test",), "Subject", "body"),
        SaveToMailboxCommand("primary", ("recipient@example.test",), "Subject", "body"),
        ForwardCommand("primary", ("recipient@example.test",), "", "", source_email_id="42"),
    ],
    ids=["send", "save", "forward"],
)
@pytest.mark.parametrize("stage", ["resolve", "open"])
async def test_empty_recipient_policy_denies_before_provider_effect(
    mode: str, command: SendCommand | SaveToMailboxCommand | ForwardCommand, stage: str
) -> None:
    account = _account(mode=mode, allowed_recipients=() if stage == "resolve" else ("recipient@example.test",))
    provider = MagicMock()
    services, _, factory, projection = _services(account=account, provider=provider)
    factory.open.return_value = MutationProviderAccess(replace(account, allowed_recipients=()), provider)
    if isinstance(command, ForwardCommand):
        operation = services.forward.execute(command)
    elif isinstance(command, SaveToMailboxCommand):
        operation = services.save_to_mailbox.execute(command)
    else:
        operation = services.send.execute(command)

    with pytest.raises(RecipientPolicyDeniedError):
        await operation

    assert factory.open.call_count == (0 if stage == "resolve" else 1)
    assert provider.mock_calls == []
    projection.invalidate.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["recipients", "cc", "bcc"])
@pytest.mark.parametrize(
    "command",
    [
        SendCommand("primary", ("recipient@example.test",), "Subject", "body"),
        SaveToMailboxCommand("primary", ("recipient@example.test",), "Subject", "body"),
        ForwardCommand("primary", ("recipient@example.test",), "", "", source_email_id="42"),
    ],
    ids=["send", "save", "forward"],
)
async def test_recipient_policy_checks_every_address_before_provider_access(
    field: str, command: SendCommand | SaveToMailboxCommand | ForwardCommand
) -> None:
    services, _, factory, _ = _services(account=_account(allowed_recipients=("*@example.test",)))
    command = replace(command, **{field: ("recipient@example.test", "blocked@other.test")})
    if isinstance(command, ForwardCommand):
        operation = services.forward.execute(command)
    elif isinstance(command, SaveToMailboxCommand):
        operation = services.save_to_mailbox.execute(command)
    else:
        operation = services.send.execute(command)

    with pytest.raises(RecipientPolicyDeniedError):
        await operation

    factory.open.assert_not_called()


def _tag_registry() -> ImapKeywordRegistry:
    return ImapKeywordRegistry.from_tags((
        ImapKeywordTag(name="todo", keyword="$label4", writable=True),
        ImapKeywordTag(name="important", keyword="$label1", writable=False),
    ))


@pytest.mark.asyncio
async def test_set_email_tags_resolves_writable_names_and_invalidates_projection() -> None:
    provider = MagicMock()
    provider.set_tags = AsyncMock(return_value=_batch(TargetMutationOutcome("1", "succeeded")))
    services, _authority, _factory, projection = _services(
        account=_account(tag_registry=_tag_registry()),
        provider=provider,
    )

    result = await services.set_tags.execute(SetEmailTagsCommand("primary", ("1",), "add", ("todo",), "Archive"))

    assert result.targets("succeeded") == ["1"]
    dispatched = provider.set_tags.await_args.args[0]
    assert dispatched.operation == "add"
    assert dispatched.tags == ("$label4",)
    assert dispatched.mailbox == "Archive"
    projection.invalidate.assert_awaited_once_with(("Archive",))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tag", "expected_error"),
    [("missing", ValueError), ("important", PermissionError)],
)
async def test_set_email_tags_rejects_unknown_or_read_only_before_provider(
    tag: str,
    expected_error: type[Exception],
) -> None:
    services, _authority, factory, _projection = _services(account=_account(tag_registry=_tag_registry()))

    with pytest.raises(expected_error):
        await services.set_tags.execute(SetEmailTagsCommand("primary", ("1",), "remove", (tag,), "INBOX"))

    factory.open.assert_not_called()


def test_set_email_tags_command_requires_non_empty_tags() -> None:
    with pytest.raises(ValueError, match="tags must not be empty"):
        SetEmailTagsCommand("primary", ("1",), "add", (), "INBOX").validate()


@pytest.mark.parametrize(
    ("operation", "flags", "message"),
    [
        ("replace", (r"\Seen",), "operation must be"),
        ("add", (), "flags must not be empty"),
        (
            "add",
            (r"\Seen", r"\Flagged", r"\Answered", r"\Draft", r"\Seen"),
            "flags must contain at most",
        ),
        ("remove", (1,), "flags must contain strings"),
        ("remove", (r"\Seen", r"\Seen"), "flags must not contain duplicates"),
        ("add", (r"\Deleted",), "unsupported mutable email flag"),
        ("remove", (r"\Recent",), "unsupported mutable email flag"),
        ("add", ("ProviderKeyword",), "unsupported mutable email flag"),
    ],
)
def test_set_email_flags_command_rejects_unsupported_contract(
    operation: str,
    flags: tuple[object, ...],
    message: str,
) -> None:
    command = SetEmailFlagsCommand(
        "primary",
        ("1",),
        cast(FlagOperation, operation),
        cast(tuple[MutableEmailFlag, ...], flags),
    )

    with pytest.raises(ValueError, match=message):
        command.validate()


@pytest.mark.parametrize("operation", ["add", "remove"])
def test_set_email_flags_command_accepts_supported_contract(operation: FlagOperation) -> None:
    SetEmailFlagsCommand(
        "primary",
        ("1", "2"),
        operation,
        (r"\Seen", r"\Flagged", r"\Answered", r"\Draft"),
        "Archive",
    ).validate()


def test_unknown_outcome_models_always_require_reconciliation() -> None:
    batch = BatchMutationOutcome((TargetMutationOutcome("1", "unknown"),))
    append = AppendMutationOutcome("unknown", "", mailbox="Drafts")
    delivery = SendMutationOutcome(
        (TargetMutationOutcome("alice@example.test", "unknown"),),
        SentCopyMutationOutcome("skipped"),
    )
    sent_copy = SendMutationOutcome(
        (TargetMutationOutcome("alice@example.test", "succeeded"),),
        SentCopyMutationOutcome("unknown", "Sent"),
    )

    assert batch.reconciliation_needed is True
    assert append.reconciliation_needed is True
    assert delivery.reconciliation_needed is True
    assert sent_copy.reconciliation_needed is True


@pytest.mark.asyncio
async def test_mark_read_unknown_is_not_replayed_and_invalidates_projection() -> None:
    provider = MagicMock()
    provider.set_flags = AsyncMock(
        return_value=_batch(
            TargetMutationOutcome("9", "succeeded"),
            TargetMutationOutcome("10", "unknown", "store"),
        )
    )
    services, _, factory, projection = _services(provider=provider)

    result = await services.mark_read.execute(MarkReadCommand("primary", ("9", "10")))

    assert result.targets("succeeded") == ["9"]
    assert result.targets("unknown") == ["10"]
    assert result.reconciliation_needed is True
    provider.set_flags.assert_awaited_once()
    flag_command = provider.set_flags.await_args.args[0]
    assert flag_command.operation == "add"
    assert flag_command.flags == (r"\Seen",)
    factory.open.assert_called_once_with("primary", expected_mode="managed", purpose="incoming")
    projection.invalidate.assert_awaited_once_with(("INBOX",))


@pytest.mark.asyncio
async def test_known_provider_success_survives_projection_failure_with_warning() -> None:
    provider = MagicMock()
    provider.delete = AsyncMock(return_value=_batch(TargetMutationOutcome("7", "succeeded")))
    projection = MagicMock()
    projection.invalidate = AsyncMock(side_effect=MutationProjectionError("unavailable"))
    services, _, _, _ = _services(provider=provider, projection=projection)

    result = await services.delete.execute(DeleteCommand("primary", ("7",)))

    assert result.targets("succeeded") == ["7"]
    assert result.reconciliation_needed is True


@pytest.mark.asyncio
async def test_projection_cancellation_does_not_erase_known_provider_success() -> None:
    provider = MagicMock()
    provider.delete = AsyncMock(return_value=_batch(TargetMutationOutcome("7", "succeeded")))
    projection = MagicMock()
    projection.invalidate = AsyncMock(side_effect=asyncio.CancelledError())
    services, _, _, _ = _services(provider=provider, projection=projection)

    result = await services.delete.execute(DeleteCommand("primary", ("7",)))

    assert result.targets("succeeded") == ["7"]
    assert result.reconciliation_needed is True


@pytest.mark.asyncio
async def test_known_failure_does_not_invalidate_projection() -> None:
    provider = MagicMock()
    provider.delete = AsyncMock(return_value=_batch(TargetMutationOutcome("7", "failed", "uidplus-unavailable")))
    services, _, _, projection = _services(provider=provider)

    result = await services.delete.execute(DeleteCommand("primary", ("7",)))

    assert result.targets("failed") == ["7"]
    projection.invalidate.assert_not_awaited()


@pytest.mark.asyncio
async def test_save_unknown_is_returned_once_and_marks_mailbox_stale() -> None:
    provider = MagicMock()
    provider.save_to_mailbox = AsyncMock(
        return_value=AppendMutationOutcome("unknown", "<draft@example.test>", mailbox="Drafts", detail="append")
    )
    services, _, factory, projection = _services(provider=provider)

    result = await services.save_to_mailbox.execute(
        SaveToMailboxCommand(
            account_name="primary",
            recipients=("recipient@example.test",),
            subject="Draft",
            body="body",
        )
    )

    assert result.status == "unknown"
    assert result.reconciliation_needed is True
    provider.save_to_mailbox.assert_awaited_once()
    factory.open.assert_called_once()
    projection.invalidate.assert_awaited_once_with(("Drafts",))


@pytest.mark.asyncio
async def test_archive_reopens_authority_between_discovery_and_move() -> None:
    provider = MagicMock()
    provider.find_archive_mailbox = AsyncMock(return_value="Archive")
    provider.move = AsyncMock(return_value=_batch(TargetMutationOutcome("11", "succeeded")))
    services, _, factory, projection = _services(provider=provider)

    result = await services.archive.execute(ArchiveCommand("primary", ("11",)))

    assert result.archive_mailbox == "Archive"
    assert factory.open.call_count == 2
    provider.move.assert_awaited_once()
    projection.invalidate.assert_awaited_once_with(("INBOX", "Archive"))


@pytest.mark.asyncio
async def test_send_preserves_partial_delivery_and_separate_sent_copy() -> None:
    provider = MagicMock()
    sent_message = object()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (
                TargetMutationOutcome("accepted@example.test", "succeeded"),
                TargetMutationOutcome("rejected@example.test", "failed", "smtp-rejected"),
            ),
            sent_message,
        )
    )
    provider.save_sent_copy = AsyncMock(return_value=SentCopyMutationOutcome("unknown", "Sent", "append"))
    services, _, factory, projection = _services(provider=provider)

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("accepted@example.test", "rejected@example.test"),
            subject="Subject",
            body="body",
        )
    )

    assert result.recipients("succeeded") == ["accepted@example.test"]
    assert result.recipients("failed") == ["rejected@example.test"]
    assert result.sent_copy.status == "unknown"
    assert result.reconciliation_needed is True
    assert factory.open.call_count == 2
    provider.save_sent_copy.assert_awaited_once()
    assert provider.save_sent_copy.await_args.args[0] is sent_message
    projection.invalidate.assert_awaited_once_with(("Sent",))


@pytest.mark.asyncio
async def test_production_send_path_hides_bcc_from_smtp_and_adds_it_only_to_fresh_sent_copy(
    email_settings,
) -> None:
    first_handler = ClassicEmailHandler(email_settings)
    sent_handler = ClassicEmailHandler(email_settings)
    first_provider = ClassicMutationProvider(first_handler)
    sent_provider = ClassicMutationProvider(sent_handler)
    account = _account()

    authority = MagicMock()
    authority.resolve.return_value = account
    factory = MagicMock()
    factory.open.side_effect = [
        MutationProviderAccess(account, first_provider),
        MutationProviderAccess(account, sent_provider),
    ]
    projection = MagicMock()
    projection.invalidate = AsyncMock()
    projections = MagicMock()
    projections.open = AsyncMock(return_value=projection)
    services = MutationServices.compose(authority, factory, projections)

    smtp = AsyncMock()
    smtp.__aenter__.return_value = smtp
    smtp.__aexit__.return_value = False
    smtp.supports_extension = MagicMock(return_value=False)

    async def rcpt(recipient: str, **_kwargs: str) -> None:
        if recipient == "rejected@example.test":
            from aiosmtplib.errors import SMTPRecipientRefused

            raise SMTPRecipientRefused(550, "rejected", recipient)

    smtp.rcpt.side_effect = rcpt

    imap = AsyncMock()
    imap.login.return_value = MagicMock(result="OK", lines=[])
    imap.id.return_value = MagicMock(result="OK")
    imap.list.return_value = ("OK", [])
    imap.select.return_value = ("OK", [])
    imap.append.return_value = ("OK", [])
    imap.protocol = SimpleNamespace(capabilities=("IMAP4rev1",), capability=AsyncMock())
    sent_handler.incoming_client._connect_imap_server = AsyncMock(return_value=imap)

    with patch("mcp_email_server.emails.classic.aiosmtplib.SMTP", return_value=smtp):
        result = await services.send.execute(
            SendCommand(
                account_name="primary",
                recipients=("accepted@example.test", "rejected@example.test"),
                bcc=("secret@example.test",),
                subject="Subject",
                body="body",
            )
        )

    assert result.recipients("succeeded") == ["accepted@example.test", "secret@example.test"]
    assert result.recipients("failed") == ["rejected@example.test"]
    assert result.sent_copy.status == "succeeded"
    smtp.data.assert_awaited_once()
    assert b"Bcc:" not in smtp.data.await_args.args[0]
    imap.append.assert_awaited_once()
    assert b"Bcc: secret@example.test" in imap.append.await_args.args[0]
    assert factory.open.call_count == 2


@pytest.mark.asyncio
async def test_send_delivery_survives_authority_failure_before_sent_copy() -> None:
    provider = MagicMock()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (TargetMutationOutcome("accepted@example.test", "succeeded"),),
            object(),
        )
    )
    services, _, factory, projection = _services(provider=provider)
    factory.open.side_effect = [factory.open.return_value, RuntimeError("configuration changed")]

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("accepted@example.test",),
            subject="Subject",
            body="body",
        )
    )

    assert result.recipients("succeeded") == ["accepted@example.test"]
    assert result.sent_copy.status == "failed"
    projection.invalidate.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_delivery_survives_pre_append_sent_copy_cancellation_as_failed() -> None:
    provider = MagicMock()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (TargetMutationOutcome("accepted@example.test", "succeeded"),),
            object(),
        )
    )
    provider.save_sent_copy = AsyncMock(side_effect=asyncio.CancelledError())
    services, _, _, projection = _services(provider=provider)

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("accepted@example.test",),
            subject="Subject",
            body="body",
        )
    )

    assert result.recipients("succeeded") == ["accepted@example.test"]
    assert result.sent_copy.status == "failed"
    assert result.sent_copy.detail == "sent-copy-unavailable"
    projection.invalidate.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_delivery_survives_untyped_sent_copy_failure_as_unknown() -> None:
    provider = MagicMock()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (TargetMutationOutcome("accepted@example.test", "succeeded"),),
            object(),
        )
    )
    provider.save_sent_copy = AsyncMock(side_effect=RuntimeError("unexpected"))
    services, _, _, projection = _services(provider=provider)

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("accepted@example.test",),
            subject="Subject",
            body="body",
        )
    )

    assert result.recipients("succeeded") == ["accepted@example.test"]
    assert result.sent_copy.status == "unknown"
    projection.invalidate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [("allowed@example.test",), ("*",)])
async def test_direct_application_call_rejects_packed_recipient_values(allowed: tuple[str, ...]) -> None:
    services, _, factory, _ = _services(account=_account(allowed_recipients=allowed))

    with pytest.raises(ValueError, match="exactly one email address"):
        await services.send.execute(
            SendCommand(
                account_name="primary",
                recipients=("allowed@example.test, blocked@example.test",),
                subject="Subject",
                body="body",
            )
        )

    factory.open.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("email_ids", [(), ("0",), ("01",), ("1", "1"), (str(2**32),)])
async def test_invalid_uid_batches_fail_before_provider_access(email_ids: tuple[str, ...]) -> None:
    services, _, factory, _ = _services()

    with pytest.raises(ValueError):
        await services.mark_read.execute(MarkReadCommand("primary", email_ids))

    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_move_rejects_identical_mailboxes_before_provider_access() -> None:
    services, _, factory, _ = _services()

    with pytest.raises(ValueError, match="must differ"):
        await services.move.execute(MoveCommand("primary", ("1",), "INBOX", "INBOX"))

    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_move_rejects_reserved_inbox_case_variant_before_provider_access() -> None:
    services, _, factory, _ = _services()

    with pytest.raises(ValueError, match="must differ"):
        await services.move.execute(MoveCommand("primary", ("1",), "INBOX", "inbox"))

    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_mailbox_control_characters_fail_before_provider_access() -> None:
    services, _, factory, _ = _services()

    with pytest.raises(ValueError, match="control characters"):
        await services.delete.execute(DeleteCommand("primary", ("1",), "INBOX\r\nEXPUNGE"))

    factory.open.assert_not_called()


@pytest.mark.asyncio
async def test_recipient_control_characters_fail_before_provider_access() -> None:
    services, _, factory, _ = _services()

    with pytest.raises(ValueError, match="control characters"):
        await services.send.execute(
            SendCommand(
                account_name="primary",
                recipients=("victim@example.test\r\nBcc: other@example.test",),
                subject="Subject",
                body="body",
            )
        )

    factory.open.assert_not_called()


@pytest.mark.parametrize(
    "command",
    [
        MarkReadCommand("primary\x7f", ("1",)),
        SendCommand("primary", ("to@example.test",), "subject\x00", "body"),
        SendCommand(
            "primary",
            ("to@example.test",),
            "subject",
            "body",
            in_reply_to="message\x1f",
        ),
        SaveToMailboxCommand(
            "primary",
            ("to@example.test",),
            "subject",
            "body",
            attachments=("attachment\x7f.txt",),
        ),
        SaveToMailboxCommand(
            "primary",
            ("to@example.test",),
            "subject",
            "body",
            flags=("flag\x00",),
        ),
    ],
)
def test_mutation_controlled_fields_reject_c0_and_del(
    command: MarkReadCommand | SendCommand | SaveToMailboxCommand,
) -> None:
    with pytest.raises(ValueError, match="control characters"):
        command.validate()


def test_mutation_subject_uses_utf8_byte_limit() -> None:
    SendCommand(
        "primary",
        ("to@example.test",),
        "é" * (APPLICATION_LIMITS.subject_bytes // 2),
        "body",
    ).validate()

    with pytest.raises(ValueError, match="exceeds"):
        SendCommand(
            "primary",
            ("to@example.test",),
            "é" * (APPLICATION_LIMITS.subject_bytes // 2) + "a",
            "body",
        ).validate()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("detail", "valid"),
    [("aaa", True), ("éé", True), ("ééa", False)],
)
async def test_mutation_error_detail_limit_uses_utf8_bytes_at_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    detail: str,
    valid: bool,
) -> None:
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, error_detail_bytes=4),
    )
    provider = MagicMock()
    provider.delete = AsyncMock(return_value=_batch(TargetMutationOutcome("1", "failed", detail)))
    services, _, _, _ = _services(provider=provider)

    if valid:
        assert (await services.delete.execute(DeleteCommand("primary", ("1",)))).outcomes[0].detail == detail
    else:
        with pytest.raises(MutationProviderError, match="limit_exceeded"):
            await services.delete.execute(DeleteCommand("primary", ("1",)))


@pytest.mark.asyncio
@pytest.mark.parametrize(("outcome_count", "valid"), [(1, True), (2, True), (3, False)])
async def test_mutation_warning_item_limit_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    outcome_count: int,
    valid: bool,
) -> None:
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, warning_items=2),
    )
    provider = MagicMock()
    provider.delete = AsyncMock(
        return_value=_batch(*(TargetMutationOutcome(str(uid), "failed") for uid in range(1, outcome_count + 1)))
    )
    services, _, _, _ = _services(provider=provider)

    if valid:
        assert len((await services.delete.execute(DeleteCommand("primary", ("1",)))).outcomes) == outcome_count
    else:
        with pytest.raises(MutationProviderError, match="limit_exceeded"):
            await services.delete.execute(DeleteCommand("primary", ("1",)))


async def _hang_provider(*_args, **_kwargs):
    await asyncio.Event().wait()


@pytest.mark.asyncio
@pytest.mark.parametrize("workflow", ["mark_read", "save", "send"])
async def test_mutation_timeout_is_unknown_and_never_replayed(monkeypatch, workflow: str) -> None:
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, provider_timeout_seconds=0.001),
    )
    provider = MagicMock()
    services, _, _, projection = _services(provider=provider)

    if workflow == "mark_read":
        provider.set_flags = AsyncMock(side_effect=_hang_provider)
        result = await services.mark_read.execute(MarkReadCommand("primary", ("7", "8")))
        assert result.targets("unknown") == ["7", "8"]
        assert result.reconciliation_needed is True
        provider.set_flags.assert_awaited_once()
        projection.invalidate.assert_awaited_once_with(("INBOX",))
    elif workflow == "save":
        provider.save_to_mailbox = AsyncMock(side_effect=_hang_provider)
        result = await services.save_to_mailbox.execute(
            SaveToMailboxCommand(
                account_name="primary",
                recipients=("recipient@example.test",),
                subject="Draft",
                body="body",
            )
        )
        assert result.status == "unknown"
        assert result.detail == "provider-timeout"
        assert result.reconciliation_needed is True
        provider.save_to_mailbox.assert_awaited_once()
    else:
        provider.send = AsyncMock(side_effect=_hang_provider)
        result = await services.send.execute(
            SendCommand(
                account_name="primary",
                recipients=("recipient@example.test",),
                subject="Message",
                body="body",
            )
        )
        assert result.recipients("unknown") == ["recipient@example.test"]
        assert result.sent_copy.status == "skipped"
        assert result.reconciliation_needed is True
        provider.send.assert_awaited_once()


@pytest.mark.asyncio
async def test_send_carries_the_delivered_message_id_through_a_failed_sent_copy() -> None:
    """The identifier belongs to authoritative SMTP delivery, not to the independent Sent copy."""
    provider = MagicMock()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            object(),
            message_id="<delivered@example.test>",
        )
    )
    provider.save_sent_copy = AsyncMock(return_value=SentCopyMutationOutcome("failed", "Sent", "append"))
    services, _, _, _ = _services(provider=provider)

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("recipient@example.test",),
            subject="Message",
            body="body",
        )
    )

    assert result.message_id == "<delivered@example.test>"
    assert result.sent_copy.status == "failed"


@pytest.mark.asyncio
async def test_send_timeout_reports_no_message_id(monkeypatch) -> None:
    """A submission that timed out before any provider evidence has no identifier to report."""
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, provider_timeout_seconds=0.001),
    )
    provider = MagicMock()
    provider.send = AsyncMock(side_effect=_hang_provider)
    services, _, _, _ = _services(provider=provider)

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("recipient@example.test",),
            subject="Message",
            body="body",
        )
    )

    assert result.recipients("unknown") == ["recipient@example.test"]
    assert result.message_id is None


@pytest.mark.asyncio
async def test_send_does_not_report_a_message_id_the_provider_withheld() -> None:
    """An ambiguous DATA phase yields no accepted message, so the workflow must not invent one."""
    provider = MagicMock()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "unknown", "smtp-data-unknown"),),
            None,
        )
    )
    services, _, _, _ = _services(provider=provider)

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("recipient@example.test",),
            subject="Message",
            body="body",
        )
    )

    assert result.reconciliation_needed is True
    assert result.message_id is None


@pytest.mark.asyncio
async def test_sent_copy_timeout_preserves_delivery_and_is_unknown(monkeypatch) -> None:
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, provider_timeout_seconds=0.001),
    )
    provider = MagicMock()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            sent_message=object(),
        )
    )
    provider.save_sent_copy = AsyncMock(side_effect=_hang_provider)
    services, _, _, _ = _services(provider=provider)

    result = await services.send.execute(
        SendCommand(
            account_name="primary",
            recipients=("recipient@example.test",),
            subject="Message",
            body="body",
        )
    )

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "unknown"
    assert result.sent_copy.detail == "provider-timeout"
    assert result.reconciliation_needed is True
    provider.send.assert_awaited_once()
    provider.save_sent_copy.assert_awaited_once()


def _forward_source(**changes: object) -> ForwardSource:
    source = ForwardSource(
        subject="Quarterly report",
        sender="author@example.test",
        body_text="---------- Forwarded message ----------\nFrom: author@example.test\n\noriginal body",
        parts=(),
        uidvalidity=7,
    )
    return replace(source, **changes)


def _part(byte_size: int) -> ForwardSourcePart:
    return ForwardSourcePart(byte_size=byte_size, raw_part=object())


def _forward_command(**changes: object) -> ForwardCommand:
    command = ForwardCommand(
        account_name="primary",
        recipients=("recipient@example.test",),
        subject="",
        body="",
        source_email_id="42",
    )
    return replace(command, **changes)


def _forward_provider(
    *,
    source: ForwardSource | None = None,
    delivery: DeliveryMutationOutcome | None = None,
    sent_copy: SentCopyMutationOutcome | None = None,
) -> MagicMock:
    provider = MagicMock()
    provider.fetch_forward_source = AsyncMock(return_value=source if source is not None else _forward_source())
    provider.forward = AsyncMock(
        return_value=delivery
        if delivery is not None
        else DeliveryMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            object(),
        )
    )
    provider.save_sent_copy = AsyncMock(
        return_value=sent_copy if sent_copy is not None else SentCopyMutationOutcome("succeeded", "Sent")
    )
    provider.mark_forwarded = AsyncMock(return_value="succeeded")
    return provider


@pytest.mark.asyncio
async def test_forward_reopens_authority_before_each_provider_effect() -> None:
    provider = _forward_provider()
    services, _, factory, projection = _services(provider=provider)

    result = await services.forward.execute(_forward_command(body="please review"))

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "succeeded"
    assert result.reconciliation_needed is False
    assert [call.kwargs["purpose"] for call in factory.open.call_args_list] == [
        "incoming",
        "outgoing",
        "sent-copy",
        "incoming",
    ]
    assert [call.args for call in projection.invalidate.await_args_list] == [(("Sent",),), (("INBOX",),)]


@pytest.mark.asyncio
async def test_accepted_forward_marks_its_source_with_send_and_organize() -> None:
    source = _forward_source()
    provider = _forward_provider(source=source)
    services, _, _, projection = _services(account=_account(allowed_mutations=("send", "organize")), provider=provider)

    result = await services.forward.execute(_forward_command(source_mailbox="Archive"))

    assert result.source_mark_status == "succeeded"
    assert result.reconciliation_needed is False
    provider.mark_forwarded.assert_awaited_once()
    command, marked_source, _ = provider.mark_forwarded.await_args.args
    assert (command.source_email_id, command.source_mailbox) == ("42", "Archive")
    assert marked_source is source
    projection.invalidate.assert_awaited_with(("Archive",))


@pytest.mark.asyncio
async def test_send_only_forward_does_not_open_a_provider_for_the_mark() -> None:
    provider = _forward_provider()
    services, _, factory, projection = _services(account=_account(allowed_mutations=("send",)), provider=provider)

    result = await services.forward.execute(_forward_command(source_mailbox="Archive"))

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "succeeded"
    assert result.source_mark_status == "skipped"
    assert result.reconciliation_needed is False
    assert [call.kwargs["purpose"] for call in factory.open.call_args_list] == ["incoming", "outgoing", "sent-copy"]
    provider.mark_forwarded.assert_not_awaited()
    projection.invalidate.assert_awaited_once_with(("Sent",))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("effect", "expected", "reconcile"),
    [
        ({"return_value": "skipped"}, "skipped", False),
        ({"return_value": "failed"}, "failed", False),
        ({"return_value": "unknown"}, "unknown", True),
        ({"side_effect": PermissionError("revoked")}, "skipped", False),
        ({"side_effect": MutationProviderError("provider_failure: connect failed")}, "failed", False),
        ({"side_effect": asyncio.CancelledError()}, "failed", False),
        ({"side_effect": TimeoutError()}, "unknown", True),
        ({"side_effect": RuntimeError("untyped")}, "unknown", True),
    ],
)
async def test_forward_mark_outcome_never_changes_delivery(
    effect: dict[str, object], expected: str, reconcile: bool
) -> None:
    provider = _forward_provider()
    provider.mark_forwarded = AsyncMock(**effect)
    services, _, _, projection = _services(provider=provider)

    result = await services.forward.execute(_forward_command())

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "succeeded"
    assert result.source_mark_status == expected
    assert result.reconciliation_needed is reconcile
    provider.forward.assert_awaited_once()
    provider.mark_forwarded.assert_awaited_once()
    # Only a mark that may have reached the server makes the source projection stale.
    invalidated = [call.args[0] for call in projection.invalidate.await_args_list]
    assert (("INBOX",) in invalidated) is (expected == "unknown")


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True], ids=["deadline", "caller-cancellation"])
@pytest.mark.parametrize(
    ("command", "status"),
    [("select", "failed"), ("uid", "unknown"), ("logout", "succeeded")],
    ids=["select", "store", "logout"],
)
async def test_forward_source_mark_discards_interrupted_imap_connection(
    email_server, cancel: bool, command: str, status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = EmailClient(email_server)
    adapter = ClassicMutationProvider(MagicMock(incoming_client=client, outgoing_client=None))
    provider = _forward_provider(source=replace(_forward_source(), uidvalidity=7))
    provider.mark_forwarded = AsyncMock(side_effect=adapter.mark_forwarded)
    services, _, _, projection = _services(provider=provider)

    imap = AsyncMock()
    transport = MagicMock(spec=asyncio.WriteTransport)
    imap.protocol = SimpleNamespace(capabilities=("IMAP4rev1",), transport=transport)
    imap.login.return_value = ("OK", [])
    imap.select.return_value = ("OK", [b"OK [UIDVALIDITY 7] UIDs valid"])
    imap.uid.return_value = ("OK", [])
    stalled = asyncio.Event()

    async def unanswered(*_: object) -> None:
        stalled.set()
        await asyncio.Future()

    getattr(imap, command).side_effect = unanswered
    if not cancel:
        monkeypatch.setattr(
            mutations_module, "APPLICATION_LIMITS", replace(APPLICATION_LIMITS, provider_timeout_seconds=0.1)
        )
    with patch.object(client, "_connect_imap", AsyncMock(return_value=imap)):
        task = asyncio.create_task(services.forward.execute(_forward_command()))
        await asyncio.wait_for(stalled.wait(), timeout=2)
        if cancel:
            task.cancel()
        result = await asyncio.wait_for(task, timeout=2)

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "succeeded"
    assert result.source_mark_status == status
    assert result.reconciliation_needed is (status == "unknown")
    assert imap.uid.await_count == int(command != "select")
    assert imap.logout.await_count == int(command == "logout")
    transport.abort.assert_called_once_with()
    assert imap.protocol is None
    invalidated = [call.args[0] for call in projection.invalidate.await_args_list]
    assert (("INBOX",) in invalidated) is (status != "failed")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed", "unknown"])
async def test_forward_does_not_mark_without_an_accepted_recipient(status: MutationStatus) -> None:
    provider = _forward_provider(
        delivery=DeliveryMutationOutcome((TargetMutationOutcome("recipient@example.test", status),), None)
    )
    services, _, _, _ = _services(provider=provider)

    result = await services.forward.execute(_forward_command())

    assert result.source_mark_status is None
    provider.mark_forwarded.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"allowed_mutations": ("organize",)},
        {"allowed_mutations": ("send",)},
        {"allowed_senders": ("someone-else@example.test",)},
        {"incoming_fingerprint": "another-endpoint"},
        None,
    ],
    ids=["send-revoked", "organize-revoked", "sender-blocked", "endpoint-changed", "account-removed"],
)
async def test_forward_skips_the_mark_when_authority_changed_after_delivery(
    changes: dict[str, object] | None,
) -> None:
    account = _account()
    provider = _forward_provider()
    services, _, factory, _ = _services(account=account, provider=provider)
    unchanged = MutationProviderAccess(account, provider)
    factory.open.side_effect = [
        unchanged,
        unchanged,
        unchanged,
        ValueError("account not found")
        if changes is None
        else MutationProviderAccess(replace(account, **changes), provider),
    ]

    result = await services.forward.execute(_forward_command())

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "succeeded"
    assert result.source_mark_status == "skipped"
    assert result.reconciliation_needed is False
    provider.mark_forwarded.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_starts_no_mark_after_cancellation() -> None:
    async def cancelled_copy(*_: object) -> SentCopyMutationOutcome:
        task = asyncio.current_task()
        assert task is not None
        task.cancel()
        await asyncio.sleep(0)
        raise AssertionError("cancellation was not delivered")

    provider = _forward_provider()
    provider.save_sent_copy = AsyncMock(side_effect=cancelled_copy)
    services, _, _, _ = _services(provider=provider)

    result = await asyncio.create_task(services.forward.execute(_forward_command()))

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.source_mark_status == "skipped"
    provider.mark_forwarded.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_mark_survives_projection_failure_with_reconciliation() -> None:
    projection = MagicMock()
    projection.invalidate = AsyncMock(side_effect=[None, MutationProjectionError("unavailable")])
    services, _, _, _ = _services(provider=_forward_provider(), projection=projection)

    result = await services.forward.execute(_forward_command())

    assert result.source_mark_status == "succeeded"
    assert result.reconciliation_needed is True


@pytest.mark.asyncio
async def test_forward_derives_subject_and_body_from_provider_source() -> None:
    source = _forward_source()
    provider = _forward_provider(source=source)
    services, _, _, _ = _services(provider=provider)

    await services.forward.execute(_forward_command(body="please review"))

    provider.fetch_forward_source.assert_awaited_once()
    assert provider.fetch_forward_source.await_args.args[0].source_email_id == "42"
    forwarded = provider.forward.await_args.args[0]
    assert forwarded.subject == "Fwd: Quarterly report"
    assert forwarded.body == f"please review\n\n{source.body_text}"
    assert forwarded.source_email_id == "42"
    assert forwarded.source_mailbox == "INBOX"
    # The unmodified provider evidence travels alongside the derived command.
    assert provider.forward.await_args.args[1] is source


@pytest.mark.asyncio
async def test_forward_body_is_the_provider_block_when_no_note_is_supplied() -> None:
    source = _forward_source()
    provider = _forward_provider(source=source)
    services, _, _, _ = _services(provider=provider)

    await services.forward.execute(_forward_command())

    assert provider.forward.await_args.args[0].body == source.body_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("original_subject", "expected"),
    [
        ("Quarterly report", "Fwd: Quarterly report"),
        ("Fwd: Quarterly report", "Fwd: Quarterly report"),
        ("fwd: quarterly report", "fwd: quarterly report"),
        ("FWD: Quarterly report", "FWD: Quarterly report"),
        ("FwD:Quarterly report", "FwD:Quarterly report"),
        ("Re: Quarterly report", "Fwd: Re: Quarterly report"),
        ("", "Fwd: "),
    ],
)
async def test_forward_subject_is_never_double_prefixed(original_subject: str, expected: str) -> None:
    provider = _forward_provider(source=_forward_source(subject=original_subject))
    services, _, _, _ = _services(provider=provider)

    await services.forward.execute(_forward_command())

    assert provider.forward.await_args.args[0].subject == expected


@pytest.mark.asyncio
async def test_forward_source_failure_aborts_before_any_delivery() -> None:
    provider = _forward_provider()
    provider.fetch_forward_source = AsyncMock(side_effect=MutationProviderError("provider_failure: fetch failed"))
    services, _, factory, projection = _services(provider=provider)

    with pytest.raises(MutationProviderError, match="fetch failed"):
        await services.forward.execute(_forward_command())

    provider.forward.assert_not_awaited()
    provider.save_sent_copy.assert_not_awaited()
    assert factory.open.call_count == 1
    projection.invalidate.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_source_not_found_aborts_before_any_delivery() -> None:
    provider = _forward_provider()
    provider.fetch_forward_source = AsyncMock(side_effect=ValueError("Email 42 not found in INBOX"))
    services, _, _, _ = _services(provider=provider)

    with pytest.raises(ValueError, match="not found"):
        await services.forward.execute(_forward_command())

    provider.forward.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_source_timeout_raises_instead_of_producing_an_outcome(monkeypatch) -> None:
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, provider_timeout_seconds=0.001),
    )
    provider = _forward_provider()
    provider.fetch_forward_source = AsyncMock(side_effect=_hang_provider)
    services, _, _, projection = _services(provider=provider)

    with pytest.raises(MutationProviderError, match="forward source retrieval timed out"):
        await services.forward.execute(_forward_command())

    provider.forward.assert_not_awaited()
    provider.save_sent_copy.assert_not_awaited()
    projection.invalidate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("parts", "message"),
    [
        (
            tuple(_part(1) for index in range(APPLICATION_LIMITS.attachments + 1)),
            "at most",
        ),
        ((_part(APPLICATION_LIMITS.attachment_bytes + 1),), "a forwarded part exceeds"),
        (
            (
                _part(APPLICATION_LIMITS.attachment_bytes),
                _part(APPLICATION_LIMITS.attachment_bytes),
                _part(1),
            ),
            "bytes in total",
        ),
        ((_part(-1),), "non-negative integer"),
    ],
)
async def test_forward_rejects_out_of_bound_parts_before_any_delivery(
    parts: tuple[ForwardSourcePart, ...],
    message: str,
) -> None:
    provider = _forward_provider(source=_forward_source(parts=parts))
    services, _, factory, _ = _services(provider=provider)

    with pytest.raises(ValueError, match=message):
        await services.forward.execute(_forward_command())

    provider.forward.assert_not_awaited()
    assert factory.open.call_count == 1


@pytest.mark.asyncio
async def test_forward_accepts_parts_at_the_aggregate_boundary() -> None:
    parts = (
        _part(APPLICATION_LIMITS.attachment_bytes),
        _part(APPLICATION_LIMITS.total_attachment_bytes - APPLICATION_LIMITS.attachment_bytes),
    )
    provider = _forward_provider(source=_forward_source(parts=parts))
    services, _, _, _ = _services(provider=provider)

    result = await services.forward.execute(_forward_command())

    assert result.recipients("succeeded") == ["recipient@example.test"]
    provider.forward.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source_changes", "message"),
    [
        ({"subject": "Quarterly\r\nBcc: other@example.test"}, "control characters"),
        ({"subject": "é" * (APPLICATION_LIMITS.subject_bytes // 2)}, "exceeds"),
        ({"body_text": "a" * (APPLICATION_LIMITS.body_bytes + 1)}, "body exceeds"),
    ],
)
async def test_forward_rejects_out_of_bound_derived_content_before_any_delivery(
    source_changes: dict[str, object],
    message: str,
) -> None:
    provider = _forward_provider(source=_forward_source(**source_changes))
    services, _, _, _ = _services(provider=provider)

    with pytest.raises(ValueError, match=message):
        await services.forward.execute(_forward_command())

    provider.forward.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_note_pushing_body_over_the_limit_fails_before_any_delivery() -> None:
    # The source alone is within the ceiling; only the derived note + block exceeds it.
    provider = _forward_provider(source=_forward_source(body_text="a" * APPLICATION_LIMITS.body_bytes))
    services, _, _, _ = _services(provider=provider)

    with pytest.raises(ValueError, match="body exceeds"):
        await services.forward.execute(_forward_command(body="note"))

    provider.forward.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_rejects_invalid_source_uid_before_provider_access() -> None:
    provider = _forward_provider()
    services, _, factory, _ = _services(provider=provider)

    with pytest.raises(ValueError, match="canonical positive decimal IMAP UID"):
        await services.forward.execute(_forward_command(source_email_id="0"))

    factory.open.assert_not_called()
    provider.fetch_forward_source.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_rejects_source_mailbox_control_characters_before_provider_access() -> None:
    provider = _forward_provider()
    services, _, factory, _ = _services(provider=provider)

    with pytest.raises(ValueError, match="control characters"):
        await services.forward.execute(_forward_command(source_mailbox="INBOX\r\nEXPUNGE"))

    factory.open.assert_not_called()
    provider.fetch_forward_source.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_recipient_policy_denial_fails_before_provider_access() -> None:
    provider = _forward_provider()
    services, _, factory, _ = _services(
        account=_account(allowed_recipients=("allowed@example.test",)),
        provider=provider,
    )

    with pytest.raises(RecipientPolicyDeniedError):
        await services.forward.execute(_forward_command(recipients=("blocked@example.test",)))

    factory.open.assert_not_called()
    provider.fetch_forward_source.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_recipient_policy_denial_after_open_fails_before_retrieval() -> None:
    provider = _forward_provider()
    services, _, factory, _ = _services(
        account=_account(allowed_recipients=("blocked@example.test",)), provider=provider
    )
    factory.open.return_value = MutationProviderAccess(
        _account(allowed_recipients=("allowed@example.test",)),
        provider,
    )

    with pytest.raises(RecipientPolicyDeniedError):
        await services.forward.execute(_forward_command(recipients=("blocked@example.test",)))

    assert factory.open.call_count == 1
    provider.fetch_forward_source.assert_not_awaited()
    provider.forward.assert_not_awaited()


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"subject": "URGENT: contract"}, "forward subject is derived"),
        ({"html": True}, "composed as plain text"),
        ({"attachments": ("extra.pdf",)}, "does not accept caller attachments"),
    ],
)
def test_forward_command_rejects_unsupported_compose_input(changes: dict[str, object], message: str) -> None:
    """Locked fields fail loudly instead of being silently overwritten or mishandled."""
    with pytest.raises(ValueError, match=message):
        _forward_command(**changes).validate()


@pytest.mark.asyncio
async def test_send_incapable_account_is_rejected_before_the_outgoing_open() -> None:
    provider = MagicMock()
    provider.send = AsyncMock()
    services, _, factory, _ = _services(account=_account(can_send=False), provider=provider)

    with pytest.raises(MutationProviderError, match="SMTP is not configured"):
        await services.send.execute(SendCommand("primary", ("a@example.test",), "s", "b"))

    factory.open.assert_not_called()
    provider.send.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_send_capability_loss_on_the_outgoing_open_fails_before_delivery() -> None:
    provider = _forward_provider()
    services, _, factory, _ = _services(provider=provider)
    factory.open.side_effect = [
        factory.open.return_value,
        MutationProviderAccess(_account(can_send=False), provider),
    ]

    with pytest.raises(MutationProviderError, match="SMTP is not configured"):
        await services.forward.execute(_forward_command())

    provider.fetch_forward_source.assert_awaited_once()
    provider.forward.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_read_snapshot_sender_denial_aborts_before_outgoing_open() -> None:
    provider = _forward_provider(source=_forward_source(sender="author@example.test"))
    services, _, factory, _ = _services(provider=provider)
    factory.open.return_value = MutationProviderAccess(
        _account(allowed_senders=("other@example.test",)),
        provider,
    )

    with pytest.raises(ValueError, match=r"^Failed to fetch email with UID 42$"):
        await services.forward.execute(_forward_command())

    provider.fetch_forward_source.assert_awaited_once()
    provider.forward.assert_not_awaited()
    provider.save_sent_copy.assert_not_awaited()
    assert factory.open.call_count == 1


@pytest.mark.asyncio
async def test_forward_sender_denial_precedes_concurrent_capability_and_recipient_denials() -> None:
    provider = _forward_provider(source=_forward_source(sender="author@example.test"))
    services, _, factory, _ = _services(provider=provider)
    factory.open.side_effect = [
        MutationProviderAccess(_account(allowed_senders=("*@example.test",)), provider),
        MutationProviderAccess(
            _account(
                allowed_senders=("other@example.test",),
                allowed_recipients=("other@example.test",),
                can_send=False,
            ),
            provider,
        ),
    ]

    with pytest.raises(ValueError, match=r"^Failed to fetch email with UID 42$"):
        await services.forward.execute(_forward_command())

    provider.fetch_forward_source.assert_awaited_once()
    provider.forward.assert_not_awaited()
    provider.save_sent_copy.assert_not_awaited()
    assert factory.open.call_count == 2


@pytest.mark.asyncio
async def test_forward_send_incapable_account_performs_no_provider_access() -> None:
    # An IMAP-only account must be refused before the source message is logged
    # into, downloaded, or parsed — not after a full source read.
    provider = _forward_provider()
    services, _, factory, _ = _services(account=_account(can_send=False), provider=provider)

    with pytest.raises(MutationProviderError, match="SMTP is not configured"):
        await services.forward.execute(_forward_command())

    factory.open.assert_not_called()
    provider.fetch_forward_source.assert_not_awaited()
    provider.forward.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_send_capability_loss_after_open_fails_before_retrieval() -> None:
    provider = _forward_provider()
    services, _, factory, _ = _services(provider=provider)
    factory.open.return_value = MutationProviderAccess(_account(can_send=False), provider)

    with pytest.raises(MutationProviderError, match="SMTP is not configured"):
        await services.forward.execute(_forward_command())

    assert factory.open.call_count == 1
    provider.fetch_forward_source.assert_not_awaited()
    provider.forward.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [(), ("allowed@example.test",)])
async def test_forward_recipient_policy_denial_before_delivery_fails_after_retrieval(
    allowed: tuple[str, ...],
) -> None:
    provider = _forward_provider()
    services, _, factory, _ = _services(
        account=_account(allowed_recipients=("blocked@example.test",)), provider=provider
    )
    factory.open.side_effect = [
        factory.open.return_value,
        MutationProviderAccess(_account(allowed_recipients=allowed), provider),
    ]

    with pytest.raises(RecipientPolicyDeniedError):
        await services.forward.execute(_forward_command(recipients=("blocked@example.test",)))

    provider.fetch_forward_source.assert_awaited_once()
    provider.forward.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_delivery_timeout_is_unknown_and_never_replayed(monkeypatch) -> None:
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, provider_timeout_seconds=0.001),
    )
    provider = _forward_provider()
    provider.forward = AsyncMock(side_effect=_hang_provider)
    services, _, _, projection = _services(provider=provider)

    result = await services.forward.execute(
        _forward_command(recipients=("recipient@example.test",), cc=("copied@example.test",))
    )

    assert result.recipients("unknown") == ["recipient@example.test", "copied@example.test"]
    assert result.sent_copy.status == "skipped"
    assert result.reconciliation_needed is True
    provider.forward.assert_awaited_once()
    provider.save_sent_copy.assert_not_awaited()
    projection.invalidate.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_preserves_partial_delivery_and_skips_sent_copy_without_evidence() -> None:
    provider = _forward_provider(
        delivery=DeliveryMutationOutcome(
            (
                TargetMutationOutcome("accepted@example.test", "succeeded"),
                TargetMutationOutcome("rejected@example.test", "failed", "smtp-recipient-rejected"),
            ),
            None,
        )
    )
    services, _, factory, _ = _services(provider=provider)

    result = await services.forward.execute(
        _forward_command(recipients=("accepted@example.test", "rejected@example.test"))
    )

    assert result.recipients("succeeded") == ["accepted@example.test"]
    assert result.recipients("failed") == ["rejected@example.test"]
    assert result.sent_copy.status == "skipped"
    # One accepted recipient is enough to call the source forwarded.
    assert result.source_mark_status == "succeeded"
    assert result.reconciliation_needed is False
    provider.save_sent_copy.assert_not_awaited()
    assert [call.kwargs["purpose"] for call in factory.open.call_args_list] == ["incoming", "outgoing", "incoming"]


@pytest.mark.asyncio
async def test_forward_carries_the_delivered_message_id() -> None:
    provider = _forward_provider(
        delivery=DeliveryMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            object(),
            message_id="<forwarded@example.test>",
        )
    )
    services, _, _, _ = _services(provider=provider)

    result = await services.forward.execute(_forward_command())

    assert result.message_id == "<forwarded@example.test>"


@pytest.mark.asyncio
async def test_forward_sent_copy_failure_does_not_downgrade_delivery() -> None:
    provider = _forward_provider()
    provider.save_sent_copy = AsyncMock(side_effect=MutationProviderError("provider_failure: append failed"))
    services, _, _, projection = _services(provider=provider)

    result = await services.forward.execute(_forward_command())

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "failed"
    assert result.sent_copy.detail == "sent-copy-unavailable"
    assert result.source_mark_status == "succeeded"
    assert result.reconciliation_needed is False
    projection.invalidate.assert_awaited_once_with(("INBOX",))


@pytest.mark.asyncio
async def test_forward_sent_copy_timeout_preserves_delivery_and_is_unknown(monkeypatch) -> None:
    monkeypatch.setattr(
        mutations_module,
        "APPLICATION_LIMITS",
        replace(APPLICATION_LIMITS, provider_timeout_seconds=0.001),
    )
    provider = _forward_provider()
    provider.save_sent_copy = AsyncMock(side_effect=_hang_provider)
    services, _, _, _ = _services(provider=provider)

    result = await services.forward.execute(_forward_command())

    assert result.recipients("succeeded") == ["recipient@example.test"]
    assert result.sent_copy.status == "unknown"
    assert result.sent_copy.detail == "provider-timeout"
    assert result.reconciliation_needed is True


@pytest.mark.asyncio
async def test_forward_sends_bcc_only_to_the_sent_copy() -> None:
    provider = _forward_provider()
    services, _, _, _ = _services(provider=provider)

    await services.forward.execute(_forward_command(bcc=("secret@example.test",)))

    provider.save_sent_copy.assert_awaited_once()
    assert provider.save_sent_copy.await_args.args[1].bcc == ("secret@example.test",)


@pytest.mark.asyncio
async def test_forward_threads_include_attachments_to_the_provider() -> None:
    provider = _forward_provider(source=_forward_source(parts=(_part(1024),)))
    services, _, _, _ = _services(provider=provider)

    await services.forward.execute(_forward_command(include_attachments=False))

    assert provider.fetch_forward_source.await_args.args[0].include_attachments is False
    assert provider.forward.await_args.args[0].include_attachments is False


_UNC_ATTACHMENT = r"\\attacker.example.test\share\payload.bin"


def _record_attachment_loads(monkeypatch: pytest.MonkeyPatch, *paths: str) -> list[str]:
    watched = set(paths)
    touched: list[str] = []
    load = mutations_module.load_local_attachments

    def recording_load(names, *args, **kwargs):
        touched.extend(path for path in names if path in watched)
        return load(names, *args, **kwargs)

    monkeypatch.setattr(mutations_module, "load_local_attachments", recording_load)
    return touched


def _attachment_file(tmp_path: Path, size: int = 4) -> str:
    attachment = tmp_path / "attachment.bin"
    attachment.write_bytes(b"x" * size)
    return str(attachment)


def _send_provider() -> MagicMock:
    provider = MagicMock()
    provider.send = AsyncMock(
        return_value=DeliveryMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            object(),
        )
    )
    provider.save_sent_copy = AsyncMock(return_value=SentCopyMutationOutcome("succeeded", "Sent"))
    provider.save_to_mailbox = AsyncMock(
        return_value=AppendMutationOutcome("succeeded", "<draft@example.test>", mailbox="Drafts")
    )
    return provider


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["resolve", "open"])
async def test_send_incapable_account_never_touches_attachment_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stage: str
) -> None:
    local = _attachment_file(tmp_path)
    touched = _record_attachment_loads(monkeypatch, local, _UNC_ATTACHMENT)
    provider = _send_provider()
    services, _, factory, _ = _services(
        account=_account(can_send=stage != "resolve"),
        provider=provider,
    )
    factory.open.return_value = MutationProviderAccess(_account(can_send=False), provider)

    with pytest.raises(MutationProviderError, match="SMTP is not configured"):
        await services.send.execute(
            SendCommand(
                "primary",
                ("recipient@example.test",),
                "Subject",
                "body",
                attachments=(local, _UNC_ATTACHMENT),
            )
        )

    assert touched == []
    assert factory.open.call_count == (0 if stage == "resolve" else 1)
    provider.send.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["resolve", "open"])
@pytest.mark.parametrize("workflow", ["send", "save"])
async def test_recipient_policy_denial_never_touches_attachment_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stage: str, workflow: str
) -> None:
    local = _attachment_file(tmp_path)
    touched = _record_attachment_loads(monkeypatch, local, _UNC_ATTACHMENT)
    provider = _send_provider()
    allowed = ("other@example.test",) if stage == "resolve" else ("recipient@example.test",)
    services, _, factory, _ = _services(account=_account(allowed_recipients=allowed), provider=provider)
    factory.open.return_value = MutationProviderAccess(_account(allowed_recipients=("other@example.test",)), provider)
    fields = {
        "account_name": "primary",
        "recipients": ("recipient@example.test",),
        "subject": "Subject",
        "body": "body",
        "attachments": (local, _UNC_ATTACHMENT),
    }
    operation = (
        services.send.execute(SendCommand(**fields))
        if workflow == "send"
        else services.save_to_mailbox.execute(SaveToMailboxCommand(**fields))
    )

    with pytest.raises(RecipientPolicyDeniedError):
        await operation

    assert touched == []
    assert factory.open.call_count == (0 if stage == "resolve" else 1)
    provider.send.assert_not_awaited()
    provider.save_to_mailbox.assert_not_awaited()


@pytest.mark.asyncio
async def test_forward_caller_attachments_are_rejected_without_touching_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    local = _attachment_file(tmp_path)
    touched = _record_attachment_loads(monkeypatch, local, _UNC_ATTACHMENT)
    provider = _forward_provider()
    services, _, factory, _ = _services(provider=provider)

    with pytest.raises(ValueError, match="does not accept caller attachments"):
        await services.forward.execute(_forward_command(attachments=(local, _UNC_ATTACHMENT)))

    assert touched == []
    factory.open.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("workflow", ["send", "save"])
async def test_authorized_attachment_is_size_checked_before_the_provider_effect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, workflow: str
) -> None:
    local = _attachment_file(tmp_path)
    touched = _record_attachment_loads(monkeypatch, local)
    provider = _send_provider()
    services, _, _, _ = _services(provider=provider)
    fields = {
        "account_name": "primary",
        "recipients": ("recipient@example.test",),
        "subject": "Subject",
        "body": "body",
        "attachments": (local,),
    }
    if workflow == "send":
        await services.send.execute(SendCommand(**fields))
        provider.send.assert_awaited_once()
    else:
        await services.save_to_mailbox.execute(SaveToMailboxCommand(**fields))
        provider.save_to_mailbox.assert_awaited_once()

    assert local in touched


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("limits", "message"),
    [
        ({"attachment_bytes": 3}, "an attachment exceeds 3 bytes"),
        ({"total_attachment_bytes": 7}, "attachments exceed 7 bytes in total"),
    ],
)
@pytest.mark.parametrize("workflow", ["send", "save"])
async def test_authorized_oversized_attachments_fail_before_the_provider_effect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, limits: dict[str, int], message: str, workflow: str
) -> None:
    first = tmp_path / "first.bin"
    second = tmp_path / "second.bin"
    first.write_bytes(b"1234")
    second.write_bytes(b"5678")
    monkeypatch.setattr(mutations_module, "APPLICATION_LIMITS", replace(APPLICATION_LIMITS, **limits))
    provider = _send_provider()
    services, _, _, _ = _services(provider=provider)
    fields = {
        "account_name": "primary",
        "recipients": ("recipient@example.test",),
        "subject": "Subject",
        "body": "body",
        "attachments": (str(first), str(second)),
    }
    operation = (
        services.send.execute(SendCommand(**fields))
        if workflow == "send"
        else services.save_to_mailbox.execute(SaveToMailboxCommand(**fields))
    )

    with pytest.raises(ValueError, match=message):
        await operation

    provider.send.assert_not_awaited()
    provider.save_to_mailbox.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("workflow", ["send", "append", "sent-copy"])
async def test_source_policy_rechecked_before_independent_effects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, workflow: str
) -> None:
    local = _attachment_file(tmp_path)
    allowed = AttachmentSourcePolicy("restricted", (str(tmp_path),))
    narrowed = AttachmentSourcePolicy("disabled") if workflow == "send" else replace(allowed, account_directories=())
    account = _account(attachment_source_policy=allowed)
    current = account
    handler = MagicMock(save_to_sent=True)
    handler.incoming_client.append_to_mailbox_with_outcome = AsyncMock()
    handler.incoming_client.append_to_sent_with_outcome = AsyncMock()
    provider = ClassicMutationProvider(handler, fresh_authority=lambda: current)
    services, _, factory, _ = _services(account=account)
    factory.open.side_effect = lambda *_args, **_kwargs: MutationProviderAccess(current, provider)
    read = mutations_module.load_local_attachments

    def read_then_narrow(*args, **kwargs):
        nonlocal current
        loaded = read(*args, **kwargs)
        assert loaded[0].content == b"xxxx"
        if workflow != "sent-copy":
            current = replace(account, attachment_source_policy=narrowed)
        return loaded

    async def submit_then_narrow(*_args, **_kwargs):
        nonlocal current
        current = replace(account, attachment_source_policy=narrowed)
        return DeliveryMutationOutcome(
            (TargetMutationOutcome("recipient@example.test", "succeeded"),),
            MIMEText("synthetic message"),
            "<delivered@example.test>",
        )

    monkeypatch.setattr(mutations_module, "load_local_attachments", read_then_narrow)
    submit = handler.outgoing_client.send_email_with_outcome = AsyncMock(side_effect=submit_then_narrow)
    fields = {
        "account_name": "primary",
        "recipients": ("recipient@example.test",),
        "subject": "Subject",
        "body": "body",
        "attachments": (local,),
    }
    if workflow == "sent-copy":
        outcome = await services.send.execute(SendCommand(**fields))
        assert outcome.delivery == (TargetMutationOutcome("recipient@example.test", "succeeded"),)
        assert outcome.message_id == "<delivered@example.test>"
        assert outcome.sent_copy == SentCopyMutationOutcome("failed", detail="mutation-policy")
        assert not outcome.reconciliation_needed
        submit.assert_awaited_once()
    else:
        with pytest.raises(PermissionError, match="source policy changed"):
            if workflow == "send":
                await services.send.execute(SendCommand(**fields))
            else:
                await services.save_to_mailbox.execute(SaveToMailboxCommand(**fields))
        submit.assert_not_awaited()
    handler.incoming_client.append_to_mailbox_with_outcome.assert_not_awaited()
    handler.incoming_client.append_to_sent_with_outcome.assert_not_awaited()


@pytest.mark.asyncio
async def test_move_partial_progress_invalidates_both_mailboxes() -> None:
    provider = MagicMock()
    provider.move = AsyncMock(
        return_value=_batch(
            TargetMutationOutcome("7", "succeeded"),
            TargetMutationOutcome("8", "unknown", "copy-unknown"),
            TargetMutationOutcome("9", "failed", "not-attempted"),
        )
    )
    services, _, _, projection = _services(provider=provider)
    result = await services.move.execute(MoveCommand("primary", ("7", "8", "9"), "INBOX", "Archive"))
    assert [outcome.status for outcome in result.batch.outcomes] == ["succeeded", "unknown", "failed"]
    assert result.batch.reconciliation_needed
    projection.invalidate.assert_awaited_once_with(("INBOX", "Archive"))
