import base64
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from importlib.metadata import version
from typing import Annotated, Any, Literal

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.types import BlobResourceContents, CallToolResult, EmbeddedResource, TextContent, ToolAnnotations
from pydantic import Field, ValidationError

from mcp_email_server.application.accounts import AvailableAccount, EffectiveConfiguration
from mcp_email_server.application.limits import (
    APPLICATION_LIMITS,
    validate_serialized_result,
    validate_serialized_result_length,
)
from mcp_email_server.application.metadata import ListEmailMetadataQuery
from mcp_email_server.application.mutations import (
    MUTABLE_EMAIL_FLAGS,
    AppendMutationOutcome,
    ArchiveCommand,
    ArchiveMutationOutcome,
    BatchMutationOutcome,
    CreateMailboxCommand,
    CreateMailboxOutcome,
    DeleteCommand,
    DraftTarget,
    FlagOperation,
    ForwardCommand,
    MarkReadCommand,
    MoveCommand,
    MoveMutationOutcome,
    MutableEmailFlag,
    RecipientPolicyDeniedError,
    SaveDraftCommand,
    SaveToMailboxCommand,
    SendCommand,
    SendMutationOutcome,
    SetEmailFlagsCommand,
    SetEmailTagsCommand,
    TargetMutationOutcome,
    UpdateDraftCommand,
)
from mcp_email_server.application.protocol import (
    ProtocolCommand,
    ProtocolFailure,
    ProtocolRequest,
    ProtocolResult,
    ProtocolStep,
    local_help,
    parse_commands,
)
from mcp_email_server.application.reads import (
    DownloadAttachmentCommand,
    GetEmailContentQuery,
    ListMailboxesQuery,
    validate_attachment_id,
)
from mcp_email_server.application.senders import SenderPolicyDeniedError
from mcp_email_server.emails.headers import DEFAULT_CONTENT_HEADERS, HEADER_NAME_PATTERN
from mcp_email_server.emails.models import (
    AttachmentDownloadResponse,
    AttachmentID,
    CreateMailboxResult,
    EmailContentBatchResponse,
    EmailMetadataPageResponse,
    MailboxInfo,
    OuterAttachmentID,
)
from mcp_email_server.emails.mutation_results import (
    DRAFT_RECONCILE_WARNING,
    DRAFT_REREAD_WARNING,
    SOURCE_MARK_WARNING,
    AppendMutationResult,
    DraftMutationResult,
    DraftSummary,
    RecipientDelivery,
    SendMutationResult,
    SentCopyResult,
)
from mcp_email_server.emails.revision import MAX_REVISION_CHARS, DraftConflictError, MailboxRole, canonical_mailbox
from mcp_email_server.imap_keywords import ImapKeywordTag
from mcp_email_server.runtime import close_application_runtime, get_application_runtime

MAX_IMAP_UID_CHARACTERS = len(str(APPLICATION_LIMITS.maximum_imap_uid))
UidInput = Annotated[str, Field(max_length=MAX_IMAP_UID_CHARACTERS, pattern=r"^[1-9][0-9]*$")]
HeaderNameInput = Annotated[
    str, Field(max_length=APPLICATION_LIMITS.content_header_name_bytes, pattern=HEADER_NAME_PATTERN)
]
AddressInput = Annotated[str, Field(max_length=APPLICATION_LIMITS.address_bytes)]
FromAddressInput = Annotated[
    str | None,
    Field(
        max_length=APPLICATION_LIMITS.address_bytes,
        description="Optional single bare email address without display name (e.g. support@example.com) overriding From and SMTP MAIL FROM. Omit to use the primary email_address. When replying, prefer the matching original address from the original To or Cc headers if permitted by allowed_from_addresses (see list_available_accounts). The matched identity or account supplies the display name.",
    ),
]
AttachmentPathInput = Annotated[str, Field(max_length=APPLICATION_LIMITS.attachment_path_bytes)]
FlagInput = Annotated[str, Field(max_length=APPLICATION_LIMITS.flag_bytes)]
AccountDiscoveryResult = Annotated[
    list[AvailableAccount],
    Field(max_length=APPLICATION_LIMITS.configured_accounts),
]
PolicyDiscoveryResult = Annotated[
    list[str],
    Field(max_length=APPLICATION_LIMITS.policy_entries),
]


def list_effective_accounts() -> list[AvailableAccount]:
    return get_application_runtime().accounts.discover()


async def list_email_metadata(query: ListEmailMetadataQuery) -> EmailMetadataPageResponse:
    return await get_application_runtime().metadata.execute(query)


async def send_email_command(command: SendCommand) -> SendMutationOutcome:
    return await get_application_runtime().mutations.send.execute(command)


async def forward_email_command(command: ForwardCommand) -> SendMutationOutcome:
    return await get_application_runtime().mutations.forward.execute(command)


async def save_to_mailbox_command(command: SaveToMailboxCommand) -> AppendMutationOutcome:
    return await get_application_runtime().mutations.save_to_mailbox.execute(command)


async def delete_emails_command(command: DeleteCommand) -> BatchMutationOutcome:
    return await get_application_runtime().mutations.delete.execute(command)


async def set_email_flags_command(command: SetEmailFlagsCommand) -> BatchMutationOutcome:
    return await get_application_runtime().mutations.set_flags.execute(command)


async def set_email_tags_command(command: SetEmailTagsCommand) -> BatchMutationOutcome:
    return await get_application_runtime().mutations.set_tags.execute(command)


async def mark_read_command(command: MarkReadCommand) -> BatchMutationOutcome:
    return await get_application_runtime().mutations.mark_read.execute(command)


async def move_emails_command(command: MoveCommand) -> MoveMutationOutcome:
    return await get_application_runtime().mutations.move.execute(command)


async def archive_emails_command(command: ArchiveCommand) -> ArchiveMutationOutcome:
    return await get_application_runtime().mutations.archive.execute(command)


async def create_mailbox_command(command: CreateMailboxCommand) -> CreateMailboxOutcome:
    return await get_application_runtime().mutations.create_mailbox.execute(command)


async def _read_mailbox(account_name: str, mailbox: str | None, mailbox_role: MailboxRole | None) -> str:
    if mailbox is not None and mailbox_role is not None:
        raise ValueError("Specify mailbox or mailbox_role, not both")
    if mailbox_role is not None:
        return await get_application_runtime().reads.mailboxes.resolve_role(account_name, mailbox_role)
    return canonical_mailbox("INBOX" if mailbox is None else mailbox)


async def get_email_content_query(query: GetEmailContentQuery) -> EmailContentBatchResponse:
    return await get_application_runtime().reads.content.execute(query)


async def list_mailboxes_query(query: ListMailboxesQuery) -> list[MailboxInfo]:
    return await get_application_runtime().reads.mailboxes.execute(query)


async def download_attachment_command(command: DownloadAttachmentCommand) -> AttachmentDownloadResponse:
    return await get_application_runtime().reads.attachments.execute(command)


async def get_attachment_content_command(command: DownloadAttachmentCommand):
    return await get_application_runtime().reads.attachment_content.execute(command)


def effective_configuration() -> EffectiveConfiguration:
    return get_application_runtime().configuration.execute()


