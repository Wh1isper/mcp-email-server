from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol, TypeVar, cast
from weakref import WeakValueDictionary

from mcp_email_server.application.limits import (
    APPLICATION_LIMITS,
    validate_controlled_string,
    validate_imap_uid,
    validate_optional_controlled_string,
    validate_serialized_result,
)
from mcp_email_server.application.metadata import RuntimeMode
from mcp_email_server.application.mutation_policy import (
    DEFAULT_ALLOWED_MUTATIONS,
    MutationClass,
    require_append_permissions,
    require_draft_permissions,
    require_mutation,
)
from mcp_email_server.application.senders import SenderEntries, resolve_sender, validate_from_address
from mcp_email_server.attachment_sources import AttachmentSourcePolicy, LoadedAttachment, load_local_attachments
from mcp_email_server.emails.mime_document import (
    DraftEdits,
    DraftWriteEvidence,
    RevisedDraft,
    draft_addresses,
    draft_summary,
    parse_document,
)
from mcp_email_server.emails.mutation_results import (
    DRAFT_CANDIDATE_WARNING,
    DRAFT_RECONCILE_WARNING,
    DRAFT_REREAD_WARNING,
    DraftCleanupStatus,
    DraftMutationResult,
    DraftSummary,
    SourceMarkStatus,
)
from mcp_email_server.emails.revision import MAX_REVISION_CHARS, DraftConflictError, canonical_mailbox
from mcp_email_server.imap_keywords import ImapKeywordRegistry

MutationStatus = Literal["succeeded", "failed", "unknown"]
MailboxCreationStatus = Literal["created", "already_exists", "unknown"]
MutationProviderPurpose = Literal["incoming", "outgoing", "sent-copy"]
SentCopyStatus = Literal["skipped", "succeeded", "failed", "unknown"]
FlagOperation = Literal["add", "remove"]
MutableEmailFlag = Literal[r"\Seen", r"\Flagged", r"\Answered", r"\Draft"]
MUTABLE_EMAIL_FLAGS: frozenset[str] = frozenset({r"\Seen", r"\Flagged", r"\Answered", r"\Draft"})
_MESSAGE_ID_ATEXT = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!#$%&'*+-/=?^_`{|}~")


ProviderResultT = TypeVar("ProviderResultT")


class MutationProviderError(RuntimeError):
    """A mutation provider failed before returning authoritative effect evidence."""


class MutationProjectionError(RuntimeError):
    """The rebuildable metadata projection could not be invalidated."""


class RecipientPolicyDeniedError(PermissionError):
    """Current account authority denies one or more message recipients."""


async def _bounded_provider_effect(operation: Awaitable[ProviderResultT]) -> ProviderResultT:
    async with asyncio.timeout(APPLICATION_LIMITS.provider_timeout_seconds):
        return await operation


@dataclass(frozen=True)
class MutationAccountSnapshot:
    account_name: str
    mode: RuntimeMode
    allowed_senders: tuple[str, ...]
    allowed_recipients: tuple[str, ...]
    report_blocked_mutations: bool
    # Non-secret capability evidence: whether the account has an outgoing binding.
    # Lets submission workflows refuse before any provider I/O without resolving
    # the outgoing secret; opening the outgoing provider remains the enforcement.
    # Required, not defaulted: an authority that forgets to state the capability
    # must fail loudly instead of silently opting into send.
    can_send: bool
    email_address: str = field(kw_only=True)
    full_name: str = field(kw_only=True)
    allowed_from_addresses: SenderEntries = field(default=(), kw_only=True)

    tag_registry: ImapKeywordRegistry = field(default_factory=ImapKeywordRegistry)
    allowed_mutations: tuple[MutationClass, ...] = DEFAULT_ALLOWED_MUTATIONS
    drafts_mailbox: str | None = None
    incoming_fingerprint: str | None = None
    attachment_source_policy: AttachmentSourcePolicy = field(default_factory=AttachmentSourcePolicy)

    def sender(self, requested: str | None) -> tuple[str, str]:
        return resolve_sender(requested, self.email_address, self.full_name, self.allowed_from_addresses)


@dataclass(frozen=True)
class TargetMutationOutcome:
    target: str
    status: MutationStatus
    detail: str | None = None


@dataclass(frozen=True)
class BatchMutationOutcome:
    outcomes: tuple[TargetMutationOutcome, ...]
    reconciliation_needed: bool = False

    def __post_init__(self) -> None:
        if not self.reconciliation_needed and any(item.status == "unknown" for item in self.outcomes):
            object.__setattr__(self, "reconciliation_needed", True)

    def targets(self, status: MutationStatus) -> list[str]:
        return [outcome.target for outcome in self.outcomes if outcome.status == status]

    @property
    def effect_may_have_started(self) -> bool:
        return any(outcome.status in ("succeeded", "unknown") for outcome in self.outcomes)


def _timeout_batch(targets: tuple[str, ...]) -> BatchMutationOutcome:
    return BatchMutationOutcome(
        tuple(TargetMutationOutcome(target, "unknown", "provider-timeout") for target in targets),
        reconciliation_needed=True,
    )


def validate_draft_result_budget(
    summary: DraftSummary, *, mailbox: str, message_id: str, previous_email_id: str | None = None
) -> None:
    # Reserve space for provider-assigned evidence, which is unknown before the write.
    largest_receipt = DraftMutationResult(
        **summary.model_dump(),
        status="succeeded",
        mailbox=mailbox,
        email_id=str(APPLICATION_LIMITS.maximum_imap_uid),
        message_id=message_id,
        revision="x" * MAX_REVISION_CHARS,
        previous_email_id=previous_email_id,
        candidate_email_id=str(APPLICATION_LIMITS.maximum_imap_uid) if previous_email_id is not None else None,
        cleanup_status="skipped_unverified" if previous_email_id is not None else None,
        reconciliation_needed=False,  # JSON `false` is longer than `true`.
        warnings=[max((DRAFT_CANDIDATE_WARNING, DRAFT_RECONCILE_WARNING, DRAFT_REREAD_WARNING), key=len)],
    )
    try:
        validate_serialized_result(largest_receipt.model_dump_json().encode())
    except ValueError:
        raise ValueError("limit_exceeded: draft summary is too large to return; no changes made") from None


@dataclass(frozen=True)
class AppendMutationOutcome:
    status: MutationStatus
    message_id: str
    uid: str | None = None
    mailbox: str | None = None
    detail: str | None = None
    reconciliation_needed: bool = False

    revision: str | None = None
    draft_summary: DraftSummary | None = None

    def __post_init__(self) -> None:
        if self.status == "unknown" and not self.reconciliation_needed:
            object.__setattr__(self, "reconciliation_needed", True)


@dataclass(frozen=True)
class DeliveryMutationOutcome:
    outcomes: tuple[TargetMutationOutcome, ...]
    sent_message: object | None
    # RFC 5322 Message-Id of the message the provider accepted, and None whenever
    # delivery failed or stayed ambiguous. A caller's send journal may therefore
    # cite an identifier only for a message that was demonstrably handed over.
    message_id: str | None = None

    @property
    def has_accepted_recipient(self) -> bool:
        return any(outcome.status == "succeeded" for outcome in self.outcomes)


@dataclass(frozen=True)
class SentCopyMutationOutcome:
    status: SentCopyStatus
    mailbox: str | None = None
    detail: str | None = None
    email_id: str | None = None


@dataclass(frozen=True)
class SendMutationOutcome:
    delivery: tuple[TargetMutationOutcome, ...]
    sent_copy: SentCopyMutationOutcome
    reconciliation_needed: bool = False
    # Carried from the delivery effect, never from composition: an ambiguous or
    # failed submission reports no identifier rather than one it cannot vouch for.
    message_id: str | None = None

    draft_cleanup_status: DraftCleanupStatus | None = None
    # Only an accepted forward attempts the mark; None on every other path.
    source_mark_status: SourceMarkStatus | None = None

    def __post_init__(self) -> None:
        ambiguous = any(item.status == "unknown" for item in self.delivery) or "unknown" in (
            self.sent_copy.status,
            self.source_mark_status,
        )
        if ambiguous and not self.reconciliation_needed:
            object.__setattr__(self, "reconciliation_needed", True)

    def recipients(self, status: MutationStatus) -> list[str]:
        return [outcome.target for outcome in self.delivery if outcome.status == status]


