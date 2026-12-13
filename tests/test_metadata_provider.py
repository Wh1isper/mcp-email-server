from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from pydantic import SecretStr

from mcp_email_server.application.metadata import MetadataProviderObservationError
from mcp_email_server.config import EmailServer
from mcp_email_server.emails.classic import (
    MAX_INDEXED_UID_WINDOW,
    MAX_METADATA_CANDIDATES,
    MAX_METADATA_HEADER_BYTES,
    MAX_METADATA_HEADER_FETCH_UIDS,
    MAX_METADATA_HEADER_TOTAL_BYTES,
    EmailClient,
    MailboxState,
    MetadataPayloadTooLargeError,
    MetadataQueryTooBroadError,
    _MetadataHeaderBudget,
)
from mcp_email_server.log import logger

NOW = datetime(2026, 7, 22, 4, 0, tzinfo=UTC)


def _client() -> EmailClient:
    return EmailClient(
        EmailServer(
            user_name="user@example.test",
            password=SecretStr("secret"),
            host="imap.example.test",
            port=993,
        ),
        sender="User <user@example.test>",
    )


def _imap() -> AsyncMock:
    imap = AsyncMock()
    imap.login.return_value = MagicMock(result="OK", lines=[])
    imap.logout.return_value = ("BYE", [])
    return imap


def test_mailbox_status_requires_uidvalidity_uidnext_and_message_count() -> None:
    state = EmailClient._parse_mailbox_state(("OK", [b"INBOX (MESSAGES 12 UIDNEXT 20 UIDVALIDITY 777)"]))
    assert state == MailboxState(uidvalidity=777, uidnext=20, message_count=12)

    with pytest.raises(RuntimeError, match="required bounded state"):
        EmailClient._parse_mailbox_state(("OK", [b"INBOX (MESSAGES 12 UIDNEXT 20)"]))


@pytest.mark.asyncio
async def test_snapshot_is_complete_only_for_exact_bounded_epoch_and_uses_peek_headers() -> None:
    client = _client()
    imap = _imap()
    imap.list.return_value = ("OK", [b'(\\HasNoChildren \\Inbox) "/" "INBOX"'])
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 77 UIDNEXT 4 MESSAGES 3)"])
    imap.select.return_value = ("OK", [b"3"])
    imap.uid_search.return_value = ("OK", [b"1 2 3"])
    metadata = {
        str(uid): {
            "email_id": str(uid),
            "message_id": f"<{uid}@example.test>",
            "subject": f"Subject {uid}",
            "from": "sender@example.test",
            "to": ["user@example.test"],
            "date": NOW,
            "attachments": [],
            "_flags": ["\\Seen"] if uid == 3 else [],
        }
        for uid in range(1, 4)
    }
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={str(uid): NOW for uid in range(1, 4)})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=metadata)) as headers,
    ):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")

    assert snapshot.complete is True
    assert snapshot.state == MailboxState(77, 4, 3)
    assert snapshot.mailbox.name == "INBOX"
    assert snapshot.mailbox.delimiter == "/"
    assert [email["email_id"] for email in snapshot.emails] == ["3", "2", "1"]
    assert snapshot.emails[0]["_internal_date"] == NOW
    headers.assert_awaited_once_with(imap, ["3", "2", "1"], include_flags=True)
    assert imap.status.await_count == 2
    imap.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_snapshot_state_change_cannot_claim_complete_coverage() -> None:
    client = _client()
    imap = _imap()
    imap.list.return_value = ("OK", [])
    imap.status.side_effect = [
        ("OK", [b"INBOX (UIDVALIDITY 77 UIDNEXT 2 MESSAGES 1)"]),
        ("OK", [b"INBOX (UIDVALIDITY 77 UIDNEXT 3 MESSAGES 1)"]),
    ]
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"2"])
    metadata = {
        "2": {
            "email_id": "2",
            "subject": "Replacement",
            "from": "sender@example.test",
            "to": [],
            "date": NOW,
            "attachments": [],
            "_flags": [],
        }
    }
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"2": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=metadata)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot()

    assert snapshot.complete is False
    assert snapshot.state == MailboxState(77, 3, 1)
    assert [email["email_id"] for email in snapshot.emails] == ["2"]


