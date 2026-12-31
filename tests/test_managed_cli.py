from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from click import Command, Group, Option
from typer.main import get_command
from typer.testing import CliRunner

from mcp_email_server import config as config_module
from mcp_email_server import managed as managed_module
from mcp_email_server.adapters.management import LocalManagementBackend
from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.application.management import (
    AccountCreationResult,
    AccountDetails,
    AccountRemovalResult,
    CatalogInitializationResult,
    ConnectivityResult,
    CredentialCleanupReport,
    CredentialMutationResult,
    CredentialRemovalResult,
    DoctorReport,
    EndpointSummary,
    IndexHealth,
    LegacyAccountSnapshot,
    LegacyCredentialMigrationResult,
    LegacyImportAccountPlan,
    LegacyImportPlan,
    LegacyPolicySnapshot,
    ManagedPolicy,
    ManagementServices,
    ModeSelectionResult,
)
from mcp_email_server.attachment_sources import normalize_source_directories
from mcp_email_server.bootstrap import BootstrapError, bootstrap_path, read_bootstrap, write_bootstrap
from mcp_email_server.cli import _cli_sender_entries, app
from mcp_email_server.config import Settings
from mcp_email_server.imap_keywords import ImapKeywordTag
from mcp_email_server.managed import ManagedCatalog, ManagedCatalogError, ManagedSqliteSecretStore


def _configure_bound_management(management: MagicMock, *, catalog_revision: int = 7) -> None:
    management.catalog.status.return_value = SimpleNamespace(
        selected_catalog="/private/catalog.sqlite3",
        bootstrap_revision=2,
        report=SimpleNamespace(catalog_revision=catalog_revision),
    )
    for service_name in ("catalog", "accounts", "credentials", "policy", "connectivity"):
        service = getattr(management, service_name)
        service.bind.return_value = service


def _private_directory(path: Path) -> Path:
    path.mkdir(mode=0o700)
    if os.name == "posix":
        path.chmod(0o700)
    return path


def _base_account_args() -> list[str]:
    return [
        "account",
        "add",
        "alice",
        "--email",
        "alice@example.test",
        "--full-name",
        "Alice",
        "--imap-host",
        "imap.example.test",
        "--password-stdin",
    ]


def test_cli_managed_setup_is_immediately_selected(monkeypatch, tmp_path, fake_keyring):
    parent = _private_directory(tmp_path / "app")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()

    initialized = runner.invoke(app, ["config", "init", "--database", str(database)])
    added = runner.invoke(app, _base_account_args(), input="incoming-secret\n")
    listed = runner.invoke(app, ["account", "list"])
    removed_activate = runner.invoke(app, ["config", "activate"])

    assert initialized.exit_code == 0, initialized.output
    assert read_bootstrap(config_path).mode == "managed"
    assert added.exit_code == 0, added.output
    assert "incoming-secret" not in added.output
    assert listed.exit_code == 0
    assert "alice" in listed.output
    assert "incoming=ACTIVE" in listed.output
    assert "incoming-secret" not in listed.output
    assert removed_activate.exit_code != 0
    assert "No such command" in removed_activate.output
    assert read_bootstrap(config_path).mode == "managed"
    assert ManagedCatalog(database).catalog_revision() == 2
    replacement = parent / "replacement.sqlite3"
    rejected_init = runner.invoke(app, ["config", "init", "--database", str(replacement)])
    assert rejected_init.exit_code == 1
    assert "Select legacy" in rejected_init.output
    assert not replacement.exists()
    assert read_bootstrap(config_path).db_path == database


def test_attachment_source_policy_import_and_managed_edits(monkeypatch, tmp_path, fake_keyring) -> None:
    parent = _private_directory(tmp_path / "app")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    toml_root = str(tmp_path / "TOML source")
    env_root = str(tmp_path / "Environment source")
    (effective_root,) = normalize_source_directories([env_root])
    fixture = Path(__file__).parent / "fixtures" / "v1_config.toml"
    original = (
        f'local_attachment_access = "restricted"\nattachment_source_directories = {json.dumps([toml_root])}\n'
        + fixture.read_text(encoding="utf-8").replace(
            "[[emails]]\n", "[[emails]]\nattachment_source_directories = []\n"
        )
    )
    config_path.write_text(original, encoding="utf-8")
    config_path.chmod(0o600)
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    monkeypatch.setattr(config_module, "CONFIG_PATH", config_path)
    monkeypatch.setitem(Settings.model_config, "toml_file", config_path)

    legacy = Settings()
    assert legacy.local_attachment_access == "restricted"
    assert legacy.attachment_source_directories == normalize_source_directories([toml_root])
    assert legacy.emails[0].attachment_source_directories == ()
    monkeypatch.setenv("MCP_EMAIL_SERVER_ATTACHMENT_SOURCE_DIRECTORIES", "[]")
    with pytest.raises(ValueError, match="requires at least one source directory"):
        Settings()
    monkeypatch.setenv("MCP_EMAIL_SERVER_ATTACHMENT_SOURCE_DIRECTORIES", json.dumps([env_root]))
    assert Settings().attachment_source_directories == (effective_root,)

    runner = CliRunner()
    initialized = runner.invoke(app, ["config", "init", "--database", str(database)])
    assert initialized.exit_code == 0, initialized.output
    assert read_bootstrap(config_path).mode == "legacy"
    imported = runner.invoke(app, ["config", "import-legacy", "--apply"], input="IMPORT\n")
    assert imported.exit_code == 0, imported.output
    assert "account=v1-alice action=create" in imported.output
    assert "  attachment_source_directories=[]" in imported.output.split("policy=update", 1)[0]
    assert f"  attachment_source_directories={json.dumps([effective_root])}" in imported.output
    assert read_bootstrap(config_path).mode == "managed"
    assert config_path.read_text(encoding="utf-8") == original

    catalog = ManagedCatalog(database)
    policy = catalog.policy()
    assert policy.local_attachment_access == "restricted"
    assert policy.attachment_source_directories == (effective_root,)
    monkeypatch.setenv("MCP_EMAIL_SERVER_LOCAL_ATTACHMENT_ACCESS", "unrestricted")
    monkeypatch.setenv("MCP_EMAIL_SERVER_ATTACHMENT_SOURCE_DIRECTORIES", "[]")
    monkeypatch.setenv("MCP_EMAIL_SERVER_ACCOUNT_ATTACHMENT_SOURCE_DIRECTORIES", "[]")

    for arguments, expected in (
        (["--full-name", "Alice Updated"], ()),
        (["--attachment-source-directories", "inherit"], None),
        (["--attachment-source-directories", json.dumps([env_root])], (effective_root,)),
        (["--attachment-source-directories", "[]"], ()),
    ):
        revision = str(catalog.show_account("v1-alice").revision)
        command = ["account", "update", "v1-alice", "--expected-revision", revision]
        updated = runner.invoke(app, [*command, *arguments])
        assert updated.exit_code == 0, updated.output
        assert catalog.show_account("v1-alice").attachment_source_directories == expected
        stale = runner.invoke(app, [*command, "--attachment-source-directories", "inherit"])
        assert stale.exit_code != 0
        assert catalog.show_account("v1-alice").attachment_source_directories == expected
        projected = config_module.get_settings(reload=True)
        assert projected.local_attachment_access == "restricted"
        assert projected.attachment_source_directories == (effective_root,)
        assert projected.emails[0].attachment_source_directories == expected

    omitted = runner.invoke(app, ["config", "update-policy", "--expected-revision", str(policy.revision)])
    assert omitted.exit_code == 0, omitted.output
    assert catalog.policy().local_attachment_access == "restricted"
    assert catalog.policy().attachment_source_directories == (effective_root,)