@dataclass(frozen=True)
class SetEmailFlagsCommand:
    account_name: str
    email_ids: tuple[str, ...]
    operation: FlagOperation
    flags: tuple[MutableEmailFlag, ...]
    mailbox: str = "INBOX"

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        _validate_email_ids(self.email_ids)
        validate_mailbox_name(self.mailbox)
        if self.operation not in ("add", "remove"):
            raise ValueError("operation must be 'add' or 'remove'")
        if not self.flags:
            raise ValueError("flags must not be empty")
        if len(self.flags) > len(MUTABLE_EMAIL_FLAGS):
            raise ValueError(f"flags must contain at most {len(MUTABLE_EMAIL_FLAGS)} values")
        if any(not isinstance(flag, str) for flag in self.flags):
            raise ValueError("flags must contain strings")
        if len(set(self.flags)) != len(self.flags):
            raise ValueError("flags must not contain duplicates")
        if any(flag not in MUTABLE_EMAIL_FLAGS for flag in self.flags):
            raise ValueError("flags contain an unsupported mutable email flag")


@dataclass(frozen=True)
class SetEmailTagsCommand:
    account_name: str
    email_ids: tuple[str, ...]
    operation: FlagOperation
    tags: tuple[str, ...]
    mailbox: str = "INBOX"

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        _validate_email_ids(self.email_ids)
        validate_mailbox_name(self.mailbox)
        if self.operation not in ("add", "remove"):
            raise ValueError("operation must be 'add' or 'remove'")
        if not self.tags:
            raise ValueError("tags must not be empty")
        if len(self.tags) > APPLICATION_LIMITS.flags:
            raise ValueError(f"tags must contain at most {APPLICATION_LIMITS.flags} values")
        if any(not isinstance(tag, str) for tag in self.tags):
            raise ValueError("tags must contain strings")
        if len({tag.casefold() for tag in self.tags}) != len(self.tags):
            raise ValueError("tags must not contain duplicates, ignoring case")
        for tag in self.tags:
            validate_controlled_string(
                tag,
                field_name="tags item",
                maximum_bytes=APPLICATION_LIMITS.flag_bytes,
            )


@dataclass(frozen=True)
class MarkReadCommand:
    account_name: str
    email_ids: tuple[str, ...]
    mailbox: str = "INBOX"

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        _validate_email_ids(self.email_ids)
        validate_mailbox_name(self.mailbox)


@dataclass(frozen=True)
class DeleteCommand:
    account_name: str
    email_ids: tuple[str, ...]
    mailbox: str = "INBOX"

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        _validate_email_ids(self.email_ids)
        validate_mailbox_name(self.mailbox)


@dataclass(frozen=True)
class MoveCommand:
    account_name: str
    email_ids: tuple[str, ...]
    source_mailbox: str
    destination_mailbox: str | None = None
    destination_role: Literal["junk"] | None = None

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        _validate_email_ids(self.email_ids)
        validate_mailbox_name(self.source_mailbox)
        if (self.destination_mailbox is None) == (self.destination_role is None):
            raise ValueError("Specify exactly one of destination_mailbox or destination_role")
        if self.destination_mailbox is None:
            if self.destination_role != "junk":
                raise ValueError("destination_role must be 'junk'")
            return
        validate_mailbox_name(self.destination_mailbox)
        same_reserved_inbox = (
            self.source_mailbox.casefold() == "inbox" and self.destination_mailbox.casefold() == "inbox"
        )
        if self.source_mailbox == self.destination_mailbox or same_reserved_inbox:
            raise ValueError("source_mailbox and destination_mailbox must differ")


_MAILBOX_LIST_WILDCARDS = frozenset("*%")


@dataclass(frozen=True)
class CreateMailboxCommand:
    account_name: str
    mailbox: str

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        validate_mailbox_name(self.mailbox)
        if _MAILBOX_LIST_WILDCARDS & set(self.mailbox):
            raise ValueError("mailbox must not contain IMAP LIST wildcards '*' or '%'")


@dataclass(frozen=True)
class ArchiveCommand:
    account_name: str
    email_ids: tuple[str, ...]
    source_mailbox: str = "INBOX"

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        _validate_email_ids(self.email_ids)
        validate_mailbox_name(self.source_mailbox)


def _is_message_id_dot_atom(value: str) -> bool:
    """Return whether value is conservative RFC 5322/RFC 6532 dot-atom text."""
    return all(
        part and all(character in _MESSAGE_ID_ATEXT or ord(character) > 0x7F for character in part)
        for part in value.split(".")
    )


def _is_message_id_domain_literal(value: str) -> bool:
    """Return whether value is one simple domain literal without quoting or folding."""
    if len(value) < 3 or not value.startswith("[") or not value.endswith("]"):
        return False
    return all(
        ord(character) > 0x7F or (0x21 <= ord(character) <= 0x7E and character not in "[]\\")
        for character in value[1:-1]
    )


def _is_simple_message_id(value: str) -> bool:
    """Recognize the unambiguous Message-ID subset that is safe to normalize."""
    candidate = value[1:-1] if value.startswith("<") and value.endswith(">") else value
    if "<" in candidate or ">" in candidate or candidate.count("@") != 1:
        return False
    left, right = candidate.split("@")
    return _is_message_id_dot_atom(left) and (_is_message_id_dot_atom(right) or _is_message_id_domain_literal(right))


def normalize_thread_message_ids(value: str) -> str:
    """Add RFC delimiters when value is a simple bare or bracketed Message-ID list.

    More complex historical syntax is preserved verbatim rather than partially
    rewritten. Callers remain responsible for controlled-string validation.
    """
    message_ids = value.split()
    if not message_ids or any(not _is_simple_message_id(message_id) for message_id in message_ids):
        return value
    return " ".join(message_id if message_id.startswith("<") else f"<{message_id}>" for message_id in message_ids)


@dataclass(frozen=True)
class ComposeCommand:
    account_name: str
    recipients: tuple[str, ...]
    subject: str
    body: str | None
    cc: tuple[str, ...] = ()
    bcc: tuple[str, ...] = ()
    html: bool = False
    attachments: tuple[str, ...] = ()
    in_reply_to: str | None = None
    references: str | None = None
    html_body: str | None = field(default=None, kw_only=True)
    reply_to: str | None = field(default=None, kw_only=True)
    from_address: str | None = field(default=None, kw_only=True)

    loaded_attachments: tuple[LoadedAttachment, ...] = field(default=(), kw_only=True, repr=False)

    def validate(self) -> None:
        self._validate_compose()

    def _validate_compose(self, *, allow_recipientless: bool = False) -> None:
        _validate_account_name(self.account_name)
        if self.from_address is not None:
            validate_from_address(self.from_address)
        _validate_recipients((*self.recipients, *self.cc, *self.bcc), allow_empty=allow_recipientless)
        _validate_content(self.subject, self.body, self.attachments, html_body=self.html_body)
        _validate_optional_header("reply_to", self.reply_to)
        _validate_optional_header("in_reply_to", self.in_reply_to)
        _validate_optional_header("references", self.references)
        if self.in_reply_to is not None:
            _validate_optional_header("in_reply_to", normalize_thread_message_ids(self.in_reply_to))
        if self.references is not None:
            _validate_optional_header("references", normalize_thread_message_ids(self.references))


@dataclass(frozen=True)
class SaveToMailboxCommand(ComposeCommand):
    mailbox: str = "Drafts"
    flags: tuple[str, ...] | None = None

    def validate(self) -> None:
        super().validate()
        validate_mailbox_name(self.mailbox)
        if self.flags is not None:
            if any(not isinstance(flag, str) for flag in self.flags):
                raise ValueError("flags must contain strings")
            if len(self.flags) > APPLICATION_LIMITS.flags:
                raise ValueError(f"flags must contain at most {APPLICATION_LIMITS.flags} values")
            for flag in self.flags:
                validate_controlled_string(
                    flag,
                    field_name="flag",
                    maximum_bytes=APPLICATION_LIMITS.flag_bytes,
                    allow_empty=True,
                )


@dataclass(frozen=True)
class DraftAppendCommand(SaveToMailboxCommand):
    """Internal trusted draft APPEND, never accepted directly from MCP."""


@dataclass(frozen=True)
class SaveDraftCommand(ComposeCommand):
    def validate(self) -> None:
        self._validate_compose(allow_recipientless=True)


@dataclass(frozen=True)
class SendCommand(ComposeCommand):
    pass