@pytest.mark.asyncio
async def test_snapshot_discards_rows_when_uidvalidity_changes_during_refresh() -> None:
    client = _client()
    imap = _imap()
    imap.list.return_value = ("OK", [])
    imap.status.side_effect = [
        ("OK", [b"INBOX (UIDVALIDITY 77 UIDNEXT 2 MESSAGES 1)"]),
        ("OK", [b"INBOX (UIDVALIDITY 78 UIDNEXT 2 MESSAGES 1)"]),
    ]
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"1"])
    metadata = {
        "1": {
            "email_id": "1",
            "subject": "Old epoch",
            "from": "sender@example.test",
            "to": [],
            "date": NOW,
            "attachments": [],
            "_flags": [],
        }
    }
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"1": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=metadata)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot()

    assert snapshot.complete is False
    assert snapshot.state == MailboxState(78, 2, 1)
    assert snapshot.emails == ()


@pytest.mark.asyncio
async def test_header_snapshot_fetches_flags_without_marking_messages_seen() -> None:
    client = _client()
    imap = _imap()
    raw_headers = b"From: sender@example.test\r\nTo: user@example.test\r\nSubject: Test\r\nDate: Tue, 22 Jul 2026 04:00:00 +0000\r\n\r\n"
    imap.uid.return_value = (
        "OK",
        [
            b"1 FETCH (UID 9 FLAGS (\\Seen \\Flagged) BODY[HEADER] {120}",
            bytearray(raw_headers),
            b")",
        ],
    )

    result = await client._batch_fetch_headers(imap, ["9"], include_flags=True)

    assert result["9"]["_flags"] == ["\\Seen", "\\Flagged"]
    imap.uid.assert_awaited_once_with("fetch", "9", "(FLAGS BODY.PEEK[HEADER]<0.65537>)")


@pytest.mark.asyncio
async def test_header_fetch_uses_partial_requests_with_wire_bounded_uid_chunks() -> None:
    client = _client()
    imap = _imap()
    raw_headers = b"From: sender@example.test\r\nSubject: Test\r\n\r\n"

    async def fetch(_command: str, uid_list: str, fetch_item: str):
        assert fetch_item == "BODY.PEEK[HEADER]<0.65537>"
        requested = uid_list.split(",")
        assert len(requested) <= MAX_METADATA_HEADER_FETCH_UIDS
        data: list[bytes | bytearray] = []
        for uid in requested:
            data.extend([
                f"1 FETCH (UID {uid} BODY[HEADER]<0> {{{len(raw_headers)}}}".encode(),
                bytearray(raw_headers),
                b")",
            ])
        return "OK", data

    imap.uid.side_effect = fetch
    email_ids = [str(uid) for uid in range(1, MAX_METADATA_HEADER_FETCH_UIDS + 2)]

    result = await client._batch_fetch_headers(imap, email_ids)

    assert set(result) == set(email_ids)
    assert imap.uid.await_count == 2


@pytest.mark.asyncio
async def test_header_fetch_rejects_provider_payload_above_per_message_budget() -> None:
    client = _client()
    imap = _imap()
    imap.uid.return_value = (
        "OK",
        [
            b"1 FETCH (UID 9 BODY[HEADER] {65537}",
            bytearray(b"x" * (MAX_METADATA_HEADER_BYTES + 1)),
            b")",
        ],
    )

    with pytest.raises(MetadataPayloadTooLargeError, match="provider_payload_too_large"):
        await client._batch_fetch_headers(imap, ["9"])


@pytest.mark.asyncio
async def test_header_fetch_rejects_provider_payload_above_batch_budget() -> None:
    client = _client()
    imap = _imap()
    message_count = MAX_METADATA_HEADER_TOTAL_BYTES // MAX_METADATA_HEADER_BYTES + 1
    response_items: list[bytes | bytearray] = []
    for uid in range(1, message_count + 1):
        response_items.extend([
            f"1 FETCH (UID {uid} BODY[HEADER] {{{MAX_METADATA_HEADER_BYTES}}}".encode(),
            bytearray(b"x" * MAX_METADATA_HEADER_BYTES),
            b")",
        ])
    imap.uid.return_value = ("OK", response_items)

    with pytest.raises(MetadataPayloadTooLargeError, match="header query exceeds 4 MiB"):
        await client._batch_fetch_headers(imap, [str(uid) for uid in range(1, message_count + 1)])