def test_empty_legacy_import_keeps_new_catalog_attachments_disabled(monkeypatch, tmp_path) -> None:
    parent = _private_directory(tmp_path / "app")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    initialized = runner.invoke(app, ["config", "init", "--database", str(database)])
    assert initialized.exit_code == 0, initialized.output
    assert read_bootstrap(config_path).mode == "managed"
    catalog = ManagedCatalog(database)
    original = catalog.policy()
    assert original.local_attachment_access == "disabled"

    imported = runner.invoke(app, ["config", "import-legacy", "--apply"])
    assert imported.exit_code == 0, imported.output
    assert "policy=unchanged" in imported.output
    assert "Type IMPORT" not in imported.output
    assert catalog.policy() == original


def test_main_branch_v1_config_remains_usable_and_imports_before_automatic_cutover(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fake_keyring,
) -> None:
    parent = _private_directory(tmp_path / "v1-upgrade")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    fixture = Path(__file__).parent / "fixtures" / "v1_config.toml"
    original = fixture.read_bytes()
    config_path.write_bytes(original)
    config_path.chmod(0o600)
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    monkeypatch.setattr(config_module, "CONFIG_PATH", config_path)
    monkeypatch.setitem(Settings.model_config, "toml_file", config_path)

    legacy = Settings()
    assert [account.account_name for account in legacy.emails] == ["v1-alice"]
    assert legacy.emails[0].incoming.password.get_secret_value() == "v1-incoming-fixture-secret"

    runner = CliRunner()
    initialized = runner.invoke(app, ["config", "init", "--database", str(database)])

    assert initialized.exit_code == 0, initialized.output
    assert "Existing settings remain in use" in initialized.output
    prepared = read_bootstrap(config_path)
    assert prepared.mode == "legacy"
    assert prepared.db_path == database
    assert config_path.read_bytes() == original

    imported = runner.invoke(app, ["config", "import-legacy", "--apply"], input="IMPORT\n")

    assert imported.exit_code == 0, imported.output
    assert "mode=managed" in imported.output
    assert "restart_required=true" in imported.output
    selected = read_bootstrap(config_path)
    assert selected.mode == "managed"
    assert selected.db_path == database
    assert config_path.read_bytes() == original
    catalog = ManagedCatalog(database)
    account = catalog.load_account("v1-alice", roles=("incoming", "outgoing"))
    assert account.incoming.password.get_secret_value() == "v1-incoming-fixture-secret"
    assert account.outgoing is not None
    assert account.outgoing.password.get_secret_value() == "v1-outgoing-fixture-secret"
    assert catalog.policy().allowed_recipients == ("recipient@example.test",)
    assert catalog.policy().allowed_senders == ("*@example.test",)
    assert catalog.policy().local_attachment_access == "unrestricted"
    assert account.attachment_source_directories is None
    assert "  attachment_source_directories=null" in imported.output.split("policy=update", 1)[0]

    selected_legacy = runner.invoke(app, ["config", "select", "legacy"])
    finalized = runner.invoke(app, ["config", "import-legacy", "--apply"])

    assert selected_legacy.exit_code == 0, selected_legacy.output
    assert finalized.exit_code == 0, finalized.output
    assert "account=v1-alice action=unchanged" in finalized.output
    assert "created=none" in finalized.output
    assert "mode=managed" in finalized.output
    assert read_bootstrap(config_path).mode == "managed"
    assert config_path.read_bytes() == original

    matching_unicode_secret = "unicode-secret-密碼甲"  # noqa: S105 - synthetic Unicode regression value
    different_unicode_secret = "unicode-secret-密碼乙"  # noqa: S105 - synthetic Unicode regression value
    rotated = runner.invoke(
        app,
        ["account", "set-secret", "v1-alice", "incoming", "--password-stdin"],
        input=f"{matching_unicode_secret}\n",
    )
    selected_legacy_again = runner.invoke(app, ["config", "select", "legacy"])
    matching_unicode_source = original.replace(
        b"v1-incoming-fixture-secret",
        matching_unicode_secret.encode("utf-8"),
    )
    config_path.write_bytes(matching_unicode_source)
    unicode_finalized = runner.invoke(app, ["config", "import-legacy", "--apply"])

    assert rotated.exit_code == 0, rotated.output
    assert selected_legacy_again.exit_code == 0, selected_legacy_again.output
    assert unicode_finalized.exit_code == 0, unicode_finalized.output
    assert "mode=managed" in unicode_finalized.output
    assert matching_unicode_secret not in unicode_finalized.output
    assert read_bootstrap(config_path).mode == "managed"

    selected_legacy_third = runner.invoke(app, ["config", "select", "legacy"])
    config_path.write_bytes(
        matching_unicode_source.replace(
            matching_unicode_secret.encode("utf-8"),
            different_unicode_secret.encode("utf-8"),
        )
    )
    credential_conflict = runner.invoke(app, ["config", "import-legacy", "--apply"])
    conflict_surface = credential_conflict.output + str(credential_conflict.exception or "")

    assert selected_legacy_third.exit_code == 0, selected_legacy_third.output
    assert credential_conflict.exit_code == 1
    assert "credentials differ" in credential_conflict.output
    assert matching_unicode_secret not in conflict_surface
    assert different_unicode_secret not in conflict_surface
    assert read_bootstrap(config_path).mode == "legacy"
    assert catalog.load_account("v1-alice").incoming.password.get_secret_value() == matching_unicode_secret


