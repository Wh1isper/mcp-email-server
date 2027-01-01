from __future__ import annotations

import asyncio
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from email.message import Message
from email.policy import SMTP as SMTP_POLICY
from email.policy import SMTPUTF8 as SMTPUTF8_POLICY
from pathlib import Path
from typing import Literal, TypeVar

from mcp_email_server.adapters.authority import resolve_local_account
from mcp_email_server.application.management import BindingRole
from mcp_email_server.application.metadata import RuntimeMode
from mcp_email_server.application.mutation_policy import (
    MutationClass,
    require_append_permissions,
    require_draft_permissions,
    require_mutation,
)
from mcp_email_server.application.mutations import (
    AppendMutationOutcome,
    BatchMutationOutcome,
    ComposeCommand,
    CreateMailboxCommand,
    DeleteCommand,
    DeliveryMutationOutcome,
    DraftAppendCommand,
    DraftTarget,
    ForwardCommand,
    ForwardSource,
    ForwardSourcePart,
    MailboxCreationStatus,
    MoveCommand,
    MutationAccountSnapshot,
    MutationProjection,
    MutationProjectionError,
    MutationProviderAccess,
    MutationProviderError,
    MutationProviderPurpose,
    SaveToMailboxCommand,
    SendCommand,
    SentCopyMutationOutcome,
    SetEmailFlagsCommand,
    SetEmailTagsCommand,
    UpdateDraftCommand,
    _validate_compose_policy,
    validate_draft_result_budget,
)
from mcp_email_server.application.senders import SenderPolicyDeniedError
from mcp_email_server.attachment_sources import AttachmentSourcePolicy
from mcp_email_server.config import EmailSettings, Settings
from mcp_email_server.emails.classic import ClassicEmailHandler, _format_sender, _validate_flags
from mcp_email_server.emails.draft_imap import clean_original, read_draft, write_revision
from mcp_email_server.emails.mailbox_roles import resolve_mailbox_role
from mcp_email_server.emails.mime_document import (
    DraftEdits,
    DraftWriteEvidence,
    RevisedDraft,
    draft_summary,
    parse_document,
    revise_draft,
    submission_bytes,
    submission_message_id,
)
from mcp_email_server.emails.mutation_results import DraftCleanupStatus, SourceMarkStatus
from mcp_email_server.emails.revision import DraftConflictError, account_fingerprint
from mcp_email_server.imap_keywords import ImapKeywordRegistry
from mcp_email_server.metadata_index import MetadataIndex, MetadataIndexError

_T = TypeVar("_T")


async def _bounded_mutation_call(awaitable: Awaitable[_T]) -> _T:
    try:
        return await awaitable
    except asyncio.CancelledError:
        raise
    except (ValueError, PermissionError):
        raise
    except Exception:
        raise MutationProviderError("provider_failure: mutation provider request failed") from None


def _forward_part_wire_size(part: Message) -> int:
    """Return a conservative serialized size for either possible SMTP policy."""

    smtp_size = len(part.as_bytes(policy=SMTP_POLICY))
    return max(smtp_size, len(part.as_bytes(policy=SMTPUTF8_POLICY)))


@dataclass(frozen=True)
class _ResolvedMutationAccount:
    account: EmailSettings
    settings: Settings
    snapshot: MutationAccountSnapshot