@dataclass(frozen=True)
class DraftTarget:
    account_name: str
    email_id: str
    expected_revision: str

    def validate(self) -> None:
        _validate_account_name(self.account_name)
        validate_imap_uid(self.email_id, field_name="email_id")
        if not self.expected_revision.startswith("rev1_") or len(self.expected_revision) > MAX_REVISION_CHARS:
            raise DraftConflictError()


ComposeCommandT = TypeVar("ComposeCommandT", bound=ComposeCommand)


@dataclass(frozen=True)
class UpdateDraftCommand(DraftTarget):
    subject: str | None = None
    body: str | None = None
    html_body: str | None = None
    clear_html: bool = False
    recipients: tuple[str, ...] | None = None
    cc: tuple[str, ...] | None = None
    bcc: tuple[str, ...] | None = None
    reply_to: str | None = None
    from_address: str | None = None
    add_attachments: tuple[str, ...] = ()
    remove_attachment_ids: tuple[str, ...] = ()
    loaded_attachments: tuple[LoadedAttachment, ...] = field(default=(), kw_only=True, repr=False)

    def validate(self) -> None:
        super().validate()
        _validate_content(
            self.subject or "",
            self.body if self.body is not None else "",
            self.add_attachments,
            html_body=self.html_body,
        )
        _validate_optional_header("reply_to", self.reply_to)
        if self.from_address is not None:
            validate_from_address(self.from_address)
        _validate_recipients((*(self.recipients or ()), *(self.cc or ()), *(self.bcc or ())), allow_empty=True)
        if len(self.remove_attachment_ids) > APPLICATION_LIMITS.attachments:
            raise ValueError("Too many attachment removal selectors")
        if any(not selector.startswith("outer:") for selector in self.remove_attachment_ids):
            raise ValueError("invalid_attachment: only outer attachment IDs can be removed")
        if not (
            any(
                value is not None
                for value in (
                    self.subject,
                    self.body,
                    self.html_body,
                    self.recipients,
                    self.cc,
                    self.bcc,
                    self.reply_to,
                    self.from_address,
                )
            )
            or self.clear_html
            or self.add_attachments
            or self.remove_attachment_ids
        ):
            raise ValueError("invalid_edit: provide at least one effective draft change")


@dataclass(frozen=True)
class ForwardSourcePart:
    """One retained body part of a forwarded message.

    ``raw_part`` is opaque to the application layer: MIME construction stays in
    the provider adapter, while the application only bounds declared sizes.
    """

    byte_size: int
    raw_part: object


@dataclass(frozen=True)
class ForwardSource:
    """Provider evidence about the message a forward is derived from.

    ``body_text`` is the provider-composed forwarded block (its own quoting
    header plus the original text); the application only prefixes the caller's
    note and never formats the block itself. ``sender`` is retained solely as
    policy evidence so a fresh allowlist can be enforced before SMTP delivery.
    """

    subject: str
    sender: str
    body_text: str
    parts: tuple[ForwardSourcePart, ...]
    # Binds the UID to the mailbox epoch it was read in, for the later mark.
    uidvalidity: int | None = None


@dataclass(frozen=True)
class ForwardCommand(ComposeCommand):
    source_email_id: str = ""
    source_mailbox: str = "INBOX"
    include_attachments: bool = True

    def validate(self) -> None:
        super().validate()
        validate_imap_uid(self.source_email_id, field_name="email_id")
        validate_mailbox_name(self.source_mailbox)
        # Lock the compose fields the forward workflow derives or does not
        # support, so a caller-supplied value is rejected instead of silently
        # overwritten (subject), mislabeling the plain-text block (html), or
        # sharing the attachment budget with forwarded parts (attachments).
        if self.subject:
            raise ValueError("forward subject is derived from the source message and must be empty")
        if self.html or self.html_body is not None:
            raise ValueError("forwarded content is composed as plain text; html is not supported")
        if self.attachments:
            raise ValueError("forward does not accept caller attachments; the source's parts are re-attached")


class MutationAccountAuthority(Protocol):
    def resolve(
        self,
        account_name: str,
        *,
        expected_mode: RuntimeMode | None = None,
    ) -> MutationAccountSnapshot: ...


