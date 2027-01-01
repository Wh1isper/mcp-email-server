from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import SecretStr

from mcp_email_server.adapters.metadata import ClassicMetadataProvider, SQLiteMetadataProjection
from mcp_email_server.application.metadata import (
    ListEmailMetadataQuery,
    MailboxState,
    MetadataAccountSnapshot,
    MetadataProviderAccess,
    MetadataProviderError,
    MetadataProviderObservationError,
    MetadataQueryService,
    MetadataQueryTooBroadError,
)
from mcp_email_server.config import EmailServer, EmailSettings
from mcp_email_server.emails.classic import ClassicEmailHandler, EmailClient, ImapSearchRejectedError
from mcp_email_server.metadata_index import MetadataIndex

NOW = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)


def _account(*, host: str = "imap.qiye.aliyun.com", search_mode: str | None = "local") -> EmailSettings:
    return EmailSettings(
        account_name="work",
        full_name="Work User",
        email_address="user@example.test",
        imap_search_mode=search_mode,  # type: ignore[arg-type]
        incoming=EmailServer(
            user_name="user@example.test",
            password=SecretStr("secret"),
            host=host,
            port=993,
        ),
    )


def _client(host: str = "imap.qiye.aliyun.com") -> EmailClient:
    return EmailClient(_account(host=host).incoming)


def _imap() -> AsyncMock:
    imap = AsyncMock()
    imap.protocol = MagicMock()
    imap.protocol.capabilities = set()
    imap.login.return_value = ("OK", [])
    imap.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"'])
    imap.logout.return_value = ("OK", [])
    return imap


def _row(uid: str, subject: str, sender: str = "alice@example.test") -> dict[str, object]:
    return {
        "email_id": uid,
        "message_id": f"<{uid}@example.test>",
        "subject": subject,
        "from": sender,
        "to": ["user@example.test"],
        "to_addresses": ["user@example.test"],
        "date": NOW,
        "attachments": [],
        "_internal_date": NOW,
        "_flags": [],
    }


def _service(
    account: EmailSettings,
    client: EmailClient,
    tmp_path: Path,
) -> MetadataQueryService:
    snapshot = MetadataAccountSnapshot(
        account_name=account.account_name,
        mode="legacy",
        allowed_senders=(),
        imap_host=account.incoming.host,
        imap_search_mode=account.imap_search_mode,
    )
    handler = ClassicEmailHandler(account)
    handler.incoming_client = client
    provider = ClassicMetadataProvider(handler)

    accounts = MagicMock()
    accounts.resolve.return_value = snapshot
    providers = MagicMock()
    providers.open.return_value = MetadataProviderAccess(account=snapshot, provider=provider)

    index = MetadataIndex(tmp_path / "private" / "metadata.sqlite3", "legacy")
    op_id = index.resolve_operational_account(account)
    projection = SQLiteMetadataProjection(index, op_id)
    projections = MagicMock()
    projections.open = AsyncMock(return_value=projection)

    return MetadataQueryService(accounts, providers, projections)


@pytest.mark.asyncio
async def test_snapshot_and_local_search_tolerate_status_messages_higher_than_select_exists(
    tmp_path: Path,
) -> None:
    """Alibaba Mail reports the highest UID as STATUS MESSAGES while SELECT EXISTS has the real count."""
    uids = [str(uid) for uid in range(175, 206)]
    account = _account(search_mode="local")
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.return_value = (
        "OK",
        [b"31 EXISTS", b"[UIDVALIDITY 2] UIDs valid", b"[UIDNEXT 206] Predicted next UID"],
    )
    imap.uid_search.return_value = ("OK", [" ".join(uids).encode()])
    rows = {uid: _row(uid, "OpenCode report" if uid == "200" else f"Update {uid}") for uid in uids}

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value=dict.fromkeys(uids, NOW))),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=rows)),
        patch.object(client, "get_email_flags", AsyncMock(return_value={"200": []})),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")
        assert snapshot.complete is True
        assert snapshot.state == MailboxState(uidvalidity=2, uidnext=206, message_count=31)
        assert len(snapshot.emails) == 31

        service = _service(account, client, tmp_path)
        response = await service.execute(ListEmailMetadataQuery(account_name="work", subject="OpenCode"))

    assert response.total == 1
    assert [email.email_id for email in response.emails] == ["200"]
    assert response.emails[0].subject == "OpenCode report"


@pytest.mark.asyncio
async def test_snapshot_rejects_concurrent_expunge_when_status_messages_disagrees_with_exists() -> None:
    """When STATUS MESSAGES stays pinned at highest UID, final SELECT EXISTS detects an expunge during fetch."""
    uids = ["175", "176", "205"]
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.side_effect = [
        ("OK", [b"3 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"]),
        ("OK", [b"2 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"]),
    ]
    imap.uid_search.return_value = ("OK", [b"175 176 205"])
    rows = {uid: _row(uid, f"Msg {uid}") for uid in uids}

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value=dict.fromkeys(uids, NOW))),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=rows)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")

    assert snapshot.complete is False


