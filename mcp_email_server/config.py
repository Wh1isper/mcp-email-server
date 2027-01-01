from __future__ import annotations

import contextlib
import datetime
import fnmatch
import os
import shutil
import tempfile
import tomllib
from collections.abc import Iterable
from email.utils import getaddresses, parseaddr
from pathlib import Path
from typing import Any, Literal, TypeGuard
from zoneinfo import ZoneInfo

import tomli_w
from pydantic import BaseModel, Field, PrivateAttr, SecretStr, SerializationInfo, field_serializer, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

from mcp_email_server import keyring_store
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.mutation_policy import (
    DEFAULT_ALLOWED_MUTATIONS,
    MutationClass,
    parse_mutations,
    validate_mutations,
)
from mcp_email_server.application.senders import SenderEntries, environment_sender_entries
from mcp_email_server.attachment_sources import (
    AttachmentSourcePolicy,
    LocalAttachmentAccess,
    normalize_source_directories,
    parse_local_attachment_access,
    parse_source_directories_json,
)
from mcp_email_server.bootstrap import (
    Bootstrap,
    Mode,
    _materialize_bootstrap_locked,
    assert_legacy_writable,
    bootstrap_file_lock,
    process_bootstrap,
    read_bootstrap,
)
from mcp_email_server.imap_keywords import ImapKeywordAccount, ImapKeywordTag
from mcp_email_server.log import logger
from mcp_email_server.sent_copy import SentCopyDecision, resolve_sent_copy
from mcp_email_server.windows_security import (
    atomic_write_private,
    ensure_private_parent,
    windows_security_supported,
)

DEFAULT_CONFIG_PATH = "~/.config/mcp-email-server/config.toml"
LEGACY_CONFIG_PATH = "~/.config/zerolib/mcp_email_server/config.toml"
CredentialStorage = Literal["auto", "keyring", "plaintext"]
_VALID_CREDENTIAL_STORAGE_MODES: tuple[CredentialStorage, ...] = ("auto", "keyring", "plaintext")
_BOOTSTRAP_FIELDS = {
    "bootstrap_version",
    "bootstrap_revision",
    "mode",
    "managed_selection",
    "managed_db_location",
}


class LegacyCredentialMigrationLoadError(ValueError):
    """Stored legacy configuration could not be loaded inside its transaction."""


class LegacyCredentialMigrationStoreError(ValueError):
    """Legacy credential migration could not commit its configuration and cleanup."""


def _is_credential_storage_mode(value: str) -> TypeGuard[CredentialStorage]:
    return value in _VALID_CREDENTIAL_STORAGE_MODES


# Set by Settings.load_for_migration() around construction so __init__ can skip
# env-composited state (override pickup, env-account injection, allowlist/bool env
# reads) and always attempt keyring resolution regardless of credential_storage.
_MIGRATION_LOAD = False


def _parse_bool_env(value: str | None, default: bool = False) -> bool:
    """Parse boolean value from environment variable."""
    if value is None:
        return default
    return value.lower() in ("true", "1", "yes", "on")


ImapNonAsciiSearchMode = Literal["literal", "quoted", "auto"]
ImapNonAsciiSearchEncoding = Literal["literal", "quoted"]
_IMAP_NON_ASCII_SEARCH_MODES = frozenset({"literal", "quoted", "auto"})
# QQ Mail mis-parses ``UID SEARCH CHARSET UTF-8 SUBJECT {n}`` synchronizing
# literals. A quoted UTF-8 string on the same CHARSET command matches. Other
# hosts, including the Exchange case from #178 and the literal framing from
# #230, keep synchronizing literals unless an operator opts into quoted mode.
_QQ_IMAP_SEARCH_HOST = "imap.qq.com"


def imap_non_ascii_search_mode() -> ImapNonAsciiSearchMode:
    """Return the process default for non-ASCII IMAP SEARCH text.

    Unset means ``auto``. An account field overrides this value when present.
    """

    raw = os.getenv("MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH")
    if raw is None:
        return "auto"
    mode = raw.strip().casefold()
    if mode not in _IMAP_NON_ASCII_SEARCH_MODES:
        raise ValueError("MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH must be one of: literal, quoted, auto")
    if mode == "literal":
        return "literal"
    if mode == "quoted":
        return "quoted"
    return "auto"


def resolve_imap_non_ascii_search(
    host: str,
    configured: ImapNonAsciiSearchMode | None,
) -> ImapNonAsciiSearchEncoding:
    """Resolve literal versus quoted non-ASCII SEARCH text for one IMAP host."""

    mode = imap_non_ascii_search_mode() if configured is None else configured
    if mode == "auto":
        normalized = host.strip().rstrip(".").casefold()
        return "quoted" if normalized == _QQ_IMAP_SEARCH_HOST else "literal"
    return mode


ImapSearchMode = Literal["server", "local"]
_IMAP_SEARCH_MODES = frozenset({"server", "local"})
_ALIBABA_IMAP_SEARCH_HOSTS = frozenset({"imap.qiye.aliyun.com", "imap.mxhichina.com"})


def imap_search_mode(host: str = "") -> ImapSearchMode:
    """Resolve the process default for subject, from, and to header search.

    An explicit environment value overrides the host default. When unset,
    use local metadata for the known Alibaba Mail hosts and IMAP SEARCH
    elsewhere. An explicit account setting takes precedence over both.
    """

    raw = os.getenv("MCP_EMAIL_SERVER_IMAP_SEARCH_MODE")
    if raw is None:
        normalized = host.strip().rstrip(".").casefold()
        return "local" if normalized in _ALIBABA_IMAP_SEARCH_HOSTS else "server"
    mode = raw.strip().casefold()
    if mode not in _IMAP_SEARCH_MODES:
        raise ValueError("MCP_EMAIL_SERVER_IMAP_SEARCH_MODE must be one of: server, local")
    if mode == "local":
        return "local"
    return "server"


def normalize_address(raw: str) -> str:
    """Extract and normalize a bare email address for case-insensitive comparison.

    "Alice <Alice@Example.com>" -> "alice@example.com"; "" -> "". ``parseaddr`` is lenient,
    so non-address input yields a token that will not equal a real configured address.
    """
    _, addr = parseaddr(raw)
    return addr.strip().lower()