class MutationProvider(Protocol):
    async def set_flags(
        self,
        command: SetEmailFlagsCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome: ...

    async def set_tags(
        self,
        command: SetEmailTagsCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome: ...

    async def save_to_mailbox(
        self,
        command: SaveToMailboxCommand,
        account: MutationAccountSnapshot,
    ) -> AppendMutationOutcome: ...

    async def delete(
        self,
        command: DeleteCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome: ...

    async def move(
        self,
        command: MoveCommand,
        account: MutationAccountSnapshot,
    ) -> BatchMutationOutcome: ...

    async def create_mailbox(
        self,
        command: CreateMailboxCommand,
        account: MutationAccountSnapshot,
    ) -> MailboxCreationStatus: ...

    async def read_draft(self, target: DraftTarget, mailbox: str, account: MutationAccountSnapshot) -> bytes: ...

    def revise_draft(
        self, raw: bytes, edits: DraftEdits, command: UpdateDraftCommand, account: MutationAccountSnapshot
    ) -> RevisedDraft: ...

    async def write_draft(
        self,
        target: DraftTarget,
        mailbox: str,
        revised: RevisedDraft,
        policy: ComposeCommand,
        account: MutationAccountSnapshot,
    ) -> DraftWriteEvidence: ...

    async def cleanup_draft(
        self, target: DraftTarget, mailbox: str, account: MutationAccountSnapshot
    ) -> DraftCleanupStatus: ...

    async def submit_draft(
        self, raw: bytes, policy: ComposeCommand, account: MutationAccountSnapshot
    ) -> DeliveryMutationOutcome: ...

    async def find_drafts_mailbox(self) -> str: ...

    async def find_archive_mailbox(self, source_mailbox: str) -> str: ...

    async def find_junk_mailbox(self) -> str: ...

    async def send(
        self,
        command: SendCommand,
        account: MutationAccountSnapshot,
    ) -> DeliveryMutationOutcome: ...

    async def save_sent_copy(
        self,
        sent_message: object,
        command: ComposeCommand,
        account: MutationAccountSnapshot,
    ) -> SentCopyMutationOutcome: ...

    async def fetch_forward_source(
        self,
        command: ForwardCommand,
        account: MutationAccountSnapshot,
    ) -> ForwardSource: ...

    async def forward(
        self,
        command: ForwardCommand,
        source: ForwardSource,
        account: MutationAccountSnapshot,
    ) -> DeliveryMutationOutcome: ...

    async def mark_forwarded(
        self,
        command: ForwardCommand,
        source: ForwardSource,
        account: MutationAccountSnapshot,
    ) -> SourceMarkStatus: ...


@dataclass(frozen=True)
class MutationProviderAccess:
    account: MutationAccountSnapshot
    provider: MutationProvider


class MutationProviderFactory(Protocol):
    def open(
        self,
        account_name: str,
        *,
        expected_mode: RuntimeMode,
        purpose: MutationProviderPurpose,
    ) -> MutationProviderAccess: ...


class MutationProjection(Protocol):
    async def invalidate(self, mailboxes: tuple[str, ...]) -> None: ...


class MutationProjectionFactory(Protocol):
    async def open(self, account: MutationAccountSnapshot) -> MutationProjection: ...


def _validate_account_name(account_name: str) -> None:
    validate_controlled_string(
        account_name,
        field_name="account_name",
        maximum_bytes=APPLICATION_LIMITS.account_name_bytes,
    )


def validate_mailbox_name(mailbox: str) -> None:
    validate_controlled_string(
        mailbox,
        field_name="mailbox",
        maximum_bytes=APPLICATION_LIMITS.mailbox_bytes,
    )


def _validate_email_ids(email_ids: tuple[str, ...]) -> None:
    if not email_ids:
        raise ValueError("email_ids must not be empty")
    if len(email_ids) > APPLICATION_LIMITS.mutation_uids:
        raise ValueError(f"email_ids must contain at most {APPLICATION_LIMITS.mutation_uids} values")
    if any(not isinstance(email_id, str) for email_id in email_ids):
        raise ValueError("email_ids must contain strings")
    if len(set(email_ids)) != len(email_ids):
        raise ValueError("email_ids must not contain duplicates")
    for email_id in email_ids:
        validate_imap_uid(email_id, field_name="email_ids item")


def _validate_recipients(recipients: tuple[str, ...], *, allow_empty: bool = False) -> None:
    from email.utils import getaddresses

    if not recipients and not allow_empty:
        raise ValueError("at least one recipient is required")
    if len(recipients) > APPLICATION_LIMITS.recipients:
        raise ValueError(f"recipient batch must contain at most {APPLICATION_LIMITS.recipients} values")
    if any(not isinstance(recipient, str) for recipient in recipients):
        raise ValueError("recipient values must be strings")
    for recipient in recipients:
        validate_controlled_string(
            recipient,
            field_name="recipient value",
            maximum_bytes=APPLICATION_LIMITS.address_bytes,
        )
    if any(len([address for _, address in getaddresses([recipient]) if address]) != 1 for recipient in recipients):
        raise ValueError("each recipient value must contain exactly one email address")


def _validate_content(
    subject: str, body: str | None, attachments: tuple[str, ...], *, html_body: str | None = None
) -> None:
    if body is None and html_body is None:
        raise ValueError("invalid_body: provide body, html_body, or both")
    validate_controlled_string(
        subject,
        field_name="subject",
        maximum_bytes=APPLICATION_LIMITS.subject_bytes,
        allow_empty=True,
    )
    for name, value in (("body", body), ("html_body", html_body)):
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{name} must be a string")
            if len(value.encode("utf-8")) > APPLICATION_LIMITS.body_bytes:
                raise ValueError(f"{name} exceeds {APPLICATION_LIMITS.body_bytes} bytes")
    _validate_attachment_paths(attachments)


def _validate_attachment_paths(attachments: tuple[str, ...]) -> None:
    """Bound caller-supplied attachment paths without touching the filesystem.

    Command validation runs before account authority is known, so it stays
    purely syntactic. The opened authority controls the later bounded load.
    """

    if len(attachments) > APPLICATION_LIMITS.attachments:
        raise ValueError(f"attachments must contain at most {APPLICATION_LIMITS.attachments} paths")
    if any(not isinstance(raw_path, str) for raw_path in attachments):
        raise ValueError("attachment paths must be strings")
    for raw_path in attachments:
        validate_controlled_string(
            raw_path,
            field_name="attachment path",
            maximum_bytes=APPLICATION_LIMITS.attachment_path_bytes,
        )


async def _load_attachment_inputs(
    paths: tuple[str, ...], account: MutationAccountSnapshot
) -> tuple[LoadedAttachment, ...]:
    if not paths:
        return ()
    try:
        return await asyncio.to_thread(
            load_local_attachments,
            paths,
            account.attachment_source_policy,
            maximum_file_bytes=APPLICATION_LIMITS.attachment_bytes,
            maximum_total_bytes=APPLICATION_LIMITS.total_attachment_bytes,
        )
    except FileNotFoundError:
        raise PermissionError("Local attachment could not be opened safely") from None


def _require_attachment_sources(paths: tuple[str, ...], account: MutationAccountSnapshot) -> None:
    if paths:
        account.attachment_source_policy.require_enabled()


async def _prepare_compose_attachments(command: ComposeCommandT, account: MutationAccountSnapshot) -> ComposeCommandT:
    if not command.attachments:
        return command
    return replace(
        command, attachments=(), loaded_attachments=await _load_attachment_inputs(command.attachments, account)
    )


def _forwarded_subject(subject: str) -> str:
    """Return the derived forward subject without stacking a second prefix."""

    return subject if subject.casefold().startswith("fwd:") else f"Fwd: {subject}"


def _forwarded_body(note: str, block: str) -> str:
    """Join the caller's note with the provider-composed forwarded block."""

    return f"{note}\n\n{block}" if note else block


def _validate_forward_source(source: ForwardSource) -> None:
    """Bound in-memory forwarded parts before any delivery.

    ``_load_attachment_inputs`` bounds caller-supplied filesystem paths; forwarded
    parts never touch the filesystem, so their declared sizes are bounded here
    against the same limits. The derived subject and body are validated once,
    by ``ComposeCommand.validate`` on the derived command — not duplicated here.
    """

    if len(source.parts) > APPLICATION_LIMITS.attachments:
        raise ValueError(
            f"forwarded message must contain at most {APPLICATION_LIMITS.attachments} parts; "
            "retry with include_attachments=false to forward the text without them"
        )
    total_size = 0
    for part in source.parts:
        if not isinstance(part.byte_size, int) or isinstance(part.byte_size, bool) or part.byte_size < 0:
            raise ValueError("forwarded part size must be a non-negative integer")
        if part.byte_size > APPLICATION_LIMITS.attachment_bytes:
            raise ValueError(f"a forwarded part exceeds {APPLICATION_LIMITS.attachment_bytes} bytes")
        total_size += part.byte_size
        if total_size > APPLICATION_LIMITS.total_attachment_bytes:
            raise ValueError(f"forwarded parts exceed {APPLICATION_LIMITS.total_attachment_bytes} bytes in total")
    if not isinstance(source.body_text, str):
        raise ValueError("body must be a string")  # noqa: TRY004 - stable validation contract
    if not isinstance(source.subject, str):
        raise ValueError("subject must be a string")  # noqa: TRY004 - stable validation contract
    if not isinstance(source.sender, str):
        raise ValueError("source sender must be a string")  # noqa: TRY004 - stable validation contract


def _validate_forward_sender_policy(
    command: ForwardCommand,
    source: ForwardSource,
    account: MutationAccountSnapshot,
) -> None:
    """Apply the current sender policy without turning a blocked UID into an oracle."""

    from mcp_email_server.config import sender_allowed

    if not sender_allowed(source.sender, list(account.allowed_senders)):
        raise ValueError(f"Failed to fetch email with UID {command.source_email_id}")


def _validate_optional_header(name: str, value: str | None) -> None:
    validate_optional_controlled_string(
        value,
        field_name=name,
        maximum_bytes=APPLICATION_LIMITS.header_bytes,
    )


def _recipient_policy_allows(recipient: str, allowed: tuple[str, ...]) -> bool:
    """Match explicit recipient glob authority; an empty allowlist denies all."""
    # Re-parse the validated single-address value for normalized matching shared
    # by MCP and direct application callers. Input validation still applies to '*'.
    from email.utils import getaddresses
    from fnmatch import fnmatchcase

    from mcp_email_server.config import normalize_address

    if not allowed:
        return False
    addresses = [normalize_address(address) for _, address in getaddresses([recipient]) if address]
    return bool(addresses) and all(
        any(fnmatchcase(address, pattern.lower()) for pattern in allowed) for address in addresses
    )


def _validate_compose_policy(command: ComposeCommand, account: MutationAccountSnapshot) -> None:
    account.sender(command.from_address)
    blocked = [
        recipient
        for recipient in (*command.recipients, *command.cc, *command.bcc)
        if not _recipient_policy_allows(recipient, account.allowed_recipients)
    ]
    if blocked:
        raise RecipientPolicyDeniedError("recipient policy denied one or more addresses")


def _result_limit_error() -> MutationProviderError:
    return MutationProviderError("limit_exceeded: mutation provider result exceeds application limits")


def _validate_result_string(
    value: object,
    *,
    field_name: str,
    maximum_bytes: int,
    allow_empty: bool = False,
) -> str:
    try:
        return validate_controlled_string(
            value,
            field_name=field_name,
            maximum_bytes=maximum_bytes,
            allow_empty=allow_empty,
        )
    except ValueError:
        raise _result_limit_error() from None


def _validate_result_detail(detail: str | None) -> None:
    try:
        validate_optional_controlled_string(
            detail,
            field_name="mutation detail",
            maximum_bytes=APPLICATION_LIMITS.error_detail_bytes,
        )
    except ValueError:
        raise _result_limit_error() from None


def _outcome_payload(outcome: TargetMutationOutcome) -> dict[str, object]:
    return {"target": outcome.target, "status": outcome.status, "detail": outcome.detail}


def _validate_target_outcomes(outcomes: tuple[TargetMutationOutcome, ...]) -> None:
    if len(outcomes) > APPLICATION_LIMITS.warning_items:
        raise _result_limit_error()
    for outcome in outcomes:
        _validate_result_string(
            outcome.target,
            field_name="mutation target",
            maximum_bytes=APPLICATION_LIMITS.address_bytes,
        )
        if outcome.status not in ("succeeded", "failed", "unknown"):
            raise _result_limit_error()
        _validate_result_detail(outcome.detail)


def _validate_result_payload(payload: object) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    try:
        validate_serialized_result(serialized)
    except ValueError:
        raise _result_limit_error() from None


def _validate_batch_result(outcome: BatchMutationOutcome) -> BatchMutationOutcome:
    _validate_target_outcomes(outcome.outcomes)
    _validate_result_payload({
        "outcomes": [_outcome_payload(item) for item in outcome.outcomes],
        "reconciliation_needed": outcome.reconciliation_needed,
    })
    return outcome


def _validate_append_result(outcome: AppendMutationOutcome) -> AppendMutationOutcome:
    if outcome.status not in ("succeeded", "failed", "unknown"):
        raise _result_limit_error()
    _validate_result_string(
        outcome.message_id,
        field_name="message_id",
        maximum_bytes=APPLICATION_LIMITS.header_bytes,
        allow_empty=True,
    )
    if outcome.uid is not None:
        try:
            _validate_email_ids((outcome.uid,))
        except ValueError:
            raise _result_limit_error() from None
    if outcome.mailbox is not None:
        _validate_result_string(
            outcome.mailbox,
            field_name="result mailbox",
            maximum_bytes=APPLICATION_LIMITS.mailbox_bytes,
        )
    _validate_result_detail(outcome.detail)
    _validate_result_payload({
        "status": outcome.status,
        "message_id": outcome.message_id,
        "uid": outcome.uid,
        "mailbox": outcome.mailbox,
        "detail": outcome.detail,
        "reconciliation_needed": outcome.reconciliation_needed,
    })
    return outcome


def _validate_optional_message_id(message_id: str | None) -> None:
    if message_id is None:
        return
    _validate_result_string(
        message_id,
        field_name="message_id",
        maximum_bytes=APPLICATION_LIMITS.header_bytes,
    )


def _validate_delivery_result(outcome: DeliveryMutationOutcome) -> DeliveryMutationOutcome:
    _validate_target_outcomes(outcome.outcomes)
    _validate_optional_message_id(outcome.message_id)
    _validate_result_payload({
        "outcomes": [_outcome_payload(item) for item in outcome.outcomes],
        "message_id": outcome.message_id,
    })
    return outcome


def _validate_sent_copy_result(outcome: SentCopyMutationOutcome) -> SentCopyMutationOutcome:
    if outcome.status not in ("skipped", "succeeded", "failed", "unknown"):
        raise _result_limit_error()
    if outcome.mailbox is not None:
        _validate_result_string(
            outcome.mailbox,
            field_name="sent-copy mailbox",
            maximum_bytes=APPLICATION_LIMITS.mailbox_bytes,
        )
    _validate_result_detail(outcome.detail)
    if outcome.email_id is not None:
        validate_imap_uid(outcome.email_id, field_name="sent-copy email_id")
    return outcome


def _validate_send_result(outcome: SendMutationOutcome) -> SendMutationOutcome:
    _validate_target_outcomes(outcome.delivery)
    _validate_sent_copy_result(outcome.sent_copy)
    _validate_optional_message_id(outcome.message_id)
    _validate_result_payload({
        "delivery": [_outcome_payload(item) for item in outcome.delivery],
        "sent_copy": {
            "status": outcome.sent_copy.status,
            "mailbox": outcome.sent_copy.mailbox,
            "detail": outcome.sent_copy.detail,
        },
        "reconciliation_needed": outcome.reconciliation_needed,
        "message_id": outcome.message_id,
        "source_mark_status": outcome.source_mark_status,
    })
    return outcome


class _MutationWorkflow:
    def __init__(
        self,
        accounts: MutationAccountAuthority,
        providers: MutationProviderFactory,
        projections: MutationProjectionFactory,
    ) -> None:
        self._accounts = accounts
        self._providers = providers
        self._projections = projections

    def _resolve(self, account_name: str) -> MutationAccountSnapshot:
        return self._accounts.resolve(account_name)

    def _open(
        self,
        account: MutationAccountSnapshot,
        *,
        purpose: MutationProviderPurpose = "incoming",
    ) -> MutationProviderAccess:
        return self._providers.open(account.account_name, expected_mode=account.mode, purpose=purpose)

    async def _invalidate(
        self,
        account: MutationAccountSnapshot,
        mailboxes: tuple[str, ...],
    ) -> bool:
        try:
            projection = await self._projections.open(account)
            await projection.invalidate(tuple(dict.fromkeys(mailboxes)))
        except (asyncio.CancelledError, Exception):
            # Projection state is rebuildable and must never overwrite known or
            # ambiguous provider evidence with a misleading mutation failure.
            return False
        return True

    async def _complete_send(
        self,
        account: MutationAccountSnapshot,
        delivery: DeliveryMutationOutcome,
        command: ComposeCommand,
    ) -> SendMutationOutcome:
        """Attach the independent Sent copy to already-authoritative delivery.

        Every submission workflow shares this tail so the ambiguity,
        ``reconciliation_needed``, and reported-identifier semantics have exactly
        one owner.
        """

        def completed(
            sent_copy: SentCopyMutationOutcome,
            *,
            reconciliation_needed: bool = False,
        ) -> SendMutationOutcome:
            """Report the delivery evidence identically on every sent-copy path."""
            return _validate_send_result(
                SendMutationOutcome(
                    delivery.outcomes,
                    sent_copy,
                    reconciliation_needed,
                    message_id=delivery.message_id,
                )
            )

        if not delivery.has_accepted_recipient or delivery.sent_message is None:
            return completed(SentCopyMutationOutcome("skipped"))

        # Saving the copy is a separate provider effect and therefore gets a fresh
        # lifecycle/credential resolution. SMTP delivery is never rewritten.
        try:
            sent_access = self._open(account, purpose="sent-copy")
            require_mutation(sent_access.account.allowed_mutations, "send")
        except Exception:
            # SMTP delivery is already authoritative. Lifecycle or credential
            # failure before opening the independent copy cannot erase it.
            return completed(SentCopyMutationOutcome("failed", detail="sent-copy-unavailable"))
        try:
            sent_copy = await _bounded_provider_effect(
                sent_access.provider.save_sent_copy(delivery.sent_message, command, account)
            )
        except PermissionError:
            return completed(SentCopyMutationOutcome("failed", detail="mutation-policy"))
        except MutationProviderError:
            # Typed APPEND-boundary cancellation is returned by the provider;
            # escaped setup/cancellation happened before APPEND started.
            return completed(SentCopyMutationOutcome("failed", detail="sent-copy-unavailable"))
        except TimeoutError:
            return completed(
                SentCopyMutationOutcome("unknown", detail="provider-timeout"),
                reconciliation_needed=True,
            )
        except asyncio.CancelledError:
            # Provider adapters use typed unknown outcomes once APPEND may have
            # started; an escaped cancellation is therefore pre-effect setup.
            return completed(SentCopyMutationOutcome("failed", detail="sent-copy-unavailable"))
        except Exception:
            # Treat an untyped provider escape conservatively rather than claim
            # that an APPEND definitely did not happen.
            return completed(SentCopyMutationOutcome("unknown", detail="sent-copy"))
        sent_copy = _validate_sent_copy_result(sent_copy)
        reconciliation_needed = False
        if sent_copy.status in ("succeeded", "unknown") and sent_copy.mailbox is not None:
            invalidated = await self._invalidate(sent_access.account, (sent_copy.mailbox,))
            reconciliation_needed = not invalidated
        return completed(sent_copy, reconciliation_needed=reconciliation_needed)

    @staticmethod
    def _require_send_capability(account: MutationAccountSnapshot) -> None:
        if not account.can_send:
            raise MutationProviderError("capability_unavailable: SMTP is not configured for this account")

    @staticmethod
    def _delivery_timeout(command: ComposeCommand) -> SendMutationOutcome:
        recipients = (*command.recipients, *command.cc, *command.bcc)
        return _validate_send_result(
            SendMutationOutcome(
                tuple(TargetMutationOutcome(recipient, "unknown", "provider-timeout") for recipient in recipients),
                SentCopyMutationOutcome("skipped"),
                reconciliation_needed=True,
            )
        )


class SetEmailFlagsService(_MutationWorkflow):
    async def execute(self, command: SetEmailFlagsCommand) -> BatchMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "organize")
        access = self._open(account)
        require_mutation(access.account.allowed_mutations, "organize")
        try:
            outcome = _validate_batch_result(
                await _bounded_provider_effect(access.provider.set_flags(command, access.account))
            )
        except TimeoutError:
            outcome = _validate_batch_result(_timeout_batch(command.email_ids))
        if not outcome.effect_may_have_started:
            return outcome
        invalidated = await self._invalidate(access.account, (command.mailbox,))
        return _validate_batch_result(
            BatchMutationOutcome(
                outcome.outcomes, reconciliation_needed=outcome.reconciliation_needed or not invalidated
            )
        )


class SetEmailTagsService(_MutationWorkflow):
    async def execute(self, command: SetEmailTagsCommand) -> BatchMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "organize")
        # Reject invalid semantic input before provider construction, then use
        # the freshly opened authority snapshot for the actual provider keyword.
        account.tag_registry.resolve(command.tags, require_writable=True)
        access = self._open(account)
        require_mutation(access.account.allowed_mutations, "organize")
        provider_command = replace(
            command,
            tags=access.account.tag_registry.resolve(command.tags, require_writable=True),
        )
        try:
            outcome = _validate_batch_result(
                await _bounded_provider_effect(access.provider.set_tags(provider_command, access.account))
            )
        except TimeoutError:
            outcome = _validate_batch_result(_timeout_batch(command.email_ids))
        if not outcome.effect_may_have_started:
            return outcome
        invalidated = await self._invalidate(access.account, (command.mailbox,))
        return _validate_batch_result(
            BatchMutationOutcome(
                outcome.outcomes,
                reconciliation_needed=outcome.reconciliation_needed or not invalidated,
            )
        )


class MarkReadService:
    """Focused mark-read executor backed by the generic mutable-flag workflow."""

    def __init__(self, set_flags: SetEmailFlagsService) -> None:
        self._set_flags = set_flags

    async def execute(self, command: MarkReadCommand) -> BatchMutationOutcome:
        return await self._set_flags.execute(
            SetEmailFlagsCommand(
                account_name=command.account_name,
                email_ids=command.email_ids,
                operation="add",
                flags=(r"\Seen",),
                mailbox=command.mailbox,
            )
        )


class SaveToMailboxService(_MutationWorkflow):
    async def execute(self, command: SaveToMailboxCommand) -> AppendMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_append_permissions(account.allowed_mutations, command.flags)
        _validate_compose_policy(command, account)
        _require_attachment_sources(command.attachments, account)
        access = self._open(account)
        require_append_permissions(access.account.allowed_mutations, command.flags)
        _validate_compose_policy(command, access.account)
        command = await _prepare_compose_attachments(command, access.account)
        try:
            outcome = _validate_append_result(
                await _bounded_provider_effect(access.provider.save_to_mailbox(command, access.account))
            )
        except TimeoutError:
            outcome = _validate_append_result(
                AppendMutationOutcome(
                    status="unknown",
                    message_id="",
                    mailbox=command.mailbox,
                    detail="provider-timeout",
                    reconciliation_needed=True,
                )
            )
        if outcome.status not in ("succeeded", "unknown"):
            return outcome
        invalidated = await self._invalidate(access.account, (command.mailbox,))
        return _validate_append_result(
            AppendMutationOutcome(
                status=outcome.status,
                message_id=outcome.message_id,
                uid=outcome.uid,
                mailbox=outcome.mailbox,
                detail=outcome.detail,
                reconciliation_needed=outcome.reconciliation_needed or not invalidated,
            )
        )


class SaveDraftService(_MutationWorkflow):
    async def execute(self, command: SaveDraftCommand) -> AppendMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_draft_permissions(account.allowed_mutations, "save")
        _validate_compose_policy(command, account)
        _require_attachment_sources(command.attachments, account)
        access = self._open(account)
        require_draft_permissions(access.account.allowed_mutations, "save")
        _validate_compose_policy(command, access.account)
        _require_attachment_sources(command.attachments, access.account)
        mailbox = access.account.drafts_mailbox
        if mailbox is None:
            mailbox = await _bounded_provider_effect(access.provider.find_drafts_mailbox())
        validate_mailbox_name(mailbox)
        # Discovery is a read; reopen fresh authority before the independent APPEND.
        access = self._open(account)
        require_draft_permissions(access.account.allowed_mutations, "save")
        if access.account.drafts_mailbox != account.drafts_mailbox:
            raise PermissionError("Draft mailbox authority changed; retry")
        _validate_compose_policy(command, access.account)
        command = await _prepare_compose_attachments(command, access.account)
        append = DraftAppendCommand(**vars(command), mailbox=mailbox, flags=(r"\Draft",))
        try:
            outcome = _validate_append_result(
                await _bounded_provider_effect(access.provider.save_to_mailbox(append, access.account))
            )
        except TimeoutError:
            outcome = AppendMutationOutcome(
                "unknown", "", mailbox=mailbox, detail="provider-timeout", reconciliation_needed=True
            )
        if outcome.status in ("succeeded", "unknown"):
            invalidated = await self._invalidate(access.account, (mailbox,))
            outcome = replace(outcome, reconciliation_needed=outcome.reconciliation_needed or not invalidated)
        return _validate_append_result(outcome)


class DeleteService(_MutationWorkflow):
    async def execute(self, command: DeleteCommand) -> BatchMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "delete")
        access = self._open(account)
        require_mutation(access.account.allowed_mutations, "delete")
        try:
            outcome = _validate_batch_result(
                await _bounded_provider_effect(access.provider.delete(command, access.account))
            )
        except TimeoutError:
            outcome = _validate_batch_result(_timeout_batch(command.email_ids))
        if not outcome.effect_may_have_started:
            return outcome
        invalidated = await self._invalidate(access.account, (command.mailbox,))
        return _validate_batch_result(
            BatchMutationOutcome(
                outcome.outcomes, reconciliation_needed=outcome.reconciliation_needed or not invalidated
            )
        )