def test_cli_can_select_legacy_when_selected_managed_catalog_is_missing(monkeypatch, tmp_path) -> None:
    parent = _private_directory(tmp_path / "recovery")
    config_path = parent / "config.toml"
    missing_database = parent / "missing.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    write_bootstrap(mode="managed", db_path=missing_database, path=config_path)
    runner = CliRunner()

    status = runner.invoke(app, ["config", "status"])
    selected = runner.invoke(app, ["config", "select", "legacy"])

    assert status.exit_code == 0, status.output
    assert "catalog_status=unavailable" in status.output
    assert selected.exit_code == 0, selected.output
    assert read_bootstrap(config_path).mode == "legacy"
    assert not missing_database.exists()


def test_config_init_selects_managed(monkeypatch, tmp_path):
    parent = _private_directory(tmp_path / "app")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))

    result = CliRunner().invoke(app, ["config", "init", "--database", str(database)])

    assert result.exit_code == 0
    assert read_bootstrap(config_path).mode == "managed"
    assert ManagedCatalog(database).catalog_revision() == 1


def test_cli_policy_update_and_index_health_use_managed_services(monkeypatch, tmp_path) -> None:
    parent = _private_directory(tmp_path / "policy-cli")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0

    initial = runner.invoke(app, ["config", "policy"])
    updated = runner.invoke(
        app,
        [
            "config",
            "update-policy",
            "--expected-revision",
            "1",
            "--enable-attachment-download",
            "--enable-attachment-content",
            "--enable-pgp-decryption",
            "--allowed-recipients",
            "BOB@EXAMPLE.TEST, Alice <ALICE@example.test>, *, *@*, *@EXAMPLE.TEST, user[0-9]@example.test",
            "--allowed-senders",
            "*@EXAMPLE.TEST,*@example.test",
            "--report-blocked-mutations",
        ],
    )
    shown = runner.invoke(app, ["config", "policy"])
    health = runner.invoke(app, ["config", "index-health"])

    assert initial.exit_code == 0, initial.output
    assert "revision=1" in initial.output
    assert "enable_attachment_content=false" in initial.output
    assert "enable_pgp_decryption=false" in initial.output
    assert "allowed_recipients=none" in initial.output
    assert updated.exit_code == 0, updated.output
    assert "revision 2" in updated.output
    assert shown.exit_code == 0, shown.output
    assert "enable_attachment_content=true" in shown.output
    policy = ManagedCatalog(database).policy()
    assert policy.enable_attachment_download is True
    assert policy.enable_attachment_content is True
    assert policy.enable_pgp_decryption is True
    assert policy.allowed_recipients == (
        "bob@example.test",
        "alice@example.test",
        "*",
        "*@*",
        "*@example.test",
        "user[0-9]@example.test",
    )
    assert policy.allowed_senders == ("*@example.test",)
    assert health.exit_code == 0, health.output
    assert "status=" in health.output
    assert "pending_operations=" in health.output


def test_cli_failed_connectivity_has_typed_exit_semantics(monkeypatch) -> None:
    management = MagicMock()
    _configure_bound_management(management)
    management.connectivity.execute = AsyncMock(
        return_value=ConnectivityResult("incoming", "failed", "Connection test failed")
    )
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )

    failed = CliRunner().invoke(app, ["account", "test", "alice", "incoming"])

    assert failed.exit_code == 1
    assert "Error: Connection test failed" in failed.output
    assert "passed" not in failed.output


def test_cli_import_apply_exits_nonzero_for_conflict_only_plan(monkeypatch) -> None:
    management = MagicMock()
    _configure_bound_management(management)
    source = LegacyAccountSnapshot(
        name="alice",
        full_name="Alice",
        email_address="alice@example.test",
        incoming=EndpointSummary("imap.example.test", 993, True, False, True, "alice@example.test"),
        incoming_secret_source="plaintext",
        outgoing=None,
        outgoing_secret_source=None,
        save_to_sent=True,
        sent_folder_name=None,
    )
    management.legacy_import.preview.return_value = LegacyImportPlan(
        preview_token="private-token",
        source_fingerprint="fingerprint",
        target_revision=5,
        target_policy_revision=1,
        created_at="2026-01-01T00:00:00Z",
        accounts=(LegacyImportAccountPlan("alice", "conflict", source, 2),),
        source_policy=LegacyPolicySnapshot(False, (), (), False),
        policy_action="unchanged",
        unsupported_provider_names=(),
    )
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )

    result = CliRunner().invoke(app, ["config", "import-legacy", "--apply"])

    assert result.exit_code == 1
    assert "destination conflicts: alice" in result.output
    management.legacy_import.apply.assert_not_called()


def test_select_managed_validates_binding_metadata_without_resolving_secret(monkeypatch, tmp_path, fake_keyring):
    parent = _private_directory(tmp_path / "app")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0
    assert runner.invoke(app, _base_account_args(), input="incoming-secret\n").exit_code == 0
    catalog = ManagedCatalog(database)
    with managed_module._connect(database) as connection:
        locator = connection.execute("SELECT opaque_locator FROM secret_binding WHERE status = 'ACTIVE'").fetchone()[0]
        if isinstance(catalog.secret_store, ManagedSqliteSecretStore):
            connection.execute("DELETE FROM managed_secret")
            connection.commit()
        else:
            assert catalog.secret_store.delete(locator) is True

    selected = runner.invoke(app, ["config", "select", "managed"])

    assert selected.exit_code == 0
    assert "incoming-secret" not in selected.output
    assert read_bootstrap(config_path).mode == "managed"
    with pytest.raises(ManagedCatalogError, match="missing"):
        ManagedCatalog(database).load_account("alice", roles=("incoming",))


def test_account_add_has_no_secret_argv_option() -> None:
    root = get_command(app)
    assert isinstance(root, Group)
    account = root.commands["account"]
    assert isinstance(account, Group)
    add = account.commands["add"]
    config = root.commands["config"]
    assert isinstance(add, Command)
    assert "repair-secret" not in account.commands
    assert isinstance(config, Group)
    assert {"policy", "update-policy", "index-health"} <= set(config.commands)
    option_names = {option for parameter in add.params if isinstance(parameter, Option) for option in parameter.opts}
    rejected = CliRunner().invoke(app, [*_base_account_args()[:-1], "--password", "secret"])

    assert "--password-stdin" in option_names
    assert "--password" not in option_names
    assert rejected.exit_code != 0
    assert "No such option" in rejected.output


def test_cli_account_add_with_smtp_reads_two_stdin_lines(monkeypatch, tmp_path, fake_keyring):
    parent = _private_directory(tmp_path / "app")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0

    result = runner.invoke(
        app,
        [
            *_base_account_args(),
            "--smtp-host",
            "smtp.example.test",
            "--smtp-user",
            "alice@example.test",
        ],
        input="incoming-secret\noutgoing-secret\n",
    )

    assert result.exit_code == 0, result.output
    summary = ManagedCatalog(database).list_accounts()[0]
    assert summary.incoming_binding == "ACTIVE"
    assert summary.outgoing_binding == "ACTIVE"
    assert "incoming-secret" not in result.output
    assert "outgoing-secret" not in result.output


