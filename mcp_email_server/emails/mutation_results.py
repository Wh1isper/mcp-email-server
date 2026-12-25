"""Structured MCP results for composition and draft lifecycle effects."""

from typing import Literal

from pydantic import BaseModel, Field

from mcp_email_server.emails.models import AttachmentDetail

EffectStatus = Literal["succeeded", "failed", "unknown"]
DraftCleanupStatus = Literal["replaced", "deleted", "skipped_conflict", "skipped_unverified", "failed", "unknown"]


class DraftSummary(BaseModel):
    subject: str
    to: list[str]
    cc: list[str] = Field(default_factory=list)
    bcc: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    has_html: bool = False
    attachment_details: list[AttachmentDetail] = Field(default_factory=list)


class DraftMutationResult(DraftSummary):
    status: Literal["succeeded", "unknown"]
    mailbox: str
    email_id: str | None
    message_id: str
    revision: str | None
    previous_email_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    cleanup_status: DraftCleanupStatus | None = Field(default=None, exclude_if=lambda value: value is None)
    reconciliation_needed: bool
    warnings: list[str] = Field(default_factory=list)


class AppendMutationResult(BaseModel):
    status: EffectStatus
    mailbox: str
    email_id: str | None
    message_id: str
    detail: str | None
    reconciliation_needed: bool
    warnings: list[str] = Field(default_factory=list)


class RecipientDelivery(BaseModel):
    status: EffectStatus
    target: str
    detail: str | None


class SentCopyResult(BaseModel):
    status: Literal["skipped", "succeeded", "failed", "unknown"]
    mailbox: str | None
    detail: str | None
    email_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


class SendMutationResult(BaseModel):
    delivery: list[RecipientDelivery]
    message_id: str | None
    sent_copy: SentCopyResult
    draft_cleanup_status: DraftCleanupStatus | None = Field(default=None, exclude_if=lambda value: value is None)
    reconciliation_needed: bool
    warnings: list[str] = Field(default_factory=list)
