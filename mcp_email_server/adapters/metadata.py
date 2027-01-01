from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import aioimaplib

from mcp_email_server import config as config_module
from mcp_email_server.adapters.authority import UnresolvedLegacySettings, resolve_local_account
from mcp_email_server.application.accounts import EffectiveConfiguration
from mcp_email_server.application.management import BindingRole
from mcp_email_server.application.metadata import (
    ListEmailMetadataQuery,
    MailboxMetadataSnapshot,
    MailboxState,
    MailboxUidDelta,
    MetadataAccountSnapshot,
    MetadataIncrementalBaseline,
    MetadataProjection,
    MetadataProjectionError,
    MetadataProviderAccess,
    MetadataProviderError,
    MetadataProviderObservationError,
    MetadataQueryTooBroadError,
    RuntimeMode,
)
from mcp_email_server.bootstrap import process_bootstrap
from mcp_email_server.config import AccountAttributes, EmailSettings, Settings, get_settings
from mcp_email_server.emails.classic import (
    ClassicEmailHandler,
    ImapSearchRejectedError,
    MetadataPayloadTooLargeError,
)
from mcp_email_server.emails.models import EmailMetadata, EmailMetadataPageResponse, MailboxInfo
from mcp_email_server.imap_keywords import ImapKeywordRegistry
from mcp_email_server.metadata_index import IndexedIncrementalBaseline, MetadataIndex, MetadataIndexError

_T = TypeVar("_T")


async def _bounded_provider_call(awaitable: Awaitable[_T]) -> _T:
    try:
        return await awaitable
    except (asyncio.CancelledError, TimeoutError):
        raise
    except aioimaplib.CommandTimeout as exc:
        raise TimeoutError("IMAP command timed out") from exc
    except (MetadataPayloadTooLargeError, MetadataProviderObservationError, MetadataQueryTooBroadError):
        raise
    except ImapSearchRejectedError as exc:
        raise MetadataProviderError(
            "search_rejected: IMAP server rejected this SEARCH request (BAD). "
            "Try simpler filters. For subject/from_address/to_address alone, "
            "try MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local.",
            diagnostic=exc,
        ) from None
    except Exception as exc:
        raise MetadataProviderError(
            "provider_failure: metadata provider request failed",
            diagnostic=exc,
        ) from None


def _incremental_baseline(
    mailbox: str,
    baseline: IndexedIncrementalBaseline | None,
) -> MetadataIncrementalBaseline | None:
    if baseline is None:
        return None
    return MetadataIncrementalBaseline(
        state=MailboxState(
            uidvalidity=baseline.uidvalidity,
            uidnext=baseline.uidnext,
            message_count=baseline.message_count,
        ),
        high_uid=baseline.high_uid,
        mailbox=MailboxInfo(
            name=mailbox,
            delimiter=baseline.delimiter or "",
            flags=list(baseline.attributes),
        ),
        emails=tuple(dict(email) for email in baseline.emails),
    )


@dataclass(frozen=True)
class _ResolvedAccount:
    account: EmailSettings
    settings: Settings
    snapshot: MetadataAccountSnapshot