def test_cli_account_lifecycle_uses_revisions_and_explicit_removal_confirmation(
    monkeypatch,
    tmp_path,
    fake_keyring,
):
    parent = _private_directory(tmp_path / "app-lifecycle")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0
    assert runner.invoke(app, _base_account_args(), input="incoming-secret\n").exit_code == 0

    updated = runner.invoke(
        app,
        [
            "account",
            "update",
            "alice",
            "--expected-revision",
            "2",
            "--name",
            "alice-renamed",
            "--full-name",
            "Alice Updated",
            "--imap-host",
            "imap-new.example.test",
        ],
    )
    stale = runner.invoke(
        app,
        ["account", "disable", "alice-renamed", "--expected-revision", "2"],
    )
    disabled = runner.invoke(
        app,
        ["account", "disable", "alice-renamed", "--expected-revision", "3"],
    )
    detached = runner.invoke(
        app,
        ["account", "remove-secret", "alice-renamed", "incoming", "--expected-revision", "4"],
    )
    reset_secret = runner.invoke(
        app,
        ["account", "set-secret", "alice-renamed", "incoming", "--password-stdin"],
        input="replacement-secret\n",
    )
    enabled = runner.invoke(
        app,
        ["account", "enable", "alice-renamed", "--expected-revision", "6"],
    )
    disabled_again = runner.invoke(
        app,
        ["account", "disable", "alice-renamed", "--expected-revision", "7"],
    )
    wrong_confirmation = runner.invoke(
        app,
        [
            "account",
            "remove",
            "alice-renamed",
            "--expected-revision",
            "8",
            "--confirm",
            "alice",
        ],
    )
    removed = runner.invoke(
        app,
        [
            "account",
            "remove",
            "alice-renamed",
            "--expected-revision",
            "8",
            "--confirm",
            "alice-renamed",
        ],
    )

    assert updated.exit_code == 0, updated.output
    assert stale.exit_code == 1
    assert "revision changed" in stale.output
    assert disabled.exit_code == 0, disabled.output
    assert detached.exit_code == 0, detached.output
    assert reset_secret.exit_code == 0, reset_secret.output
    assert "replacement-secret" not in reset_secret.output
    assert enabled.exit_code == 0, enabled.output
    assert disabled_again.exit_code == 0, disabled_again.output
    assert wrong_confirmation.exit_code == 1
    assert "exactly match" in wrong_confirmation.output
    assert removed.exit_code == 0, removed.output
    assert ManagedCatalog(database).list_accounts() == []


def test_cli_update_can_add_complete_outgoing_endpoint_to_disabled_account(monkeypatch, tmp_path, fake_keyring):
    parent = _private_directory(tmp_path / "app-outgoing")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0
    assert runner.invoke(app, _base_account_args(), input="incoming-secret\n").exit_code == 0
    assert (
        runner.invoke(
            app,
            ["account", "disable", "alice", "--expected-revision", "2"],
        ).exit_code
        == 0
    )

    updated = runner.invoke(
        app,
        [
            "account",
            "update",
            "alice",
            "--expected-revision",
            "3",
            "--smtp-host",
            "smtp.example.test",
            "--smtp-port",
            "465",
            "--smtp-user",
            "alice@example.test",
            "--smtp-ssl",
            "--no-smtp-starttls",
            "--smtp-verify-ssl",
        ],
    )

    assert updated.exit_code == 0, updated.output
    details = ManagedCatalog(database).show_account("alice")
    assert details.outgoing is not None
    assert details.outgoing.host == "smtp.example.test"
    assert details.outgoing_binding is None


def test_cli_legacy_import_preview_apply_and_repeat_are_deterministic(
    monkeypatch,
    tmp_path,
    fake_keyring,
):
    parent = _private_directory(tmp_path / "app-import")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    config_path.write_text(
        """credential_storage = "plaintext"
enable_attachment_download = true
enable_attachment_content = true
enable_pgp_decryption = true
allowed_recipients = ["BOB@EXAMPLE.TEST"]
allowed_senders = ["*@example.test"]
report_blocked_mutations = true

[[emails]]
account_name = "stored"
full_name = "Stored User"
email_address = "stored@example.test"
save_to_sent = false
sent_folder_name = "Sent Items"
allowed_from_addresses = ["*@example.test", { address = "SUPPORT@example.test", full_name = "Support" }]

[[emails.tags]]
name = "todo"
keyword = "$label4"
description = "Needs action"
writable = true

[emails.incoming]
user_name = "stored@example.test"
password = "stored-secret"
host = "imap.stored.example.test"
port = 993
use_ssl = true
start_ssl = false
verify_ssl = true

[[providers]]
account_name = "unsupported-provider"
provider_name = "example"
api_key = "provider-secret"
"""
    )
    config_path.chmod(0o600)
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("MCP_EMAIL_SERVER_ACCOUNT_NAME", "environment-only")
    monkeypatch.setenv("MCP_EMAIL_SERVER_EMAIL_ADDRESS", "environment@example.test")
    monkeypatch.setenv("MCP_EMAIL_SERVER_PASSWORD", "environment-secret")
    monkeypatch.setenv("MCP_EMAIL_SERVER_IMAP_HOST", "imap.163.com")
    monkeypatch.setenv("MCP_EMAIL_SERVER_SMTP_HOST", "smtp.163.com")
    monkeypatch.delenv("MCP_EMAIL_SERVER_SAVE_TO_SENT", raising=False)
    monkeypatch.setenv("MCP_EMAIL_SERVER_ALLOWED_FROM_ADDRESSES", "one@example.test, *@mail.test")
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0
    source_after_init = config_path.read_bytes()
    keyring_before_preview = dict(fake_keyring._store)

    preview = runner.invoke(app, ["config", "import-legacy"])

    assert preview.exit_code == 0, preview.output
    assert (
        'allowed_from_addresses=[{"address":"*@example.test","full_name":null},{"address":"support@example.test","full_name":"Support"}]'
        in preview.output
    )
    assert "mode=preview" in preview.output
    assert (
        "save_to_sent=null effective_save_to_sent=false default_save_to_sent=false save_to_sent_default_reason=provider_auto_saves"
        in preview.output
    )
    assert (
        "save_to_sent=false effective_save_to_sent=false default_save_to_sent=true save_to_sent_default_reason=custom_sent_folder"
        in preview.output
    )
    sources = _json_document(runner.invoke(app, ["config", "import-legacy", "--json"]))["data"]["accounts"]
    choices = {item["name"]: item["identity"] for item in sources}
    assert choices["environment-only"]["save_to_sent"] is None
    assert choices["environment-only"]["effective_save_to_sent"] is False
    assert choices["stored"]["save_to_sent"] is False
    assert choices["stored"]["default_save_to_sent"] is True
    assert "account=stored action=create" in preview.output
    assert 'tags=[{"name":"todo","keyword":"$label4","description":"Needs action","writable":true}]' in preview.output
    assert "provider=unsupported-provider action=unsupported" in preview.output
    assert "account=environment-only action=create" in preview.output
    assert "secret_source=environment" in preview.output
    assert "stored-secret" not in preview.output
    assert "provider-secret" not in preview.output
    assert "environment-secret" not in preview.output
    assert fake_keyring._store == keyring_before_preview
    assert config_path.read_bytes() == source_after_init

    missing_confirmation = runner.invoke(app, ["config", "import-legacy", "--apply"], input="NO\n")
    applied = runner.invoke(
        app,
        ["config", "import-legacy", "--apply"],
        input="IMPORT\n",
    )
    keyring_after_apply = dict(fake_keyring._store)
    repeated = runner.invoke(app, ["config", "import-legacy", "--apply"])

    assert missing_confirmation.exit_code == 1
    assert "exactly IMPORT" in missing_confirmation.output
    assert applied.exit_code == 0, applied.output
    assert "created=environment-only,stored" in applied.output
    assert repeated.exit_code == 0, repeated.output
    assert "account=stored action=unchanged" in repeated.output
    assert "created=none" in repeated.output
    assert "mode=legacy" in repeated.output
    assert fake_keyring._store == keyring_after_apply
    assert config_path.read_bytes() == source_after_init
    catalog = ManagedCatalog(database)
    account = catalog.load_account("stored")
    assert account.incoming.password.get_secret_value() == "stored-secret"
    assert account.tags == (ImapKeywordTag(name="todo", keyword="$label4", description="Needs action", writable=True),)
    shown = runner.invoke(app, ["account", "show", "stored", "--json"])
    assert shown.exit_code == 0, shown.output
    assert _json_document(shown)["data"]["tags"] == [
        {
            "name": "todo",
            "keyword": "$label4",
            "description": "Needs action",
            "writable": True,
        }
    ]
    environment_account = catalog.load_account("environment-only")
    assert environment_account.save_to_sent is None
    assert not environment_account.sent_copy.effective
    assert account.save_to_sent is False
    assert [entry.address for entry in environment_account.allowed_from_addresses] == [
        "one@example.test",
        "*@mail.test",
    ]
    assert account.allowed_from_addresses[1].full_name == "Support"
    assert environment_account.incoming.password.get_secret_value() == "environment-secret"
    assert {item.account_name for item in catalog.load_settings().emails} == {
        "stored",
        "environment-only",
    }
    policy = catalog.policy()
    assert policy.enable_attachment_download is True
    assert policy.enable_attachment_content is True
    assert policy.enable_pgp_decryption is True
    assert policy.allowed_recipients == ("bob@example.test",)
    assert policy.allowed_senders == ("*@example.test",)
    assert policy.report_blocked_mutations is True