def sender_allowed(sender: str, patterns: list[str]) -> bool:
    """Return True if exactly one sender address matches any allowlist pattern.

    An empty allowlist allows everyone. When an allowlist is configured, malformed, empty, or
    multi-address From headers fail closed rather than relying on parser leniency.
    """
    if not patterns:
        return True

    addrs = [addr.strip().lower() for _name, addr in getaddresses([sender]) if addr.strip()]
    if len(addrs) != 1:
        return False

    return any(fnmatch.fnmatchcase(addrs[0], pattern.lower()) for pattern in patterns)


def normalize_recipient_patterns(raw: Iterable[str]) -> list[str]:
    """Normalize exact addresses and bare glob patterns without losing glob syntax.

    Display-name addresses retain legacy address extraction. Bare patterns must
    not go through ``parseaddr``, which can discard bracket expressions.
    """
    return normalize_pattern_list(
        value if any(char in value for char in "*?[") and "<" not in value else normalize_address(value)
        for value in raw
    )


def normalize_pattern_list(raw: Iterable[str]) -> list[str]:
    """Lowercase, strip, de-duplicate (order-preserving). Glob characters are preserved."""
    return list(dict.fromkeys(p.strip().lower() for p in raw if p.strip()))


def compose_legacy_attachment_source_policy(mode: object, directories: object) -> AttachmentSourcePolicy:
    raw_mode = os.getenv("MCP_EMAIL_SERVER_LOCAL_ATTACHMENT_ACCESS")
    raw_directories = os.getenv("MCP_EMAIL_SERVER_ATTACHMENT_SOURCE_DIRECTORIES")
    return AttachmentSourcePolicy(
        parse_local_attachment_access(raw_mode if raw_mode is not None else mode),
        parse_source_directories_json(raw_directories)
        if raw_directories is not None
        else normalize_source_directories(directories),
    )


def environment_save_to_sent() -> bool | None:
    value = os.getenv("MCP_EMAIL_SERVER_SAVE_TO_SENT")
    return None if value is None else _parse_bool_env(value)


def environment_account_attachment_directories() -> tuple[str, ...] | None:
    raw = os.getenv("MCP_EMAIL_SERVER_ACCOUNT_ATTACHMENT_SOURCE_DIRECTORIES")
    return None if raw is None else parse_source_directories_json(raw)


def compose_legacy_policy_environment(
    *,
    enable_attachment_download: bool,
    enable_attachment_content: bool,
    enable_pgp_decryption: bool,
    allowed_recipients: Iterable[str],
    allowed_senders: Iterable[str],
    report_blocked_mutations: bool,
) -> tuple[bool, bool, bool, list[str], list[str], bool]:
    """Apply legacy policy environment precedence without resolving credentials."""
    attachment_download_value = os.getenv("MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_DOWNLOAD")
    attachment_content_value = os.getenv("MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_CONTENT")
    pgp_value = os.getenv("MCP_EMAIL_SERVER_ENABLE_PGP_DECRYPTION")
    report_value = os.getenv("MCP_EMAIL_SERVER_REPORT_BLOCKED_MUTATIONS")
    recipients_value = os.getenv("MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS")
    senders_value = os.getenv("MCP_EMAIL_SERVER_ALLOWED_SENDERS")
    return (
        _parse_bool_env(attachment_download_value, False)
        if attachment_download_value is not None
        else enable_attachment_download,
        _parse_bool_env(attachment_content_value, False)
        if attachment_content_value is not None
        else enable_attachment_content,
        _parse_bool_env(pgp_value, False) if pgp_value is not None else enable_pgp_decryption,
        normalize_recipient_patterns(recipients_value.split(","))
        if recipients_value is not None
        else normalize_recipient_patterns(allowed_recipients),
        normalize_pattern_list(senders_value.split(","))
        if senders_value is not None
        else normalize_pattern_list(allowed_senders),
        _parse_bool_env(report_value, False) if report_value is not None else report_blocked_mutations,
    )


def _reject_sentinel_secret(secret: SecretStr, label: str) -> None:
    """Reject the reserved keyring sentinel as a literal secret value.

    Cannot be enforced with a field validator on EmailServer/ProviderSettings:
    those run during the TOML load itself, before any Settings-level code, and
    would reject every legitimately keyring-stored config. Enforced instead at
    creation entry points (EmailSettings.init, Settings.add_email/add_provider)
    and as a defense-in-depth pre-write check in Settings.store().
    """
    if secret.get_secret_value() == keyring_store.SENTINEL:
        raise ValueError(
            f"{label} cannot be the reserved value {keyring_store.SENTINEL!r} "
            "(used internally to mark keyring-stored credentials)"
        )


def _stage_legacy_config_copy(legacy_path: Path, config_path: Path) -> Path:
    config_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with (
            legacy_path.open("rb") as source,
            tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=f".{config_path.name}.",
                dir=config_path.parent,
                delete=False,
            ) as destination,
        ):
            temporary_path = Path(destination.name)
            shutil.copyfileobj(source, destination)
            destination.flush()
            os.fsync(destination.fileno())
            return temporary_path
    except BaseException:
        if temporary_path is not None:
            with contextlib.suppress(OSError):
                temporary_path.unlink()
        raise


def _copy_legacy_config_no_clobber(legacy_path: Path, config_path: Path) -> bool:
    if os.name == "nt" and windows_security_supported():  # pragma: no cover - native Windows CI
        try:
            atomic_write_private(
                config_path,
                legacy_path.read_bytes(),
                private_parent=False,
                replace_existing=False,
            )
        except FileExistsError:
            return False
        return True

    temporary_path = _stage_legacy_config_copy(legacy_path, config_path)
    try:
        try:
            os.link(temporary_path, config_path)
        except FileExistsError:
            return False
        return True
    finally:
        with contextlib.suppress(OSError):
            temporary_path.unlink()