class ClassicMetadataProvider:
    """Adapt the classic IMAP handler to the metadata provider port."""

    def __init__(self, handler: ClassicEmailHandler) -> None:
        self._handler = handler

    async def list_metadata(
        self,
        query: ListEmailMetadataQuery,
        account: MetadataAccountSnapshot,
    ) -> EmailMetadataPageResponse:
        total, email_dicts = await _bounded_provider_call(
            self._handler.incoming_client.get_emails_metadata(
                page=query.page,
                page_size=query.page_size,
                before=query.before,
                since=query.since,
                subject=query.subject,
                from_address=query.from_address,
                to_address=query.to_address,
                order=query.order,
                mailbox=query.mailbox,
                seen=query.seen,
                flagged=query.flagged,
                answered=query.answered,
                body=query.body,
                text=query.text,
                has_attachment=query.has_attachment,
                tag_keywords=list(query.provider_keywords),
                tag_match=query.tag_match,
                allowed_senders=list(account.allowed_senders),
            )
        )
        return EmailMetadataPageResponse(
            page=query.page,
            page_size=query.page_size,
            before=query.before,
            since=query.since,
            subject=query.subject,
            emails=[EmailMetadata.from_email(email) for email in email_dicts],
            total=total,
        )

    async def mailbox_state(self, mailbox: str) -> MailboxState:
        return await _bounded_provider_call(self._handler.incoming_client.get_mailbox_state(mailbox))

    async def mailbox_snapshot(
        self,
        mailbox: str,
        *,
        retained_emails: tuple[dict[str, object], ...] = (),
        retained_uidvalidity: int | None = None,
    ) -> MailboxMetadataSnapshot:
        if retained_emails:
            operation = self._handler.incoming_client.get_mailbox_metadata_snapshot(
                mailbox,
                retained_emails=retained_emails,
                retained_uidvalidity=retained_uidvalidity,
            )
        else:
            operation = self._handler.incoming_client.get_mailbox_metadata_snapshot(mailbox)
        return await _bounded_provider_call(operation)

    async def mailbox_uid_delta(
        self,
        mailbox: str,
        minimum_exclusive_uid: int,
        *,
        maximum_new_messages: int,
    ) -> MailboxUidDelta:
        return await _bounded_provider_call(
            self._handler.incoming_client.get_mailbox_uid_delta(
                mailbox,
                minimum_exclusive_uid,
                maximum_new_messages=maximum_new_messages,
            )
        )

    async def flags_for(self, mailbox: str, email_ids: tuple[str, ...]) -> dict[str, list[str]]:
        return await _bounded_provider_call(self._handler.incoming_client.get_email_flags(list(email_ids), mailbox))


class SQLiteMetadataProjection:
    """Bind one operational account identity to the SQLite projection port."""

    def __init__(self, index: MetadataIndex, operational_account_id: str) -> None:
        self._index = index
        self._operational_account_id = operational_account_id

    async def read_complete(
        self,
        mailbox: str,
        state: MailboxState,
    ) -> list[dict[str, object]] | None:
        uidvalidity = state.uidvalidity
        uidnext = state.uidnext
        if uidvalidity is None or uidnext is None:
            # Missing provider identity cannot qualify a stored epoch.
            return None
        try:
            snapshot = await asyncio.to_thread(
                self._index.read_complete,
                self._operational_account_id,
                mailbox,
                uidvalidity=uidvalidity,
                uidnext=uidnext,
                message_count=state.message_count,
            )
        except MetadataIndexError as exc:
            raise MetadataProjectionError("Operational metadata projection read failed") from exc
        if snapshot is None:
            return None
        return [dict(email) for email in snapshot.emails]

    async def read_incremental_baseline(
        self,
        mailbox: str,
        uidvalidity: int,
    ) -> MetadataIncrementalBaseline | None:
        try:
            baseline = await asyncio.to_thread(
                self._index.read_incremental_baseline,
                self._operational_account_id,
                mailbox,
                uidvalidity=uidvalidity,
            )
        except MetadataIndexError as exc:
            raise MetadataProjectionError("Operational metadata projection read failed") from exc
        return _incremental_baseline(mailbox, baseline)

    async def read_partial_emails(
        self,
        mailbox: str,
        uidvalidity: int,
    ) -> tuple[dict[str, object], ...] | None:
        try:
            emails = await asyncio.to_thread(
                self._index.read_partial_emails,
                self._operational_account_id,
                mailbox,
                uidvalidity=uidvalidity,
            )
        except MetadataIndexError as exc:
            raise MetadataProjectionError("Operational metadata projection read failed") from exc
        if emails is None:
            return None
        return tuple(dict(email) for email in emails)

    async def write_snapshot(self, mailbox: str, snapshot: MailboxMetadataSnapshot) -> None:
        uidvalidity = snapshot.state.uidvalidity
        uidnext = snapshot.state.uidnext
        if uidvalidity is None or uidnext is None:
            raise MetadataProjectionError("Mailbox observation omitted UIDVALIDITY or UIDNEXT and cannot be reused")
        try:
            await asyncio.to_thread(
                self._index.write_snapshot,
                self._operational_account_id,
                mailbox,
                delimiter=snapshot.mailbox.delimiter or None,
                attributes=snapshot.mailbox.flags,
                uidvalidity=uidvalidity,
                uidnext=uidnext,
                message_count=snapshot.state.message_count,
                emails=[dict(email) for email in snapshot.emails],
                complete=snapshot.complete,
                observed_at=snapshot.observed_at,
            )
        except MetadataIndexError as exc:
            raise MetadataProjectionError("Operational metadata projection write failed") from exc