def test_cli_legacy_import_preview_does_not_resolve_missing_keyring_secret(
    monkeypatch,
    tmp_path,
    fake_keyring,
):
    parent = _private_directory(tmp_path / "app-import-keyring")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    config_path.write_text(
        """credential_storage = "keyring"

[[emails]]
account_name = "stored"
full_name = "Stored User"
email_address = "stored@example.test"

[emails.incoming]
user_name = "stored@example.test"
password = "__KEYRING__"
host = "imap.stored.example.test"
port = 993
use_ssl = true
start_ssl = false
verify_ssl = true
"""
    )
    config_path.chmod(0o600)
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0

    preview = runner.invoke(app, ["config", "import-legacy"])
    applied = runner.invoke(
        app,
        ["config", "import-legacy", "--apply"],
        input="IMPORT\n",
    )

    assert preview.exit_code == 0, preview.output
    assert "action=create" in preview.output
    assert applied.exit_code == 1
    assert "credential" in applied.output
    assert "unavailable" in applied.output
    assert read_bootstrap(config_path).mode == "legacy"
    assert ManagedCatalog(database).list_accounts() == []


def _json_document(result: object) -> dict[str, object]:
    output = result.output
    assert isinstance(output, str)
    return json.loads(output)


def test_cli_json_mode_exposes_stable_non_secret_management_results(monkeypatch, tmp_path, fake_keyring) -> None:
    parent = _private_directory(tmp_path / "json-cli")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()

    initialized = runner.invoke(app, ["config", "init", "--database", str(database), "--json"])
    added = runner.invoke(app, [*_base_account_args(), "--json"], input="incoming-secret\n")
    status = runner.invoke(app, ["config", "status", "--json"])
    doctor = runner.invoke(app, ["config", "doctor", "--json"])
    listed = runner.invoke(app, ["account", "list", "--json"])
    shown = runner.invoke(app, ["account", "show", "alice", "--json"])

    for result in (initialized, added, status, doctor, listed, shown):
        assert result.exit_code == 0, result.output
        document = _json_document(result)
        assert document["schema_version"] == 1
        assert document["ok"] is True
        assert document["warnings"] == []
        assert "incoming-secret" not in result.output

    assert _json_document(initialized)["command"] == "config.init"
    assert _json_document(status)["data"]["catalog_status"] == "available"  # type: ignore[index]
    assert _json_document(status)["data"]["restart_required"] is False  # type: ignore[index]
    assert _json_document(doctor)["data"]["catalog_revision"] == 2  # type: ignore[index]
    accounts = _json_document(listed)["data"]["accounts"]  # type: ignore[index]
    assert accounts == [
        {
            "name": "alice",
            "email_address": "alice@example.test",
            "enabled": True,
            "revision": 2,
            "has_outgoing": False,
            "incoming_binding": "ACTIVE",
            "outgoing_binding": None,
        }
    ]
    details = _json_document(shown)["data"]
    assert details["incoming"]["host"] == "imap.example.test"  # type: ignore[index]
    assert details["incoming"]["use_ssl"] is True  # type: ignore[index]
    assert details["outgoing"] is None  # type: ignore[index]
    assert details["tags"] == []  # type: ignore[index]


def test_cli_json_error_is_single_document_and_preflight_precedes_secret_read(monkeypatch, tmp_path) -> None:
    config_path = tmp_path / "missing" / "config.toml"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    read_secret = MagicMock(side_effect=AssertionError("secret must not be read"))
    monkeypatch.setattr("mcp_email_server.cli._read_secret", read_secret)

    result = CliRunner().invoke(app, [*_base_account_args(), "--json"], input="unused-secret\n")

    assert result.exit_code == 1
    document = _json_document(result)
    assert document == {
        "schema_version": 1,
        "ok": False,
        "command": "account.add",
        "error": {
            "code": "catalog_not_configured",
            "message": "No managed catalog is configured.",
            "details": {},
        },
        "warnings": [],
    }
    read_secret.assert_not_called()