def _resolve_config_path() -> Path:
    """Resolve config and migrate the old legacy default without managed side effects."""
    configured_path = os.getenv("MCP_EMAIL_SERVER_CONFIG_PATH")
    if configured_path:
        config_path = Path(os.path.abspath(Path(configured_path).expanduser()))
        if config_path.exists() or config_path.is_symlink():
            read_bootstrap(config_path)
        return config_path

    config_path = Path(os.path.abspath(Path(DEFAULT_CONFIG_PATH).expanduser()))
    legacy_path = Path(os.path.abspath(Path(LEGACY_CONFIG_PATH).expanduser()))
    if config_path.exists() or config_path.is_symlink():
        read_bootstrap(config_path)
        return config_path
    if not legacy_path.is_file():
        return config_path

    # Parse before mkdir/temp/link. An explicitly managed bootstrap remains at
    # its old location until the user deliberately selects another config path.
    legacy_bootstrap = read_bootstrap(legacy_path)
    if legacy_bootstrap.mode == "managed":
        return legacy_path

    try:
        if not _copy_legacy_config_no_clobber(legacy_path, config_path):
            return config_path
    except OSError as exc:
        if config_path.exists():
            return config_path
        logger.warning(f"Could not migrate config from {legacy_path} to {config_path}: {exc}")
        return legacy_path

    logger.info(f"Migrated config from {legacy_path} to {config_path}")
    return config_path


CONFIG_PATH = _resolve_config_path()


class EmailServer(BaseModel):
    user_name: str
    password: SecretStr
    host: str
    port: int
    use_ssl: bool = True  # Usually port 465
    start_ssl: bool = False  # Usually port 587
    verify_ssl: bool = True  # Set to False for self-signed certificates (e.g., ProtonMail Bridge)

    @field_serializer("password")
    def serialize_password(self, v: SecretStr, info: SerializationInfo) -> str:
        if info.context and info.context.get("secrets") == "keyring":
            return keyring_store.SENTINEL
        return v.get_secret_value()

    def masked(self) -> EmailServer:
        return self.model_copy(update={"password": SecretStr("********")})


class AccountAttributes(BaseModel):
    account_name: str
    description: str = ""
    created_at: datetime.datetime = Field(default_factory=lambda: datetime.datetime.now(ZoneInfo("UTC")))
    updated_at: datetime.datetime = Field(default_factory=lambda: datetime.datetime.now(ZoneInfo("UTC")))

    @model_validator(mode="after")
    def update_updated_at(self) -> AccountAttributes:
        """Update updated_at field."""
        self.updated_at = datetime.datetime.now(ZoneInfo("UTC"))
        return self

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, AccountAttributes):
            return NotImplemented
        return self.model_dump(exclude={"created_at", "updated_at"}) == other.model_dump(
            exclude={"created_at", "updated_at"}
        )

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, v: datetime.datetime) -> str:
        return v.isoformat()

    def masked(self) -> AccountAttributes:
        return self.model_copy()