@pytest.mark.asyncio
async def test_snapshot_rejects_uidvalidity_mismatch_between_status_and_select() -> None:
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.return_value = ("OK", [b"1 EXISTS", b"[UIDVALIDITY 9]", b"[UIDNEXT 206]"])

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        pytest.raises(MetadataProviderObservationError, match="UIDVALIDITY"),
    ):
        await client.get_mailbox_metadata_snapshot("INBOX")


@pytest.mark.asyncio
async def test_snapshot_handles_empty_select_exists_when_status_messages_is_stale() -> None:
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.return_value = ("OK", [b"0 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"])
    imap.uid_search.return_value = ("OK", [b""])

    with patch.object(client, "_connect_imap", AsyncMock(return_value=imap)):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")

    assert snapshot.complete is True
    assert snapshot.state == MailboxState(uidvalidity=2, uidnext=206, message_count=0)
    assert snapshot.emails == ()


@pytest.mark.asyncio
async def test_snapshot_uses_select_exists_when_search_overcounts_on_skewed_status() -> None:
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.return_value = ("OK", [b"2 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"])
    imap.uid_search.return_value = ("OK", [b"175 176 205"])
    imap.fetch.return_value = ("OK", [b"1 FETCH (UID 175)", b"2 FETCH (UID 205)"])
    rows = {"175": _row("175", "First"), "205": _row("205", "Second")}

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"175": NOW, "205": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=rows)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")

    assert snapshot.complete is True
    assert snapshot.state == MailboxState(uidvalidity=2, uidnext=206, message_count=2)
    assert [email["email_id"] for email in snapshot.emails] == ["205", "175"]
    imap.fetch.assert_awaited_once_with("1:2", "(UID)")


@pytest.mark.asyncio
async def test_local_search_incremental_arrival_and_expunge_with_skewed_status_messages(
    tmp_path: Path,
) -> None:
    account = _account(search_mode="local")
    client = _client()
    service = _service(account, client, tmp_path)

    # 1. Initial complete snapshot: 2 messages (UID 175, 205), STATUS MESSAGES=205.
    imap1 = _imap()
    imap1.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap1.select.return_value = ("OK", [b"2 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"])
    imap1.uid_search.return_value = ("OK", [b"175 205"])

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap1)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"175": NOW, "205": NOW})),
        patch.object(
            client,
            "_batch_fetch_headers",
            AsyncMock(return_value={"175": _row("175", "OpenCode alpha"), "205": _row("205", "Other")}),
        ),
    ):
        first = await service.execute(ListEmailMetadataQuery(account_name="work", subject="OpenCode"))
    assert [email.email_id for email in first.emails] == ["175"]

    # 2. Arrival of UID 206: delta merges append-only using SELECT EXISTS=3.
    imap2 = _imap()
    imap2.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 207 MESSAGES 206)"])
    imap2.select.return_value = ("OK", [b"3 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 207]"])
    imap2.uid_search.return_value = ("OK", [b"206"])
    headers_delta = AsyncMock(return_value={"206": _row("206", "OpenCode beta")})

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap2)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"206": NOW})),
        patch.object(client, "_batch_fetch_headers", headers_delta),
        patch.object(client, "get_email_flags", AsyncMock(return_value={"175": [], "206": []})),
    ):
        second = await service.execute(ListEmailMetadataQuery(account_name="work", subject="OpenCode"))
    assert {email.email_id for email in second.emails} == {"175", "206"}
    headers_delta.assert_awaited_once()

    # 3. Expunge of UID 175: STATUS MESSAGES stays 206, SELECT EXISTS drops to 2.
    # Delta reports message_count=2 != 3+0, forcing a retained refresh that removes UID 175.
    imap3 = _imap()
    imap3.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 207 MESSAGES 206)"])
    imap3.select.return_value = ("OK", [b"2 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 207]"])
    imap3.uid_search.side_effect = [
        ("OK", [b""]),
        ("OK", [b"205 206"]),
    ]
    headers_refresh = AsyncMock(return_value={})

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap3)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={})),
        patch.object(client, "_batch_fetch_headers", headers_refresh),
        patch.object(client, "get_email_flags", AsyncMock(return_value={"206": []})),
    ):
        third = await service.execute(ListEmailMetadataQuery(account_name="work", subject="OpenCode"))
    assert [email.email_id for email in third.emails] == ["206"]
    assert all(not call.args[1] for call in headers_refresh.await_args_list)