_PUBLIC_SEND_DETAILS = frozenset({
    "not-attempted",
    "provider-timeout",
    "smtp-8bitmime-required",
    "smtp-binarymime-unsupported",
    "smtp-cancelled-before-data",
    "smtp-mime-transport-invalid",
    "smtp-data-rejected",
    "smtp-data-unknown",
    "smtp-mail-cancelled",
    "smtp-mail-rejected",
    "smtp-mail-unavailable",
    "smtp-recipient-rejected",
    "smtp-session-lost-before-data",
    "smtp-utf8-unsupported",
})
_PUBLIC_APPEND_DETAILS = frozenset({
    "append-unknown",
    "provider-timeout",
    "utf8-append-unsupported",
})


def _ordered_target_sections(
    outcomes: tuple[TargetMutationOutcome, ...],
    *,
    detail_allowlist: frozenset[str] | None = None,
    include_failed_detail: bool = False,
    include_unknown_detail: bool,
) -> list[str]:
    """Format contiguous statuses without reordering input-aligned outcomes."""
    sections: list[str] = []
    current_status: str | None = None
    current_targets: list[str] = []
    for item in outcomes:
        if item.status != current_status and current_targets:
            sections.append(f"{current_status}: {', '.join(current_targets)}")
            current_targets = []
        current_status = item.status
        target = item.target
        include_detail = (include_failed_detail and item.status == "failed") or (
            include_unknown_detail and item.status == "unknown"
        )
        detail_is_allowed = detail_allowlist is None or item.detail in detail_allowlist
        if include_detail and item.detail is not None and detail_is_allowed:
            target = f"{target} ({item.detail})"
        current_targets.append(target)
    if current_targets:
        sections.append(f"{current_status}: {', '.join(current_targets)}")
    return sections


def _tagged_batch_result(outcome: BatchMutationOutcome) -> str:
    sections = _ordered_target_sections(outcome.outcomes, include_unknown_detail=True)
    if outcome.reconciliation_needed:
        sections.append("warning: reconciliation needed")
    return "; ".join(sections)


def _send_result(outcome: SendMutationOutcome) -> SendMutationResult:
    warnings = ["Reconcile provider state before retrying."] if outcome.reconciliation_needed else []
    if outcome.source_mark_status in ("failed", "unknown"):
        warnings.append(SOURCE_MARK_WARNING)
    return SendMutationResult(
        delivery=[
            RecipientDelivery(
                status=item.status,
                target=item.target,
                detail=item.detail if item.detail in _PUBLIC_SEND_DETAILS else None,
            )
            for item in outcome.delivery
        ],
        draft_cleanup_status=outcome.draft_cleanup_status,
        message_id=None if any(item.status == "unknown" for item in outcome.delivery) else outcome.message_id,
        sent_copy=SentCopyResult(
            status=outcome.sent_copy.status,
            email_id=outcome.sent_copy.email_id,
            mailbox=outcome.sent_copy.mailbox,
            detail=outcome.sent_copy.detail if outcome.sent_copy.detail in _PUBLIC_APPEND_DETAILS else None,
        ),
        source_mark_status=outcome.source_mark_status,
        reconciliation_needed=outcome.reconciliation_needed,
        warnings=warnings,
    )


@asynccontextmanager
async def _application_lifespan(_server: FastMCP) -> AsyncIterator[dict[str, object]]:
    try:
        yield {}
    finally:
        with anyio.CancelScope(shield=True):
            await close_application_runtime()


def _protocol_tool_result(result: ProtocolResult) -> CallToolResult:
    return CallToolResult(
        isError=result.status != "completed",
        content=[TextContent(type="text", text=result.model_dump_json())],
        structuredContent=result.model_dump(mode="json"),
    )


async def _execute_protocol_request(request: ProtocolRequest) -> CallToolResult:
    try:
        parsed = parse_commands(request)
        if parsed[0].name == "HELP":
            return _protocol_tool_result(local_help(request.protocol, parsed[0]))
    except (ProtocolFailure, UnicodeError) as exc:
        return _protocol_tool_result(
            ProtocolResult(
                results=[ProtocolStep(index=index) for index in range(len(request.commands))],
                error=str(exc) if isinstance(exc, ProtocolFailure) else "invalid_input: invalid Unicode",
            )
        )
    service = get_application_runtime().protocol_commands
    if service is None:
        return _protocol_tool_result(ProtocolResult(error="protocol_unavailable: execution service is unavailable"))
    return _protocol_tool_result(await service.execute(request))


def _preserve_tool_text(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name in {"list_emails_metadata", "get_emails_content", "get_attachment_content", "download_attachment"}:
        if arguments.get("mailbox") is not None and arguments.get("mailbox_role") is not None:
            raise ValueError("Specify mailbox or mailbox_role, not both")
        fields = ("mailbox",)
    elif name in {"save_draft", "update_draft"}:
        fields = ("body", "html_body", "reply_to", "from_address")
        fields += ("subject",) if name == "update_draft" else ("in_reply_to", "references")
    else:
        return arguments
    # FastMCP JSON-preparses nullable strings, including exact text such as "null".
    # UTF-8 bytes bypass that preparse and Pydantic decodes them as strings before validation.
    return {
        key: value.encode() if key in fields and isinstance(value, str) else value for key, value in arguments.items()
    }


class EmailMCP(FastMCP):
    """Keep legacy coercion unchanged while validating exact selectors and protocol input."""

    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            if tool.name == "email_command":
                tool.inputSchema = ProtocolRequest.model_json_schema()
                tool.outputSchema = ProtocolResult.model_json_schema()
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]):  # pyright: ignore[reportIncompatibleMethodOverride] - MCP supports CallToolResult, SDK annotation omits it
        if name != "email_command":
            if name in {"send_email", "forward_email", "save_to_mailbox", "save_draft", "update_draft"}:
                if "recipients" in arguments:
                    raise ValueError("invalid_input: recipients was renamed to to; no changes made")
                if name != "forward_email" and "html" in arguments:
                    raise ValueError("invalid_input: html was replaced by html_body; no changes made")
            if name == "update_draft" and {"mailbox", "mailbox_role", "flags"} & arguments.keys():
                raise ValueError("update_draft uses the resolved Drafts mailbox and fixed Draft flag")
            if name == "send_draft" and arguments.keys() - {"account_name", "email_id", "expected_revision"}:
                raise ValueError("send_draft accepts only account_name, email_id, and expected_revision")
            if name in {"get_attachment_content", "download_attachment"}:
                # FastMCP would coerce a string such as "null" into an omitted selector.
                validate_attachment_id(arguments.get("attachment_id"))
            return await super().call_tool(name, _preserve_tool_text(name, arguments))
        try:
            request = ProtocolRequest.model_validate(arguments)
        except ValidationError:
            # SDK validation errors include original input. Never echo message data.
            return _protocol_tool_result(
                ProtocolResult(
                    error='invalid_input: use the email_command schema; call commands=[{"command":"HELP"}] for examples'
                )
            )
        return await _execute_protocol_request(request)


mcp = EmailMCP("email", lifespan=_application_lifespan)
# FastMCP 1.x does not expose its low-level server version in the constructor.
mcp._mcp_server.version = version("mcp-email-server")  # pyright: ignore[reportPrivateUsage]