@pytest.mark.asyncio
async def test_sender_and_page_fetches_share_one_logical_query_budget() -> None:
    client = _client()
    imap = _imap()
    budget = _MetadataHeaderBudget()
    sender_items: list[bytes | bytearray] = []
    sender_ids = [str(uid) for uid in range(1, MAX_METADATA_HEADER_FETCH_UIDS + 1)]
    for uid in sender_ids:
        sender_items.extend([
            f"1 FETCH (UID {uid} BODY[HEADER.FIELDS (FROM)] {{{MAX_METADATA_HEADER_BYTES}}}".encode(),
            bytearray(b"x" * MAX_METADATA_HEADER_BYTES),
            b")",
        ])
    imap.uid.return_value = ("OK", sender_items)
    await client._batch_fetch_senders(imap, sender_ids, header_budget=budget)

    imap.uid.return_value = (
        "OK",
        [
            b"1 FETCH (UID 64 BODY[HEADER] {65536}",
            bytearray(b"x" * MAX_METADATA_HEADER_BYTES),
            b")",
            b"2 FETCH (UID 65 BODY[HEADER] {1}",
            bytearray(b"x"),
            b")",
        ],
    )
    with pytest.raises(MetadataPayloadTooLargeError, match="header query exceeds 4 MiB"):
        await client._batch_fetch_headers(imap, ["64", "65"], header_budget=budget)


@pytest.mark.asyncio
async def test_sender_allowlist_header_fetch_uses_same_payload_budget() -> None:
    client = _client()
    imap = _imap()
    imap.uid.return_value = (
        "OK",
        [
            b"1 FETCH (UID 9 BODY[HEADER.FIELDS (FROM)] {65537}",
            bytearray(b"x" * (MAX_METADATA_HEADER_BYTES + 1)),
            b")",
        ],
    )

    with pytest.raises(MetadataPayloadTooLargeError, match="metadata header exceeds 64 KiB"):
        await client._batch_fetch_senders(imap, ["9"])


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["NO", "BAD", "BYE", "UNEXPECTED"])
async def test_internaldate_fetch_requires_ok_status(status: str) -> None:
    client = _client()
    imap = _imap()
    imap.uid.return_value = (status, [b"provider detail must not be exposed"])

    with pytest.raises(RuntimeError, match="FETCH INTERNALDATE for 1 UIDs failed") as exc_info:
        await client._fetch_dates_chunk(imap, ["1"], 1, 1)
    assert "provider detail" not in str(exc_info.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["NO", "BAD", "BYE", "UNEXPECTED"])
async def test_provider_fallback_rejects_failed_search_instead_of_false_empty(status: str) -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = (status, [b"provider detail must not be exposed"])
    with patch.object(client, "_connect_imap", AsyncMock(return_value=imap)):
        with pytest.raises(RuntimeError, match="SEARCH mailbox INBOX failed") as exc_info:
            await client.get_emails_metadata()
    assert "provider detail" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_snapshot_search_failure_is_not_interpreted_as_empty_coverage() -> None:
    client = _client()
    imap = _imap()
    imap.list.return_value = ("OK", [])
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 77 UIDNEXT 2 MESSAGES 1)"])
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("NO", [])
    with patch.object(client, "_connect_imap", AsyncMock(return_value=imap)):
        with pytest.raises(RuntimeError, match="SEARCH mailbox INBOX failed"):
            await client.get_mailbox_metadata_snapshot()


@pytest.mark.asyncio
async def test_provider_fallback_rejects_sender_uid_outside_search_candidates() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"1 2"])
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_senders", AsyncMock(return_value={"3": "allowed@example.test"})),
        patch.object(client, "_batch_fetch_dates", AsyncMock()) as dates,
    ):
        with pytest.raises(MetadataProviderObservationError, match="invalid sender metadata"):
            await client.get_emails_metadata(allowed_senders=["allowed@example.test"])
    dates.assert_not_awaited()


@pytest.mark.asyncio
async def test_snapshot_missing_internaldate_cannot_claim_complete_coverage() -> None:
    client = _client()
    imap = _imap()
    imap.list.return_value = ("OK", [])
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 77 UIDNEXT 2 MESSAGES 1)"])
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"1"])
    metadata = {
        "1": {
            "email_id": "1",
            "subject": "No date evidence",
            "from": "sender@example.test",
            "to": [],
            "date": NOW,
            "attachments": [],
            "_flags": [],
        }
    }
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=metadata)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot()

    assert snapshot.complete is False
    assert snapshot.emails[0]["_internal_date"] is None


@pytest.mark.asyncio
async def test_snapshot_same_count_wrong_internaldate_uid_set_cannot_claim_complete_coverage() -> None:
    client = _client()
    imap = _imap()
    imap.list.return_value = ("OK", [])
    imap.status.return_value = ("OK", [b"INBOX (UIDVALIDITY 77 UIDNEXT 2 MESSAGES 1)"])
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"1"])
    metadata = {
        "1": {
            "email_id": "1",
            "subject": "Wrong date evidence",
            "from": "sender@example.test",
            "to": [],
            "date": NOW,
            "attachments": [],
            "_flags": [],
        }
    }
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"999": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=metadata)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot()

    assert snapshot.complete is False
    assert snapshot.emails[0]["_internal_date"] is None


