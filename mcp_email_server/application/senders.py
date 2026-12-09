"""Configured outbound identities, independent of inbound sender visibility."""

from __future__ import annotations

import re
from fnmatch import fnmatchcase
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from mcp_email_server.application.limits import APPLICATION_LIMITS, contains_c0_or_del, validate_controlled_string


class SenderPolicyDeniedError(PermissionError):
    """The requested outbound identity is not permitted for this account."""


# RFC 5322 dot-atom punctuation, excluding wildcard syntax in concrete senders.
_LOCAL_PUNCTUATION = "!#$%&'+-/=^_`{|}~"
_GLOB_TOKEN = re.compile(r"\[!?(?P<characters>[\w+-]+)\]|[?*]")


def _local_atom(atom: str) -> bool:
    return bool(atom) and all(c.isalnum() or c in _LOCAL_PUNCTUATION or not c.isascii() for c in atom)


def _domain_label(label: str) -> bool:
    return (
        bool(label)
        and not label.startswith("-")
        and not label.endswith("-")
        and all(c.isalnum() or c == "-" for c in label)
    )


def validate_from_address(value: str) -> str:
    error = "from_address must be a single bare email address without display name"
    validate_controlled_string(value, field_name=error, maximum_bytes=APPLICATION_LIMITS.address_bytes)
    local, sep, domain = value.partition("@")
    if (
        not sep
        or any(c.isspace() or not c.isprintable() for c in value)
        or not all(_local_atom(atom) for atom in local.split("."))
        or not all(_domain_label(label) for label in domain.split("."))
    ):
        raise ValueError(error)
    return value


def _example_character(token: re.Match[str]) -> str:
    characters = token.group("characters")
    if characters is not None:
        # fnmatch silently drops reversed ranges. Reject the misconfiguration.
        try:
            re.compile(f"[{characters}]")
        except re.error as exc:
            raise ValueError("Invalid character range in sender pattern") from exc
    return "x"


class AllowedFromAddress(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    address: str = Field(max_length=APPLICATION_LIMITS.address_bytes)
    full_name: str | None = Field(default=None, max_length=APPLICATION_LIMITS.query_bytes)

    @model_validator(mode="before")
    @classmethod
    def expand_shorthand(cls, value: object) -> object:
        return {"address": value} if isinstance(value, str) else value

    @field_validator("address")
    @classmethod
    def validate_pattern(cls, value: str) -> str:
        if contains_c0_or_del(value):
            raise ValueError("Sender pattern must not contain controls")
        pattern = value.strip(" ").lower()
        validate_controlled_string(pattern, field_name="sender pattern", maximum_bytes=APPLICATION_LIMITS.address_bytes)
        # Validate the addr-spec shape with each shell wildcard standing for a letter.
        example = _GLOB_TOKEN.sub(_example_character, pattern)
        validate_from_address(example)
        return pattern

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, name: str | None) -> str | None:
        if name is not None:
            validate_controlled_string(
                name, field_name="sender full_name", maximum_bytes=APPLICATION_LIMITS.query_bytes, allow_empty=True
            )
        return name


def _unique(entries: tuple[AllowedFromAddress, ...]) -> tuple[AllowedFromAddress, ...]:
    if len({entry.address for entry in entries}) != len(entries):
        raise ValueError("Duplicate allowed_from_addresses pattern")
    return entries


SenderEntries = Annotated[
    tuple[AllowedFromAddress, ...], Field(max_length=APPLICATION_LIMITS.policy_entries), AfterValidator(_unique)
]
SENDER_ENTRIES = TypeAdapter[SenderEntries](SenderEntries)  # pyright: ignore[reportArgumentType] - Annotated is a valid Pydantic TypeForm


def environment_sender_entries(raw: str | None) -> tuple[AllowedFromAddress, ...]:
    items = [item for item in raw.split(",") if item.strip(" ")] if raw else ()
    return SENDER_ENTRIES.validate_python(items)


def resolve_sender(
    requested: str | None, primary: str, full_name: str, entries: tuple[AllowedFromAddress, ...]
) -> tuple[str, str]:
    if requested is None:
        return full_name, primary
    normalized = requested.lower()
    for entry in entries:
        if entry.address == normalized:
            return full_name if entry.full_name is None else entry.full_name, requested
    if normalized == primary.lower():
        return full_name, primary
    for entry in entries:
        if fnmatchcase(normalized, entry.address):
            return full_name if entry.full_name is None else entry.full_name, requested
    raise SenderPolicyDeniedError(
        "Sender identity is not allowed; omit from_address, check allowed_from_addresses in list_available_accounts, or ask the user to configure it via CLI/UI"
    )