_READ_ONLY_LOCAL = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
_READ_ONLY_REMOTE = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)
_NONDESTRUCTIVE_REMOTE_MUTATION = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=True,
)
_IDEMPOTENT_REMOTE_MUTATION = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)
_DESTRUCTIVE_REMOTE_MUTATION = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=True,
)
_FILESYSTEM_WRITE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=True,
)


@mcp.resource(
    "email://{account_name}",
    description="Return stable non-secret discovery capabilities for one configured account.",
)
async def get_account(account_name: str) -> AvailableAccount | None:
    return get_application_runtime().accounts.discover_one(account_name)


@mcp.tool(
    description=(
        "List configured accounts as stable non-secret capability records. Check "
        "allowed_from_addresses for permitted sender identities (empty means primary email_address only). Use accounts with can_receive=true for mail reads and can_send=true for send_email and forward_email. If the result is "
        "empty, ask the user to run `mcp-email-server ui` or the user-operated CLI; never ask for credentials "
        "in chat. save_draft requires draft; update_draft requires draft and delete; send_draft requires can_send "
        "and delete. can_send reflects SMTP configuration and the send grant, not whether a specific recipient "
        "passes list_allowed_recipients."
    ),
    annotations=_READ_ONLY_LOCAL,
)
async def list_available_accounts() -> AccountDiscoveryResult:
    return list_effective_accounts()


@mcp.tool(
    description=(
        "List the configured semantic IMAP tags for one account. The name and description support natural-language "
        "selection; writable is false unless explicitly enabled in the account configuration."
    ),
    annotations=_READ_ONLY_LOCAL,
)
async def list_email_tags(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
) -> list[ImapKeywordTag]:
    return list(get_application_runtime().metadata.list_tags(account_name))


@mcp.tool(
    description=(
        "List email metadata (email_id, subject, sender, to, cc, date) without body content. "
        "Time filtering and ordering use provider INTERNALDATE; the returned date is the message's RFC 5322 Date header. "
        "subject is a substring filter (IMAP SUBJECT). has_attachment is a MIME heuristic filter. "
        "Use get_emails_content with the returned email_id to read body content or attachment filenames."
    ),
    annotations=_READ_ONLY_REMOTE,
)
async def list_emails_metadata(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    page: Annotated[
        int,
        Field(default=1, ge=1, description="The page number to retrieve (starting from 1)."),
    ] = 1,
    page_size: Annotated[
        int,
        Field(default=10, ge=1, le=100, description="The number of emails to retrieve per page."),
    ] = 10,
    before: Annotated[
        datetime | None,
        Field(
            default=None,
            description=(
                "Filter to messages whose provider INTERNALDATE is earlier than this timezone-aware datetime "
                "(exclusive); any UTC offset is accepted and normalized to UTC."
            ),
        ),
    ] = None,
    since: Annotated[
        datetime | None,
        Field(
            default=None,
            description=(
                "Filter to messages whose provider INTERNALDATE is equal to or later than this timezone-aware "
                "datetime (inclusive); any UTC offset is accepted and normalized to UTC."
            ),
        ),
    ] = None,
    subject: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.query_bytes,
            description="Filter emails by subject.",
        ),
    ] = None,
    from_address: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.address_bytes,
            description="Filter emails by sender address.",
        ),
    ] = None,
    to_address: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.address_bytes,
            description="Filter emails by recipient address.",
        ),
    ] = None,
    order: Annotated[
        Literal["asc", "desc"],
        Field(
            default=None,
            description="Sort matching emails by provider INTERNALDATE: oldest first (`asc`) or newest first (`desc`).",
        ),
    ] = "desc",
    mailbox: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="Exact mailbox name; defaults to INBOX when mailbox_role is omitted.",
        ),
    ] = None,
    mailbox_role: Annotated[
        MailboxRole | None,
        Field(description="Resolve a mailbox by role. Mutually exclusive with mailbox."),
    ] = None,
    seen: Annotated[
        bool | None,
        Field(default=None, description="Filter by read status: True=read, False=unread, None=all."),
    ] = None,
    flagged: Annotated[
        bool | None,
        Field(default=None, description="Filter by flagged/starred status: True=flagged, False=unflagged, None=all."),
    ] = None,
    answered: Annotated[
        bool | None,
        Field(default=None, description="Filter by replied status: True=replied, False=not replied, None=all."),
    ] = None,
    body: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.query_bytes,
            description="Search for text in the email body (IMAP BODY).",
        ),
    ] = None,
    text: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.query_bytes,
            description="Search for text in the entire message — headers and body (IMAP TEXT).",
        ),
    ] = None,
    has_attachment: Annotated[
        bool | None,
        Field(
            default=None,
            description="Filter by attachment presence: True=has attachment, False=none, None=all "
            "(multipart/mixed heuristic; may miss inline images or yield false positives).",
        ),
    ] = None,
    semantic_tags: Annotated[
        list[FlagInput] | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.flags,
            description="Configured semantic tag names to match.",
        ),
    ] = None,
    tag_match: Annotated[
        Literal["all", "any"],
        Field(default="all", description="Require all requested tags or at least any one requested tag."),
    ] = "all",
) -> EmailMetadataPageResponse:
    return await list_email_metadata(
        ListEmailMetadataQuery(
            account_name=account_name,
            page=page,
            page_size=page_size,
            before=before,
            since=since,
            subject=subject,
            from_address=from_address,
            to_address=to_address,
            order=order,
            mailbox=await _read_mailbox(account_name, mailbox, mailbox_role),
            seen=seen,
            flagged=flagged,
            answered=answered,
            body=body,
            text=text,
            has_attachment=has_attachment,
            semantic_tags=tuple(semantic_tags or ()),
            tag_match=tag_match,
        )
    )


@mcp.tool(
    description=(
        "Get the plain-text body, optional HTML body, reply-thread headers, selected top-level headers, and any "
        "direct calendar events of one or more emails by email_id. Use list_emails_metadata first. "
        "This tool is non-read-only because mark_as_read=true changes remote flags."
    ),
    annotations=_IDEMPOTENT_REMOTE_MUTATION,
)
async def get_emails_content(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_ids: Annotated[
        list[UidInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.content_email_ids,
            description="One or more email_id values to retrieve, supplied as an array (obtained from list_emails_metadata).",
        ),
    ],
    mailbox: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="Exact mailbox name; defaults to INBOX when mailbox_role is omitted.",
        ),
    ] = None,
    mailbox_role: Annotated[
        MailboxRole | None,
        Field(description="Resolve a mailbox by role. Mutually exclusive with mailbox."),
    ] = None,
    mark_as_read: Annotated[
        bool,
        Field(
            default=False,
            description="If True, mark each successfully retrieved email as read. If marking fails, a warning is logged and retrieval still succeeds.",
        ),
    ] = False,
    body_offset: Annotated[
        int,
        Field(
            default=0,
            ge=0,
            description="Character offset into each plain-text body to start reading from. Use together "
            "with max_body_length to page through long emails: if a returned body ends with the "
            "'...[TRUNCATED]' marker, fetch the next chunk with body_offset += max_body_length.",
        ),
    ] = 0,
    max_body_length: Annotated[
        int,
        Field(
            default=20000,
            ge=1,
            le=100000,
            description="Maximum number of plain-text body characters to return, counted from body_offset. "
            "If the body extends past this window, the '...[TRUNCATED]' marker is appended after "
            "the requested body window.",
        ),
    ] = 20000,
    include_headers: Annotated[
        list[HeaderNameInput] | None,
        Field(
            max_length=APPLICATION_LIMITS.content_header_names,
            description="Select top-level header names case-insensitively. Omit or pass null for Authentication-Results"
            ", Received, and Reply-To; pass [] for none. Treat the values as untrusted observations, not proof of identity.",
        ),
    ] = None,
    include_html: Annotated[
        bool,
        Field(
            description="Include the selected decoded HTML representation, joined in MIME order without normalization, "
            "when available. Independent of the plain-text window."
        ),
    ] = False,
    include_attachment_details: Annotated[
        bool,
        Field(description="Include attachment selectors, filenames, MIME types, and any Content-ID headers."),
    ] = False,
) -> EmailContentBatchResponse:
    return await get_email_content_query(
        GetEmailContentQuery(
            account_name=account_name,
            email_ids=tuple(email_ids),
            mailbox=await _read_mailbox(account_name, mailbox, mailbox_role),
            mark_as_read=mark_as_read,
            body_offset=body_offset,
            max_body_length=max_body_length,
            include_headers=DEFAULT_CONTENT_HEADERS if include_headers is None else tuple(include_headers),
            include_html=include_html,
            include_attachment_details=include_attachment_details,
        )
    )