@dataclass(frozen=True)
class MoveMutationOutcome:
    batch: BatchMutationOutcome
    destination_mailbox: str


class MoveService(_MutationWorkflow):
    async def execute(self, command: MoveCommand) -> MoveMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "organize")
        access = self._open(account)
        require_mutation(access.account.allowed_mutations, "organize")
        if command.destination_role == "junk":
            try:
                destination = await _bounded_provider_effect(access.provider.find_junk_mailbox())
            except TimeoutError:
                raise MutationProviderError("junk mailbox discovery timed out") from None
            command = replace(command, destination_mailbox=destination, destination_role=None)
            command.validate()
            # Discovery does not authorize the subsequent move effect.
            access = self._open(account)
            require_mutation(access.account.allowed_mutations, "organize")
        destination_mailbox = cast(str, command.destination_mailbox)
        try:
            outcome = _validate_batch_result(
                await _bounded_provider_effect(access.provider.move(command, access.account))
            )
        except TimeoutError:
            outcome = _validate_batch_result(_timeout_batch(command.email_ids))
        if outcome.effect_may_have_started:
            invalidated = await self._invalidate(access.account, (command.source_mailbox, destination_mailbox))
            outcome = _validate_batch_result(
                BatchMutationOutcome(
                    outcome.outcomes, reconciliation_needed=outcome.reconciliation_needed or not invalidated
                )
            )
        _validate_result_payload({
            "outcomes": [_outcome_payload(item) for item in outcome.outcomes],
            "reconciliation_needed": outcome.reconciliation_needed,
            "destination_mailbox": destination_mailbox,
        })
        return MoveMutationOutcome(outcome, destination_mailbox)