@pytest.mark.asyncio
async def test_provider_fallback_treats_icloud_completion_only_search_response_as_empty() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"SEARCH completed (took 2 ms)"])
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock()) as dates,
        patch.object(client, "_batch_fetch_headers", AsyncMock()) as headers,
    ):
        total, emails = await client.get_emails_metadata()

    assert total == 0
    assert emails == []
    dates.assert_not_awaited()
    headers.assert_not_awaited()


@pytest.mark.asyncio
async def test_provider_fallback_rejects_completion_text_with_extra_response_elements() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = (
        "OK",
        [b"SEARCH completed (took 2 ms)", b"unexpected response"],
    )
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock()) as dates,
        patch.object(client, "_batch_fetch_headers", AsyncMock()) as headers,
    ):
        with pytest.raises(MetadataProviderObservationError, match="invalid UID search results"):
            await client.get_emails_metadata()

    dates.assert_not_awaited()
    headers.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "search_payload",
    [
        b"1:*",
        b"1,2",
        b"0",
        b"01",
        b"4294967296",
        b"1 1",
        b"SEARCH failed",
        b"SEARCH completed but results were omitted",
        b"SEARCH completed (took 2 ms) trailing-data",
        b"UID SEARCH completed (took 2 ms)",
        b"\xff",
    ],
)
async def test_provider_fallback_rejects_noncanonical_search_uids_before_fetch_work(
    search_payload: bytes,
) -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [search_payload])
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock()) as dates,
        patch.object(client, "_batch_fetch_headers", AsyncMock()) as headers,
    ):
        with pytest.raises(MetadataProviderObservationError, match="invalid UID search results"):
            await client.get_emails_metadata()

    dates.assert_not_awaited()
    headers.assert_not_awaited()


@pytest.mark.asyncio
async def test_provider_fallback_rejects_same_count_wrong_internaldate_uid_set() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"1 2"])
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"1": NOW, "999": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock()) as headers,
    ):
        with pytest.raises(MetadataProviderObservationError, match="invalid INTERNALDATE metadata: unexpected UID"):
            await client.get_emails_metadata()

    headers.assert_not_awaited()


@pytest.mark.asyncio
async def test_internaldate_fetch_rejects_unrequested_response_uid() -> None:
    client = _client()
    imap = _imap()
    imap.uid.return_value = (
        "OK",
        [b'1 FETCH (UID 999 INTERNALDATE "22-Jul-2026 04:00:00 +0000")'],
    )

    with pytest.raises(MetadataProviderObservationError, match="invalid INTERNALDATE"):
        await client._fetch_dates_chunk(imap, ["1"], 1, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows",
    [
        [b"* 5 FETCH (UID 5)"],
        [b"5 FETCH UID 5 INTERNALDATE NIL"],
        [b"5 FETCH(UID 5 INTERNALDATE NIL)"],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000" X-GM-LABELS [("unclosed section"))'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000" BODY[HEADER.FIELDS )] NIL)'],
        [b'5 FETCH (INTERNALDATE "22-Jul-2026 04:00:00 +0000" RFC822.TEXT "text UID 5 ignored")'],
        [b"5 FETCH (UID 5 INTERNALDATE NIL)"],
        [b'5 FETCH (UID 5 INTERNALDATE "not-a-date")'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000 FLAGS (junk)")'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000"'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000)'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000" X-GM-MSGID)'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000" MODSEQ (123)'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000" BODY[HEADER.FIELDS (FROM) NIL)'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000" RFC822.TEXT {1} FLAGS (\\Seen))'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000" INTERNALDATE NIL)'],
        [b'5 FETCH (INTERNALDATE "22-Jul-2026 04:00:00 +0000")'],
        [b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000")'] * 2,
    ],
)
async def test_internaldate_fetch_rejects_invalid_rows(rows: list[bytes]) -> None:
    imap = _imap()
    imap.uid.return_value = ("OK", rows)
    with pytest.raises(MetadataProviderObservationError, match="invalid INTERNALDATE metadata"):
        await _client()._fetch_dates_chunk(imap, ["5"], 1, 1)


@pytest.mark.asyncio
async def test_internaldate_fetch_accepts_additional_attributes_without_reading_their_contents() -> None:
    imap = _imap()
    imap.uid.return_value = (
        "OK",
        [
            rb'5 FETCH (X-GM-MSGID 42 RFC822.TEXT "escaped quote \" UID 999" '
            rb'INTERNALDATE "22-Jul-2026 04:00:00 +0000" X-GM-LABELS (("text ) ] UID 999")) MODSEQ (123) UID 5)',
        ],
    )
    assert await _client()._fetch_dates_chunk(imap, ["5"], 1, 1) == {"5": NOW}