def test_agent_readable_status_error_omits_bootstrap_path(monkeypatch, tmp_path: Path) -> None:
    parent = _private_directory(tmp_path / "private-owner-name")
    config_path = parent / "private-config.toml"
    authority_path = bootstrap_path(config_path)
    authority_path.write_text("[local_app\n", encoding="utf-8")
    if os.name == "posix":
        authority_path.chmod(0o600)
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))

    result = CliRunner().invoke(app, ["config", "status", "--json"])

    assert result.exit_code == 1
    document = _json_document(result)
    assert document["error"] == {  # type: ignore[index]
        "code": "bootstrap_unavailable",
        "message": "The bootstrap configuration is unavailable or busy.",
        "details": {},
    }
    assert str(config_path) not in result.output
    assert "private-owner-name" not in result.output


def test_json_mode_maps_account_validation_errors_to_single_documents(monkeypatch) -> None:
    management = MagicMock()
    _configure_bound_management(management)
    management.accounts.show.return_value = SimpleNamespace(revision=7, outgoing=None)
    management.credentials.set.side_effect = ValueError("account name must not contain control characters")
    management.accounts.update.side_effect = ValueError("full name must not contain control characters")
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )
    runner = CliRunner()

    set_secret = runner.invoke(
        app,
        ["account", "set-secret", "alice", "incoming", "--password-stdin", "--json"],
        input="private-value\n",
    )
    updated = runner.invoke(
        app,
        ["account", "update", "alice", "--expected-revision", "7", "--full-name", "Alice", "--json"],
    )

    for result, command in ((set_secret, "account.set-secret"), (updated, "account.update")):
        assert result.exit_code == 1
        document = _json_document(result)
        assert document["command"] == command
        assert document["error"]["code"] == "invalid_input"  # type: ignore[index]
        assert "private-value" not in result.output

    management.accounts.update.side_effect = ValueError("é" * APPLICATION_LIMITS.error_detail_bytes)
    bounded = runner.invoke(
        app,
        ["account", "update", "alice", "--expected-revision", "7", "--full-name", "Alice", "--json"],
    )
    message = _json_document(bounded)["error"]["message"]  # type: ignore[index]
    assert message == "The command input is invalid."


def test_catalog_json_mutations_use_committed_results_without_post_write_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    management = MagicMock()
    _configure_bound_management(management)
    management.catalog.initialize.return_value = CatalogInitializationResult(
        mode="managed",
        database="/private/catalog.sqlite3",
        bootstrap_revision=3,
        restart_required=True,
        catalog_revision=1,
    )
    management.catalog.select.return_value = ModeSelectionResult(
        mode="legacy",
        bootstrap_revision=3,
        restart_required=False,
    )
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )
    runner = CliRunner()

    management.catalog.status.side_effect = AssertionError("init must not observe after commit")
    initialized = runner.invoke(
        app,
        ["config", "init", "--database", str(tmp_path / "catalog.sqlite3"), "--json"],
    )
    assert initialized.exit_code == 0
    management.catalog.status.assert_not_called()

    management.catalog.status.reset_mock(side_effect=True)
    management.catalog.status.return_value = SimpleNamespace(
        selected_catalog="/private/catalog.sqlite3",
        bootstrap_revision=2,
        report=SimpleNamespace(catalog_revision=7),
    )
    selected = runner.invoke(app, ["config", "select", "legacy", "--json"])
    assert selected.exit_code == 0
    management.catalog.status.assert_called_once_with()


def test_every_finite_management_command_emits_one_json_success_document(monkeypatch, tmp_path: Path) -> None:
    endpoint = EndpointSummary(
        host="imap.example.test",
        port=993,
        use_ssl=True,
        start_ssl=False,
        verify_ssl=True,
        user_name="alice@example.test",
    )
    doctor = DoctorReport(
        schema_version=3,
        catalog_revision=7,
        account_count=1,
        enabled_account_count=1,
        cleanup_required_bindings=0,
        problems=(),
    )
    policy = ManagedPolicy(
        revision=3,
        enable_attachment_download=False,
        allowed_recipients=(),
        allowed_senders=(),
        report_blocked_mutations=False,
    )
    account = AccountDetails(
        name="alice",
        full_name="Alice",
        email_address="alice@example.test",
        enabled=True,
        revision=7,
        save_to_sent=True,
        sent_folder_name=None,
        incoming=endpoint,
        outgoing=None,
        incoming_binding="ACTIVE",
        outgoing_binding=None,
    )
    credential = CredentialMutationResult(status="active", revision=8)
    management = MagicMock()
    _configure_bound_management(management)
    management.catalog.status.return_value = SimpleNamespace(
        mode="legacy",
        selected_catalog="configured",
        bootstrap_revision=2,
        restart_required=False,
        report=doctor,
        catalog_problem=None,
    )
    management.catalog.initialize.return_value = CatalogInitializationResult(
        mode="managed",
        database="/private/catalog.sqlite3",
        bootstrap_revision=3,
        restart_required=True,
        catalog_revision=1,
    )
    management.catalog.select.return_value = ModeSelectionResult(
        mode="legacy",
        bootstrap_revision=3,
        restart_required=False,
    )
    management.catalog.doctor.return_value = doctor
    management.index_health.get.return_value = IndexHealth("healthy", 1, 0, ())
    management.policy.get.return_value = policy
    management.policy.update.return_value = policy
    management.credentials.cleanup.return_value = CredentialCleanupReport(0, 0, 0)
    management.legacy_import.preview.return_value = SimpleNamespace(
        source_fingerprint="fingerprint",
        target_revision=7,
        target_policy_revision=3,
        has_conflicts=False,
        accounts=(),
        source_policy=policy,
        policy_action="unchanged",
        unsupported_provider_names=(),
    )
    management.accounts.create.return_value = AccountCreationResult(credential, None)
    management.accounts.list.return_value = []
    management.accounts.show.return_value = account
    management.accounts.update.return_value = 8
    management.accounts.disable.return_value = 8
    management.accounts.enable.return_value = 9
    management.accounts.soft_remove.return_value = AccountRemovalResult(8, 1, 1, 0)
    management.credentials.set.return_value = credential
    management.credentials.remove.return_value = CredentialRemovalResult("removed", 8)
    management.connectivity.execute = AsyncMock(
        return_value=ConnectivityResult("incoming", "ok", "Connection succeeded")
    )
    management.legacy_compatibility.migrate_credentials.return_value = LegacyCredentialMigrationResult(
        account_count=1,
        remaining_entries=(),
        unverifiable_entries=(),
        keyring_service="mcp-email-server",
    )
    monkeypatch.delenv("MCP_EMAIL_SERVER_CREDENTIAL_STORAGE", raising=False)
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )
    runner = CliRunner()
    invocations = [
        ("config.init", ["config", "init", "--database", str(tmp_path / "catalog.sqlite3"), "--json"], None),
        ("config.status", ["config", "status", "--json"], None),
        ("config.doctor", ["config", "doctor", "--json"], None),
        ("config.index-health", ["config", "index-health", "--json"], None),
        ("config.policy", ["config", "policy", "--json"], None),
        ("config.update-policy", ["config", "update-policy", "--expected-revision", "3", "--json"], None),
        ("config.cleanup-credentials", ["config", "cleanup-credentials", "--json"], None),
        ("config.import-legacy", ["config", "import-legacy", "--json"], None),
        ("config.select", ["config", "select", "legacy", "--json"], None),
        ("account.add", [*_base_account_args(), "--json"], "incoming-secret\n"),
        (
            "account.set-secret",
            ["account", "set-secret", "alice", "incoming", "--password-stdin", "--json"],
            "incoming-secret\n",
        ),
        ("account.list", ["account", "list", "--json"], None),
        ("account.show", ["account", "show", "alice", "--json"], None),
        (
            "account.update",
            ["account", "update", "alice", "--expected-revision", "7", "--full-name", "Alice", "--json"],
            None,
        ),
        ("account.disable", ["account", "disable", "alice", "--expected-revision", "7", "--json"], None),
        ("account.enable", ["account", "enable", "alice", "--expected-revision", "8", "--json"], None),
        (
            "account.remove",
            ["account", "remove", "alice", "--expected-revision", "7", "--confirm", "alice", "--json"],
            None,
        ),
        (
            "account.remove-secret",
            ["account", "remove-secret", "alice", "incoming", "--expected-revision", "7", "--json"],
            None,
        ),
        ("account.test", ["account", "test", "alice", "incoming", "--json"], None),
        ("reset", ["reset", "--confirm", "RESET", "--json"], None),
        ("migrate-credentials", ["migrate-credentials", "--json"], None),
    ]

    for command, arguments, stdin in invocations:
        result = runner.invoke(app, arguments, input=stdin)
        assert result.exit_code == 0, f"{command}: {result.output}"
        document = _json_document(result)
        assert document["schema_version"] == 1
        assert document["ok"] is True
        assert document["command"] == command
        assert isinstance(document["data"], dict)
        assert isinstance(document["warnings"], list)
        assert "incoming-secret" not in result.output


