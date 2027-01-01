from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

import pytest
from pydantic import SecretStr, ValidationError

from mcp_email_server.adapters.metadata import ClassicMetadataProvider, SQLiteMetadataProjection
from mcp_email_server.application.metadata import (
    ListEmailMetadataQuery,
    MailboxMetadataSnapshot,
    MailboxState,
    MetadataAccountSnapshot,
    MetadataProviderAccess,
    MetadataProviderError,
    MetadataProviderObservationError,
    MetadataQueryService,
    MetadataQueryTooBroadError,
    _configured_header_search,
)
from mcp_email_server.config import EmailServer, EmailSettings, ImapSearchMode, imap_search_mode
from mcp_email_server.emails.classic import ClassicEmailHandler, ImapSearchRejectedError
from mcp_email_server.emails.models import MailboxInfo
from mcp_email_server.imap_keywords import ImapKeywordRegistry
from mcp_email_server.metadata_index import MetadataIndex

NOW = datetime(2026, 7, 22, tzinfo=UTC)
HOST = "imap.qiye.aliyun.com"
SEARCH_MODE_ENV = "MCP_EMAIL_SERVER_IMAP_SEARCH_MODE"
QUERY = ListEmailMetadataQuery(account_name="work", subject="Invoice")


def _settings(host: str = HOST, mode: ImapSearchMode | None = None) -> EmailSettings:
    return EmailSettings(
        account_name="work",
        full_name="Work",
        email_address="user@example.test",
        incoming=EmailServer(user_name="user@example.test", password=SecretStr("secret"), host=host, port=993),
        imap_search_mode=mode,
    )


def _account(settings: EmailSettings) -> MetadataAccountSnapshot:
    return MetadataAccountSnapshot(
        account_name=settings.account_name,
        mode="legacy",
        allowed_senders=(),
        tag_registry=ImapKeywordRegistry(),
        imap_host=settings.incoming.host,
        imap_search_mode=settings.imap_search_mode,
    )


def _select(count: int, uidnext: int) -> tuple[str, list[bytes]]:
    return "OK", [f"{count} EXISTS".encode(), b"OK [UIDVALIDITY 2]", f"OK [UIDNEXT {uidnext}]".encode()]


def _uids(*uids: int) -> tuple[str, list[bytes]]:
    return "OK", [" ".join(str(uid) for uid in uids).encode()]


def _row(uid: str) -> dict[str, object]:
    return {
        "email_id": uid,
        "message_id": f"<{uid}@example.test>",
        "subject": f"Invoice {uid}",
        "from": "sender@example.test",
        "to": ["user@example.test"],
        "to_addresses": ["user@example.test"],
        "date": NOW,
        "attachments": [],
        "_internal_date": NOW,
        "_flags": [],
    }


@pytest.fixture
def imap_handler(monkeypatch: pytest.MonkeyPatch) -> tuple[AsyncMock, ClassicEmailHandler]:
    monkeypatch.delenv(SEARCH_MODE_ENV, raising=False)
    handler = ClassicEmailHandler(_settings())
    imap = AsyncMock()
    imap.protocol = None
    imap.login.return_value = Mock(result="OK", lines=[])
    imap.list.return_value = ("OK", [])
    imap.select.return_value = _select(31, 206)
    imap.status.return_value = ("OK", [b"INBOX (MESSAGES 205 UIDVALIDITY 2 UIDNEXT 206)"])
    imap.uid_search.return_value = _uids(*range(175, 206))
    client = handler.incoming_client
    monkeypatch.setattr(client, "_connect_imap", AsyncMock(return_value=imap))
    monkeypatch.setattr(
        client, "_batch_fetch_dates", AsyncMock(side_effect=lambda _imap, uids: dict.fromkeys(uids, NOW))
    )
    monkeypatch.setattr(
        client, "_batch_fetch_headers", AsyncMock(side_effect=lambda _imap, uids, **_: {uid: _row(uid) for uid in uids})
    )
    return imap, handler


def _service(handler: ClassicEmailHandler, projection: SQLiteMetadataProjection) -> MetadataQueryService:
    account = _account(handler.email_settings)
    provider = ClassicMetadataProvider(handler)
    accounts = Mock()
    accounts.resolve.return_value = account
    providers = Mock()
    providers.open.return_value = MetadataProviderAccess(account=account, provider=provider)
    projections = Mock()
    projections.open = AsyncMock(return_value=projection)
    return MetadataQueryService(accounts, providers, projections)


def _projection(handler: ClassicEmailHandler, path: Path) -> SQLiteMetadataProjection:
    index = MetadataIndex(path, "legacy")
    return SQLiteMetadataProjection(index, index.resolve_operational_account(handler.email_settings))