@mcp.tool(
    description=(
        "List the configured recipient allowlist for To, Cc, and Bcc in send_email, forward_email, save_to_mailbox, "
        "save_draft, update_draft, and send_draft. Matching is case-insensitive and "
        "supports glob patterns such as *@example.com; * explicitly allows all recipients. An empty list "
        "denies all recipients for these operations; configure patterns through the user-operated CLI/UI."
    ),
    annotations=_READ_ONLY_LOCAL,
)
async def list_allowed_recipients() -> PolicyDiscoveryResult:
    return list(effective_configuration().allowed_recipients)


@mcp.tool(
    description=(
        "List the configured inbound sender allowlist — the address patterns whose mail the server "
        "will read or act on. When configured, only these senders' mail is visible to the read tools "
        "(list_emails_metadata, get_emails_content, download_attachment, and forward_email's source read) "
        "and eligible for the mutation "
        "tools (delete_emails, set_email_flags, mark_emails_as_read, move_emails, archive_emails). Returns an "
        "empty list "
        "when unrestricted."
    ),
    annotations=_READ_ONLY_LOCAL,
)
async def list_allowed_senders() -> PolicyDiscoveryResult:
    return list(effective_configuration().allowed_senders)


@mcp.tool(
    description=(
        "Send one email using the specified account. Supports reply threading. Partial or ambiguous SMTP "
        "delivery reports per-recipient succeeded/failed/unknown status and reports the independent Sent-copy "
        "outcome separately; ambiguous effects are not retried automatically. The response names the delivered "
        "message's RFC Message-Id once the provider accepts the message data, and reports no identifier for an "
        "ambiguous delivery."
    ),
    annotations=_NONDESTRUCTIVE_REMOTE_MUTATION,
)
async def send_email(
    account_name: Annotated[
        str,
        Field(
            max_length=APPLICATION_LIMITS.account_name_bytes,
            description="The name of the email account to send from.",
        ),
    ],
    to: Annotated[
        list[AddressInput],
        Field(min_length=1, max_length=APPLICATION_LIMITS.recipients, description="Addresses for the To header only."),
    ],
    subject: Annotated[
        str,
        Field(max_length=APPLICATION_LIMITS.subject_bytes, description="The subject of the email."),
    ],
    body: Annotated[str | None, Field(max_length=APPLICATION_LIMITS.body_bytes, description="Plain-text body.")] = None,
    html_body: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.body_bytes,
            description="HTML body. Provide either body, html_body, or both for multipart/alternative.",
        ),
    ] = None,
    cc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of CC email addresses."),
    ] = None,
    bcc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of BCC email addresses."),
    ] = None,
    attachments: Annotated[
        list[AttachmentPathInput] | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.attachments,
            description="Files on the server host to attach, subject to local attachment policy. Use absolute paths when multiple allowed directories apply.",
        ),
    ] = None,
    in_reply_to: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.header_bytes,
            description="Message-ID of the email being replied to. Simple IDs may be bare or bracketed; bare IDs gain RFC angle brackets during composition.",
        ),
    ] = None,
    references: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.header_bytes,
            description="Space-separated Message-IDs for the thread chain. Simple IDs may be bare or bracketed; bare IDs gain RFC angle brackets during composition. Usually includes in_reply_to plus ancestors.",
        ),
    ] = None,
    reply_to: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.header_bytes,
            description="Email address to set as the Reply-To header. When set, email clients will reply to this address instead of the From address.",
        ),
    ] = None,
    from_address: FromAddressInput = None,
) -> SendMutationResult:
    try:
        outcome = await send_email_command(
            SendCommand(
                account_name=account_name,
                from_address=from_address,
                recipients=tuple(to),
                subject=subject,
                body=body,
                cc=tuple(cc or ()),
                bcc=tuple(bcc or ()),
                html_body=html_body,
                attachments=tuple(attachments or ()),
                in_reply_to=in_reply_to,
                references=references,
                reply_to=reply_to,
            )
        )
    except SenderPolicyDeniedError as exc:
        raise ValueError(str(exc)) from exc
    except RecipientPolicyDeniedError as exc:
        raise ValueError(
            "Recipient(s) not in allowlist; configure allowed recipients through the user-operated CLI/UI "
            "before sending or saving. An empty allowlist denies all recipients."
        ) from exc
    return _send_result(outcome)


@mcp.tool(
    description=(
        "Forward an existing message to new recipients using the specified account. The source message is read "
        "over IMAP first: if it cannot be read, the call fails before any SMTP session is opened, so a forward is "
        "never delivered without the content it was supposed to carry. The subject is derived from the source as "
        "'Fwd: <original subject>' without stacking a second prefix, the caller's note is placed above a "
        "plain-text forwarded block re-composed from the source's parsed text body, and the source's attachments "
        "are re-attached with their original MIME types unless include_attachments is false. Partial or ambiguous "
        "SMTP delivery reports per-recipient succeeded/failed/unknown status and reports the independent "
        "Sent-copy outcome separately; ambiguous effects are not retried automatically. The response names the "
        "delivered message's RFC Message-Id once the provider accepts the message data, and reports no "
        "identifier for an ambiguous delivery. Forwarding requires send. After SMTP accepts at least one "
        "recipient, the server adds the IMAP keyword $Forwarded to the source only with organize and a mailbox "
        "that supports it. The independent source_mark_status is skipped without organize; it does not change "
        "the delivery result or depend on configured semantic tags."
    ),
    annotations=_NONDESTRUCTIVE_REMOTE_MUTATION,
)
async def forward_email(
    account_name: Annotated[
        str,
        Field(
            max_length=APPLICATION_LIMITS.account_name_bytes,
            description="The name of the email account to forward from.",
        ),
    ],
    email_id: Annotated[UidInput, Field(description="UID of the source message to forward.")],
    to: Annotated[
        list[AddressInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.recipients,
            description="A list of addresses that receive the forwarded message.",
        ),
    ],
    source_mailbox: Annotated[
        str,
        Field(
            default="INBOX",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The mailbox that contains the source message.",
        ),
    ] = "INBOX",
    body: Annotated[
        str,
        Field(
            default="",
            max_length=APPLICATION_LIMITS.body_bytes,
            description="An optional note placed above the forwarded content.",
        ),
    ] = "",
    cc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of CC email addresses."),
    ] = None,
    bcc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of BCC email addresses."),
    ] = None,
    include_attachments: Annotated[
        bool,
        Field(default=True, description="Whether to re-attach the source message's attachments."),
    ] = True,
    from_address: FromAddressInput = None,
) -> SendMutationResult:
    try:
        outcome = await forward_email_command(
            ForwardCommand(
                account_name=account_name,
                from_address=from_address,
                recipients=tuple(to),
                subject="",
                body=body,
                cc=tuple(cc or ()),
                bcc=tuple(bcc or ()),
                source_email_id=email_id,
                source_mailbox=source_mailbox,
                include_attachments=include_attachments,
            )
        )
    except SenderPolicyDeniedError as exc:
        raise ValueError(str(exc)) from exc
    except RecipientPolicyDeniedError as exc:
        raise ValueError(
            "Recipient(s) not in allowlist; configure allowed recipients through the user-operated CLI/UI "
            "before sending or saving. An empty allowlist denies all recipients."
        ) from exc
    return _send_result(outcome)