@dataclass(frozen=True)
class ArchiveMutationOutcome:
    batch: BatchMutationOutcome
    archive_mailbox: str


class ArchiveService(_MutationWorkflow):
    async def execute(self, command: ArchiveCommand) -> ArchiveMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "organize")
        discovery = self._open(account)
        require_mutation(discovery.account.allowed_mutations, "organize")
        try:
            archive_mailbox = await _bounded_provider_effect(
                discovery.provider.find_archive_mailbox(command.source_mailbox)
            )
        except TimeoutError:
            raise MutationProviderError("archive mailbox discovery timed out") from None
        move = MoveCommand(
            account_name=command.account_name,
            email_ids=command.email_ids,
            source_mailbox=command.source_mailbox,
            destination_mailbox=archive_mailbox,
        )
        move.validate()
        # Re-resolve selected-mode authority immediately before the move effect.
        access = self._providers.open(
            command.account_name,
            expected_mode=account.mode,
            purpose="incoming",
        )
        require_mutation(access.account.allowed_mutations, "organize")
        try:
            outcome = _validate_batch_result(await _bounded_provider_effect(access.provider.move(move, access.account)))
        except TimeoutError:
            outcome = _validate_batch_result(_timeout_batch(command.email_ids))
        if outcome.effect_may_have_started:
            invalidated = await self._invalidate(access.account, (command.source_mailbox, archive_mailbox))
            outcome = _validate_batch_result(
                BatchMutationOutcome(
                    outcome.outcomes, reconciliation_needed=outcome.reconciliation_needed or not invalidated
                )
            )
        result = ArchiveMutationOutcome(outcome, archive_mailbox)
        _validate_result_payload({
            "batch": {
                "outcomes": [_outcome_payload(item) for item in outcome.outcomes],
                "reconciliation_needed": outcome.reconciliation_needed,
            },
            "archive_mailbox": archive_mailbox,
        })
        return result