def test_migrate_credentials_json_redacts_bootstrap_path(monkeypatch, tmp_path: Path) -> None:
    sensitive_path = tmp_path / "private-config-name" / "config.toml"
    failure = BootstrapError(f"Could not inspect bootstrap lock: {sensitive_path}")
    monkeypatch.setattr(Settings, "migrate_credentials", MagicMock(side_effect=failure))
    management = ManagementServices.compose(LocalManagementBackend())
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )

    result = CliRunner().invoke(app, ["migrate-credentials", "--to", "plaintext", "--json"])

    assert result.exit_code == 1
    document = _json_document(result)
    assert document["ok"] is False
    assert sensitive_path.as_posix() not in result.output
    assert "private-config-name" not in result.output
    assert document["error"] == {
        "code": "bootstrap_unavailable",
        "message": "The bootstrap configuration is unavailable or busy.",
        "details": {},
    }


def test_migrate_credentials_json_redacts_filesystem_failure(monkeypatch, tmp_path: Path) -> None:
    sensitive_path = tmp_path / "private-config-name" / "config.toml"
    failure = OSError(f"Could not create configuration parent: {sensitive_path}")
    monkeypatch.setattr(Settings, "migrate_credentials", MagicMock(side_effect=failure))
    management = ManagementServices.compose(LocalManagementBackend())
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )

    result = CliRunner().invoke(app, ["migrate-credentials", "--to", "plaintext", "--json"])

    assert result.exit_code == 1
    document = _json_document(result)
    assert document["ok"] is False
    assert sensitive_path.as_posix() not in result.output
    assert "private-config-name" not in result.output
    assert document["error"] == {
        "code": "storage_unavailable",
        "message": "The required management storage is unavailable.",
        "details": {},
    }


def test_migrate_credentials_json_reports_cleanup_without_secret_locators(monkeypatch) -> None:
    management = MagicMock()
    _configure_bound_management(management)
    management.legacy_compatibility.migrate_credentials.return_value = LegacyCredentialMigrationResult(
        account_count=2,
        remaining_entries=("alice:incoming",),
        unverifiable_entries=("bob:outgoing",),
        keyring_service="mcp-email-server",
    )
    monkeypatch.delenv("MCP_EMAIL_SERVER_CREDENTIAL_STORAGE", raising=False)
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )

    result = CliRunner().invoke(app, ["migrate-credentials", "--to", "plaintext", "--json"])

    assert result.exit_code == 0, result.output
    document = _json_document(result)
    assert document["data"] == {
        "target": "plaintext",
        "account_count": 2,
        "remaining_entry_count": 1,
        "unverifiable_entry_count": 1,
        "cleanup_complete": False,
    }
    assert [warning["code"] for warning in document["warnings"]] == [
        "keyring_entries_remaining",
        "keyring_cleanup_unverifiable",
    ]
    assert "alice:incoming" not in result.output
    assert "bob:outgoing" not in result.output
    assert "mcp-email-server" not in result.output


def test_all_finite_management_commands_advertise_json_mode() -> None:
    root = get_command(app)
    assert isinstance(root, Group)
    command_groups = {
        "config": {
            "init",
            "status",
            "doctor",
            "index-health",
            "policy",
            "update-policy",
            "cleanup-credentials",
            "import-legacy",
            "select",
        },
        "account": {
            "add",
            "set-secret",
            "list",
            "show",
            "update",
            "disable",
            "enable",
            "remove",
            "remove-secret",
            "test",
        },
    }
    for group_name, command_names in command_groups.items():
        group = root.commands[group_name]
        assert isinstance(group, Group)
        for command_name in command_names:
            command = group.commands[command_name]
            assert isinstance(command, Command)
            options = {
                option for parameter in command.params if isinstance(parameter, Option) for option in parameter.opts
            }
            assert "--json" in options, f"{group_name} {command_name}"

    for command_name in ("reset", "migrate-credentials"):
        command = root.commands[command_name]
        assert isinstance(command, Command)
        options = {option for parameter in command.params if isinstance(parameter, Option) for option in parameter.opts}
        assert "--json" in options