@mcp.tool(
    description="Compose an email and save it to an IMAP folder (e.g., Drafts). "
    "Shares recipient, body, attachment, reply_to, and threading parameters with send_email; "
    "adds mailbox and flags. "
    "Default folder is Drafts with \\Draft and \\Seen flags. "
    "Pure IMAP operation — works without SMTP configuration. An ambiguous APPEND is reported as unknown "
    "and is not retried automatically.",
    annotations=_NONDESTRUCTIVE_REMOTE_MUTATION,
)
async def save_to_mailbox(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    to: Annotated[
        list[AddressInput],
        Field(min_length=1, max_length=APPLICATION_LIMITS.recipients, description="Addresses for the To header only."),
    ],
    subject: Annotated[
        str,
        Field(max_length=APPLICATION_LIMITS.subject_bytes, description="The subject of the email."),
    ],
    body: Annotated[str | None, Field(max_length=APPLICATION_LIMITS.body_bytes, description="Plain-text body.")] = None,
    html_body: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.body_bytes,
            description="HTML body. Provide either body, html_body, or both for multipart/alternative.",
        ),
    ] = None,
    mailbox: Annotated[
        str,
        Field(
            default="Drafts",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The IMAP folder to save to (e.g., 'Drafts', 'INBOX.Drafts', 'Templates').",
        ),
    ] = "Drafts",
    cc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of CC email addresses."),
    ] = None,
    bcc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of BCC email addresses."),
    ] = None,
    attachments: Annotated[
        list[AttachmentPathInput] | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.attachments,
            description="Files on the server host to attach, subject to local attachment policy. Use absolute paths when multiple allowed directories apply.",
        ),
    ] = None,
    in_reply_to: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.header_bytes,
            description="Message-ID of the email being replied to. Simple IDs may be bare or bracketed; bare IDs gain RFC angle brackets during composition.",
        ),
    ] = None,
    references: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.header_bytes,
            description="Space-separated Message-IDs for the thread chain. Simple IDs may be bare or bracketed; bare IDs gain RFC angle brackets during composition.",
        ),
    ] = None,
    flags: Annotated[
        list[FlagInput] | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.flags,
            description=r"IMAP flags to set on the message. Defaults to ['\Draft', '\Seen']. Common flags: '\Draft', '\Seen', '\Flagged'.",
        ),
    ] = None,
    reply_to: Annotated[
        str | None, Field(max_length=APPLICATION_LIMITS.header_bytes, description="Optional Reply-To header.")
    ] = None,
    from_address: FromAddressInput = None,
) -> AppendMutationResult:
    try:
        outcome = await save_to_mailbox_command(
            SaveToMailboxCommand(
                account_name=account_name,
                from_address=from_address,
                recipients=tuple(to),
                subject=subject,
                body=body,
                mailbox=mailbox,
                cc=tuple(cc or ()),
                bcc=tuple(bcc or ()),
                html_body=html_body,
                attachments=tuple(attachments or ()),
                in_reply_to=in_reply_to,
                references=references,
                reply_to=reply_to,
                flags=tuple(flags) if flags is not None else None,
            )
        )
    except SenderPolicyDeniedError as exc:
        raise ValueError(str(exc)) from exc
    except RecipientPolicyDeniedError as exc:
        raise ValueError(
            "Recipient(s) not in allowlist; configure allowed recipients through the user-operated CLI/UI "
            "before sending or saving. An empty allowlist denies all recipients."
        ) from exc
    return AppendMutationResult(
        status=outcome.status,
        mailbox=outcome.mailbox or mailbox,
        email_id=outcome.uid,
        message_id=outcome.message_id,
        detail=outcome.detail if outcome.detail in _PUBLIC_APPEND_DETAILS else None,
        reconciliation_needed=outcome.reconciliation_needed,
        warnings=["Reconcile provider state before retrying."] if outcome.reconciliation_needed else [],
    )


@mcp.tool(
    description="Compose and save an unsent draft to the configured drafts mailbox or unique special-use Drafts mailbox. Requires draft permission, not append or send. Recipients may be omitted; supplied recipients obey the recipient allowlist. The Draft flag is fixed; no arbitrary target or flags. If saved without a revision, read the stored draft instead of repeating the save.",
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True),
)
async def save_draft(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    subject: Annotated[
        str,
        Field(max_length=APPLICATION_LIMITS.subject_bytes, description="The subject of the email."),
    ],
    body: Annotated[str | None, Field(max_length=APPLICATION_LIMITS.body_bytes, description="Plain-text body.")] = None,
    html_body: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.body_bytes,
            description="HTML body. Provide either body, html_body, or both for multipart/alternative.",
        ),
    ] = None,
    to: Annotated[
        list[AddressInput] | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.recipients,
            description="Optional draft recipients; supplied addresses obey the recipient allowlist.",
        ),
    ] = None,
    cc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of CC email addresses."),
    ] = None,
    bcc: Annotated[
        list[AddressInput] | None,
        Field(default=None, max_length=APPLICATION_LIMITS.recipients, description="A list of BCC email addresses."),
    ] = None,
    attachments: Annotated[
        list[AttachmentPathInput] | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.attachments,
            description="Files on the server host to attach, subject to local attachment policy. Use absolute paths when multiple allowed directories apply.",
        ),
    ] = None,
    in_reply_to: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.header_bytes,
            description="Message-ID of the email being replied to. Simple IDs may be bare or bracketed; bare IDs gain RFC angle brackets during composition.",
        ),
    ] = None,
    references: Annotated[
        str | None,
        Field(
            default=None,
            max_length=APPLICATION_LIMITS.header_bytes,
            description="Space-separated Message-IDs for the thread chain. Simple IDs may be bare or bracketed; bare IDs gain RFC angle brackets during composition.",
        ),
    ] = None,
    reply_to: Annotated[
        str | None, Field(max_length=APPLICATION_LIMITS.header_bytes, description="Optional Reply-To header.")
    ] = None,
    from_address: FromAddressInput = None,
) -> DraftMutationResult:
    try:
        outcome = await get_application_runtime().mutations.save_draft.execute(
            SaveDraftCommand(
                account_name=account_name,
                from_address=from_address,
                recipients=tuple(to or ()),
                subject=subject,
                body=body,
                cc=tuple(cc or ()),
                bcc=tuple(bcc or ()),
                html_body=html_body,
                attachments=tuple(attachments or ()),
                in_reply_to=in_reply_to,
                references=references,
                reply_to=reply_to,
            )
        )
    except SenderPolicyDeniedError as exc:
        raise ValueError(str(exc)) from exc
    if outcome.status == "failed":
        raise ValueError(f"draft_save_failed: {outcome.detail or 'provider rejected the draft'}")
    summary = outcome.draft_summary or DraftSummary(
        subject=subject, to=to or [], cc=cc or [], bcc=bcc or [], has_html=html_body is not None
    )
    warnings = []
    if outcome.status == "succeeded" and outcome.revision is None:
        warnings.append(DRAFT_REREAD_WARNING)
    elif outcome.reconciliation_needed:
        warnings.append(DRAFT_RECONCILE_WARNING)
    return DraftMutationResult(
        **summary.model_dump(),
        status=outcome.status,
        mailbox=outcome.mailbox or "",
        email_id=outcome.uid,
        message_id=outcome.message_id,
        revision=outcome.revision,
        reconciliation_needed=outcome.reconciliation_needed,
        warnings=warnings,
    )