@pytest.mark.parametrize(("count", "uidnext"), [(31, 206), (0, 1)])
async def test_complete_select_supplies_mailbox_state_without_status(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], count: int, uidnext: int
) -> None:
    imap, handler = imap_handler
    imap.select.return_value = _select(count, uidnext)
    assert await handler.incoming_client.get_mailbox_state() == MailboxState(2, uidnext, count)
    imap.select.assert_awaited_once_with('"INBOX"')
    imap.status.assert_not_awaited()


async def test_failed_select_never_falls_back_to_status(imap_handler: tuple[AsyncMock, ClassicEmailHandler]) -> None:
    imap, handler = imap_handler
    imap.select.return_value = ("NO", [b"mailbox unavailable"])
    with pytest.raises(RuntimeError, match="SELECT mailbox INBOX failed"):
        await handler.incoming_client.get_mailbox_state()
    imap.status.assert_not_awaited()


@pytest.mark.parametrize(
    ("selected_fields", "status_fields", "state"),
    [
        ([b"31 EXISTS", b"OK [UIDVALIDITY 2]"], b"MESSAGES 205 UIDNEXT 206", MailboxState(2, 206, 31)),
        ([b"31 EXISTS", b"OK [UIDNEXT 206]"], b"UIDVALIDITY 2", MailboxState(2, 206, 31)),
        ([b"0 EXISTS", b"OK [UIDNEXT 1]"], b"MESSAGES invalid UIDVALIDITY 2", MailboxState(2, 1, 0)),
        ([b"OK [UIDVALIDITY 2]", b"OK [UIDNEXT 206]"], b"MESSAGES 31", MailboxState(2, 206, 31)),
    ],
)
async def test_status_fills_only_missing_select_fields(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler],
    selected_fields: list[bytes],
    status_fields: bytes,
    state: MailboxState,
) -> None:
    imap, handler = imap_handler
    imap.select.return_value = ("OK", selected_fields)
    imap.status.return_value = ("OK", [b"INBOX (" + status_fields + b")"])
    assert await handler.incoming_client.get_mailbox_state() == state
    imap.status.assert_awaited_once_with('"INBOX"', "(UIDVALIDITY UIDNEXT MESSAGES)")
    assert [call[0] for call in imap.mock_calls if call[0] in {"select", "status"}] == ["select", "status"]


@pytest.mark.parametrize("status_count", [b"", b" MESSAGES -1"])
async def test_qualification_fails_without_a_valid_message_count(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], status_count: bytes
) -> None:
    imap, handler = imap_handler
    imap.select.return_value = ("OK", [b"OK [UIDVALIDITY 2]", b"OK [UIDNEXT 206]"])
    imap.status.return_value = ("OK", [b"INBOX (UIDNEXT 206" + status_count + b")"])
    with pytest.raises(RuntimeError, match="required bounded state"):
        await handler.incoming_client.get_mailbox_state()


@pytest.mark.parametrize(
    ("selected_field", "conflict"), [(b"OK [UIDVALIDITY 3]", "UIDVALIDITY"), (b"OK [UIDNEXT 207]", "UIDNEXT")]
)
async def test_fallback_does_not_combine_conflicting_uid_fields(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], selected_field: bytes, conflict: str
) -> None:
    imap, handler = imap_handler
    imap.select.return_value = ("OK", [b"31 EXISTS", selected_field])
    with pytest.raises(MetadataProviderObservationError, match=rf"{conflict} changed between SELECT and STATUS"):
        await handler.incoming_client.get_mailbox_state()
    imap.status.assert_awaited_once()