@pytest.mark.asyncio
async def test_snapshot_clears_rows_when_final_select_reports_different_uidvalidity() -> None:
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.side_effect = [
        ("OK", [b"1 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"]),
        ("OK", [b"1 EXISTS", b"[UIDVALIDITY 9]", b"[UIDNEXT 206]"]),
    ]
    imap.uid_search.return_value = ("OK", [b"205"])

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"205": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value={"205": _row("205", "Old")})),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")

    assert snapshot.complete is False
    assert snapshot.emails == ()


@pytest.mark.asyncio
async def test_snapshot_partial_batch_failure_keeps_select_exists_count_on_skewed_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_EMAIL_SERVER_METADATA_REFRESH_BATCH_SIZE", "1")
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.return_value = ("OK", [b"2 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"])
    imap.uid_search.return_value = ("OK", [b"175 205"])

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(
            client,
            "_batch_fetch_dates",
            AsyncMock(side_effect=[{"205": NOW}, RuntimeError("transient batch failure")]),
        ),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value={"205": _row("205", "Newest")})),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")

    assert snapshot.complete is False
    assert snapshot.state == MailboxState(uidvalidity=2, uidnext=206, message_count=2)
    assert [email["email_id"] for email in snapshot.emails] == ["205"]


@pytest.mark.asyncio
async def test_delta_rejects_concurrent_expunge_in_final_select_on_skewed_status() -> None:
    client = _client()
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 207 MESSAGES 206)"])
    imap.select.side_effect = [
        ("OK", [b"3 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 207]"]),
        ("OK", [b"2 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 207]"]),
    ]
    imap.uid_search.return_value = ("OK", [b"206"])

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"206": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value={"206": _row("206", "New")})),
    ):
        delta = await client.get_mailbox_uid_delta("INBOX", 205, maximum_new_messages=10)

    assert delta.resumable is False
    assert delta.state == MailboxState(uidvalidity=2, uidnext=207, message_count=2)


@pytest.mark.asyncio
async def test_client_search_bad_raises_imap_search_rejected_error_without_retry() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [b"31 EXISTS"])
    imap.uid_search.return_value = ("BAD", [b"invalid command or parameters"])

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        pytest.raises(ImapSearchRejectedError, match=r"SEARCH mailbox INBOX failed \(BAD\)") as exc_info,
    ):
        await client.get_emails_metadata(subject="OpenCode")

    assert isinstance(exc_info.value, RuntimeError)
    assert "invalid command" not in str(exc_info.value)
    imap.uid_search.assert_awaited_once()


@pytest.mark.asyncio
async def test_search_bad_surfaces_search_unsupported_without_retry(tmp_path: Path) -> None:
    account = _account(search_mode="server")
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [b"31 EXISTS"])
    imap.uid_search.return_value = ("BAD", [b"invalid command or parameters - secret detail"])

    service = _service(account, client, tmp_path)
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        pytest.raises(MetadataProviderError, match=r"^search_unsupported:") as exc_info,
    ):
        await service.execute(ListEmailMetadataQuery(account_name="work", subject="OpenCode"))

    message = str(exc_info.value)
    assert "MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local" in message
    assert "secret detail" not in message
    imap.uid_search.assert_awaited_once()


@pytest.mark.asyncio
async def test_search_no_keeps_provider_failure_error(tmp_path: Path) -> None:
    account = _account(search_mode="server")
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [b"31 EXISTS"])
    imap.uid_search.return_value = ("NO", [b"temporary mailbox error"])

    service = _service(account, client, tmp_path)
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        pytest.raises(MetadataProviderError, match=r"^provider_failure:") as exc_info,
    ):
        await service.execute(ListEmailMetadataQuery(account_name="work", subject="OpenCode"))

    assert "temporary mailbox error" not in str(exc_info.value)
    imap.uid_search.assert_awaited_once()


@pytest.mark.asyncio
async def test_local_search_with_stale_partial_projection_fails_closed_when_refresh_incomplete(
    tmp_path: Path,
) -> None:
    account = _account(search_mode="local")
    client = _client()
    service = _service(account, client, tmp_path)

    # Refresh cannot prove complete coverage (UID SEARCH returns 1 of 2 EXISTS).
    imap = _imap()
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 2 UIDNEXT 206 MESSAGES 205)"])
    imap.select.return_value = ("OK", [b"2 EXISTS", b"[UIDVALIDITY 2]", b"[UIDNEXT 206]"])
    imap.uid_search.return_value = ("OK", [b"205"])

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"205": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value={"205": _row("205", "Other")})),
        pytest.raises(MetadataQueryTooBroadError, match="complete mailbox coverage"),
    ):
        await service.execute(ListEmailMetadataQuery(account_name="work", subject="OpenCode"))