DraftRevisionInput = Annotated[
    str,
    Field(
        max_length=MAX_REVISION_CHARS,
        description="Opaque revision from save_draft, update_draft, or get_emails_content.",
    ),
]
DraftRecipientEdit = Annotated[
    list[AddressInput] | None,
    Field(max_length=APPLICATION_LIMITS.recipients, description="Omit to preserve, [] to clear."),
]


@mcp.tool(
    description=(
        "Revise one verified draft without discarding unchanged MIME, attachments, or headers. "
        "Requires draft and delete permissions. Read with mailbox_role='drafts', include_html=True and "
        "include_attachment_details=True when editing rich text or attachments. A conflict requires a fresh read. "
        "If an acknowledged write returns candidate_email_id, read it to verify content instead of repeating the write. "
        "Reconcile unknown outcomes before retrying."
    ),
    annotations=_DESTRUCTIVE_REMOTE_MUTATION,
)
async def update_draft(
    account_name: Annotated[str, Field(max_length=APPLICATION_LIMITS.account_name_bytes)],
    email_id: UidInput,
    expected_revision: DraftRevisionInput,
    subject: Annotated[str | None, Field(max_length=APPLICATION_LIMITS.subject_bytes)] = None,
    body: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.body_bytes,
            description="New plain text; omit to preserve. When the draft already has both forms, edit both together.",
        ),
    ] = None,
    html_body: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.body_bytes,
            description="New HTML; omit to preserve. Read with include_html=true before editing both forms.",
        ),
    ] = None,
    clear_html: Annotated[
        bool, Field(description="Convert to plain text; unavailable when this would remove related inline media.")
    ] = False,
    to: DraftRecipientEdit = None,
    cc: DraftRecipientEdit = None,
    bcc: DraftRecipientEdit = None,
    reply_to: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.header_bytes,
            description='Set the outbound Reply-To; pass "" to clear, or omit to preserve.',
        ),
    ] = None,
    from_address: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.address_bytes,
            description="Use a permitted bare sender address. Omit to preserve the draft's existing From header.",
        ),
    ] = None,
    add_attachments: Annotated[
        list[AttachmentPathInput] | None,
        Field(
            max_length=APPLICATION_LIMITS.attachments,
            description="Files on the server host to attach, subject to local attachment policy. Use absolute paths when multiple allowed directories apply.",
        ),
    ] = None,
    remove_attachment_ids: Annotated[
        list[OuterAttachmentID] | None,
        Field(
            max_length=APPLICATION_LIMITS.attachments, description="outer:<n> attachment IDs from the current draft."
        ),
    ] = None,
) -> DraftMutationResult:
    try:
        return await get_application_runtime().mutations.draft_lifecycle.update(
            UpdateDraftCommand(
                account_name,
                email_id,
                expected_revision,
                subject=subject,
                body=body,
                html_body=html_body,
                clear_html=clear_html,
                recipients=None if to is None else tuple(to),
                cc=None if cc is None else tuple(cc),
                bcc=None if bcc is None else tuple(bcc),
                reply_to=reply_to,
                from_address=from_address,
                add_attachments=tuple(add_attachments or ()),
                remove_attachment_ids=tuple(remove_attachment_ids or ()),
            )
        )
    except DraftConflictError as exc:
        raise DraftConflictError(email_id) from exc


@mcp.tool(
    description=(
        "Send the exact verified draft and remove it only after SMTP accepts it for all recipients. "
        "Requires send and delete permissions. Supply the revision from the Drafts mailbox. "
        "A delivery status of succeeded means SMTP server acceptance, not remote inbox verification. "
        "SMTP delivery, the optional Sent copy, and draft cleanup are independent; reconcile uncertain results."
    ),
    annotations=_DESTRUCTIVE_REMOTE_MUTATION,
)
async def send_draft(
    account_name: Annotated[str, Field(max_length=APPLICATION_LIMITS.account_name_bytes)],
    email_id: UidInput,
    expected_revision: DraftRevisionInput,
) -> SendMutationResult:
    try:
        return _send_result(
            await get_application_runtime().mutations.draft_lifecycle.send(
                DraftTarget(account_name, email_id, expected_revision)
            )
        )
    except DraftConflictError as exc:
        raise DraftConflictError(email_id) from exc


@mcp.tool(
    description=(
        "Delete one or more emails by email_id using target-scoped UID EXPUNGE. Use list_emails_metadata first. "
        "Partial or ambiguous effects report per-ID succeeded/failed/unknown status and are not retried automatically."
    ),
    annotations=_DESTRUCTIVE_REMOTE_MUTATION,
)
async def delete_emails(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_ids: Annotated[
        list[UidInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.mutation_uids,
            description="List of email_id to delete (obtained from list_emails_metadata).",
        ),
    ],
    mailbox: Annotated[
        str,
        Field(
            default="INBOX",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The mailbox to delete emails from.",
        ),
    ] = "INBOX",
) -> str:
    outcome = await delete_emails_command(DeleteCommand(account_name, tuple(email_ids), mailbox))
    succeeded = outcome.targets("succeeded")
    if len(succeeded) == len(email_ids) and not outcome.reconciliation_needed:
        return f"Successfully deleted {len(succeeded)} email(s)"
    return f"Delete result [{_tagged_batch_result(outcome)}]"