@dataclass(frozen=True)
class CreateMailboxOutcome:
    mailbox: str
    status: MailboxCreationStatus
    reconciliation_needed: bool


class CreateMailboxService(_MutationWorkflow):
    async def execute(self, command: CreateMailboxCommand) -> CreateMailboxOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "organize")
        access = self._open(account)
        require_mutation(access.account.allowed_mutations, "organize")
        status: MailboxCreationStatus
        try:
            status = await _bounded_provider_effect(access.provider.create_mailbox(command, access.account))
        except TimeoutError:
            # CREATE may already have reached the server; never replay.
            status = "unknown"
        if status not in ("created", "already_exists", "unknown"):
            raise MutationProviderError("provider_failure: invalid mailbox creation status")
        outcome = CreateMailboxOutcome(command.mailbox, status, reconciliation_needed=status == "unknown")
        _validate_result_payload({
            "mailbox": outcome.mailbox,
            "status": outcome.status,
            "reconciliation_needed": outcome.reconciliation_needed,
        })
        return outcome


class SendService(_MutationWorkflow):
    async def execute(self, command: SendCommand) -> SendMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "send")
        # In compatibility mode the outgoing open does not itself enforce role
        # presence, so both submission workflows check the same non-secret flag.
        self._require_send_capability(account)
        _validate_compose_policy(command, account)
        _require_attachment_sources(command.attachments, account)
        access = self._open(account, purpose="outgoing")
        require_mutation(access.account.allowed_mutations, "send")
        self._require_send_capability(access.account)
        _validate_compose_policy(command, access.account)
        command = await _prepare_compose_attachments(command, access.account)
        try:
            delivery = _validate_delivery_result(
                await _bounded_provider_effect(access.provider.send(command, access.account))
            )
        except TimeoutError:
            return self._delivery_timeout(command)
        return await self._complete_send(access.account, delivery, command)


class ForwardService(_MutationWorkflow):
    async def execute(self, command: ForwardCommand) -> SendMutationOutcome:
        command.validate()
        account = self._resolve(command.account_name)
        require_mutation(account.allowed_mutations, "send")
        # A forward is a submission: refuse a send-incapable account before the
        # source message is ever logged into, downloaded, or parsed. The flag is
        # non-secret authority evidence, so the outgoing secret stays unresolved
        # until the submission effect itself opens the outgoing provider.
        self._require_send_capability(account)
        _validate_compose_policy(command, account)
        incoming = self._open(account, purpose="incoming")
        require_mutation(incoming.account.allowed_mutations, "send")
        self._require_send_capability(incoming.account)
        _validate_compose_policy(command, incoming.account)
        try:
            source = await _bounded_provider_effect(incoming.provider.fetch_forward_source(command, incoming.account))
        except TimeoutError:
            # Retrieval is a read, not an effect: a forward must never be
            # submitted without the content and parts it was meant to carry.
            raise MutationProviderError("forward source retrieval timed out") from None
        _validate_forward_source(source)
        # The provider blocks disallowed sources before reading their body. Keep
        # the application boundary fail-closed as well if a provider returns
        # evidence that does not satisfy the snapshot used for that read.
        _validate_forward_sender_policy(command, source, incoming.account)
        forwarded = replace(
            command,
            subject=_forwarded_subject(source.subject),
            body=_forwarded_body(command.body or "", source.body_text),
        )
        # The derived command carries the derived subject, so it revalidates
        # through the shared compose contract; ForwardCommand.validate's input
        # locks (empty subject) applied to the caller's own input above.
        ComposeCommand.validate(forwarded)
        # Re-resolve authority immediately before the outgoing submission effect.
        access = self._open(account, purpose="outgoing")
        require_mutation(access.account.allowed_mutations, "send")
        # Protect source privacy before reporting any independently tightened
        # send capability or recipient policy. Otherwise those errors could
        # distinguish a newly blocked retained source from a missing message.
        _validate_forward_sender_policy(forwarded, source, access.account)
        self._require_send_capability(access.account)
        _validate_compose_policy(forwarded, access.account)
        try:
            delivery = _validate_delivery_result(
                await _bounded_provider_effect(access.provider.forward(forwarded, source, access.account))
            )
        except TimeoutError:
            return self._delivery_timeout(forwarded)
        outcome = await self._complete_send(access.account, delivery, forwarded)
        if not delivery.has_accepted_recipient:
            return outcome
        status, projected = await self._mark_source(incoming.account, forwarded, source)
        return _validate_send_result(
            replace(
                outcome,
                source_mark_status=status,
                reconciliation_needed=outcome.reconciliation_needed or status == "unknown" or not projected,
            )
        )

    async def _mark_source(
        self,
        read_account: MutationAccountSnapshot,
        command: ForwardCommand,
        source: ForwardSource,
    ) -> tuple[SourceMarkStatus, bool]:
        """Mark the source of an accepted forward; never raise or resubmit.

        Returns the mark status and whether the metadata projection is consistent.
        """
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            return "skipped", True
        try:
            current = self._resolve(read_account.account_name)
            require_mutation(current.allowed_mutations, "send")
            require_mutation(current.allowed_mutations, "organize")
            access = self._open(read_account, purpose="incoming")
            require_mutation(access.account.allowed_mutations, "send")
            require_mutation(access.account.allowed_mutations, "organize")
            _validate_forward_sender_policy(command, source, access.account)
        except Exception:
            return "skipped", True
        # The UID only names the source on the endpoint it was read from.
        if access.account.incoming_fingerprint != read_account.incoming_fingerprint:
            return "skipped", True
        status: SourceMarkStatus
        try:
            status = await _bounded_provider_effect(access.provider.mark_forwarded(command, source, access.account))
        except PermissionError:
            return "skipped", True
        except (asyncio.CancelledError, MutationProviderError):
            # Classic reports failed during setup and unknown once STORE may have started.
            return "failed", True
        except Exception:
            # An unclassified timeout gives no evidence about STORE.
            status = "unknown"
        if status not in ("succeeded", "unknown"):
            return status, True
        return status, await self._invalidate(access.account, (command.source_mailbox,))


def _draft_update_warnings(written: DraftWriteEvidence, reconcile: bool) -> list[str]:
    if written.candidate_email_id is not None:
        return [DRAFT_CANDIDATE_WARNING]
    if written.status == "succeeded" and written.revision is None:
        return [DRAFT_REREAD_WARNING]
    return [DRAFT_RECONCILE_WARNING] if reconcile else []