class EmailSettings(AccountAttributes):
    full_name: str
    email_address: str
    incoming: EmailServer
    outgoing: EmailServer | None = None
    save_to_sent: bool | None = None
    sent_folder_name: str | None = None  # Override Sent folder name (auto-detect if None)
    tags: tuple[ImapKeywordTag, ...] = ()
    allowed_from_addresses: SenderEntries = ()
    allowed_mutations: list[MutationClass] | None = None
    attachment_source_directories: tuple[str, ...] | None = None
    drafts_mailbox: str | None = None
    allow_protocol_commands: bool = False
    # None inherits MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH, which defaults to auto.
    # Managed accounts leave this unset; auto still quotes imap.qq.com by host.
    imap_non_ascii_search: ImapNonAsciiSearchMode | None = None
    # None inherits MCP_EMAIL_SERVER_IMAP_SEARCH_MODE, which defaults to server.
    # Managed accounts leave this unset and follow that same process default.
    imap_search_mode: ImapSearchMode | None = None

    @property
    def sent_copy(self) -> SentCopyDecision:
        return resolve_sent_copy(self.incoming, self.outgoing, self.save_to_sent, self.sent_folder_name)

    @model_validator(mode="after")
    def validate_tags(self) -> EmailSettings:
        if self.allowed_mutations is not None:
            validate_mutations(self.allowed_mutations)
        if self.attachment_source_directories is not None:
            self.attachment_source_directories = normalize_source_directories(self.attachment_source_directories)
        if self.drafts_mailbox is not None:
            from mcp_email_server.application.mutations import validate_mailbox_name

            validate_mailbox_name(self.drafts_mailbox)
        ImapKeywordAccount(tags=self.tags)
        return self

    @property
    def can_send(self) -> bool:
        """Return whether this account has SMTP configuration."""
        return self.outgoing is not None

    @classmethod
    def init(
        cls,
        *,
        account_name: str,
        full_name: str,
        email_address: str,
        user_name: str,
        password: str,
        imap_host: str,
        smtp_host: str | None = None,
        imap_user_name: str | None = None,
        imap_password: str | None = None,
        imap_port: int = 993,
        imap_ssl: bool = True,
        imap_start_ssl: bool = False,
        imap_verify_ssl: bool = True,
        smtp_port: int = 465,
        smtp_ssl: bool = True,
        smtp_start_ssl: bool = False,
        smtp_verify_ssl: bool = True,
        smtp_user_name: str | None = None,
        smtp_password: str | None = None,
        save_to_sent: bool | None = None,
        sent_folder_name: str | None = None,
        allowed_from_addresses: SenderEntries = (),
        allowed_mutations: list[MutationClass] | None = None,
        attachment_source_directories: tuple[str, ...] | None = None,
        drafts_mailbox: str | None = None,
        allow_protocol_commands: bool = False,
    ) -> EmailSettings:
        for candidate in (password, imap_password, smtp_password):
            if candidate == keyring_store.SENTINEL:
                raise ValueError(
                    f"Password value {keyring_store.SENTINEL!r} is reserved for keyring-stored "
                    "credentials and cannot be used as an account password"
                )
        # Pass raw strings through so Pydantic retains runtime validation before
        # converting them to SecretStr. Its generated constructor type omits this coercion.
        return cls(
            account_name=account_name,
            full_name=full_name,
            email_address=email_address,
            incoming=EmailServer(
                user_name=imap_user_name or user_name,
                password=imap_password or password,  # pyright: ignore[reportArgumentType]
                host=imap_host,
                port=imap_port,
                use_ssl=imap_ssl,
                start_ssl=imap_start_ssl,
                verify_ssl=imap_verify_ssl,
            ),
            outgoing=(
                EmailServer(
                    user_name=smtp_user_name or user_name,
                    password=smtp_password or password,  # pyright: ignore[reportArgumentType]
                    host=smtp_host,
                    port=smtp_port,
                    use_ssl=smtp_ssl,
                    start_ssl=smtp_start_ssl,
                    verify_ssl=smtp_verify_ssl,
                )
                if smtp_host
                else None
            ),
            save_to_sent=save_to_sent,
            sent_folder_name=sent_folder_name,
            allowed_from_addresses=allowed_from_addresses,
            allowed_mutations=allowed_mutations,
            attachment_source_directories=attachment_source_directories,
            drafts_mailbox=drafts_mailbox,
            allow_protocol_commands=allow_protocol_commands,
        )

    @classmethod
    def from_env(cls) -> EmailSettings | None:
        """Create EmailSettings from environment variables.

        Expected environment variables:
        - MCP_EMAIL_SERVER_ACCOUNT_NAME (default: "default")
        - MCP_EMAIL_SERVER_FULL_NAME
        - MCP_EMAIL_SERVER_EMAIL_ADDRESS
        - MCP_EMAIL_SERVER_USER_NAME
        - MCP_EMAIL_SERVER_PASSWORD
        - MCP_EMAIL_SERVER_IMAP_HOST
        - MCP_EMAIL_SERVER_IMAP_PORT (default: 993)
        - MCP_EMAIL_SERVER_IMAP_SSL (default: true)
        - MCP_EMAIL_SERVER_IMAP_START_SSL (default: false)
        - MCP_EMAIL_SERVER_IMAP_VERIFY_SSL (default: true)
        - MCP_EMAIL_SERVER_SMTP_HOST (optional; enables send_email)
        - MCP_EMAIL_SERVER_SMTP_PORT (default: 465)
        - MCP_EMAIL_SERVER_SMTP_SSL (default: true)
        - MCP_EMAIL_SERVER_SMTP_START_SSL (default: false)
        - MCP_EMAIL_SERVER_SMTP_VERIFY_SSL (default: true)
        - MCP_EMAIL_SERVER_SAVE_TO_SENT (default: provider-dependent)
        - MCP_EMAIL_SERVER_SENT_FOLDER_NAME (default: auto-detect)
        - MCP_EMAIL_SERVER_ALLOW_PROTOCOL_COMMANDS (default: false)
        """
        # Check if minimum required environment variables are set
        email_address = os.getenv("MCP_EMAIL_SERVER_EMAIL_ADDRESS")
        password = os.getenv("MCP_EMAIL_SERVER_PASSWORD")

        if not email_address or not password:
            return None

        # Get all environment variables with defaults
        account_name = os.getenv("MCP_EMAIL_SERVER_ACCOUNT_NAME", "default")
        full_name = os.getenv("MCP_EMAIL_SERVER_FULL_NAME", email_address.split("@")[0])
        user_name = os.getenv("MCP_EMAIL_SERVER_USER_NAME", email_address)
        imap_host = os.getenv("MCP_EMAIL_SERVER_IMAP_HOST")
        smtp_host = os.getenv("MCP_EMAIL_SERVER_SMTP_HOST")

        # Required fields check
        if not imap_host:
            logger.warning("Missing required email configuration environment variable: IMAP_HOST")
            return None

        allowed_from_addresses = environment_sender_entries(os.getenv("MCP_EMAIL_SERVER_ALLOWED_FROM_ADDRESSES"))
        attachment_source_directories = environment_account_attachment_directories()
        try:
            return cls.init(
                account_name=account_name,
                full_name=full_name,
                allowed_from_addresses=allowed_from_addresses,
                email_address=email_address,
                user_name=user_name,
                password=password,
                imap_host=imap_host,
                imap_port=int(os.getenv("MCP_EMAIL_SERVER_IMAP_PORT", "993")),
                imap_ssl=_parse_bool_env(os.getenv("MCP_EMAIL_SERVER_IMAP_SSL"), True),
                imap_start_ssl=_parse_bool_env(os.getenv("MCP_EMAIL_SERVER_IMAP_START_SSL"), False),
                imap_verify_ssl=_parse_bool_env(os.getenv("MCP_EMAIL_SERVER_IMAP_VERIFY_SSL"), True),
                smtp_host=smtp_host,
                smtp_port=int(os.getenv("MCP_EMAIL_SERVER_SMTP_PORT", "465")),
                smtp_ssl=_parse_bool_env(os.getenv("MCP_EMAIL_SERVER_SMTP_SSL"), True),
                smtp_start_ssl=_parse_bool_env(os.getenv("MCP_EMAIL_SERVER_SMTP_START_SSL"), False),
                smtp_verify_ssl=_parse_bool_env(os.getenv("MCP_EMAIL_SERVER_SMTP_VERIFY_SSL"), True),
                smtp_user_name=os.getenv("MCP_EMAIL_SERVER_SMTP_USER_NAME", user_name),
                smtp_password=os.getenv("MCP_EMAIL_SERVER_SMTP_PASSWORD", password),
                imap_user_name=os.getenv("MCP_EMAIL_SERVER_IMAP_USER_NAME", user_name),
                imap_password=os.getenv("MCP_EMAIL_SERVER_IMAP_PASSWORD", password),
                save_to_sent=environment_save_to_sent(),
                sent_folder_name=os.getenv("MCP_EMAIL_SERVER_SENT_FOLDER_NAME"),
                drafts_mailbox=os.getenv("MCP_EMAIL_SERVER_DRAFTS_MAILBOX"),
                attachment_source_directories=attachment_source_directories,
                allow_protocol_commands=_parse_bool_env(os.getenv("MCP_EMAIL_SERVER_ALLOW_PROTOCOL_COMMANDS"), False),
                allowed_mutations=(
                    list(
                        parse_mutations([
                            item.strip()
                            for item in os.environ["MCP_EMAIL_SERVER_ACCOUNT_ALLOWED_MUTATIONS"].split(",")
                            if item.strip()
                        ])
                    )
                    if "MCP_EMAIL_SERVER_ACCOUNT_ALLOWED_MUTATIONS" in os.environ
                    else None
                ),
            )
        except (ValueError, TypeError) as e:
            logger.error(f"Failed to create email settings from environment variables: {e}")
            return None

    def masked(self) -> EmailSettings:
        return self.model_copy(
            update={
                "incoming": self.incoming.masked(),
                "outgoing": self.outgoing.masked() if self.outgoing else None,
            }
        )