async def test_skewed_status_local_search_qualifies_and_reuses_complete_sqlite_projection(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    imap, handler = imap_handler
    path = tmp_path / "private" / "metadata.sqlite3"
    projection = _projection(handler, path)
    first = await _service(handler, projection).execute(QUERY)
    assert first.total == 31
    assert [email.email_id for email in first.emails] == [str(uid) for uid in range(205, 195, -1)]
    imap.uid_search.assert_awaited_once_with("ALL", charset=None)
    assert imap.select.await_count == 3  # Qualification plus both snapshot observations.
    imap.status.assert_not_awaited()

    reopened = _projection(handler, path)
    write = AsyncMock(wraps=reopened.write_snapshot)
    flags = AsyncMock(side_effect=lambda _mailbox, ids: {uid: ["fresh-flag"] for uid in ids})
    monkeypatch.setattr(reopened, "write_snapshot", write)
    monkeypatch.setattr(ClassicMetadataProvider, "flags_for", flags)
    imap.reset_mock()
    second = await _service(handler, reopened).execute(QUERY)
    assert second.total == first.total
    ids = tuple(email.email_id for email in second.emails)
    assert ids == tuple(email.email_id for email in first.emails)
    assert all(email.provider_keywords == ["fresh-flag"] for email in second.emails)
    flags.assert_awaited_once_with("INBOX", ids)
    imap.select.assert_awaited_once_with('"INBOX"')
    imap.status.assert_not_awaited()
    imap.uid_search.assert_not_awaited()
    write.assert_not_awaited()


async def test_select_keywords_cannot_mask_uidnext_change_in_sqlite_projection(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], tmp_path: Path
) -> None:
    imap, handler = imap_handler
    misleading_flags = b"OK [PERMANENTFLAGS (UIDNEXT 5 UIDVALIDITY 7)]"
    imap.select.return_value = ("OK", [misleading_flags, *_select(1, 3)[1]])
    imap.uid_search.return_value = _uids(2)
    service = _service(handler, _projection(handler, tmp_path / "private" / "metadata.sqlite3"))
    first = await service.execute(QUERY)
    assert [email.email_id for email in first.emails] == ["2"]

    # A replacement leaves the count and epoch unchanged; only UIDNEXT advances.
    imap.select.return_value = ("OK", [misleading_flags, *_select(1, 4)[1]])
    imap.uid_search.side_effect = [_uids(3), _uids(3)]
    imap.uid.return_value = ("OK", [b"1 FETCH (UID 3 FLAGS ())"])
    second = await service.execute(QUERY)
    assert second.total == 1
    assert [email.email_id for email in second.emails] == ["3"]
    imap.status.assert_not_awaited()


async def test_first_expunge_invalidates_previously_gapless_projection(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    imap, handler = imap_handler
    imap.select.return_value = _select(31, 32)
    imap.status.return_value = ("OK", [b"INBOX (MESSAGES 31 UIDVALIDITY 2 UIDNEXT 32)"])
    imap.uid_search.return_value = _uids(*range(1, 32))
    flags = AsyncMock(side_effect=lambda _mailbox, ids: {uid: [] for uid in ids})
    monkeypatch.setattr(ClassicMetadataProvider, "flags_for", flags)
    service = _service(handler, _projection(handler, tmp_path / "private" / "metadata.sqlite3"))
    first = await service.execute(QUERY)
    assert first.total == 31
    assert first.emails[0].email_id == "31"

    # Expunging UID 31 changes EXISTS only; status still echoes the high UID.
    imap.select.return_value = _select(30, 32)
    imap.uid_search.reset_mock()
    imap.uid_search.side_effect = [_uids(30), _uids(*range(1, 31))]
    second = await service.execute(QUERY)
    assert second.total == 30
    assert second.emails[0].email_id == "30"
    assert imap.uid_search.await_args_list == [call("UID", "32:*", charset=None), call("ALL", charset=None)]
    imap.status.assert_not_awaited()


async def test_first_expunge_during_snapshot_marks_it_incomplete(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler],
) -> None:
    imap, handler = imap_handler
    imap.select.side_effect = [_select(31, 32), _select(30, 32)]
    imap.status.return_value = ("OK", [b"INBOX (MESSAGES 31 UIDVALIDITY 2 UIDNEXT 32)"])
    imap.uid_search.return_value = _uids(*range(1, 32))

    snapshot = await handler.incoming_client.get_mailbox_metadata_snapshot()
    assert not snapshot.complete
    assert snapshot.state == MailboxState(2, 32, 30)
    assert len(snapshot.emails) == 31
    assert imap.select.await_count == 2
    imap.status.assert_not_awaited()


@pytest.mark.parametrize(("maximum_new_messages", "returned_rows"), [(2, 2), (1, 0)])
async def test_first_expunge_during_delta_updates_final_count_and_prevents_resume(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], maximum_new_messages: int, returned_rows: int
) -> None:
    imap, handler = imap_handler
    imap.select.side_effect = [_select(31, 32), _select(30, 32)]
    imap.status.return_value = ("OK", [b"INBOX (MESSAGES 31 UIDVALIDITY 2 UIDNEXT 32)"])
    imap.uid_search.return_value = _uids(30, 31)

    delta = await handler.incoming_client.get_mailbox_uid_delta("INBOX", 29, maximum_new_messages=maximum_new_messages)
    assert not delta.resumable
    assert not delta.uidvalidity_changed
    assert delta.state == MailboxState(2, 32, 30)
    assert len(delta.emails) == returned_rows
    assert imap.select.await_count == 2
    imap.status.assert_not_awaited()


async def test_qualified_empty_mailbox_returns_exact_empty_local_page(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], tmp_path: Path
) -> None:
    imap, handler = imap_handler
    imap.select.return_value = _select(0, 206)
    imap.uid_search.return_value = _uids()
    service = _service(handler, _projection(handler, tmp_path / "private" / "metadata.sqlite3"))
    response = await service.execute(QUERY)
    assert response.total == 0
    assert response.emails == []
    imap.status.assert_not_awaited()