class LocalMetadataBackend:
    """Config, classic-provider, and SQLite adapters for local composition."""

    @staticmethod
    def _resolve(
        account_name: str,
        *,
        roles: tuple[BindingRole, ...] = (),
        expected_mode: RuntimeMode | None = None,
    ) -> _ResolvedAccount:
        resolved = (
            resolve_local_account(account_name, roles=roles, expected_mode=expected_mode)
            if roles
            else resolve_local_account(account_name, expected_mode=expected_mode)
        )
        return _ResolvedAccount(
            account=resolved.account,
            settings=resolved.settings,
            snapshot=MetadataAccountSnapshot(
                account_name=resolved.account.account_name,
                mode=resolved.mode,
                allowed_senders=tuple(resolved.settings.allowed_senders),
                tag_registry=ImapKeywordRegistry.from_tags(resolved.account.tags),
                imap_host=resolved.account.incoming.host,
                imap_search_mode=resolved.account.imap_search_mode,
            ),
        )

    def resolve(
        self,
        account_name: str,
        *,
        expected_mode: RuntimeMode | None = None,
    ) -> MetadataAccountSnapshot:
        return self._resolve(account_name, expected_mode=expected_mode).snapshot

    def open(self, account_name: str, *, expected_mode: RuntimeMode) -> MetadataProviderAccess:
        resolved = self._resolve(
            account_name,
            roles=("incoming",),
            expected_mode=expected_mode,
        )
        return MetadataProviderAccess(
            account=resolved.snapshot,
            provider=ClassicMetadataProvider(ClassicEmailHandler(resolved.account)),
        )

    async def open_projection(self, account: MetadataAccountSnapshot) -> MetadataProjection:
        resolved = self._resolve(account.account_name, expected_mode=account.mode)
        index = MetadataIndex(Path(resolved.settings.db_location), account.mode)
        try:
            operational_account_id = await asyncio.to_thread(index.resolve_operational_account, resolved.account)
        except MetadataIndexError as exc:
            raise MetadataProjectionError("Operational metadata projection is unavailable") from exc
        return SQLiteMetadataProjection(index, operational_account_id)

    def list_effective_accounts(self) -> list[AccountAttributes]:
        return list(self.effective_configuration().accounts)

    def effective_configuration(self) -> EffectiveConfiguration:
        mode = process_bootstrap(config_module.CONFIG_PATH).mode
        settings = get_settings(reload=True) if mode == "managed" else UnresolvedLegacySettings()
        return EffectiveConfiguration(
            accounts=tuple(account.masked() for account in settings.get_accounts()),
            allowed_recipients=tuple(settings.allowed_recipients),
            allowed_senders=tuple(settings.allowed_senders),
            allowed_mutations=tuple(settings.allowed_mutations),
        )


class LocalMetadataProjectionFactory:
    """Expose the backend's projection constructor as its narrow port."""

    def __init__(self, backend: LocalMetadataBackend) -> None:
        self._backend = backend

    async def open(self, account: MetadataAccountSnapshot) -> MetadataProjection:
        return await self._backend.open_projection(account)