@pytest.mark.asyncio
async def test_internaldate_fetch_ignores_nested_extension_literals_and_reads_the_trailing_uid() -> None:
    imap = _imap()
    subject = bytearray(b'5 FETCH (UID 999 INTERNALDATE "ignored")')
    imap.uid.return_value = (
        "OK",
        [
            b'5 FETCH (INTERNALDATE "22-Jul-2026 04:00:00 +0000" ' + f"ENVELOPE (NIL {{{len(subject)}}}".encode(),
            subject,
            b" NIL NIL NIL NIL NIL NIL NIL NIL) UID 5)",
        ],
    )
    assert await _client()._fetch_dates_chunk(imap, ["5"], 1, 1) == {"5": NOW}


@pytest.mark.asyncio
async def test_internaldate_fetch_never_interprets_orphaned_literals_as_rows() -> None:
    imap = _imap()
    imap.uid.return_value = ("OK", [bytearray(b'5 FETCH (UID 5 INTERNALDATE "22-Jul-2026 04:00:00 +0000")')])
    assert await _client()._fetch_dates_chunk(imap, ["5"], 1, 1) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("page, expected_uid", [(1, "2"), (2, "1")])
async def test_live_metadata_ignores_stale_search_uids_before_sorting_and_pagination(
    page: int, expected_uid: str
) -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [b"2 EXISTS", b"SELECT completed"])
    imap.uid_search.return_value = ("OK", [b"1 2 80001"])
    imap.uid.return_value = (
        "OK",
        [
            b"* 2 EXPUNGE",
            b"* 1 FETCH (FLAGS (\\Seen UID 80001 INTERNALDATE))",
            b'* 2 FETCH (INTERNALDATE "22-Jul-2026 04:00:00 +0000" FLAGS (\\Seen) UID 2)',
            b'1 FETCH (UID 1 INTERNALDATE "21-Jul-2026 04:00:00 +0000")',
            b"FETCH completed",
        ],
    )
    warnings: list[str] = []
    sink = logger.add(lambda message: warnings.append(message.record["message"]), level="WARNING")
    try:
        with (
            patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
            patch.object(
                client, "_batch_fetch_headers", AsyncMock(return_value={expected_uid: {"email_id": expected_uid}})
            ) as headers,
        ):
            total, messages = await client.get_emails_metadata(page=page, page_size=1)
    finally:
        logger.remove(sink)

    assert (total, messages) == (2, [{"email_id": expected_uid}])
    assert warnings == ["Skipping 1 UID SEARCH candidates with no INTERNALDATE FETCH row"]
    headers.assert_awaited_once()
    assert headers.await_args.args[1] == [expected_uid]
    imap.uid.assert_awaited_once_with("fetch", "1,2,80001", "(INTERNALDATE)")
    imap.fetch.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("has_live_matches", [True, False])
async def test_filtered_metadata_accepts_partial_or_total_fetch_omissions(has_live_matches: bool) -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [b"* 2 EXISTS"])
    imap.uid_search.return_value = ("OK", [b"1 2 80001"])
    imap.uid.return_value = (
        "OK",
        [
            b'1 FETCH (UID 1 INTERNALDATE "21-Jul-2026 04:00:00 +0000")',
            b'2 FETCH (UID 2 INTERNALDATE "22-Jul-2026 04:00:00 +0000")',
        ]
        if has_live_matches
        else [b"FETCH completed"],
    )
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value={"2": {"email_id": "2"}})) as headers,
    ):
        result = await client.get_emails_metadata(subject="matching", since=NOW)
    if has_live_matches:
        assert result == (1, [{"email_id": "2"}])
        assert headers.await_args.args[1] == ["2"]
    else:
        assert result == (0, [])
        headers.assert_not_awaited()


def _sender_fetch_rows(uid: int, sender: str) -> list[bytes | bytearray]:
    literal = f"From: {sender}\r\n\r\n".encode()
    return [f"1 FETCH (UID {uid} BODY[HEADER.FIELDS (FROM)]<0> {{{len(literal)}}}".encode(), bytearray(literal), b")"]