class ClassicMutationProvider:
    """Adapt classic SMTP/IMAP primitives to effect-aware mutation ports."""

    def __init__(
        self, handler: ClassicEmailHandler, fresh_authority: Callable[[], MutationAccountSnapshot] | None = None
    ) -> None:
        self._handler = handler
        self._fresh_authority = fresh_authority

    def _guard(  # noqa: C901 - explicit grant, binding, and message policy checks
        self,
        account: MutationAccountSnapshot,
        grant: MutationClass,
        command: ComposeCommand | None = None,
        *,
        check_tags: bool = False,
        check_incoming_endpoint: bool = False,
        draft_target: bool = False,
        require_organize: bool = False,
        require_delete: bool = False,
        check_attachment_sources: bool = False,
    ) -> None:
        draft_action: Literal["update", "send", "save"] | None = None
        if require_delete:
            draft_action = "update" if grant == "draft" else "send"
        elif isinstance(command, DraftAppendCommand):
            draft_action = "save"

        def check() -> None:  # noqa: C901 - explicit authority checks before one effect
            try:
                current = self._fresh_authority() if self._fresh_authority is not None else account
            except (ValueError, RuntimeError) as exc:
                raise PermissionError("Mutation account authority is unavailable; retry") from exc
            if draft_action is not None:
                require_draft_permissions(current.allowed_mutations, draft_action)
            elif grant == "append" and isinstance(command, SaveToMailboxCommand):
                require_append_permissions(current.allowed_mutations, command.flags)
            else:
                require_mutation(current.allowed_mutations, grant)
            if require_organize:
                require_mutation(current.allowed_mutations, "organize")
            if (
                grant in ("organize", "delete") or draft_target or isinstance(command, ForwardCommand)
            ) and current.allowed_senders != account.allowed_senders:
                raise PermissionError("Mutation sender policy changed; retry")
            if draft_target and (current.drafts_mailbox, current.incoming_fingerprint) != (
                account.drafts_mailbox,
                account.incoming_fingerprint,
            ):
                raise DraftConflictError()
            if check_incoming_endpoint and current.incoming_fingerprint != account.incoming_fingerprint:
                raise PermissionError("Mutation incoming endpoint changed; retry")
            if check_tags and current.tag_registry != account.tag_registry:
                raise PermissionError("Mutation tag policy changed; retry")
            if command is not None and self._fresh_authority is not None:
                _validate_compose_policy(command, current)
                if current.sender(command.from_address) != account.sender(command.from_address):
                    raise SenderPolicyDeniedError(
                        "Sender identity changed; check allowed_from_addresses in list_available_accounts and retry"
                    )
            if check_attachment_sources and current.attachment_source_policy != account.attachment_source_policy:
                raise PermissionError("Local attachment source policy changed; retry")
            if grant == "draft" and current.drafts_mailbox != account.drafts_mailbox:
                raise PermissionError("Draft mailbox authority changed; retry")

        check()
        self._handler.incoming_client.mutation_guard = check
        if self._handler.outgoing_client is not None:
            self._handler.outgoing_client.mutation_guard = check

    async def set_flags(
        self,
        command: SetEmailFlagsCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome:
        self._guard(account, "organize")
        return await _bounded_mutation_call(
            self._handler.incoming_client.set_email_flags_with_outcome(
                list(command.email_ids),
                command.operation,
                list(command.flags),
                command.mailbox,
                list(account.allowed_senders),
                account.report_blocked_mutations,
            )
        )

    async def set_tags(
        self,
        command: SetEmailTagsCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome:
        self._guard(account, "organize", check_tags=True)
        return await _bounded_mutation_call(
            self._handler.incoming_client.set_email_tags_with_outcome(
                list(command.email_ids),
                command.operation,
                list(command.tags),
                command.mailbox,
                list(account.allowed_senders),
                account.report_blocked_mutations,
            )
        )

    async def save_to_mailbox(
        self,
        command: SaveToMailboxCommand,
        account: MutationAccountSnapshot,
    ) -> AppendMutationOutcome:
        is_draft = isinstance(command, DraftAppendCommand)
        self._guard(
            account,
            "draft" if is_draft else "append",
            command,
            draft_target=is_draft,
            check_attachment_sources=bool(command.loaded_attachments),
        )
        extras = (
            {"extra_parts": self._handler.incoming_client.make_attachment_parts(command.loaded_attachments)}
            if command.loaded_attachments
            else {}
        )
        message = self._handler.incoming_client.compose_message(
            list(command.recipients),
            command.subject,
            command.body,
            list(command.cc) or None,
            list(command.bcc) or None,
            command.html,
            None,
            command.in_reply_to,
            command.references,
            include_bcc_header=True,
            reply_to=command.reply_to,
            html_body=command.html_body,
            sender_override=account.sender(command.from_address),
            **extras,
        )
        flags = r"(\Draft \Seen)" if command.flags is None else _validate_flags(list(command.flags))
        summary = draft_summary(message) if is_draft else None
        if summary is not None:
            validate_draft_result_budget(summary, mailbox=command.mailbox, message_id=str(message["Message-ID"]))
        try:
            outcome = await _bounded_mutation_call(
                self._handler.incoming_client.append_to_mailbox_with_outcome(
                    message,
                    self._handler.email_settings.incoming,
                    command.mailbox,
                    flags,
                    **({"draft_allowed_senders": account.allowed_senders} if is_draft else {}),
                )
            )
        except asyncio.CancelledError:
            if summary is None:
                raise
            outcome = AppendMutationOutcome(
                "unknown", str(message["Message-Id"]), mailbox=command.mailbox, detail="provider-timeout"
            )
        return replace(outcome, draft_summary=summary) if summary is not None else outcome

    async def delete(
        self,
        command: DeleteCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome:
        self._guard(account, "delete")
        return await _bounded_mutation_call(
            self._handler.incoming_client.delete_emails_with_outcome(
                list(command.email_ids),
                command.mailbox,
                list(account.allowed_senders),
                account.report_blocked_mutations,
            )
        )

    async def move(
        self,
        command: MoveCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome:
        if command.destination_mailbox is None or command.destination_role is not None:
            raise ValueError("Move destination must be resolved before provider access")
        self._guard(account, "organize")
        return await _bounded_mutation_call(
            self._handler.incoming_client.move_emails_with_outcome(
                list(command.email_ids),
                command.source_mailbox,
                command.destination_mailbox,
                list(account.allowed_senders),
                account.report_blocked_mutations,
            )
        )

    async def create_mailbox(
        self,
        command: CreateMailboxCommand,
        account: MutationAccountSnapshot,
    ) -> MailboxCreationStatus:
        self._guard(account, "organize")
        return await _bounded_mutation_call(self._handler.incoming_client.create_mailbox(command.mailbox))

    async def read_draft(self, target: DraftTarget, mailbox: str, account: MutationAccountSnapshot) -> bytes:
        return await _bounded_mutation_call(
            read_draft(
                self._handler.incoming_client,
                mailbox,
                target.email_id,
                target.expected_revision,
                account.allowed_senders,
            )
        )

    def revise_draft(
        self, raw: bytes, edits: DraftEdits, command: UpdateDraftCommand, account: MutationAccountSnapshot
    ) -> RevisedDraft:
        if command.from_address is not None:
            edits = replace(edits, from_header=_format_sender(*account.sender(command.from_address)))
        if command.loaded_attachments:
            edits = replace(
                edits, attachments=self._handler.incoming_client.make_attachment_parts(command.loaded_attachments)
            )
        return revise_draft(raw, edits, now=datetime.now(UTC), message_id=secrets.token_hex(16))

    async def write_draft(
        self,
        target: DraftTarget,
        mailbox: str,
        revised: RevisedDraft,
        policy: ComposeCommand,
        account: MutationAccountSnapshot,
    ) -> DraftWriteEvidence:
        self._guard(
            account,
            "draft",
            policy,
            draft_target=True,
            require_delete=True,
            check_attachment_sources=isinstance(target, UpdateDraftCommand) and bool(target.loaded_attachments),
        )
        return await _bounded_mutation_call(
            write_revision(
                self._handler.incoming_client,
                mailbox,
                target.email_id,
                target.expected_revision,
                revised.message,
                account.allowed_senders,
            )
        )

    async def cleanup_draft(
        self, target: DraftTarget, mailbox: str, account: MutationAccountSnapshot
    ) -> DraftCleanupStatus:
        self._guard(account, "delete", draft_target=True)
        return await _bounded_mutation_call(
            clean_original(
                self._handler.incoming_client,
                mailbox,
                target.email_id,
                target.expected_revision,
                account.allowed_senders,
            )
        )

    async def submit_draft(
        self, raw: bytes, policy: ComposeCommand, account: MutationAccountSnapshot
    ) -> DeliveryMutationOutcome:
        self._guard(account, "send", policy, draft_target=True, require_delete=True)
        client = self._handler.outgoing_client
        if client is None:
            raise MutationProviderError("capability_unavailable: SMTP is not configured for this account")
        wire = submission_bytes(raw)
        message = parse_document(raw, for_revision=False)
        recipients = [*policy.recipients, *policy.cc, *policy.bcc]
        return await _bounded_mutation_call(
            client.submit_message_with_outcome(
                message,
                account.sender(policy.from_address)[1],
                recipients,
                recipients,
                wire_bytes=wire,
                reported_message_id=submission_message_id(message),
            )
        )

    async def find_drafts_mailbox(self) -> str:
        mailboxes = await _bounded_mutation_call(self._handler.incoming_client.list_mailboxes())
        return resolve_mailbox_role("drafts", mailboxes)

    async def find_junk_mailbox(self) -> str:
        junk_mailbox = await _bounded_mutation_call(self._handler._find_junk_folder())
        if junk_mailbox is None:
            raise ValueError("No selectable Junk folder found; use list_mailboxes and specify destination_mailbox")
        return junk_mailbox

    async def find_archive_mailbox(self, source_mailbox: str) -> str:
        archive_mailbox = await _bounded_mutation_call(self._handler._find_archive_folder())
        if archive_mailbox is None or archive_mailbox == source_mailbox:
            raise ValueError(
                "No distinct Archive folder found (looked for the RFC 6154 \\Archive flag and common names)"
            )
        return archive_mailbox

    async def _submit(
        self,
        command: ComposeCommand,
        account: MutationAccountSnapshot,
        *,
        reply_to: str | None,
        extra_parts: list[Message] | None = None,
    ) -> DeliveryMutationOutcome:
        """One SMTP submission shape shared by send and forward.

        A change to the delivery call lands here once, so forwards can never
        silently diverge from sends.
        """
        client = self._handler.outgoing_client
        if client is None:
            raise MutationProviderError("capability_unavailable: SMTP is not configured for this account")
        if command.loaded_attachments:
            extra_parts = [*client.make_attachment_parts(command.loaded_attachments), *(extra_parts or [])]
        return await _bounded_mutation_call(
            client.send_email_with_outcome(
                list(command.recipients),
                command.subject,
                command.body,
                list(command.cc) or None,
                list(command.bcc) or None,
                command.html,
                None,
                command.in_reply_to,
                command.references,
                reply_to,
                extra_parts=extra_parts,
                html_body=command.html_body,
                sender_override=account.sender(command.from_address),
            )
        )

    async def send(
        self,
        command: SendCommand,
        account: MutationAccountSnapshot,
    ) -> DeliveryMutationOutcome:
        self._guard(account, "send", command, check_attachment_sources=bool(command.loaded_attachments))
        return await self._submit(command, account, reply_to=command.reply_to)

    async def _read_forward_source(
        self,
        command: ForwardCommand,
        account: MutationAccountSnapshot,
    ) -> ForwardSource:
        source = await self._handler.incoming_client.fetch_forward_source(
            command.source_email_id,
            command.source_mailbox,
            list(account.allowed_senders),
            command.include_attachments,
        )
        return ForwardSource(
            subject=source["subject"],
            sender=source["from"],
            body_text=source["body"],
            parts=tuple(
                ForwardSourcePart(
                    # The outgoing transaction selects SMTP or SMTPUTF8 only
                    # after the full message and envelope are known. Bound the
                    # conservative wire-compatible size across both policies.
                    byte_size=_forward_part_wire_size(part),
                    raw_part=part,
                )
                for part in source["parts"]
            ),
            uidvalidity=source["uidvalidity"],
        )

    async def fetch_forward_source(
        self,
        command: ForwardCommand,
        account: MutationAccountSnapshot,
    ) -> ForwardSource:
        # Sentinel ValueErrors (missing, blocked, unreadable, oversized, unparseable)
        # reach the workflow unchanged; anything else is sanitized before it escapes.
        return await _bounded_mutation_call(self._read_forward_source(command, account))

    async def forward(
        self,
        command: ForwardCommand,
        source: ForwardSource,
        account: MutationAccountSnapshot,
    ) -> DeliveryMutationOutcome:
        self._guard(account, "send", command)
        extra_parts: list[Message] = []
        for part in source.parts:
            raw_part = part.raw_part
            if not isinstance(raw_part, Message):
                raise MutationProviderError("provider_failure: forwarded part evidence is invalid")
            extra_parts.append(raw_part)
        # The application layer already derived the subject and prefixed the
        # caller's note above the composed block: submit both verbatim.
        return await self._submit(command, account, reply_to=None, extra_parts=extra_parts)

    async def mark_forwarded(
        self,
        command: ForwardCommand,
        source: ForwardSource,
        account: MutationAccountSnapshot,
    ) -> SourceMarkStatus:
        self._guard(account, "send", command, check_incoming_endpoint=True, require_organize=True)
        return await _bounded_mutation_call(
            self._handler.incoming_client.mark_forwarded_with_outcome(
                command.source_email_id,
                command.source_mailbox,
                source.uidvalidity,
            )
        )

    async def save_sent_copy(
        self,
        sent_message: object,
        command: ComposeCommand,
        account: MutationAccountSnapshot,
    ) -> SentCopyMutationOutcome:
        if not self._handler.save_to_sent:
            return SentCopyMutationOutcome("skipped")
        if not isinstance(sent_message, Message):
            raise MutationProviderError("provider_failure: sent message evidence is invalid")
        self._guard(account, "send", command, check_attachment_sources=bool(command.loaded_attachments))
        bcc = command.bcc
        # BCC belongs only in the local copy and must be added after SMTP submission.
        if bcc and sent_message["Bcc"] is None:
            sent_message["Bcc"] = ", ".join(bcc)
        return await _bounded_mutation_call(
            self._handler.incoming_client.append_to_sent_with_outcome(
                sent_message,
                self._handler.email_settings.incoming,
                self._handler.sent_folder_name,
            )
        )


class SQLiteMutationProjection:
    def __init__(self, index: MetadataIndex, operational_account_id: str) -> None:
        self._index = index
        self._operational_account_id = operational_account_id

    async def invalidate(self, mailboxes: tuple[str, ...]) -> None:
        try:
            await asyncio.to_thread(
                self._index.invalidate_mailboxes,
                self._operational_account_id,
                mailboxes,
            )
        except MetadataIndexError as exc:
            raise MutationProjectionError("Operational metadata projection invalidation failed") from exc


class LocalMutationBackend:
    """Resolve current local authority for each independent mutation effect."""

    @staticmethod
    def _resolve(
        account_name: str,
        *,
        roles: tuple[BindingRole, ...] = (),
        expected_mode: RuntimeMode | None = None,
    ) -> _ResolvedMutationAccount:
        resolved = resolve_local_account(account_name, roles=roles, expected_mode=expected_mode, fresh_legacy=True)
        return _ResolvedMutationAccount(
            account=resolved.account,
            settings=resolved.settings,
            snapshot=MutationAccountSnapshot(
                account_name=resolved.account.account_name,
                mode=resolved.mode,
                email_address=resolved.account.email_address,
                full_name=resolved.account.full_name,
                allowed_from_addresses=resolved.account.allowed_from_addresses,
                allowed_senders=tuple(resolved.settings.allowed_senders),
                allowed_recipients=tuple(resolved.settings.allowed_recipients),
                report_blocked_mutations=resolved.settings.report_blocked_mutations,
                tag_registry=ImapKeywordRegistry.from_tags(resolved.account.tags),
                # Endpoint presence is authority metadata, not a secret: resolving
                # it here does not read any outgoing credential.
                can_send=resolved.account.can_send,
                allowed_mutations=tuple(
                    resolved.settings.allowed_mutations
                    if resolved.account.allowed_mutations is None
                    else resolved.account.allowed_mutations
                ),
                drafts_mailbox=resolved.account.drafts_mailbox,
                attachment_source_policy=AttachmentSourcePolicy(
                    resolved.settings.local_attachment_access,
                    tuple(resolved.settings.attachment_source_directories),
                    tuple(resolved.account.attachment_source_directories)
                    if resolved.account.attachment_source_directories is not None
                    else None,
                ),
                incoming_fingerprint=account_fingerprint(
                    resolved.account.account_name,
                    resolved.account.incoming.host,
                    resolved.account.incoming.port,
                    resolved.account.incoming.user_name,
                ),
            ),
        )

    def resolve(
        self,
        account_name: str,
        *,
        expected_mode: RuntimeMode | None = None,
    ) -> MutationAccountSnapshot:
        return self._resolve(account_name, expected_mode=expected_mode).snapshot

    def open(
        self,
        account_name: str,
        *,
        expected_mode: RuntimeMode,
        purpose: MutationProviderPurpose,
    ) -> MutationProviderAccess:
        roles: tuple[BindingRole, ...] = ("outgoing",) if purpose == "outgoing" else ("incoming",)
        resolved = self._resolve(account_name, roles=roles, expected_mode=expected_mode)
        handler = ClassicEmailHandler(resolved.account)
        provider = ClassicMutationProvider(handler, lambda: self.resolve(account_name, expected_mode=expected_mode))
        if purpose == "sent-copy":
            provider._guard(resolved.snapshot, "send")
        return MutationProviderAccess(
            account=resolved.snapshot,
            provider=provider,
        )

    async def open_projection(self, account: MutationAccountSnapshot) -> MutationProjection:
        resolved = self._resolve(account.account_name, expected_mode=account.mode)
        index = MetadataIndex(Path(resolved.settings.db_location), account.mode)
        try:
            operational_account_id = await asyncio.to_thread(index.resolve_operational_account, resolved.account)
        except MetadataIndexError as exc:
            raise MutationProjectionError("Operational metadata projection is unavailable") from exc
        return SQLiteMutationProjection(index, operational_account_id)


class LocalMutationProjectionFactory:
    def __init__(self, backend: LocalMutationBackend) -> None:
        self._backend = backend

    async def open(self, account: MutationAccountSnapshot) -> MutationProjection:
        return await self._backend.open_projection(account)