async def test_incomplete_refresh_cannot_answer_from_partial_sqlite_baseline(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], tmp_path: Path
) -> None:
    imap, handler = imap_handler
    projection = _projection(handler, tmp_path / "private" / "metadata.sqlite3")
    state = MailboxState(2, 206, 31)
    await projection.write_snapshot(
        "INBOX",
        MailboxMetadataSnapshot(
            state=state,
            mailbox=MailboxInfo(name="INBOX", delimiter="", flags=[]),
            emails=(_row("205"),),
            complete=False,
            observed_at=NOW,
        ),
    )
    imap.uid_search.return_value = _uids(204, 205)  # Provider does not cover the selected count of 31.

    with pytest.raises(MetadataQueryTooBroadError, match=r"^query_too_broad:"):
        await _service(handler, projection).execute(QUERY)
    assert await projection.read_complete("INBOX", state) is None
    rows = await projection.read_partial_emails("INBOX", 2)
    assert rows is not None
    assert {row["email_id"] for row in rows} == {"204", "205"}
    imap.uid_search.assert_awaited_once_with("ALL", charset=None)


@pytest.mark.parametrize(("status", "prefix"), [("BAD", "search_rejected:"), ("NO", "provider_failure:")])
async def test_live_search_failure_is_sanitized_and_not_retried(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], status: str, prefix: str
) -> None:
    imap, handler = imap_handler
    imap.uid_search.return_value = (status, [b"private diagnostic test marker"])
    if status == "BAD":
        with pytest.raises(ImapSearchRejectedError, match=r"^SEARCH mailbox INBOX failed \(BAD\)$"):
            await handler.incoming_client.get_emails_metadata(subject="Invoice")
        imap.uid_search.assert_awaited_once()
        imap.uid_search.reset_mock()

    provider = ClassicMetadataProvider(handler)
    with pytest.raises(MetadataProviderError, match=rf"^{prefix}") as error:
        await provider.list_metadata(QUERY, _account(handler.email_settings))
    assert "private diagnostic test marker" not in str(error.value)
    if status == "BAD":
        assert "MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local" in str(error.value)
        assert isinstance(error.value.diagnostic, ImapSearchRejectedError)
    imap.uid_search.assert_awaited_once_with("SUBJECT", "Invoice", charset=None)


@pytest.mark.parametrize("method", ["snapshot", "delta"])
async def test_internal_uid_search_bad_stays_generic(
    imap_handler: tuple[AsyncMock, ClassicEmailHandler], method: str
) -> None:
    imap, handler = imap_handler
    imap.uid_search.return_value = ("BAD", [b"private diagnostic test marker"])
    provider = ClassicMetadataProvider(handler)
    with pytest.raises(MetadataProviderError, match=r"^provider_failure:"):
        if method == "snapshot":
            await provider.mailbox_snapshot("INBOX")
        else:
            await provider.mailbox_uid_delta("INBOX", 174, maximum_new_messages=40)
    imap.uid_search.assert_awaited_once()


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        (HOST, "local"),
        ("  IMAP.QIYE.ALIYUN.COM.  ", "local"),
        ("imap.mxhichina.com", "local"),
        ("IMAP.MXHICHINA.COM.", "local"),
        ("imap.sg.aliyun.com", "server"),
        ("alias.imap.qiye.aliyun.com", "server"),
        ("imap.qiye.aliyun.com.example.test", "server"),
        ("imap.163.com", "server"),
        ("", "server"),
    ],
)
def test_unset_mode_uses_only_known_exact_alibaba_hosts(
    monkeypatch: pytest.MonkeyPatch, host: str, expected: ImapSearchMode
) -> None:
    monkeypatch.delenv(SEARCH_MODE_ENV, raising=False)
    assert imap_search_mode(host) == expected
    if host:
        assert _configured_header_search(_account(_settings(host))) == expected


@pytest.mark.parametrize(
    ("host", "env", "legacy", "expected"),
    [
        (HOST, " SERVER ", None, "server"),
        ("imap.example.test", "LOCAL", None, "local"),
        (HOST, "local", "server", "server"),
        (HOST, "server", "local", "local"),
    ],
)
def test_explicit_search_mode_precedence(
    monkeypatch: pytest.MonkeyPatch, host: str, env: str, legacy: ImapSearchMode | None, expected: ImapSearchMode
) -> None:
    monkeypatch.setenv(SEARCH_MODE_ENV, env)
    assert _configured_header_search(_account(_settings(host, legacy))) == expected


def test_auto_is_not_a_valid_explicit_alibaba_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SEARCH_MODE_ENV, "auto")
    with pytest.raises(ValueError, match="server, local"):
        imap_search_mode(HOST)
    with pytest.raises(ValidationError):
        EmailSettings.model_validate({**_settings().model_dump(), "imap_search_mode": "auto"})