@pytest.mark.asyncio
async def test_live_metadata_sender_allowlist_drops_omissions_but_filters_returned_senders() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [b"2 EXISTS"])
    imap.uid_search.return_value = ("OK", [b"1 2 80001"])
    imap.uid.return_value = (
        "OK",
        [
            b"* 1 FETCH (FLAGS (UID 80001))",
            *_sender_fetch_rows(1, "allowed@example.test"),
            *_sender_fetch_rows(2, "blocked@example.test"),
        ],
    )
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"1": NOW})) as dates,
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value={"1": {"email_id": "1"}})),
        patch("mcp_email_server.emails.classic.logger.warning") as warn,
    ):
        assert await client.get_emails_metadata(allowed_senders=["allowed@example.test"]) == (1, [{"email_id": "1"}])
    warn.assert_called_once_with("Skipping {} UID SEARCH candidates with no sender FETCH row", 1)
    dates.assert_awaited_once_with(imap, ["1"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows",
    [
        [b"* 1 FETCH (UID 1)"],
        [b"1 FETCH UID 1"],
        [b"1 FETCH(UID 1 BODY[HEADER.FIELDS (FROM)] {1}", bytearray(b"x"), b")"],
        [b"1 FETCH (UID 1 X-GM-LABELS (\x00) BODY[HEADER.FIELDS (FROM)] {1}", bytearray(b"x"), b")"],
        [
            b'1 FETCH (RFC822.TEXT "text UID 1 ignored" BODY[HEADER.FIELDS (FROM)] {30}',
            bytearray(b"From: allowed@example.test\r\n\r\n"),
            b")",
        ],
        [b"1 FETCH (BODY[HEADER.FIELDS (FROM)] {30}", bytearray(b"From: allowed@example.test\r\n\r\n"), b" UID 1"],
        [b"1 FETCH (UID 1 BODY[HEADER.FIELDS (FROM)] {1}", bytearray(b"x")],
        [b"1 FETCH (UID 1 BODY[HEADER.FIELDS (FROM)] {2}", bytearray(b"x"), b")"],
        [b"1 FETCH (UID 1 BODY[HEADER.FIELDS (FROM)] {1}", bytearray(b"x"), b" UID 1)"],
        [
            b"1 FETCH (UID 1 BODY[HEADER.FIELDS (FROM)] {1}",
            bytearray(b"x"),
            b' BODY[HEADER.FIELDS ("FROM")]<0> {1}',
            bytearray(b"x"),
            b")",
        ],
        _sender_fetch_rows(3, "unexpected@example.test"),
        _sender_fetch_rows(1, "duplicate@example.test") * 2,
    ],
)
async def test_live_metadata_rejects_invalid_sender_rows_even_on_filtered_search(rows: list[bytes | bytearray]) -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"1 2"])
    imap.uid.return_value = ("OK", rows)
    with patch.object(client, "_connect_imap", AsyncMock(return_value=imap)):
        with pytest.raises(MetadataProviderObservationError, match="invalid sender metadata"):
            await client.get_emails_metadata(subject="matching", allowed_senders=["allowed@example.test"])


@pytest.mark.asyncio
@pytest.mark.parametrize("header_name", [b'BODY[HEADER.FIELDS ("FROM")]<0>', b"body[header.fields (from)]"])
async def test_sender_fetch_accepts_header_section_and_extensions_across_literals(header_name: bytes) -> None:
    imap = _imap()
    extra = bytearray(b"1 FETCH (UID 99)")
    sender = bytearray(b"From: allowed@example.test\r\n\r\n")
    imap.uid.return_value = (
        "OK",
        [
            f"1 FETCH (X-GM-MSGID 42 RFC822.TEXT {{{len(extra)}}}".encode(),
            extra,
            b" " + header_name + f" {{{len(sender)}}}".encode(),
            sender,
            b" MODSEQ (123) UID 1)",
        ],
    )
    assert await _client()._batch_fetch_senders(imap, ["1"]) == {"1": "allowed@example.test"}


@pytest.mark.asyncio
async def test_all_query_after_sender_filter_can_lose_every_remaining_date_row() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [bytearray(b"  * 2 EXISTS  ")])
    imap.uid_search.return_value = ("OK", [b"1 2"])
    imap.uid.side_effect = [
        ("OK", [*_sender_fetch_rows(1, "allowed@example.test"), *_sender_fetch_rows(2, "blocked@example.test")]),
        ("OK", [b"FETCH completed"]),
    ]
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_headers", AsyncMock()) as headers,
    ):
        assert await client.get_emails_metadata(allowed_senders=["allowed@example.test"]) == (0, [])
    assert imap.uid.await_args_list[-1] == call("fetch", "1", "(INTERNALDATE)")
    headers.assert_not_awaited()