@mcp.tool(
    description=(
        "Add or remove approved IMAP flags on one or more emails by email_id. Supported flags are \\Seen, "
        "\\Flagged, \\Answered, and \\Draft; \\Deleted and provider-specific keywords are not supported. "
        "Use list_emails_metadata first. Partial or ambiguous effects report per-ID succeeded/failed/unknown "
        "status and are not retried automatically."
    ),
    annotations=_IDEMPOTENT_REMOTE_MUTATION,
)
async def set_email_flags(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_ids: Annotated[
        list[UidInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.mutation_uids,
            description="List of email_id values whose flags should be changed.",
        ),
    ],
    operation: Annotated[
        FlagOperation,
        Field(description="Whether to add or remove every supplied flag."),
    ],
    flags: Annotated[
        list[MutableEmailFlag],
        Field(
            min_length=1,
            max_length=len(MUTABLE_EMAIL_FLAGS),
            description="Unique approved flags to add or remove: \\Seen, \\Flagged, \\Answered, or \\Draft.",
        ),
    ],
    mailbox: Annotated[
        str,
        Field(
            default="INBOX",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The mailbox containing the emails.",
        ),
    ] = "INBOX",
) -> str:
    outcome = await set_email_flags_command(
        SetEmailFlagsCommand(account_name, tuple(email_ids), operation, tuple(flags), mailbox)
    )
    succeeded = outcome.targets("succeeded")
    if len(succeeded) == len(email_ids) and not outcome.reconciliation_needed:
        verb, preposition = ("added", "to") if operation == "add" else ("removed", "from")
        return f"Successfully {verb} {', '.join(flags)} {preposition} {len(succeeded)} email(s)"
    return f"Set-flags result [{_tagged_batch_result(outcome)}]"


@mcp.tool(
    description=(
        "Add or remove configured writable semantic tags on emails. Only semantic names are accepted; "
        "standard flags and unrelated provider keywords are preserved."
    ),
    annotations=_IDEMPOTENT_REMOTE_MUTATION,
)
async def set_email_tags(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_ids: Annotated[
        list[UidInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.mutation_uids,
            description="List of email_id values whose tags should be changed.",
        ),
    ],
    operation: Annotated[
        Literal["add", "remove"],
        Field(description="Whether to add or remove every supplied semantic tag."),
    ],
    tags: Annotated[
        list[FlagInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.flags,
            description="Configured writable semantic tag names.",
        ),
    ],
    mailbox: Annotated[
        str,
        Field(
            default="INBOX",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The mailbox containing the emails.",
        ),
    ] = "INBOX",
) -> str:
    outcome = await set_email_tags_command(
        SetEmailTagsCommand(
            account_name=account_name,
            email_ids=tuple(email_ids),
            operation=operation,
            tags=tuple(tags),
            mailbox=mailbox,
        )
    )
    succeeded = outcome.targets("succeeded")
    if len(succeeded) == len(email_ids) and not outcome.reconciliation_needed:
        action = "added" if operation == "add" else "removed"
        return f"Successfully {action} configured tags on {len(succeeded)} email(s)"
    return f"Set-tags result [{_tagged_batch_result(outcome)}]"


@mcp.tool(
    description=(
        "Mark one or more emails as read by email_id. This is the common-workflow equivalent of adding \\Seen "
        "with set_email_flags. Use list_emails_metadata first. Partial or ambiguous effects report per-ID "
        "succeeded/failed/unknown status and are not retried automatically."
    ),
    annotations=_IDEMPOTENT_REMOTE_MUTATION,
)
async def mark_emails_as_read(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_ids: Annotated[
        list[UidInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.mutation_uids,
            description="List of email_id to mark as read (obtained from list_emails_metadata).",
        ),
    ],
    mailbox: Annotated[
        str,
        Field(
            default="INBOX",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The mailbox containing the emails.",
        ),
    ] = "INBOX",
) -> str:
    outcome = await mark_read_command(MarkReadCommand(account_name, tuple(email_ids), mailbox))
    succeeded = outcome.targets("succeeded")
    if len(succeeded) == len(email_ids) and not outcome.reconciliation_needed:
        return f"Successfully marked {len(succeeded)} email(s) as read"
    return f"Mark-read result [{_tagged_batch_result(outcome)}]"


@mcp.tool(
    description=(
        "Move emails between IMAP folders using UIDs from list_emails_metadata in source_mailbox. "
        "Specify exactly one of destination_mailbox or destination_role='junk' to discover the Junk folder "
        "via \\Junk, then common names. Missing or ambiguous discovery requires an explicit destination; "
        "no folder is created. To restore from Junk, list it again for current UIDs and move to INBOX with "
        "that explicit source_mailbox. This requests a move, not guaranteed spam training or reporting. "
        "Partial or ambiguous effects report per-ID succeeded/failed/unknown status and are not retried."
    ),
    annotations=_DESTRUCTIVE_REMOTE_MUTATION,
)
async def move_emails(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_ids: Annotated[
        list[UidInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.mutation_uids,
            description="List of email_id to move (obtained from list_emails_metadata).",
        ),
    ],
    destination_mailbox: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="Exact destination mailbox. Omit only when destination_role='junk' is supplied.",
        ),
    ] = None,
    source_mailbox: Annotated[
        str,
        Field(
            default="INBOX",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="Mailbox in which email_ids were listed; UIDs are not transferable across mailboxes.",
        ),
    ] = "INBOX",
    destination_role: Annotated[
        Literal["junk"] | None,
        Field(description="Discover the Junk destination. Mutually exclusive with destination_mailbox."),
    ] = None,
) -> str:
    outcome = await move_emails_command(
        MoveCommand(account_name, tuple(email_ids), source_mailbox, destination_mailbox, destination_role)
    )
    succeeded = outcome.batch.targets("succeeded")
    if len(succeeded) == len(email_ids) and not outcome.batch.reconciliation_needed:
        return f"Successfully moved {len(succeeded)} email(s) to {outcome.destination_mailbox}"
    placement = f"; mailbox: {outcome.destination_mailbox}" if destination_role is not None else ""
    return f"Move result [{_tagged_batch_result(outcome.batch)}{placement}]"


@mcp.tool(
    description="Archive one or more emails by moving them to the account's Archive folder, "
    "auto-detected via the RFC 6154 \\Archive flag (falling back to common names like Archive or "
    "[Gmail]/All Mail). Use list_emails_metadata first. Partial or ambiguous effects report per-ID "
    "succeeded/failed/unknown status and are not retried automatically.",
    annotations=_DESTRUCTIVE_REMOTE_MUTATION,
)
async def archive_emails(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_ids: Annotated[
        list[UidInput],
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.mutation_uids,
            description="List of email_id to archive (obtained from list_emails_metadata).",
        ),
    ],
    mailbox: Annotated[
        str,
        Field(
            default="INBOX",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The source mailbox containing the emails.",
        ),
    ] = "INBOX",
) -> str:
    outcome = await archive_emails_command(ArchiveCommand(account_name, tuple(email_ids), mailbox))
    succeeded = outcome.batch.targets("succeeded")
    if len(succeeded) == len(email_ids) and not outcome.batch.reconciliation_needed:
        return f"Successfully archived {len(succeeded)} email(s) to {outcome.archive_mailbox}"
    return f"Archive result [{_tagged_batch_result(outcome.batch)}; mailbox: {outcome.archive_mailbox}]"