def test_reset_requires_exact_confirmation_and_supports_json(monkeypatch) -> None:
    management = MagicMock()
    _configure_bound_management(management)
    monkeypatch.setattr(
        "mcp_email_server.cli.get_application_runtime",
        lambda: SimpleNamespace(management=management),
    )
    runner = CliRunner()

    missing = runner.invoke(app, ["reset"])
    wrong = runner.invoke(app, ["reset", "--confirm", "reset"])
    confirmed = runner.invoke(app, ["reset", "--confirm", "RESET", "--json"])

    assert missing.exit_code == 2
    assert wrong.exit_code == 1
    assert "exactly RESET" in wrong.output
    assert confirmed.exit_code == 0, confirmed.output
    assert _json_document(confirmed)["data"] == {
        "reset": True,
        "scope": "persistent_legacy_configuration",
    }
    management.legacy_compatibility.reset.assert_called_once_with()


def test_account_add_validates_non_secret_endpoint_before_secret_read(monkeypatch, tmp_path) -> None:
    parent = _private_directory(tmp_path / "preflight")
    config_path = parent / "config.toml"
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(config_path))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0
    read_secret = MagicMock(side_effect=AssertionError("secret must not be read"))
    monkeypatch.setattr("mcp_email_server.cli._read_secret", read_secret)

    result = runner.invoke(app, [*_base_account_args(), "--imap-starttls", "--json"], input="unused\n")

    assert result.exit_code == 1
    document = _json_document(result)
    assert document["error"] == {  # type: ignore[index]
        "code": "invalid_input",
        "message": "The command input is invalid.",
        "details": {},
    }
    read_secret.assert_not_called()


def test_protocol_opt_in_cli_round_trip_and_omitted_update(monkeypatch, tmp_path, fake_keyring):
    parent = _private_directory(tmp_path / "protocol-cli")
    database = parent / "catalog.sqlite3"
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(parent / "config.toml"))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(database)]).exit_code == 0
    added = runner.invoke(app, [*_base_account_args(), "--allow-protocol-commands"], input="synthetic-secret\n")
    assert added.exit_code == 0, added.output
    catalog = ManagedCatalog(database)
    assert catalog.show_account("alice").allow_protocol_commands
    shown = runner.invoke(app, ["account", "show", "alice"])
    assert shown.exit_code == 0, shown.output
    assert "allow_protocol_commands=true" in shown.output
    updated = runner.invoke(app, ["account", "update", "alice", "--expected-revision", "2", "--full-name", "Renamed"])
    assert updated.exit_code == 0, updated.output
    assert catalog.show_account("alice").allow_protocol_commands
    disabled = runner.invoke(
        app, ["account", "update", "alice", "--expected-revision", "3", "--no-allow-protocol-commands"]
    )
    assert disabled.exit_code == 0, disabled.output
    assert not catalog.show_account("alice").allow_protocol_commands


@pytest.mark.parametrize(
    ("value", "address", "name"),
    [
        ("Acme <3 <support@acme.example>", "support@acme.example", "Acme <3"),
        ("<bare@example.test>", "bare@example.test", ""),
    ],
)
def test_cli_sender_display_name(value, address, name):
    (entry,) = _cli_sender_entries([value])
    assert (entry.address, entry.full_name) == (address, name)


@pytest.mark.parametrize("value", ["\nSupport <support@acme.example>", "Support\t <support@acme.example>"])
def test_cli_sender_display_name_rejects_controls(value):
    with pytest.raises(ValueError, match="sender full_name must not contain control characters"):
        _cli_sender_entries([value])


def test_cli_sender_entries_replace_clear_and_revision_check(monkeypatch, tmp_path):
    parent = _private_directory(tmp_path / "sender-policy")
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(parent / "config.toml"))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(parent / "catalog.db")]).exit_code == 0
    added = runner.invoke(
        app,
        [
            *_base_account_args(),
            "--allowed-from-address",
            "Support <SUPPORT@example.test>",
            "--allowed-from-address",
            "*@work.test",
        ],
        input="synthetic\n",
    )
    assert added.exit_code == 0, added.output
    shown = _json_document(runner.invoke(app, ["account", "show", "alice", "--json"]))["data"]
    assert shown["allowed_from_addresses"] == [
        {"address": "support@example.test", "full_name": "Support"},
        {"address": "*@work.test", "full_name": None},
    ]
    update = ["account", "update", "alice", "--expected-revision", str(shown["revision"])]
    assert runner.invoke(app, [*update, "--allowed-from-address", "new@example.test"]).exit_code == 0
    assert runner.invoke(app, [*update, "--clear-allowed-from-addresses"]).exit_code != 0
    update[-1] = str(shown["revision"] + 1)
    assert runner.invoke(app, [*update, "--clear-allowed-from-addresses"]).exit_code == 0
    assert (
        _json_document(runner.invoke(app, ["account", "show", "alice", "--json"]))["data"]["allowed_from_addresses"]
        == []
    )


@pytest.mark.parametrize("option,raw", [([], None), (["--save-to-sent"], True), (["--no-save-to-sent"], False)])
def test_cli_sent_copy_default_override_and_clear(monkeypatch, tmp_path, fake_keyring, option, raw):
    parent = _private_directory(tmp_path / "sent-copy")
    monkeypatch.setenv("MCP_EMAIL_SERVER_CONFIG_PATH", str(parent / "config.toml"))
    runner = CliRunner()
    assert runner.invoke(app, ["config", "init", "--database", str(parent / "catalog.sqlite3")]).exit_code == 0
    added = runner.invoke(
        app, [*_base_account_args(), "--smtp-host", "smtp.qiye.163.com", *option], input="incoming\noutgoing\n"
    )
    assert added.exit_code == 0, added.output

    def check(expected):
        shown = _json_document(runner.invoke(app, ["account", "show", "alice", "--json"]))["data"]
        assert shown["save_to_sent"] is expected
        assert shown["default_save_to_sent"] is False
        assert shown["effective_save_to_sent"] is (expected is True)
        assert shown["save_to_sent_default_reason"] == "provider_auto_saves"
        return ["account", "update", "alice", "--expected-revision", str(shown["revision"])]

    update = check(raw)
    for flags, expected in (
        (["--save-to-sent"], True),
        (["--full-name", "New"], True),
        (["--no-save-to-sent"], False),
        (["--clear-save-to-sent"], None),
    ):
        updated = runner.invoke(app, [*update, *flags])
        assert updated.exit_code == 0, updated.output
        update = check(expected)
    assert "save_to_sent=null effective_save_to_sent=false" in runner.invoke(app, ["account", "show", "alice"]).output
    for flag in ("--save-to-sent", "--no-save-to-sent"):
        conflict = runner.invoke(app, [*update, flag, "--clear-save-to-sent"])
        assert conflict.exit_code != 0 and "mutually exclusive" in conflict.output