@pytest.mark.parametrize("response", [None, ("OK",), ("OK", None), ("OK", [None, b"FLAGS (\\Seen)"])])
def test_select_exists_ignores_missing_optional_state(response: object) -> None:
    assert EmailClient._parse_select_exists(response) is None


def test_select_exists_accepts_bytearray_and_surrounding_whitespace() -> None:
    assert EmailClient._parse_select_exists(("OK", [b"0 EXISTS", bytearray(b"  * 2 exists  ")])) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("exists", [[], [b"0 EXISTS"], [b"1 EXISTS"]])
@pytest.mark.parametrize("allowed_senders", [None, ["allowed@example.test"]])
async def test_all_search_fetch_omissions_require_positive_exists_to_fail_closed(
    exists: list[bytes], allowed_senders: list[str] | None
) -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", exists)
    imap.uid_search.return_value = ("OK", [b"1 2"])
    imap.uid.return_value = ("OK", [b"FETCH completed"])
    with patch.object(client, "_connect_imap", AsyncMock(return_value=imap)):
        if exists == [b"1 EXISTS"]:
            if allowed_senders:
                with pytest.raises(RuntimeError, match="incomplete sender metadata"):
                    await client.get_emails_metadata(allowed_senders=allowed_senders)
            else:
                with pytest.raises(
                    MetadataProviderObservationError, match="incomplete INTERNALDATE metadata for 2 UIDs"
                ):
                    await client.get_emails_metadata()
        else:
            assert await client.get_emails_metadata(allowed_senders=allowed_senders) == (0, [])
    imap.uid.assert_awaited_once()


@pytest.mark.asyncio
async def test_explicit_sender_policy_targets_still_fail_closed_when_fetch_omits_uid() -> None:
    client = _client()
    imap = _imap()
    imap.uid.return_value = ("OK", _sender_fetch_rows(2, "allowed@example.test"))
    assert await client._blocked_uids(imap, ["1", "2"], ["allowed@example.test"]) == {"1"}
    imap.uid.return_value = ("OK", [b"FETCH completed"])
    with pytest.raises(ValueError, match="Failed to fetch email"):
        await client._enforce_sender_allowlist(imap, "1", ["allowed@example.test"])


@pytest.mark.asyncio
@pytest.mark.parametrize("message_count", [0, 503])
async def test_snapshot_replaces_overcounting_search_with_bounded_mailstore_inventory(message_count: int) -> None:
    client = _client()
    imap = _imap()
    imap.list.return_value = ("OK", [])
    imap.status.return_value = ("OK", [f"INBOX (UIDVALIDITY 77 UIDNEXT 2000 MESSAGES {message_count})".encode()])
    imap.select.return_value = ("OK", [f"{message_count} EXISTS".encode()])
    uids = [str(sequence * 2) for sequence in range(1, message_count + 1)]
    imap.uid_search.return_value = ("OK", [" ".join([*uids, "1", "3"]).encode()])

    async def fetch(message_set: str, item: str) -> tuple[str, list[bytes]]:
        assert item == "(UID)"
        start, end = map(int, message_set.split(":"))
        return "OK", [
            b"1 FETCH (FLAGS (\\Seen))",
            *(f"{sequence} FETCH (UID {sequence * 2})".encode() for sequence in range(start, end + 1)),
        ]

    imap.fetch.side_effect = fetch

    async def dates(_imap: AsyncMock, batch: list[str]) -> dict[str, datetime]:
        assert set(batch) <= set(uids)
        return dict.fromkeys(batch, NOW)

    async def headers(_imap: AsyncMock, batch: list[str], *, include_flags: bool) -> dict[str, dict[str, str]]:
        assert include_flags
        return {uid: {"email_id": uid} for uid in batch}

    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(side_effect=dates)),
        patch.object(client, "_batch_fetch_headers", AsyncMock(side_effect=headers)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot(maximum_window=503)

    assert snapshot.complete is True
    assert [email["email_id"] for email in snapshot.emails] == list(reversed(uids))
    imap.uid_search.assert_awaited_once_with("ALL", charset=None)
    assert imap.fetch.await_args_list == ([call("1:500", "(UID)"), call("501:503", "(UID)")] if message_count else [])
    imap.uid.assert_not_awaited()


@pytest.mark.asyncio
async def test_chunked_uid_inventory_accepts_additional_attributes() -> None:
    imap = _imap()
    imap.fetch.return_value = ("OK", [b"* 1 FETCH (MODSEQ (123) X-GM-MSGID 42 UID 77)"])
    assert await _client()._fetch_uid_inventory(imap, maximum_uids=1, message_count=1) == ["77"]


@pytest.mark.asyncio
async def test_chunked_uid_inventory_rejects_count_over_ceiling_before_fetch() -> None:
    imap = _imap()
    with pytest.raises(MetadataQueryTooBroadError, match="exceeded 500 candidate UIDs"):
        await _client()._fetch_uid_inventory(imap, maximum_uids=500, message_count=501)
    imap.fetch.assert_not_awaited()
    imap.uid.assert_not_awaited()


@pytest.mark.asyncio
async def test_chunked_uid_inventory_rejects_duplicate_across_fetches() -> None:
    imap = _imap()
    imap.fetch.side_effect = [("OK", [b"1 FETCH (UID 8)"]), ("OK", [b"501 FETCH (UID 8)"])]
    with pytest.raises(MetadataProviderObservationError, match="invalid UID inventory"):
        await _client()._fetch_uid_inventory(imap, maximum_uids=600, message_count=501)
    assert imap.fetch.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows",
    [
        [b"1 FETCH (UID 8)", b"1 FETCH (UID 9)"],
        [b"1 FETCH (UID 8)", b"3 FETCH (UID 9)"],
        [b"01 FETCH (UID 8)", b"2 FETCH (UID 9)"],
    ],
)
async def test_chunked_uid_inventory_rejects_invalid_sequence_membership(rows: list[bytes]) -> None:
    imap = _imap()
    imap.fetch.return_value = ("OK", rows)
    with pytest.raises(MetadataProviderObservationError, match="invalid UID inventory"):
        await _client()._fetch_uid_inventory(imap, maximum_uids=2, message_count=2)