class DraftLifecycleService(_MutationWorkflow):
    def __init__(
        self,
        accounts: MutationAccountAuthority,
        providers: MutationProviderFactory,
        projections: MutationProjectionFactory,
    ) -> None:
        super().__init__(accounts, providers, projections)
        self._draft_locks: WeakValueDictionary[tuple[str, str], asyncio.Lock] = WeakValueDictionary()

    def _lock(self, target: DraftTarget) -> asyncio.Lock:
        key = (target.account_name, target.email_id)
        lock = self._draft_locks.get(key)
        if lock is not None and lock.locked():
            raise ValueError("draft_busy: another request is operating on this draft; reconcile its result first")
        if lock is None:
            lock = asyncio.Lock()
            self._draft_locks[key] = lock
        return lock

    async def _drafts(self, account: MutationAccountSnapshot, access: MutationProviderAccess) -> str:
        mailbox = access.account.drafts_mailbox
        if mailbox is None:
            mailbox = await _bounded_provider_effect(access.provider.find_drafts_mailbox())
        validate_mailbox_name(mailbox)
        if (access.account.drafts_mailbox, access.account.incoming_fingerprint) != (
            account.drafts_mailbox,
            account.incoming_fingerprint,
        ):
            raise DraftConflictError()
        return canonical_mailbox(mailbox)

    def _access(self, account: MutationAccountSnapshot, grant: MutationClass) -> MutationProviderAccess:
        action = "update" if grant == "draft" else "send"
        require_draft_permissions(account.allowed_mutations, action)
        access = self._open(account)
        require_draft_permissions(access.account.allowed_mutations, action)
        return access

    async def _cleanup(self, account: MutationAccountSnapshot, target: DraftTarget, mailbox: str) -> DraftCleanupStatus:
        try:
            fresh = self._open(account)
            require_mutation(fresh.account.allowed_mutations, "delete")
            if await self._drafts(account, fresh) != mailbox:
                return "skipped_conflict"
            return await _bounded_provider_effect(fresh.provider.cleanup_draft(target, mailbox, fresh.account))
        except DraftConflictError:
            return "skipped_conflict"
        except TimeoutError:
            return "unknown"
        except (Exception, asyncio.CancelledError):
            return "failed"

    async def update(self, command: UpdateDraftCommand) -> DraftMutationResult:
        command.validate()
        async with self._lock(command):
            return await self._update(command)

    async def _update(self, command: UpdateDraftCommand) -> DraftMutationResult:
        account = self._resolve(command.account_name)
        require_draft_permissions(account.allowed_mutations, "update")
        _require_attachment_sources(command.add_attachments, account)
        access = self._access(account, "draft")
        _require_attachment_sources(command.add_attachments, access.account)
        mailbox = await self._drafts(account, access)
        raw = await _bounded_provider_effect(access.provider.read_draft(command, mailbox, access.account))
        original = draft_addresses(parse_document(raw))
        policy_preview = ComposeCommand(
            account.account_name,
            original.to if command.recipients is None else command.recipients,
            "",
            "",
            cc=original.cc if command.cc is None else command.cc,
            bcc=original.bcc if command.bcc is None else command.bcc,
            from_address=command.from_address or original.sender,
        )
        _validate_compose_policy(policy_preview, access.account)
        source_policy = access.account.attachment_source_policy
        if command.add_attachments:
            current = self._accounts.resolve(command.account_name, expected_mode=account.mode)
            require_draft_permissions(current.allowed_mutations, "update")
            if (current.drafts_mailbox, current.incoming_fingerprint, current.allowed_senders) != (
                access.account.drafts_mailbox,
                access.account.incoming_fingerprint,
                access.account.allowed_senders,
            ):
                raise DraftConflictError()
            _validate_compose_policy(policy_preview, current)
            source_policy = current.attachment_source_policy
            command = replace(
                command,
                add_attachments=(),
                loaded_attachments=await _load_attachment_inputs(command.add_attachments, current),
            )
        revised = access.provider.revise_draft(
            raw,
            DraftEdits(
                subject=command.subject,
                body=command.body,
                html_body=command.html_body,
                clear_html=command.clear_html,
                recipients=command.recipients,
                cc=command.cc,
                bcc=command.bcc,
                reply_to=command.reply_to,
                remove_attachment_ids=command.remove_attachment_ids,
            ),
            command,
            access.account,
        )
        policy = ComposeCommand(
            account.account_name,
            revised.addresses.to,
            "",
            "",
            cc=revised.addresses.cc,
            bcc=revised.addresses.bcc,
            from_address=revised.addresses.sender,
        )
        _validate_recipients(revised.addresses.recipients, allow_empty=True)
        access = self._access(self._accounts.resolve(command.account_name, expected_mode=account.mode), "draft")
        if await self._drafts(account, access) != mailbox:
            raise DraftConflictError()
        _validate_compose_policy(policy, access.account)
        if command.loaded_attachments and access.account.attachment_source_policy != source_policy:
            raise PermissionError("Local attachment source policy changed; retry")
        summary = draft_summary(revised.message)
        message_id = str(revised.message["Message-ID"])
        validate_draft_result_budget(
            summary, mailbox=mailbox, message_id=message_id, previous_email_id=command.email_id
        )
        try:
            written = await _bounded_provider_effect(
                access.provider.write_draft(command, mailbox, revised, policy, access.account)
            )
        except TimeoutError:
            written = DraftWriteEvidence("unknown")
        cleanup: DraftCleanupStatus | None = None
        if written.status == "succeeded":
            if written.replaced:
                cleanup = "replaced"
            elif not written.cleanup_verified:
                cleanup = "skipped_unverified"
            else:
                cleanup = await self._cleanup(account, command, mailbox)
        invalidated = await self._invalidate(account, (mailbox,))
        reconcile = written.revision is None or cleanup not in ("replaced", "deleted") or not invalidated
        return DraftMutationResult(
            **summary.model_dump(),
            previous_email_id=command.email_id,
            status=written.status,
            mailbox=mailbox,
            email_id=written.email_id,
            revision=written.revision,
            message_id=message_id,
            candidate_email_id=written.candidate_email_id,
            cleanup_status=cleanup,
            reconciliation_needed=reconcile,
            warnings=_draft_update_warnings(written, reconcile),
        )

    async def send(self, target: DraftTarget) -> SendMutationOutcome:
        target.validate()
        async with self._lock(target):
            return await self._send(target)

    async def _send(self, target: DraftTarget) -> SendMutationOutcome:
        account = self._resolve(target.account_name)
        require_draft_permissions(account.allowed_mutations, "send")
        self._require_send_capability(account)
        access = self._access(account, "send")
        mailbox = await self._drafts(account, access)
        raw = await _bounded_provider_effect(access.provider.read_draft(target, mailbox, access.account))
        addresses = draft_addresses(parse_document(raw, for_revision=False))
        _validate_recipients(addresses.recipients)
        policy = ComposeCommand(
            account.account_name,
            addresses.to,
            "",
            "",
            cc=addresses.cc,
            bcc=addresses.bcc,
            from_address=addresses.sender,
        )
        outgoing = self._open(account, purpose="outgoing")
        require_draft_permissions(outgoing.account.allowed_mutations, "send")
        if (
            outgoing.account.drafts_mailbox,
            outgoing.account.incoming_fingerprint,
            outgoing.account.allowed_senders,
        ) != (
            access.account.drafts_mailbox,
            access.account.incoming_fingerprint,
            access.account.allowed_senders,
        ):
            raise DraftConflictError()
        _validate_compose_policy(policy, outgoing.account)
        try:
            delivery = _validate_delivery_result(
                await _bounded_provider_effect(outgoing.provider.submit_draft(raw, policy, outgoing.account))
            )
        except TimeoutError:
            return self._delivery_timeout(policy)
        outcome = await self._complete_send(outgoing.account, delivery, policy)
        if not all(item.status == "succeeded" for item in delivery.outcomes):
            # A partly delivered draft is retained: never lose undelivered recipients or replay accepted ones.
            return replace(
                outcome, reconciliation_needed=outcome.reconciliation_needed or delivery.has_accepted_recipient
            )
        cleanup = await self._cleanup(account, target, mailbox)
        invalidated = await self._invalidate(account, (mailbox,))
        return replace(
            outcome,
            draft_cleanup_status=cleanup,
            reconciliation_needed=outcome.reconciliation_needed or cleanup != "deleted" or not invalidated,
        )


@dataclass(frozen=True)
class MutationServices:
    set_flags: SetEmailFlagsService
    set_tags: SetEmailTagsService
    mark_read: MarkReadService
    save_draft: SaveDraftService
    draft_lifecycle: DraftLifecycleService
    save_to_mailbox: SaveToMailboxService
    delete: DeleteService
    move: MoveService
    archive: ArchiveService
    create_mailbox: CreateMailboxService
    send: SendService
    forward: ForwardService

    @classmethod
    def compose(
        cls,
        accounts: MutationAccountAuthority,
        providers: MutationProviderFactory,
        projections: MutationProjectionFactory,
    ) -> MutationServices:
        arguments = (accounts, providers, projections)
        set_flags = SetEmailFlagsService(*arguments)
        return cls(
            set_flags=set_flags,
            set_tags=SetEmailTagsService(*arguments),
            mark_read=MarkReadService(set_flags),
            save_draft=SaveDraftService(*arguments),
            draft_lifecycle=DraftLifecycleService(*arguments),
            save_to_mailbox=SaveToMailboxService(*arguments),
            delete=DeleteService(*arguments),
            move=MoveService(*arguments),
            archive=ArchiveService(*arguments),
            create_mailbox=CreateMailboxService(*arguments),
            send=SendService(*arguments),
            forward=ForwardService(*arguments),
        )