class ProviderSettings(AccountAttributes):
    provider_name: str
    api_key: SecretStr

    @field_serializer("api_key")
    def serialize_api_key(self, v: SecretStr, info: SerializationInfo) -> str:
        if info.context and info.context.get("secrets") == "keyring":
            return keyring_store.SENTINEL
        return v.get_secret_value()

    def masked(self) -> ProviderSettings:
        return self.model_copy(update={"api_key": SecretStr("********")})


class Settings(BaseSettings):
    bootstrap_version: int | None = None
    bootstrap_revision: int | None = Field(default=None, ge=0)
    mode: Mode = "legacy"
    managed_selection: bool | None = None
    managed_db_location: str | None = None
    emails: list[EmailSettings] = []
    providers: list[ProviderSettings] = []
    db_location: str = CONFIG_PATH.with_name("db.sqlite3").as_posix()
    enable_attachment_download: bool = False
    enable_attachment_content: bool = False
    local_attachment_access: LocalAttachmentAccess = "unrestricted"
    attachment_source_directories: tuple[str, ...] = ()
    enable_pgp_decryption: bool = False
    allowed_mutations: list[MutationClass] = Field(default_factory=lambda: list(DEFAULT_ALLOWED_MUTATIONS))
    allowed_recipients: list[str] = []
    allowed_senders: list[str] = []
    report_blocked_mutations: bool = False
    credential_storage: CredentialStorage = "auto"

    # Env-var override for credential_storage. Kept separate from the loaded field
    # so environment precedence is explicit. A later store serializes the effective
    # value because the override controls the credential representation written to
    # that same file; persisting the old mode would make the file self-contradictory.
    _credential_storage_override: CredentialStorage | None = PrivateAttr(default=None)
    _loaded_keyring_references: set[tuple[str, str]] = PrivateAttr(default_factory=set)

    model_config = SettingsConfigDict(toml_file=CONFIG_PATH, validate_assignment=True, revalidate_instances="always")

    @property
    def effective_credential_storage(self) -> CredentialStorage:
        """The mode that actually governs storage decisions: env override, else the field.

        Returns the raw three-value literal — never probes the keyring. Only
        store() maps "auto" to a concrete backend via keyring_store.keyring_usable().
        """
        return self._credential_storage_override or self.credential_storage

    def _pickup_credential_storage_override(self) -> None:
        override = os.getenv("MCP_EMAIL_SERVER_CREDENTIAL_STORAGE")
        if override is None:
            return
        if not _is_credential_storage_mode(override):
            raise ValueError(
                f"Invalid MCP_EMAIL_SERVER_CREDENTIAL_STORAGE={override!r}; "
                f"must be one of {', '.join(_VALID_CREDENTIAL_STORAGE_MODES)}"
            )
        self._credential_storage_override = override

    def __init__(self, **data: Any) -> None:
        """Initialize Settings with support for environment variables."""
        super().__init__(**data)

        migration_load = _MIGRATION_LOAD

        # TOML normalisation is unconditional (safe during migration loads too): it
        # only reshapes values already in the file, independent of env state.
        validate_mutations(self.allowed_mutations)
        if self.allowed_recipients:
            self.allowed_recipients = normalize_recipient_patterns(self.allowed_recipients)
        if self.allowed_senders:
            self.allowed_senders = normalize_pattern_list(self.allowed_senders)

        if not migration_load:
            self._apply_env_overrides()
        else:
            self.attachment_source_directories = AttachmentSourcePolicy(
                self.local_attachment_access, self.attachment_source_directories
            ).directories

        # Preserve which entries were keyring references before replacing their
        # sentinels with live secrets. Plaintext migration uses this provenance to
        # clean up only entries that the file actually referenced.
        pending = self._pending_keyring_sentinels()
        if migration_load:
            self._loaded_keyring_references = {(name, role) for name, role, _obj in pending}

        # Sentinel resolution always runs (including migration loads); only the
        # plaintext-mode hard error is suppressed during migration (§2/§5/§7).
        self._resolve_keyring_sentinels(migration_load=migration_load, pending=pending)

    def _apply_env_overrides(self) -> None:
        """Compose the effective legacy runtime view from file and environment."""
        self._pickup_credential_storage_override()
        source_policy = compose_legacy_attachment_source_policy(
            self.local_attachment_access, self.attachment_source_directories
        )
        self.local_attachment_access = source_policy.access
        self.attachment_source_directories = source_policy.directories
        (
            self.enable_attachment_download,
            self.enable_attachment_content,
            self.enable_pgp_decryption,
            self.allowed_recipients,
            self.allowed_senders,
            self.report_blocked_mutations,
        ) = compose_legacy_policy_environment(
            enable_attachment_download=self.enable_attachment_download,
            enable_attachment_content=self.enable_attachment_content,
            enable_pgp_decryption=self.enable_pgp_decryption,
            allowed_recipients=self.allowed_recipients,
            allowed_senders=self.allowed_senders,
            report_blocked_mutations=self.report_blocked_mutations,
        )
        raw_mutations = os.getenv("MCP_EMAIL_SERVER_ALLOWED_MUTATIONS")
        if raw_mutations is not None:
            self.allowed_mutations = list(
                parse_mutations([value.strip() for value in raw_mutations.split(",") if value.strip()])
            )
        validate_mutations(self.allowed_mutations)
        self._inject_env_account()

    def _inject_env_account(self) -> None:
        env_email = EmailSettings.from_env()
        if not env_email:
            return

        existing_account = None
        for i, email in enumerate(self.emails):
            if email.account_name == env_email.account_name:
                existing_account = i
                break

        if existing_account is not None:
            self.emails[existing_account] = env_email
            logger.info(f"Overriding email account '{env_email.account_name}' with environment variables")
        else:
            self.emails.insert(0, env_email)
            logger.info(f"Added email account '{env_email.account_name}' from environment variables")

    def _pending_keyring_sentinels(self) -> list[tuple[str, str, EmailServer | ProviderSettings]]:
        pending: list[tuple[str, str, EmailServer | ProviderSettings]] = []
        for email in self.emails:
            if email.incoming.password.get_secret_value() == keyring_store.SENTINEL:
                pending.append((email.account_name, "incoming", email.incoming))
            if email.outgoing and email.outgoing.password.get_secret_value() == keyring_store.SENTINEL:
                pending.append((email.account_name, "outgoing", email.outgoing))
        for provider in self.providers:
            if provider.api_key.get_secret_value() == keyring_store.SENTINEL:
                pending.append((provider.account_name, "api_key", provider))
        return pending

    def _resolve_keyring_sentinels(
        self,
        *,
        migration_load: bool,
        pending: list[tuple[str, str, EmailServer | ProviderSettings]] | None = None,
    ) -> None:
        pending = self._pending_keyring_sentinels() if pending is None else pending
        if not pending:
            return

        if not migration_load and self.effective_credential_storage == "plaintext":
            names = ", ".join(sorted({name for name, _role, _obj in pending}))
            raise ValueError(
                f"Account(s) {names} reference keyring-stored credentials but credential_storage "
                "is 'plaintext'. Run `mcp-email-server migrate-credentials --to plaintext` to "
                "convert them, or unset MCP_EMAIL_SERVER_CREDENTIAL_STORAGE / the credential_storage "
                "setting."
            )

        for account_name, role, obj in pending:
            self._resolve_one_sentinel(account_name, role, obj)

    @staticmethod
    def _resolve_one_sentinel(account_name: str, role: str, obj: EmailServer | ProviderSettings) -> None:
        try:
            value = keyring_store.get_secret(account_name, role)
        except Exception:
            value = None
        if value is None:
            raise ValueError(
                f"Could not resolve credential for account '{account_name}' ({role}) from the OS "
                f"keyring (service '{keyring_store.SERVICE}', entry '{account_name}:{role}'). Re-add "
                "the account, restore access to your OS keyring, or check for a Keychain access "
                "prompt/ACL denial if the server binary changed (e.g. uvx re-resolution)."
            )
        secret = SecretStr(value)
        if isinstance(obj, ProviderSettings):
            obj.api_key = secret
        else:
            obj.password = secret

    @property
    def loaded_keyring_references(self) -> frozenset[tuple[str, str]]:
        """Keyring entries referenced by sentinels in the file at load time."""
        return frozenset(self._loaded_keyring_references)

    @classmethod
    def load_for_migration(cls) -> Settings:
        """Load ignoring env-composited state, so migration transforms the stored config only.

        Skips the credential_storage env override, env-account injection, and the
        bool/allowlist env reads; suppresses the plaintext-sentinel load error so
        sentinels always resolve via keyring regardless of the file's mode.
        """
        global _MIGRATION_LOAD
        _MIGRATION_LOAD = True
        try:
            return cls()
        finally:
            _MIGRATION_LOAD = False

    def add_email(self, email: EmailSettings) -> None:
        """Use re-assigned for validation to work."""
        _reject_sentinel_secret(email.incoming.password, "incoming password")
        if email.outgoing:
            _reject_sentinel_secret(email.outgoing.password, "outgoing password")
        self.emails = [email, *self.emails]

    def add_provider(self, provider: ProviderSettings) -> None:
        """Use re-assigned for validation to work."""
        _reject_sentinel_secret(provider.api_key, "api_key")
        self.providers = [provider, *self.providers]

    def delete_email(self, account_name: str) -> None:
        """Use re-assigned for validation to work."""
        self.emails = [email for email in self.emails if email.account_name != account_name]

    def delete_provider(self, account_name: str) -> None:
        """Use re-assigned for validation to work."""
        self.providers = [provider for provider in self.providers if provider.account_name != account_name]

    def get_account(self, account_name: str, masked: bool = False) -> EmailSettings | ProviderSettings | None:
        for email in self.emails:
            if email.account_name == account_name:
                return email if not masked else email.masked()
        for provider in self.providers:
            if provider.account_name == account_name:
                return provider if not masked else provider.masked()
        return None

    def get_accounts(self, masked: bool = False) -> list[EmailSettings | ProviderSettings]:
        accounts: list[EmailSettings | ProviderSettings] = [*self.emails, *self.providers]
        if masked:
            return [account.masked() for account in accounts]
        return accounts

    @model_validator(mode="after")
    def check_unique_account_names(self) -> Settings:
        if len(self.emails) + len(self.providers) > APPLICATION_LIMITS.configured_accounts:
            raise ValueError(f"Configured accounts exceed the limit of {APPLICATION_LIMITS.configured_accounts}")
        if len(self.allowed_recipients) > APPLICATION_LIMITS.policy_entries:
            raise ValueError(f"Allowed recipients exceed the limit of {APPLICATION_LIMITS.policy_entries}")
        if len(self.allowed_senders) > APPLICATION_LIMITS.policy_entries:
            raise ValueError(f"Allowed senders exceed the limit of {APPLICATION_LIMITS.policy_entries}")
        account_names = set()
        for email in self.emails:
            if email.account_name in account_names:
                raise ValueError(f"Duplicate account name {email.account_name}")
            account_names.add(email.account_name)
        for provider in self.providers:
            if provider.account_name in account_names:
                raise ValueError(f"Duplicate account name {provider.account_name}")
            account_names.add(provider.account_name)

        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (TomlConfigSettingsSource(settings_cls),)

    def _to_toml(self, *, use_keyring: bool = False, credential_storage: CredentialStorage | None = None) -> str:
        context = {"secrets": "keyring"} if use_keyring else None
        data = self.model_dump(exclude=_BOOTSTRAP_FIELDS, exclude_none=True, context=context)
        if credential_storage is not None:
            data["credential_storage"] = credential_storage
        return tomli_w.dumps(data)

    def _reject_cleartext_sentinels(self) -> None:
        """Defense-in-depth: catches sentinel values that bypassed add_email/add_provider
        (e.g. direct ``settings.emails.append(...)``) before they'd be written as a literal
        cleartext password.
        """
        for email in self.emails:
            _reject_sentinel_secret(email.incoming.password, f"'{email.account_name}' incoming password")
            if email.outgoing:
                _reject_sentinel_secret(email.outgoing.password, f"'{email.account_name}' outgoing password")
        for provider in self.providers:
            _reject_sentinel_secret(provider.api_key, f"'{provider.account_name}' api_key")

    def _store_secrets_to_keyring(self) -> list[tuple[str, str, str]]:
        """Push every secret to the keyring; returns (account_name, role, error) for failures."""
        failures: list[tuple[str, str, str]] = []
        for email in self.emails:
            for role, server in (("incoming", email.incoming), ("outgoing", email.outgoing)):
                if server is None:
                    continue
                try:
                    keyring_store.set_secret(email.account_name, role, server.password.get_secret_value())
                except Exception as e:
                    failures.append((email.account_name, role, str(e)))
        for provider in self.providers:
            try:
                keyring_store.set_secret(provider.account_name, "api_key", provider.api_key.get_secret_value())
            except Exception as e:
                failures.append((provider.account_name, "api_key", str(e)))
        return failures

    @staticmethod
    def _write_toml(toml_file: Path, content: str) -> None:
        assert_legacy_writable("write legacy settings", toml_file)
        if os.name == "nt" and windows_security_supported():  # pragma: no cover - native Windows CI
            atomic_write_private(
                toml_file,
                content.encode("utf-8"),
                private_parent=False,
                existing_private=False,
            )
            return
        if os.name != "posix":
            toml_file.write_text(content)
            return
        # Atomic, owner-only write. The file may hold cleartext IMAP/SMTP passwords
        # (plaintext mode), so the new content must never exist in a world-readable
        # file — not even transiently. Writing 0600 onto an *existing* 0644 file and
        # chmod'ing afterwards leaves such a window (and a permanent leak if the
        # chmod fails). Instead: write to a same-directory temp file that is 0600
        # from its first byte (tempfile.mkstemp opens it 0600), fsync it, then
        # os.replace() it over the destination. os.replace is atomic within a
        # filesystem, so a reader sees either the old file or the fully-written new
        # one (already 0600), never a partial or permissive intermediate.
        directory = toml_file.parent
        fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=f".{toml_file.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, toml_file)
            # fsync the directory so the rename itself (not just the file bytes)
            # survives a crash; best-effort, never fatal to a successful write.
            with contextlib.suppress(OSError):
                dir_fd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp_name)
            raise

    @classmethod
    def _configured_toml_file(cls) -> Path:
        toml_file_setting = cls.model_config.get("toml_file")
        if isinstance(toml_file_setting, Path):
            return toml_file_setting
        if isinstance(toml_file_setting, str):
            return Path(toml_file_setting)
        raise TypeError("Settings model_config.toml_file must identify exactly one file")

    def _purge_loaded_keyring_references(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        remaining: list[str] = []
        unverifiable: list[str] = []
        for account_name, role in sorted(self.loaded_keyring_references):
            entry = f"{account_name}:{role}"
            try:
                status = keyring_store.delete_secret_checked(account_name, role)
            except Exception:
                unverifiable.append(entry)
                continue
            if status == "present":
                remaining.append(entry)
            elif status == "unverifiable":
                unverifiable.append(entry)
        return tuple(remaining), tuple(unverifiable)

    def _store_locked(
        self,
        toml_file: Path,
        _durable_bootstrap: Bootstrap,
        *,
        purge_loaded_keyring_references: bool = False,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        effective = self.effective_credential_storage  # raw literal; never probes
        auto_probe_usable = effective == "auto" and keyring_store.keyring_usable()
        use_keyring = effective == "keyring" or auto_probe_usable

        if use_keyring:
            failures = self._store_secrets_to_keyring()
            if failures:
                if effective == "keyring":
                    detail = "; ".join(f"{name}:{role} ({err})" for name, role, err in failures)
                    raise ValueError(
                        f"Failed to store credential(s) in the OS keyring: {detail}. "
                        "An entry may already exist but be owned by a different application "
                        "(e.g. a previous install path). Remove the stale entries — on macOS: "
                        f"`security delete-generic-password -s {keyring_store.SERVICE}` — and retry, "
                        "or set credential_storage to 'auto' (falls back to plaintext) or 'plaintext'."
                    )
                logger.warning(
                    f"Keyring store failed for {len(failures)} credential(s) in auto mode; "
                    "falling back to plaintext for this write"
                )
                use_keyring = False
        elif effective == "auto":
            logger.warning(
                "No usable OS keyring backend detected; storing credentials in plaintext. Set "
                "MCP_EMAIL_SERVER_CREDENTIAL_STORAGE=keyring to require the keyring, or 'plaintext' "
                "to silence this warning."
            )

        if not use_keyring:
            self._reject_cleartext_sentinels()

        # The environment override determines the representation written above,
        # so persist that effective mode too. Otherwise a plaintext-config + keyring
        # override would produce plaintext mode alongside __KEYRING__ sentinels and
        # become unloadable as soon as the override was removed.
        persisted_storage = effective if self._credential_storage_override is not None else self.credential_storage
        content = self._to_toml(use_keyring=use_keyring, credential_storage=persisted_storage)
        self._write_toml(toml_file, content)
        cleanup = self._purge_loaded_keyring_references() if purge_loaded_keyring_references else ((), ())
        if self._credential_storage_override is not None:
            self.credential_storage = effective
        logger.info(f"Settings stored in {toml_file} ({'keyring' if use_keyring else 'plaintext'})")
        return cleanup

    @classmethod
    def migrate_credentials(
        cls,
        target: Literal["keyring", "plaintext"],
    ) -> tuple[Settings, tuple[str, ...], tuple[str, ...]]:
        """Load, persist, and clean one stored legacy credential migration under one lock."""
        toml_file = cls._configured_toml_file()
        assert_legacy_writable("migrate legacy credentials", toml_file)
        if (  # pragma: no cover - native Windows CI
            os.name == "nt" and windows_security_supported() and not toml_file.parent.exists()
        ):
            ensure_private_parent(toml_file)
        else:
            toml_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with bootstrap_file_lock(toml_file, require_secure_parent=False):
            durable_bootstrap = _materialize_bootstrap_locked(read_bootstrap(toml_file))
            try:
                settings = cls.load_for_migration()
            except Exception as exc:
                raise LegacyCredentialMigrationLoadError from exc
            settings.credential_storage = target
            settings._credential_storage_override = target
            try:
                remaining, unverifiable = settings._store_locked(
                    toml_file,
                    durable_bootstrap,
                    purge_loaded_keyring_references=target == "plaintext",
                )
            except Exception as exc:
                raise LegacyCredentialMigrationStoreError from exc
        return settings, remaining, unverifiable

    def store(self) -> None:
        # Sink-level fence: reject before mkdir, keyring probe, or serialization.
        toml_file = self._configured_toml_file()
        assert_legacy_writable("write legacy settings", toml_file)
        # Keep a newly created immediate parent suitable for a later managed
        # catalog without changing permissions on an existing legacy directory.
        if (  # pragma: no cover - native Windows CI
            os.name == "nt" and windows_security_supported() and not toml_file.parent.exists()
        ):
            ensure_private_parent(toml_file)
        else:
            toml_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

        # The shared source/sidecar lock covers keyring effects, the legacy TOML
        # commit, and any migration cleanup as one logical operation. Re-read durable
        # authority before any secret effect.
        with bootstrap_file_lock(toml_file, require_secure_parent=False):
            durable_bootstrap = _materialize_bootstrap_locked(read_bootstrap(toml_file))
            self._store_locked(toml_file, durable_bootstrap)


_settings = None


def get_settings(reload: bool = False) -> Settings:
    global _settings
    if not _settings or reload:
        bootstrap = process_bootstrap(CONFIG_PATH)
        logger.info(f"Loading {bootstrap.mode} settings from {CONFIG_PATH}")
        if bootstrap.mode == "managed":
            if bootstrap.db_path is None:
                raise ValueError("Managed mode requires a database path")
            # Imported lazily to keep bootstrap parsing independent and to avoid
            # constructing Settings(), which would parse legacy rows and overlays.
            from mcp_email_server.managed import ManagedCatalog

            loaded = ManagedCatalog(bootstrap.db_path).load_settings()
        else:
            loaded = Settings()
        _settings = loaded
    return _settings


def clear_settings_cache() -> None:
    """Discard the cached Settings instance.

    Used after a failed store() to stop a divergent in-memory instance (one that
    was mutated before the store raised) from being served by a later
    get_settings() call. get_settings(reload=True) alone is NOT equivalent: if the
    reload itself raises (e.g. a locked keychain plus a sentinel-bearing file — the
    same failure that made store() raise), get_settings keeps the old divergent
    instance rather than discarding it.
    """
    global _settings
    _settings = None


def store_settings(settings: Settings | None = None) -> None:
    if not settings:
        settings = get_settings()
    settings.store()


def _reset_cleanup_mode(raw: dict[str, Any]) -> CredentialStorage:
    override = os.getenv("MCP_EMAIL_SERVER_CREDENTIAL_STORAGE")
    if override is not None:
        if _is_credential_storage_mode(override):
            return override
        logger.warning(
            f"Invalid MCP_EMAIL_SERVER_CREDENTIAL_STORAGE={override!r} while cleaning up keyring "
            "entries during reset; proceeding as if it were unset"
        )
    toml_mode = raw.get("credential_storage", "auto")
    return toml_mode if isinstance(toml_mode, str) and _is_credential_storage_mode(toml_mode) else "auto"


def _cleanup_keyring_entries_for_reset(raw: dict[str, Any]) -> None:
    """Best-effort keyring cleanup after the reset file commit; must never raise.

    The caller parses the raw TOML before removing legacy state. This deliberately
    does not construct Settings, which could fail on the broken keyring that reset
    is intended to escape or compose environment-only accounts.
    """
    try:
        if _reset_cleanup_mode(raw) == "plaintext":
            return
        for email in raw.get("emails", []):
            name = email.get("account_name")
            if not name:
                continue
            roles = ["incoming"]
            if email.get("outgoing"):
                roles.append("outgoing")
            keyring_store.delete_account_credentials(name, roles)
        for provider in raw.get("providers", []):
            name = provider.get("account_name")
            if name:
                keyring_store.delete_account_credentials(name, ["api_key"])
    except Exception as e:
        logger.warning(
            f"Could not clean up keyring entries for {CONFIG_PATH}: {e}; some entries may remain "
            f"under service '{keyring_store.SERVICE}'"
        )


def delete_settings() -> None:
    # Sink-level fence: reject before keyring cleanup or unlink.
    assert_legacy_writable("reset legacy settings", CONFIG_PATH)
    # A fresh reset linearizes before any later writer and should leave no
    # directory or pseudo-lock artifact. Do not treat a dangling symlink as absent.
    if not CONFIG_PATH.exists() and not CONFIG_PATH.is_symlink():
        logger.info(f"Settings file {CONFIG_PATH} does not exist")
        return
    with bootstrap_file_lock(CONFIG_PATH, require_secure_parent=False):
        durable = _materialize_bootstrap_locked(read_bootstrap(CONFIG_PATH))
        if not CONFIG_PATH.exists():
            logger.info(f"Settings file {CONFIG_PATH} does not exist")
            return
        raw = tomllib.loads(CONFIG_PATH.read_text())
        CONFIG_PATH.unlink()
        message = (
            "Deleted legacy settings while preserving managed selection in its private sidecar"
            if durable.db_path is not None
            else f"Deleted settings file {CONFIG_PATH}"
        )
        # Commit removal first: a failed unlink/replace must not leave an old
        # sentinel file after its referenced secret was deleted. Keep cleanup
        # inside the same transaction so no writer can reuse an entry mid-purge.
        _cleanup_keyring_entries_for_reset(raw)
        logger.info(message)