@pytest.mark.asyncio
async def test_provider_fallback_rejects_more_than_candidate_ceiling_before_fetch_work() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = (
        "OK",
        [b" ".join(str(uid).encode() for uid in range(1, MAX_METADATA_CANDIDATES + 2))],
    )
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock()) as dates,
        patch.object(client, "_batch_fetch_headers", AsyncMock()) as headers,
    ):
        with pytest.raises(MetadataQueryTooBroadError, match="query_too_broad"):
            await client.get_emails_metadata()

    dates.assert_not_awaited()
    headers.assert_not_awaited()
    imap.logout.assert_awaited_once()


@pytest.mark.asyncio
async def test_provider_fallback_rejects_incomplete_page_instead_of_returning_short_exact_result() -> None:
    client = _client()
    imap = _imap()
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = ("OK", [b"1"])
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value={"1": NOW})),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value={})),
    ):
        with pytest.raises(RuntimeError, match="incomplete metadata page"):
            await client.get_emails_metadata()


@pytest.mark.asyncio
async def test_snapshot_larger_than_recent_window_is_partial_without_absence_deletion_claim() -> None:
    client = _client()
    imap = _imap()
    count = MAX_INDEXED_UID_WINDOW + 1
    imap.list.return_value = ("OK", [])
    imap.status.return_value = (
        "OK",
        [f"INBOX (UIDVALIDITY 77 UIDNEXT {count + 1} MESSAGES {count})".encode()],
    )
    imap.select.return_value = ("OK", [])
    imap.uid_search.return_value = (
        "OK",
        [b" ".join(str(uid).encode() for uid in range(1, count + 1))],
    )
    selected = [str(uid) for uid in range(count, 1, -1)]
    metadata = {
        uid: {
            "email_id": uid,
            "subject": uid,
            "from": "sender@example.test",
            "to": [],
            "date": NOW,
            "attachments": [],
            "_flags": [],
        }
        for uid in selected
    }
    with (
        patch.object(client, "_connect_imap", AsyncMock(return_value=imap)),
        patch.object(client, "_batch_fetch_dates", AsyncMock(return_value=dict.fromkeys(selected, NOW))),
        patch.object(client, "_batch_fetch_headers", AsyncMock(return_value=metadata)),
    ):
        snapshot = await client.get_mailbox_metadata_snapshot("INBOX")

    assert snapshot.complete is False
    assert len(snapshot.emails) == MAX_INDEXED_UID_WINDOW
    assert snapshot.emails[0]["email_id"] == str(count)
    assert snapshot.emails[-1]["email_id"] == "2"


def test_header_parse_error_does_not_log_provider_controlled_exception() -> None:
    client = _client()
    with (
        patch("mcp_email_server.emails.classic.BytesParser", side_effect=RuntimeError("sensitive provider text")),
        patch("mcp_email_server.emails.classic.logger.error") as error_log,
    ):
        result = client._parse_headers("9", b"provider-controlled headers")

    assert result is None
    error_log.assert_called_once_with("Error parsing email headers")