@mcp.tool(
    description="List available mailboxes/folders for an email account. Returns folder names, hierarchy delimiters, and flags. Useful for discovering folder names before moving emails.",
    annotations=_READ_ONLY_REMOTE,
)
async def list_mailboxes(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    pattern: Annotated[
        str,
        Field(
            default="*",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="IMAP LIST pattern. Use '*' for all folders, 'INBOX.*' for INBOX children.",
        ),
    ] = "*",
    reference: Annotated[
        str,
        Field(
            default="",
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="IMAP LIST reference name (namespace prefix). Usually empty.",
        ),
    ] = "",
) -> list[MailboxInfo]:
    return await list_mailboxes_query(
        ListMailboxesQuery(account_name=account_name, pattern=pattern, reference=reference)
    )


@mcp.tool(
    description="Create one mailbox/folder by its exact server name, including the hierarchy delimiter "
    "reported by list_mailboxes (for example 'Archive/Projects' or 'INBOX.Projects'). Requires the "
    "organize permission. Idempotent: an existing mailbox reports already_exists without changes. "
    "Parent levels are created only if the server does so itself. An unknown status is not retried "
    "automatically; verify with list_mailboxes.",
    annotations=_IDEMPOTENT_REMOTE_MUTATION,
)
async def create_mailbox(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    mailbox: Annotated[
        str,
        Field(
            min_length=1,
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="Exact mailbox name to create; must not contain the LIST wildcards '*' or '%' "
            "or end with the server's hierarchy delimiter.",
        ),
    ],
) -> CreateMailboxResult:
    outcome = await create_mailbox_command(CreateMailboxCommand(account_name, mailbox))
    return CreateMailboxResult(
        mailbox=outcome.mailbox, status=outcome.status, reconciliation_needed=outcome.reconciliation_needed
    )


@mcp.tool(
    description=(
        "Read one email attachment as an MCP embedded binary resource without writing a local file. "
        "This independent transfer mode requires enable_attachment_content=true."
    ),
    annotations=_READ_ONLY_REMOTE,
)
async def get_attachment_content(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_id: Annotated[
        UidInput,
        Field(description="The email ID obtained from list_emails_metadata or get_emails_content."),
    ],
    attachment_name: Annotated[
        str,
        Field(
            max_length=APPLICATION_LIMITS.attachment_path_bytes,
            description="The attachment filename shown in the message's attachments list.",
        ),
    ],
    mailbox: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The mailbox containing the email.",
        ),
    ] = None,
    attachment_id: Annotated[
        AttachmentID | None,
        Field(description="Exact selector from this email's attachment_details. Must match the supplied filename."),
    ] = None,
    mailbox_role: Annotated[
        MailboxRole | None,
        Field(
            description="Resolve a mailbox role instead of specifying mailbox. Defaults to INBOX when both are omitted."
        ),
    ] = None,
) -> CallToolResult:
    payload = await get_attachment_content_command(
        DownloadAttachmentCommand(
            account_name=account_name,
            email_id=email_id,
            attachment_name=attachment_name,
            mailbox=mailbox,
            mailbox_role=mailbox_role,
            attachment_id=attachment_id,
        )
    )
    base64_length = 4 * ((len(payload.content) + 2) // 3)
    try:
        validate_serialized_result_length(base64_length)
    except ValueError:
        raise ValueError("serialized attachment content exceeds the global result limit") from None

    uri = f"email-attachment://content/{secrets.token_urlsafe(18)}"
    resource = BlobResourceContents.model_validate({
        "uri": uri,
        "mimeType": payload.mime_type,
        "blob": base64.b64encode(payload.content).decode("ascii"),
    })
    embedded = EmbeddedResource.model_validate({
        "type": "resource",
        "resource": resource,
        "_meta": {
            "filename": payload.attachment_name,
            "size": len(payload.content),
        },
    })
    result = CallToolResult(content=[embedded])
    try:
        validate_serialized_result(result.model_dump_json(by_alias=True, exclude_none=True).encode("utf-8"))
    except ValueError:
        raise ValueError("serialized attachment content exceeds the global result limit") from None
    return result


@mcp.tool(
    description="Download an email attachment. By default it is saved with a safe randomized name under the current user's Downloads/mcp-email-server directory; an explicit destination path remains supported. This feature must be explicitly enabled in settings (enable_attachment_download=true) due to security considerations.",
    annotations=_FILESYSTEM_WRITE,
)
async def download_attachment(
    account_name: Annotated[
        str, Field(max_length=APPLICATION_LIMITS.account_name_bytes, description="The name of the email account.")
    ],
    email_id: Annotated[
        str,
        Field(
            max_length=MAX_IMAP_UID_CHARACTERS,
            description="The email ID (obtained from list_emails_metadata or get_emails_content).",
        ),
    ],
    attachment_name: Annotated[
        str,
        Field(
            max_length=APPLICATION_LIMITS.attachment_path_bytes,
            description="The name of the attachment to download (as shown in the attachments list).",
        ),
    ],
    save_path: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.attachment_path_bytes,
            description="Optional exact destination path. Omit it to use a safe randomized filename under the current user's Downloads/mcp-email-server directory. Relative explicit paths are resolved against the server process working directory.",
        ),
    ] = None,
    mailbox: Annotated[
        str | None,
        Field(
            max_length=APPLICATION_LIMITS.mailbox_bytes,
            description="The mailbox to search in (default: INBOX).",
        ),
    ] = None,
    attachment_id: Annotated[
        AttachmentID | None,
        Field(description="Exact selector from this email's attachment_details. Must match the supplied filename."),
    ] = None,
    mailbox_role: Annotated[
        MailboxRole | None,
        Field(
            description="Resolve a mailbox role instead of specifying mailbox. Defaults to INBOX when both are omitted."
        ),
    ] = None,
) -> AttachmentDownloadResponse:
    return await download_attachment_command(
        DownloadAttachmentCommand(
            account_name=account_name,
            email_id=email_id,
            attachment_name=attachment_name,
            save_path=save_path,
            mailbox=mailbox,
            mailbox_role=mailbox_role,
            attachment_id=attachment_id,
        )
    )


@mcp.tool(
    description=(
        "Execute IMAP or SMTP primitives when a focused email tool does not cover the operation. "
        "Existing tools, including create_mailbox, remain the simpler policy-aware route. "
        'Start with commands=[{"command":"HELP"}] or HELP UID COPY for local syntax and examples; no account is needed for help. '
        "Execution requires account_name and user-enabled allow_protocol_commands with compatible policy. "
        "Commands run in order on one automatically authenticated connection; state lasts only for this call. "
        "For example SELECT a mailbox, then UID COPY known UIDs to an existing destination. "
        "Put APPEND/DATA message content in data, never in command lines. No login commands, passwords, hosts, "
        "shell scripts or local paths. Stops on the first error. Inspect every result: prior effects may exist "
        "and unknown completion must not be replayed automatically. HELP lists supported syntax; server "
        "CAPABILITY alone does not imply client support for arbitrary extensions."
    ),
    annotations=_DESTRUCTIVE_REMOTE_MUTATION,
)
async def email_command(
    commands: Annotated[list[ProtocolCommand], Field(min_length=1, max_length=20)],
    account_name: str | None = None,
    protocol: Literal["imap", "smtp"] = "imap",
) -> CallToolResult:
    """The MCP boundary bypasses SDK string coercion only for this tool."""
    return await _execute_protocol_request(
        ProtocolRequest(account_name=account_name, protocol=protocol, commands=commands)
    )
