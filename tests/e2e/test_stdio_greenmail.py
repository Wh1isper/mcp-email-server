from __future__ import annotations

import base64
import contextlib
import imaplib
import importlib.metadata
import json
import os
import re
import smtplib
import sqlite3
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage, Message
from email.mime.text import MIMEText
from email.parser import BytesParser
from email.utils import getaddresses, make_msgid
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import BlobResourceContents, EmbeddedResource, TextContent

from mcp_email_server.bootstrap import read_bootstrap
from mcp_email_server.managed import SCHEMA_VERSION

pytestmark = pytest.mark.e2e

SMTP_HOST = "127.0.0.1"
SMTP_PORT = int(os.environ.get("MCP_EMAIL_SERVER_E2E_SMTP_PORT", "3025"))
IMAP_HOST = "127.0.0.1"
IMAP_PORT = int(os.environ.get("MCP_EMAIL_SERVER_E2E_IMAP_PORT", "3143"))
ALICE = ("alice@example.test", "alice-password")
BOB = ("bob@example.test", "bob-password")


def _server_environment() -> dict[str, str]:
    # Isolate application settings while inheriting coverage.py and pytest-cov's subprocess environment.
    return {key: value for key, value in os.environ.items() if not key.startswith("MCP_EMAIL_SERVER_")}


CONFIG_TEMPLATE = f"""credential_storage = "plaintext"
enable_attachment_download = true
enable_attachment_content = true
allowed_recipients = ["bob@example.test"]

[[emails]]
account_name = "alice"
full_name = "alice@example.test"
email_address = "alice@example.test"
save_to_sent = true
sent_folder_name = "Sent"

[[emails.tags]]
name = "todo"
keyword = "$label4"
description = "Messages requiring an action"
writable = true

[emails.incoming]
user_name = "alice@example.test"
password = "alice-password"
host = "127.0.0.1"
port = {IMAP_PORT}
use_ssl = false
start_ssl = false
verify_ssl = true

[emails.outgoing]
user_name = "alice@example.test"
password = "alice-password"
host = "127.0.0.1"
port = {SMTP_PORT}
use_ssl = false
start_ssl = false
verify_ssl = true

[[emails]]
account_name = "bob"
full_name = "Bob Example"
email_address = "bob@example.test"
save_to_sent = false

[emails.incoming]
user_name = "bob@example.test"
password = "bob-password"
host = "127.0.0.1"
port = {IMAP_PORT}
use_ssl = false
start_ssl = false
verify_ssl = true
"""


@dataclass(frozen=True)
class ObservedMessage:
    uid: str
    message: Message
    flags: set[str]


@contextlib.contextmanager
def _imap_session(credentials: tuple[str, str]) -> Iterator[imaplib.IMAP4]:
    client = imaplib.IMAP4(IMAP_HOST, IMAP_PORT, timeout=5)
    try:
        status, _ = client.login(*credentials)
        assert status == "OK"
        yield client
    finally:
        with contextlib.suppress(Exception):
            client.logout()


def _wait_until_ready(timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=2) as smtp:
                smtp.login(*ALICE)
            with _imap_session(BOB):
                pass
            return
        except (OSError, smtplib.SMTPException, imaplib.IMAP4.error, AssertionError) as exc:
            last_error = exc
            time.sleep(0.25)
    pytest.fail(f"GreenMail is not ready on SMTP {SMTP_PORT}/IMAP {IMAP_PORT}: {last_error}")


def _ensure_empty_mailboxes(credentials: tuple[str, str], mailboxes: list[str]) -> None:
    with _imap_session(credentials) as client:
        for mailbox in mailboxes:
            if mailbox != "INBOX":
                status, _ = client.create(mailbox)
                assert status in {"OK", "NO"}
            status, _ = client.select(mailbox)
            assert status == "OK"
            status, data = client.uid("search", None, "ALL")
            assert status == "OK"
            for uid in (data[0] or b"").split():
                status, _ = client.uid("store", uid, "+FLAGS.SILENT", r"(\Deleted)")
                assert status == "OK"
            status, _ = client.expunge()
            assert status == "OK"


def _message_count(credentials: tuple[str, str], mailbox: str) -> int:
    with _imap_session(credentials) as client:
        status, data = client.select(mailbox, readonly=True)
        assert status == "OK"
        return int(data[0])


def _find_message(credentials: tuple[str, str], mailbox: str, subject: str) -> ObservedMessage | None:
    with _imap_session(credentials) as client:
        status, _ = client.select(mailbox, readonly=True)
        assert status == "OK"
        status, data = client.uid("search", None, "ALL")
        assert status == "OK"
        for uid in reversed((data[0] or b"").split()):
            status, fetched = client.uid("fetch", uid, "(BODY.PEEK[] FLAGS)")
            assert status == "OK"
            response = next((item for item in fetched if isinstance(item, tuple)), None)
            assert response is not None
            metadata, raw_message = response
            message = BytesParser(policy=policy.default).parsebytes(raw_message)
            if str(message.get("Subject", "")) != subject:
                continue
            flag_match = re.search(rb"FLAGS \(([^)]*)\)", metadata)
            flags = set(flag_match.group(1).decode().split()) if flag_match else set()
            return ObservedMessage(uid.decode(), message, flags)
    return None


def _wait_for_message(credentials: tuple[str, str], mailbox: str, subject: str, timeout: float = 5) -> ObservedMessage:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        observed = _find_message(credentials, mailbox, subject)
        if observed is not None:
            return observed
        time.sleep(0.1)
    pytest.fail(f"Message {subject!r} did not arrive in {mailbox!r}")


def _seed_message_as(
    sender: tuple[str, str],
    recipient: str,
    subject: str,
    body: str,
) -> None:
    message = EmailMessage()
    message["From"] = sender[0]
    message["To"] = recipient
    message["Subject"] = subject
    message["Message-ID"] = make_msgid(domain="example.test")
    message.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=5) as smtp:
        smtp.login(*sender)
        smtp.send_message(message)


def _seed_message_with_attachment_as(
    sender: tuple[str, str],
    recipient: str,
    subject: str,
    body: str,
    *,
    filename: str,
    payload: bytes,
    maintype: str,
    subtype: str,
) -> None:
    """Plant a real multipart source message so a forward has parts to carry."""
    message = EmailMessage()
    message["From"] = sender[0]
    message["To"] = recipient
    message["Subject"] = subject
    message["Message-ID"] = make_msgid(domain="example.test")
    message.set_content(body)
    message.add_attachment(payload, maintype=maintype, subtype=subtype, filename=filename)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=5) as smtp:
        smtp.login(*sender)
        smtp.send_message(message)


def _seed_message(subject: str, body: str) -> None:
    _seed_message_as(ALICE, BOB[0], subject, body)


def _append_message_at(
    credentials: tuple[str, str],
    mailbox: str,
    *,
    sender: str,
    recipient: str,
    subject: str,
    body: str,
    internal_date: datetime,
) -> None:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    message["Date"] = "Fri, 01 Jan 1999 00:00:00 +0000"
    message["Message-ID"] = make_msgid(domain="example.test")
    message.set_content(body)
    with _imap_session(credentials) as client:
        status, _ = client.append(mailbox, None, internal_date, message.as_bytes())
        assert status == "OK"


def _mark_deleted_without_expunge(credentials: tuple[str, str], mailbox: str, uid: str) -> None:
    """Simulate another client leaving an unrelated message pending deletion."""
    with _imap_session(credentials) as client:
        status, _ = client.select(mailbox)
        assert status == "OK"
        status, _ = client.uid("store", uid, "+FLAGS.SILENT", r"(\Deleted)")
        assert status == "OK"


def _add_flags(credentials: tuple[str, str], mailbox: str, uid: str, flags: str) -> None:
    with _imap_session(credentials) as client:
        status, _ = client.select(mailbox)
        assert status == "OK"
        status, _ = client.uid("store", uid, "+FLAGS.SILENT", f"({flags})")
        assert status == "OK"


def _text_content(result: Any) -> str:
    return "\n".join(item.text for item in result.content if isinstance(item, TextContent))


async def _call_tool(session: ClientSession, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = await session.call_tool(name, arguments=arguments)
    assert result.isError is not True, f"{name} failed: {_text_content(result)}"
    assert result.structuredContent is not None, f"{name} returned no structured content"
    return result.structuredContent


async def _assert_empty_recipient_policy_blocks_compose(
    session: ClientSession, account_name: str, source_uid: str
) -> None:
    assert (await _call_tool(session, "list_allowed_recipients", {}))["result"] == []
    counts_before = (
        _message_count(BOB, "INBOX"),
        _message_count(ALICE, "Drafts"),
        _message_count(ALICE, "INBOX"),
    )
    for tool_name, arguments in (
        ("send_email", {"subject": "Denied send", "body": "Synthetic body"}),
        ("forward_email", {"email_id": source_uid}),
        ("save_to_mailbox", {"subject": "Denied draft", "body": "Synthetic body"}),
    ):
        result = await session.call_tool(
            tool_name, arguments={"account_name": account_name, "to": [BOB[0]], **arguments}
        )
        assert result.isError is True
        assert "An empty allowlist denies all recipients" in _text_content(result)
        assert "CLI/UI" in _text_content(result)
    assert (
        _message_count(BOB, "INBOX"),
        _message_count(ALICE, "Drafts"),
        _message_count(ALICE, "INBOX"),
    ) == counts_before


async def _metadata_for_subject_in_mailbox(
    session: ClientSession, account_name: str, mailbox: str, subject: str
) -> dict[str, Any]:
    payload = await _call_tool(
        session,
        "list_emails_metadata",
        {"account_name": account_name, "mailbox": mailbox, "subject": subject, "page_size": 50},
    )
    matches = [email for email in payload["emails"] if email["subject"] == subject]
    assert len(matches) == 1, payload
    return matches[0]


async def _metadata_for_subject(session: ClientSession, account_name: str, subject: str) -> dict[str, Any]:
    return await _metadata_for_subject_in_mailbox(session, account_name, "INBOX", subject)


def _run_cli(console_script: Path, env: dict[str, str], arguments: list[str], *, stdin: str | None = None) -> str:
    completed = subprocess.run(  # noqa: S603 - fixed installed script with test-owned arguments
        [str(console_script), *arguments],
        cwd=Path.cwd(),
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return completed.stdout


def _update_recipient_policy(console_script: Path, env: dict[str, str], recipients: str) -> None:
    policy = json.loads(_run_cli(console_script, env, ["config", "policy", "--json"]))["data"]
    _run_cli(
        console_script,
        env,
        [
            "config",
            "update-policy",
            "--expected-revision",
            str(policy["revision"]),
            "--allowed-recipients",
            recipients,
        ],
    )


@pytest.mark.asyncio
async def test_managed_cli_setup_restart_and_stdio_list_mailboxes_against_greenmail(tmp_path: Path) -> None:
    """Prove CLI setup -> test -> restart -> live managed IMAP without catalog activation."""
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["INBOX", "Drafts", "Archive", "WildcardDrafts"])
    subject = f"managed-index-{uuid.uuid4().hex}"
    _seed_message_as(BOB, ALICE[0], subject, "Managed indexed metadata")
    _wait_for_message(ALICE, "INBOX", subject)
    app_dir = tmp_path / "managed-app"
    app_dir.mkdir(mode=0o700)
    app_dir.chmod(0o700)
    config_path = app_dir / "config.toml"
    database = app_dir / "catalog.sqlite3"
    keyring_path = app_dir / "e2e-keyring.sqlite3"
    console_script = Path(sys.executable).with_name("mcp-email-server")
    assert console_script.is_file()
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_E2E_KEYRING_PATH": str(keyring_path),
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
        "PYTHON_KEYRING_BACKEND": "dev.greenmail.file_keyring.FileKeyring",
        "PYTHONPATH": str(Path.cwd()),
    })

    _run_cli(console_script, server_env, ["config", "init", "--database", str(database)])
    bootstrap = read_bootstrap(config_path)
    assert bootstrap.mode == "managed"
    assert bootstrap.db_path == database
    assert not config_path.exists()
    add_arguments = [
        "account",
        "add",
        "alice-managed",
        "--email",
        ALICE[0],
        "--full-name",
        "Alice Managed",
        "--imap-host",
        IMAP_HOST,
        "--imap-port",
        str(IMAP_PORT),
        "--imap-user",
        ALICE[0],
        "--no-imap-ssl",
        "--smtp-host",
        SMTP_HOST,
        "--smtp-port",
        str(SMTP_PORT),
        "--smtp-user",
        ALICE[0],
        "--no-smtp-ssl",
        "--password-stdin",
    ]
    assert ALICE[1] not in add_arguments
    add_output = _run_cli(console_script, server_env, add_arguments, stdin=f"{ALICE[1]}\n{ALICE[1]}\n")
    assert ALICE[1] not in add_output
    test_output = _run_cli(console_script, server_env, ["account", "test", "alice-managed"])
    assert "connectivity test passed" in test_output
    counts_before = (_message_count(ALICE, "INBOX"), _message_count(BOB, "INBOX"))
    outgoing_test_output = _run_cli(
        console_script,
        server_env,
        ["account", "test", "alice-managed", "outgoing"],
    )
    assert "Outgoing connectivity test passed" in outgoing_test_output
    assert (_message_count(ALICE, "INBOX"), _message_count(BOB, "INBOX")) == counts_before
    assert read_bootstrap(config_path).mode == "managed"
    assert not config_path.exists()

    server = StdioServerParameters(
        command=str(console_script),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(
            read_stream,
            write_stream,
            read_timeout_seconds=timedelta(seconds=15),
        ) as session:
            await session.initialize()
            accounts = await _call_tool(session, "list_available_accounts", {})
            assert [account["account_name"] for account in accounts["result"]] == ["alice-managed"]
            assert ALICE[1] not in str(accounts)
            mailboxes = await _call_tool(session, "list_mailboxes", {"account_name": "alice-managed"})
            assert "INBOX" in {mailbox["name"] for mailbox in mailboxes["result"]}
            metadata = await _call_tool(
                session,
                "list_emails_metadata",
                {"account_name": "alice-managed", "page_size": 10},
            )
            assert metadata["total"] == 1
            assert metadata["emails"][0]["subject"] == subject
            with contextlib.closing(sqlite3.connect(database)) as connection:
                assert connection.execute("SELECT version FROM schema_metadata").fetchone()[0] == SCHEMA_VERSION
                assert connection.execute("SELECT completeness FROM index_coverage").fetchone()[0] == "COMPLETE"

            managed_uid = metadata["emails"][0]["email_id"]
            await _assert_empty_recipient_policy_blocks_compose(session, "alice-managed", managed_uid)
            # Policy changes must be visible in this same stdio session: default
            # denial -> explicit permission -> clearing the last recipient.
            _update_recipient_policy(console_script, server_env, BOB[0])
            assert (await _call_tool(session, "list_allowed_recipients", {}))["result"] == [BOB[0]]
            allowed_subject = f"managed-allowed-{uuid.uuid4().hex}"
            await _call_tool(
                session,
                "send_email",
                {
                    "account_name": "alice-managed",
                    "to": [BOB[0]],
                    "subject": allowed_subject,
                    "body": "Explicitly allowed synthetic message",
                },
            )
            _wait_for_message(BOB, "INBOX", allowed_subject)
            _update_recipient_policy(console_script, server_env, "*")
            assert (await _call_tool(session, "list_allowed_recipients", {}))["result"] == ["*"]
            wildcard_draft_subject = f"managed-wildcard-draft-{uuid.uuid4().hex}"
            await _call_tool(
                session,
                "save_to_mailbox",
                {
                    "account_name": "alice-managed",
                    "to": ["dynamic@partner.test"],
                    "subject": wildcard_draft_subject,
                    "mailbox": "WildcardDrafts",
                    "body": "Explicit wildcard draft",
                },
            )
            _wait_for_message(ALICE, "WildcardDrafts", wildcard_draft_subject)
            _update_recipient_policy(console_script, server_env, "")
            await _assert_empty_recipient_policy_blocks_compose(session, "alice-managed", managed_uid)
            _update_recipient_policy(console_script, server_env, BOB[0])
            mark = await _call_tool(
                session,
                "mark_emails_as_read",
                {"account_name": "alice-managed", "email_ids": [managed_uid]},
            )
            assert mark["result"] == "Successfully marked 1 email(s) as read"
            assert r"\Seen" in _wait_for_message(ALICE, "INBOX", subject).flags
            unset_seen = await _call_tool(
                session,
                "set_email_flags",
                {
                    "account_name": "alice-managed",
                    "email_ids": [managed_uid],
                    "operation": "remove",
                    "flags": [r"\Seen"],
                },
            )
            assert unset_seen["result"] == r"Successfully removed \Seen from 1 email(s)"
            assert r"\Seen" not in _wait_for_message(ALICE, "INBOX", subject).flags
            set_flagged = await _call_tool(
                session,
                "set_email_flags",
                {
                    "account_name": "alice-managed",
                    "email_ids": [managed_uid],
                    "operation": "add",
                    "flags": [r"\Flagged"],
                },
            )
            assert set_flagged["result"] == r"Successfully added \Flagged to 1 email(s)"
            assert r"\Flagged" in _wait_for_message(ALICE, "INBOX", subject).flags
            with contextlib.closing(sqlite3.connect(database)) as connection:
                assert connection.execute("SELECT COUNT(*) FROM index_coverage").fetchone()[0] == 0

            refreshed = await _call_tool(
                session,
                "list_emails_metadata",
                {"account_name": "alice-managed", "page_size": 10},
            )
            assert refreshed["total"] == 1
            move = await _call_tool(
                session,
                "move_emails",
                {
                    "account_name": "alice-managed",
                    "email_ids": [managed_uid],
                    "source_mailbox": "INBOX",
                    "destination_mailbox": "Archive",
                },
            )
            assert move["result"] == "Successfully moved 1 email(s) to Archive"
            assert _find_message(ALICE, "INBOX", subject) is None
            _wait_for_message(ALICE, "Archive", subject)
            with contextlib.closing(sqlite3.connect(database)) as connection:
                assert connection.execute("SELECT COUNT(*) FROM index_coverage").fetchone()[0] == 0

            draft_subject = f"managed-draft-{uuid.uuid4().hex}"
            saved = await _call_tool(
                session,
                "save_to_mailbox",
                {
                    "account_name": "alice-managed",
                    "to": [BOB[0]],
                    "subject": draft_subject,
                    "body": "Managed draft body",
                    "mailbox": "Drafts",
                },
            )
            assert saved["status"] == "succeeded" and saved["mailbox"] == "Drafts"
            draft = _wait_for_message(ALICE, "Drafts", draft_subject)
            draft_page = await _call_tool(
                session,
                "list_emails_metadata",
                {"account_name": "alice-managed", "mailbox": "Drafts", "page_size": 10},
            )
            assert draft_page["total"] == 1
            deleted = await _call_tool(
                session,
                "delete_emails",
                {
                    "account_name": "alice-managed",
                    "email_ids": [draft.uid],
                    "mailbox": "Drafts",
                },
            )
            assert deleted["result"] == "Successfully deleted 1 email(s)"
            assert _find_message(ALICE, "Drafts", draft_subject) is None
            with contextlib.closing(sqlite3.connect(database)) as connection:
                remaining = connection.execute(
                    """SELECT COUNT(*) FROM index_coverage c
                       JOIN mailbox_projection m ON m.id = c.mailbox_id
                       WHERE m.remote_name = 'Drafts'"""
                ).fetchone()[0]
                assert remaining == 0

            invalid = await session.call_tool(
                "mark_emails_as_read",
                arguments={"account_name": "alice-managed", "email_ids": ["01"]},
            )
            assert invalid.isError is True
            validation_error = _text_content(invalid)
            assert "email_ids.0" in validation_error
            assert "pattern" in validation_error.lower()

            # Disablement commits in a separate management process and must be
            # observed before the next provider access in this same stdio session.
            _run_cli(
                console_script,
                server_env,
                ["account", "disable", "alice-managed", "--expected-revision", "3"],
            )
            denied = await session.call_tool("list_mailboxes", arguments={"account_name": "alice-managed"})
            assert denied.isError is True
            assert "not found" in _text_content(denied).lower()
            denied_metadata = await session.call_tool(
                "list_emails_metadata",
                arguments={"account_name": "alice-managed"},
            )
            assert denied_metadata.isError is True
            assert "not found" in _text_content(denied_metadata).lower()
            denied_mutation = await session.call_tool(
                "mark_emails_as_read",
                arguments={"account_name": "alice-managed", "email_ids": [managed_uid]},
            )
            assert denied_mutation.isError is True
            assert "not found" in _text_content(denied_mutation).lower()

            # Credential detachment, replacement, re-enable, active update, and
            # soft removal must all be observed by the already-running server.
            _run_cli(
                console_script,
                server_env,
                [
                    "account",
                    "remove-secret",
                    "alice-managed",
                    "incoming",
                    "--expected-revision",
                    "4",
                ],
            )
            _run_cli(
                console_script,
                server_env,
                ["account", "set-secret", "alice-managed", "incoming", "--password-stdin"],
                stdin=f"{ALICE[1]}\n",
            )
            _run_cli(
                console_script,
                server_env,
                ["account", "enable", "alice-managed", "--expected-revision", "6"],
            )
            restored = await _call_tool(session, "list_mailboxes", {"account_name": "alice-managed"})
            assert "INBOX" in {mailbox["name"] for mailbox in restored["result"]}
            _run_cli(
                console_script,
                server_env,
                [
                    "account",
                    "update",
                    "alice-managed",
                    "--expected-revision",
                    "7",
                    "--name",
                    "alice-managed-updated",
                ],
            )
            updated_accounts = await _call_tool(session, "list_available_accounts", {})
            assert [account["account_name"] for account in updated_accounts["result"]] == ["alice-managed-updated"]
            _run_cli(
                console_script,
                server_env,
                ["account", "disable", "alice-managed-updated", "--expected-revision", "8"],
            )
            _run_cli(
                console_script,
                server_env,
                [
                    "account",
                    "remove",
                    "alice-managed-updated",
                    "--expected-revision",
                    "9",
                    "--confirm",
                    "alice-managed-updated",
                ],
            )
            removed = await session.call_tool("list_mailboxes", arguments={"account_name": "alice-managed-updated"})
            assert removed.isError is True
            assert "not found" in _text_content(removed).lower()


@pytest.mark.asyncio
async def test_explicit_legacy_import_preview_apply_and_managed_stdio_against_greenmail(tmp_path: Path) -> None:
    """Prove effective legacy preview, confirmed import, automatic cutover, and stdio."""
    _wait_until_ready()
    app_dir = tmp_path / "managed-import"
    app_dir.mkdir(mode=0o700)
    app_dir.chmod(0o700)
    config_path = app_dir / "config.toml"
    config_path.write_text(CONFIG_TEMPLATE)
    config_path.chmod(0o600)
    database = app_dir / "catalog.sqlite3"
    keyring_path = app_dir / "e2e-keyring.sqlite3"
    console_script = Path(sys.executable).with_name("mcp-email-server")
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_E2E_KEYRING_PATH": str(keyring_path),
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
        "PYTHON_KEYRING_BACKEND": "dev.greenmail.file_keyring.FileKeyring",
        "PYTHONPATH": str(Path.cwd()),
        # A complete environment account proves effective legacy composition.
        "MCP_EMAIL_SERVER_ACCOUNT_NAME": "environment-only",
        "MCP_EMAIL_SERVER_EMAIL_ADDRESS": ALICE[0],
        "MCP_EMAIL_SERVER_PASSWORD": ALICE[1],
        "MCP_EMAIL_SERVER_IMAP_HOST": IMAP_HOST,
        "MCP_EMAIL_SERVER_IMAP_PORT": str(IMAP_PORT),
        "MCP_EMAIL_SERVER_IMAP_SSL": "false",
    })

    _run_cli(console_script, server_env, ["config", "init", "--database", str(database)])
    stored_source = config_path.read_bytes()
    preview = _run_cli(console_script, server_env, ["config", "import-legacy"])
    assert "account=alice action=create" in preview
    assert "account=bob action=create" in preview
    assert "account=environment-only action=create" in preview
    assert "secret_source=environment" in preview
    assert ALICE[1] not in preview
    with contextlib.closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM managed_account").fetchone()[0] == 0

    applied = _run_cli(
        console_script,
        server_env,
        ["config", "import-legacy", "--apply"],
        stdin="IMPORT\n",
    )
    assert "created=environment-only,alice,bob" in applied
    assert config_path.read_bytes() == stored_source
    bootstrap = read_bootstrap(config_path)
    assert bootstrap.mode == "managed"
    assert bootstrap.db_path == database
    assert bootstrap.revision == 2
    test_output = _run_cli(console_script, server_env, ["account", "test", "alice"])
    assert "connectivity test passed" in test_output
    environment_test = _run_cli(console_script, server_env, ["account", "test", "environment-only"])
    assert "connectivity test passed" in environment_test

    server = StdioServerParameters(
        command=str(console_script),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(
            read_stream,
            write_stream,
            read_timeout_seconds=timedelta(seconds=15),
        ) as session:
            await session.initialize()
            accounts = await _call_tool(session, "list_available_accounts", {})
            assert {account["account_name"] for account in accounts["result"]} == {
                "alice",
                "bob",
                "environment-only",
            }
            mailboxes = await _call_tool(session, "list_mailboxes", {"account_name": "alice"})
            assert "INBOX" in {mailbox["name"] for mailbox in mailboxes["result"]}


@pytest.mark.asyncio
async def test_managed_stdio_missing_database_fails_closed_without_legacy_fallback(tmp_path: Path) -> None:
    """A selected managed catalog cannot silently fall back to preserved TOML rows."""
    app_dir = tmp_path / "managed-fail-closed"
    app_dir.mkdir(mode=0o700)
    app_dir.chmod(0o700)
    config_path = app_dir / "config.toml"
    database = app_dir / "catalog.sqlite3"
    keyring_path = app_dir / "e2e-keyring.sqlite3"
    console_script = Path(sys.executable).with_name("mcp-email-server")
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_E2E_KEYRING_PATH": str(keyring_path),
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
        "PYTHON_KEYRING_BACKEND": "dev.greenmail.file_keyring.FileKeyring",
        "PYTHONPATH": str(Path.cwd()),
    })
    _run_cli(console_script, server_env, ["config", "init", "--database", str(database)])
    _run_cli(
        console_script,
        server_env,
        [
            "account",
            "add",
            "managed-only",
            "--email",
            ALICE[0],
            "--full-name",
            "Managed Only",
            "--imap-host",
            IMAP_HOST,
            "--imap-port",
            str(IMAP_PORT),
            "--imap-user",
            ALICE[0],
            "--no-imap-ssl",
            "--password-stdin",
        ],
        stdin=f"{ALICE[1]}\n",
    )
    # Preserve a complete legacy account as a fallback tripwire. Managed startup
    # must ignore it even when the selected database disappears.
    with config_path.open("a") as destination:
        destination.write("\n" + CONFIG_TEMPLATE)
    config_path.chmod(0o600)
    missing_path = database.with_suffix(".missing")
    database.rename(missing_path)

    completed = subprocess.run(  # noqa: S603 - fixed installed script and literal stdio command
        [str(console_script), "stdio"],
        cwd=Path.cwd(),
        env=server_env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    output = completed.stdout + completed.stderr
    assert completed.returncode == 1
    assert "missing" in output.lower()
    assert "alice-password" not in output
    assert "alice" not in output.lower()


@pytest.mark.asyncio
async def test_read_html_and_save_formatted_reply_draft_over_stdio(tmp_path: Path) -> None:
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["INBOX", "Drafts"])
    first_html = "<p>Keep <strong>this formatting</strong>.</p>"
    second_html = "<p>Keep the <em>rest of the message</em>, too.</p>"
    html = first_html + second_html
    message = EmailMessage()
    message["From"] = BOB[0]
    message["To"] = ALICE[0]
    message["Subject"] = "HTML draft source"
    message["Message-ID"] = "<html-draft-source@example.test>"
    message.set_content("Plain alternative")
    message.add_alternative("<p>Non-selected HTML alternative</p>", subtype="html")
    mixed = EmailMessage()
    mixed.make_mixed()
    mixed.attach(MIMEText(first_html, "html"))
    mixed.add_attachment(b"%PDF-1.4\nTEST\n%%EOF", "application", "pdf", disposition="inline", filename="inline.pdf")
    mixed.attach(MIMEText(second_html, "html"))
    message.attach(mixed)
    with _imap_session(ALICE) as client:
        status, _ = client.append("INBOX", None, None, message.as_bytes(policy=policy.SMTP))
        assert status == "OK"
    original = _wait_for_message(ALICE, "INBOX", "HTML draft source")
    config_path = tmp_path / "config.toml"
    config = CONFIG_TEMPLATE.replace(
        'account_name = "alice"\n', 'account_name = "alice"\nallow_protocol_commands = false\n'
    )
    config_path.write_text(config, encoding="utf-8")
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env["MCP_EMAIL_SERVER_CONFIG_PATH"] = str(config_path)
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")), args=["stdio"], env=server_env, cwd=Path.cwd()
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            query = {"account_name": "alice", "email_ids": [original.uid]}
            [default] = (await _call_tool(session, "get_emails_content", query))["emails"]
            assert "html_body" not in default
            [item] = (await _call_tool(session, "get_emails_content", {**query, "include_html": True}))["emails"]
            assert item["body"].splitlines() == ["Plain alternative"]
            assert item["attachments"] == ["inline.pdf"]
            assert item["html_body"] == html
            await _call_tool(
                session,
                "save_to_mailbox",
                {
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "subject": "Re: HTML draft source",
                    "in_reply_to": item["message_id"],
                    "references": item["message_id"],
                    "html_body": "<p>Reply</p><blockquote>" + item["html_body"] + "</blockquote>",
                },
            )

    draft = _wait_for_message(ALICE, "Drafts", "Re: HTML draft source")
    assert r"\Draft" in draft.flags
    assert draft.message["In-Reply-To"] == "<html-draft-source@example.test>"
    assert draft.message.get_content_type() == "text/html"
    payload = draft.message.get_payload(decode=True)
    assert isinstance(payload, bytes)
    assert payload.splitlines() == [f"<p>Reply</p><blockquote>{html}</blockquote>".encode()]


@pytest.mark.asyncio
async def test_read_duplicate_attachments_by_id_over_stdio(tmp_path: Path) -> None:
    _wait_until_ready()
    subject = f"Duplicate attachment selectors {uuid.uuid4().hex}"
    image_bytes = [b"first image\x00", b"second image\xff", b"third image\x00\xff"]
    content_ids = [f"image-{index}@example.test" for index in (1, 2, 3)]
    html = "".join(f'<img src="cid:{cid}">' for cid in reversed(content_ids))
    message = EmailMessage()
    message["From"] = ALICE[0]
    message["To"] = BOB[0]
    message["Subject"] = subject
    message.set_content(html, subtype="html")
    for cid, payload in zip(content_ids, image_bytes, strict=True):
        message.add_related(payload, "image", "png", cid=f"<{cid}>", filename="image.png")
    message.add_related(b"notes", "text", "plain", filename="notes.txt")
    with _imap_session(BOB) as client:
        status, _ = client.append("INBOX", None, None, message.as_bytes(policy=policy.SMTP))
        assert status == "OK"
    original = _wait_for_message(BOB, "INBOX", subject)

    config_path = tmp_path / "config.toml"
    config_path.write_text(CONFIG_TEMPLATE, encoding="utf-8")
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env["MCP_EMAIL_SERVER_CONFIG_PATH"] = str(config_path)
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")), args=["stdio"], env=server_env, cwd=Path.cwd()
    )

    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            account = {"account_name": "bob"}
            query = {**account, "email_ids": [original.uid]}
            [default] = (await _call_tool(session, "get_emails_content", query))["emails"]
            assert "attachment_details" not in default
            assert default["attachments"] == ["image.png"] * 3 + ["notes.txt"]
            [item] = (
                await _call_tool(
                    session, "get_emails_content", {**query, "include_attachment_details": True, "include_html": True}
                )
            )["emails"]
            assert item["attachments"] == default["attachments"]
            assert re.findall(r"cid:([^\"]+)", item["html_body"]) == list(reversed(content_ids))
            assert item["attachment_details"] == [
                {
                    "attachment_id": f"outer:{index}",
                    "filename": "image.png",
                    "content_id": f"<{cid}>",
                    "mime_type": "image/png",
                }
                for index, cid in enumerate(content_ids, 1)
            ] + [{"attachment_id": "outer:4", "filename": "notes.txt", "mime_type": "text/plain"}]

            arguments = {**account, "email_id": original.uid, "attachment_name": "image.png"}
            destination = tmp_path / "selected.png"
            image_details = item["attachment_details"][:3]
            cases = [
                (arguments, image_bytes[0]),
                ({**arguments, "attachment_id": None}, image_bytes[0]),
                *(
                    ({**arguments, "attachment_id": detail["attachment_id"]}, payload)
                    for detail, payload in zip(image_details, image_bytes, strict=True)
                ),
            ]
            for selected, expected in cases:
                result = await session.call_tool("get_attachment_content", arguments=selected)
                assert result.isError is not True, _text_content(result)
                [attachment] = result.content
                assert isinstance(attachment, EmbeddedResource) and isinstance(
                    attachment.resource, BlobResourceContents
                )
                assert base64.b64decode(attachment.resource.blob) == expected
                saved = await _call_tool(session, "download_attachment", {**selected, "save_path": str(destination)})
                assert saved["size"] == len(expected) and destination.read_bytes() == expected

            for bad_id in ("null", "  null ", "outer:02", "outer:99", "decrypted:2", "outer:4"):
                selected = {**arguments, "attachment_id": bad_id}
                result = await session.call_tool("get_attachment_content", arguments=selected)
                assert result.isError is True and "attachment_id" in _text_content(result)
                result = await session.call_tool(
                    "download_attachment", arguments={**selected, "save_path": str(destination)}
                )
                assert result.isError is True and "attachment_id" in _text_content(result)
                assert destination.read_bytes() == image_bytes[2]

    assert "\\Seen" not in _wait_for_message(BOB, "INBOX", subject).flags


@pytest.mark.asyncio
async def test_content_headers_and_calendar_over_stdio_against_greenmail(tmp_path: Path) -> None:
    _wait_until_ready()
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    message = EmailMessage()
    message["Received"] = "by mx.example.test"
    message["Authentication-Results"] = "mx.example.test; dmarc=pass"
    message["Received"] = "by upstream.example.test"
    message["From"] = ALICE[0]
    message["To"] = BOB[0]
    message["Cc"] = "carbon@example.test"
    message["Reply-To"] = "billing@example.test"
    message["Subject"] = "Synthetic content header and calendar test"
    message.set_content("Synthetic body")
    message.add_alternative(
        "BEGIN:VCALENDAR\nMETHOD:REQUEST\nBEGIN:VEVENT\nUID:greenmail-test\n"
        "SUMMARY:Synthetic meeting\nDTSTART:20261201T100000Z\n"
        "CONFERENCE:https://example.test/join\nEND:VEVENT\nEND:VCALENDAR\n",
        subtype="calendar",
    )
    with _imap_session(BOB) as client:
        status, _ = client.append("INBOX", None, None, message.as_bytes(policy=policy.SMTP))
        assert status == "OK"
    observed = _find_message(BOB, "INBOX", str(message["Subject"]))
    assert observed is not None
    config_path = tmp_path / "config.toml"
    config_path.write_text(CONFIG_TEMPLATE)
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_CREDENTIAL_STORAGE": "plaintext",
    })
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")), args=["stdio"], env=server_env, cwd=Path.cwd()
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            query = {"account_name": "bob", "email_ids": [observed.uid]}
            default_result = await _call_tool(session, "get_emails_content", query)
            [email] = default_result["emails"]
            assert email["to"] == [BOB[0]] and email["cc"] == ["carbon@example.test"]
            assert "recipients" not in email and "revision" not in email
            for filters in ({}, {}, {"seen": False}):
                [metadata] = (await _call_tool(session, "list_emails_metadata", {"account_name": "bob", **filters}))[
                    "emails"
                ]
                assert metadata["to"] == [BOB[0]] and metadata["cc"] == ["carbon@example.test"]
                assert "attachments" not in metadata and "recipients" not in metadata
            assert email["headers"] == [
                {"name": "Received", "value": "by mx.example.test"},
                {"name": "Authentication-Results", "value": "mx.example.test; dmarc=pass"},
                {"name": "Received", "value": "by upstream.example.test"},
                {"name": "Reply-To", "value": "billing@example.test"},
            ]
            assert email["body"].splitlines() == ["Synthetic body"] and email["attachments"] == []
            [event] = email["calendar_events"]
            assert event["method"] == "REQUEST" and event["uid"] == "greenmail-test"
            assert event["summary"] == "Synthetic meeting" and event["start"] == "2026-12-01T10:00:00Z"
            assert event["meeting_urls"] == ["https://example.test/join"]
            custom = await _call_tool(session, "get_emails_content", {**query, "include_headers": ["subject"]})
            assert custom["emails"][0]["headers"] == [{"name": "Subject", "value": str(message["Subject"])}]
            disabled = await _call_tool(session, "get_emails_content", {**query, "include_headers": []})
            assert "headers" not in disabled["emails"][0]
    after = _find_message(BOB, "INBOX", str(message["Subject"]))
    assert after is not None and "\\Seen" not in after.flags


@pytest.mark.asyncio
async def test_local_to_search_cache_restart_and_append_against_greenmail(tmp_path: Path) -> None:
    """Exercise real MCP, IMAP header parsing, SQLite reuse, and append-only sync."""
    _wait_until_ready()
    _ensure_empty_mailboxes(BOB, ["INBOX"])

    def append(*, cc_only: bool, subject: str) -> None:
        message = EmailMessage()
        message["From"] = ALICE[0]
        message["Cc" if cc_only else "To"] = BOB[0]
        message["Subject"] = subject
        message["Date"] = "Wed, 02 Sep 2026 17:00:00 +0000"
        message.set_content("Synthetic local-search regression message")
        with _imap_session(BOB) as client:
            status, _ = client.append("INBOX", None, None, message.as_bytes(policy=policy.SMTP))
            assert status == "OK"

    append(cc_only=False, subject="To match")
    append(cc_only=True, subject="Cc only")
    config_path = tmp_path / "config.toml"
    config_path.write_text(CONFIG_TEMPLATE)
    config_path.chmod(0o600)
    database = tmp_path / "db.sqlite3"
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_CREDENTIAL_STORAGE": "plaintext",
        "MCP_EMAIL_SERVER_IMAP_SEARCH_MODE": "local",
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
    })
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    observed_at = None
    for restart in (False, True):
        async with stdio_client(server) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                query = {"account_name": "bob", "to_address": BOB[0]}
                for _ in range(2):
                    result = await _call_tool(session, "list_emails_metadata", query)
                    assert result["total"] == 1
                    assert [row["subject"] for row in result["emails"]] == ["To match"]
                    with contextlib.closing(sqlite3.connect(database)) as connection:
                        timestamp = connection.execute("SELECT observed_at FROM index_coverage").fetchone()[0]
                        assert (
                            connection.execute(
                                "SELECT COUNT(*) FROM message_metadata_projection WHERE to_addresses_json IS NULL"
                            ).fetchone()[0]
                            == 0
                        )
                    if observed_at is None:
                        observed_at = timestamp
                    else:
                        assert timestamp == observed_at
                if restart:
                    append(cc_only=False, subject="New To match")
                    for _ in range(2):
                        result = await _call_tool(session, "list_emails_metadata", query)
                        assert result["total"] == 2
                        assert {row["subject"] for row in result["emails"]} == {"To match", "New To match"}
                    with contextlib.closing(sqlite3.connect(database)) as connection:
                        assert connection.execute("SELECT message_count FROM index_coverage").fetchone()[0] == 3


@pytest.mark.asyncio
async def test_metadata_index_paging_fallback_and_restart_reuse_against_greenmail(tmp_path: Path) -> None:
    """Exercise population, qualified SQLite reuse, filters, bounds, and restart."""
    _wait_until_ready()
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    run_id = uuid.uuid4().hex
    subjects = [f"metadata-index-{run_id}-{number}" for number in range(5)]
    internal_dates = [
        datetime(2026, 9, 2, 16, 47, 59, tzinfo=UTC),
        datetime(2026, 9, 2, 16, 48, tzinfo=UTC),
        datetime(2026, 9, 2, 17, 0, tzinfo=UTC),
        datetime(2026, 9, 2, 19, 12, 59, tzinfo=UTC),
        datetime(2026, 9, 2, 19, 13, tzinfo=UTC),
    ]
    for number, (subject, internal_date) in enumerate(zip(subjects, internal_dates, strict=True)):
        _append_message_at(
            BOB,
            "INBOX",
            sender=ALICE[0],
            recipient=BOB[0],
            subject=subject,
            body=f"indexed body {number}; unique needle {run_id}-{number}",
            internal_date=internal_date,
        )
    flagged = _wait_for_message(BOB, "INBOX", subjects[2])
    _add_flags(BOB, "INBOX", flagged.uid, r"\Seen \Flagged")

    config_path = tmp_path / "config.toml"
    config_path.write_text(CONFIG_TEMPLATE)
    config_path.chmod(0o600)
    database = tmp_path / "db.sqlite3"
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_CREDENTIAL_STORAGE": "plaintext",
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
    })
    console_script = Path(sys.executable).with_name("mcp-email-server")
    server = StdioServerParameters(
        command=str(console_script),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )

    async def exercise_session(*, verify_filters: bool) -> tuple[str, dict[str, Any]]:
        async with stdio_client(server) as (read_stream, write_stream):
            async with ClientSession(
                read_stream,
                write_stream,
                read_timeout_seconds=timedelta(seconds=15),
            ) as session:
                await session.initialize()
                first = await _call_tool(
                    session,
                    "list_emails_metadata",
                    {"account_name": "bob", "page": 1, "page_size": 2},
                )
                assert first["total"] == 5
                assert len(first["emails"]) == 2
                assert [int(email["email_id"]) for email in first["emails"]] == sorted(
                    [int(email["email_id"]) for email in first["emails"]], reverse=True
                )
                with contextlib.closing(sqlite3.connect(database)) as connection:
                    coverage = connection.execute(
                        "SELECT completeness, message_count, observed_at FROM index_coverage"
                    ).fetchone()
                    rows = connection.execute("SELECT COUNT(*) FROM message_metadata_projection").fetchone()[0]
                assert coverage is not None
                assert coverage[0:2] == ("COMPLETE", 5)
                assert rows == 5

                second = await _call_tool(
                    session,
                    "list_emails_metadata",
                    {"account_name": "bob", "page": 2, "page_size": 2},
                )
                assert second["total"] == 5
                assert len(second["emails"]) == 2
                with contextlib.closing(sqlite3.connect(database)) as connection:
                    reused_at = connection.execute("SELECT observed_at FROM index_coverage").fetchone()[0]
                assert reused_at == coverage[2]

                if verify_filters:
                    filter_cases = [
                        ({"subject": subjects[1]}, 1),
                        ({"from_address": ALICE[0]}, 5),
                        ({"to_address": BOB[0]}, 5),
                        ({"seen": True}, 1),
                        ({"flagged": True}, 1),
                        ({"body": f"unique needle {run_id}-4"}, 1),
                        ({"text": subjects[3]}, 1),
                        ({"has_attachment": False}, 5),
                        ({"has_attachment": True}, 0),
                    ]
                    for filters, expected_total in filter_cases:
                        result = await _call_tool(
                            session,
                            "list_emails_metadata",
                            {"account_name": "bob", "page_size": 10, **filters},
                        )
                        assert result["total"] == expected_total, (filters, result)

                    datetime_arguments = {
                        "account_name": "bob",
                        "page_size": 2,
                        "since": "2026-09-02T16:48:00Z",
                        "before": "2026-09-02T19:13:00Z",
                    }
                    datetime_first = await _call_tool(
                        session,
                        "list_emails_metadata",
                        datetime_arguments,
                    )
                    datetime_second = await _call_tool(
                        session,
                        "list_emails_metadata",
                        {**datetime_arguments, "page": 2},
                    )
                    assert datetime_first["total"] == datetime_second["total"] == 3
                    assert [email["subject"] for email in datetime_first["emails"]] == [subjects[3], subjects[2]]
                    assert [email["subject"] for email in datetime_second["emails"]] == [subjects[1]]
                    assert all(
                        email["date"].startswith("1999-01-01")
                        for email in datetime_first["emails"] + datetime_second["emails"]
                    )

                    invalid = await session.call_tool(
                        "list_emails_metadata",
                        arguments={"account_name": "bob", "page_size": 101},
                    )
                    assert invalid.isError is True
                return coverage[2], first

    first_observed_at, first_page = await exercise_session(verify_filters=True)
    restart_observed_at, restart_page = await exercise_session(verify_filters=False)
    assert restart_observed_at == first_observed_at
    assert restart_page == first_page


@pytest.mark.asyncio
@pytest.mark.parametrize("policy_source", ["unset", "empty-toml", "empty-env"])
async def test_legacy_empty_recipient_policy_against_greenmail(tmp_path: Path, policy_source: str) -> None:
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["INBOX", "Drafts"])
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    subject = f"denied-forward-source-{uuid.uuid4().hex}"
    _seed_message_as(BOB, ALICE[0], subject, "Synthetic forward source")
    source = _wait_for_message(ALICE, "INBOX", subject)
    config = CONFIG_TEMPLATE
    if policy_source == "unset":
        config = config.replace('allowed_recipients = ["bob@example.test"]\n', "")
    elif policy_source == "empty-toml":
        config = config.replace('allowed_recipients = ["bob@example.test"]', "allowed_recipients = []")
    config_path = tmp_path / "config.toml"
    config_path.write_text(config)
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
    })
    if policy_source == "empty-env":
        server_env["MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS"] = ""
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            metadata = await _metadata_for_subject(session, "alice", subject)
            assert metadata["email_id"] == source.uid
            await _assert_empty_recipient_policy_blocks_compose(session, "alice", source.uid)
            assert r"\Seen" not in _wait_for_message(ALICE, "INBOX", subject).flags


@pytest.mark.asyncio
@pytest.mark.parametrize("pattern", ["*", "*@*", "*@example.test", "[ab]*@example.test"])
async def test_recipient_globs_against_greenmail(tmp_path: Path, pattern: str) -> None:
    """Explicit wildcard authority permits send, forward, and recipient-bound APPEND."""
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["INBOX", "Sent", "Drafts"])
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        CONFIG_TEMPLATE.replace('allowed_recipients = ["bob@example.test"]', f'allowed_recipients = ["{pattern}"]')
    )
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env.update({"MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path), "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING"})
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            assert (await _call_tool(session, "list_allowed_recipients", {}))["result"] == [pattern]
            subject = f"glob-{uuid.uuid4().hex}"
            await _call_tool(
                session,
                "send_email",
                {
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "cc": [ALICE[0]],
                    "subject": subject,
                    "body": "Synthetic wildcard delivery",
                },
            )
            _wait_for_message(BOB, "INBOX", subject)
            _wait_for_message(ALICE, "INBOX", subject)
            source = await _metadata_for_subject(session, "alice", subject)
            await _call_tool(
                session,
                "forward_email",
                {
                    "account_name": "alice",
                    "email_id": source["email_id"],
                    "to": [ALICE[0]],
                },
            )
            _wait_for_message(ALICE, "INBOX", f"Fwd: {subject}")
            await _call_tool(
                session,
                "save_to_mailbox",
                {
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "bcc": [ALICE[0]],
                    "subject": f"draft-{subject}",
                    "body": "Synthetic wildcard draft",
                },
            )
            _wait_for_message(ALICE, "Drafts", f"draft-{subject}")
            assert _find_message(BOB, "INBOX", f"draft-{subject}") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("organize", [True, False], ids=["send-and-organize", "send-only"])
async def test_forward_marks_only_its_source_with_organize_against_greenmail(tmp_path: Path, organize: bool) -> None:
    """An accepted forward only marks its source with the organize grant."""
    _wait_until_ready()
    run_id = uuid.uuid4().hex
    mailbox = f"Forward-{run_id}"
    _ensure_empty_mailboxes(ALICE, [mailbox, "Sent"])
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    source_subject, other_subject = f"source-{run_id}", f"other-{run_id}"
    for subject in (source_subject, other_subject):
        _append_message_at(
            ALICE,
            mailbox,
            sender=BOB[0],
            recipient=ALICE[0],
            subject=subject,
            body="Synthetic forward source",
            internal_date=datetime.now(UTC),
        )
    source, other = (_find_message(ALICE, mailbox, subject) for subject in (source_subject, other_subject))
    assert source is not None and other is not None
    # A keyword already known to the mailbox follows "\*" in GreenMail's PERMANENTFLAGS.
    with _imap_session(ALICE) as client:
        assert client.select(mailbox)[0] == "OK"
        assert client.uid("store", source.uid, "+FLAGS.SILENT", r"(\Flagged $label3)")[0] == "OK"
        assert client.uid("store", other.uid, "+FLAGS.SILENT", r"(\Seen $label4)")[0] == "OK"
    grants = '["send", "organize"]' if organize else '["send"]'
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        CONFIG_TEMPLATE.replace(
            'allowed_recipients = ["bob@example.test"]',
            f'allowed_recipients = ["bob@example.test"]\nallowed_mutations = {grants}',
        )
    )
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env.update({"MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path), "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING"})
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            result = await _call_tool(
                session,
                "forward_email",
                {"account_name": "alice", "email_id": source.uid, "to": [BOB[0]], "source_mailbox": mailbox},
            )

    assert result["delivery"][0]["status"] == "succeeded"
    assert result["source_mark_status"] == ("succeeded" if organize else "skipped")
    assert result["reconciliation_needed"] is False
    assert result["warnings"] == []
    _wait_for_message(BOB, "INBOX", f"Fwd: {source_subject}")
    marked, unmarked = (_find_message(ALICE, mailbox, subject) for subject in (source_subject, other_subject))
    assert marked is not None and unmarked is not None
    # GreenMail sets the Recent flag on its own.
    source_flags = {r"\flagged", "$label3"}
    if organize:
        source_flags.add("$forwarded")
    assert {flag.casefold() for flag in marked.flags} - {r"\recent"} == source_flags
    assert {flag.casefold() for flag in unmarked.flags} - {r"\recent"} == {r"\seen", "$label4"}


async def _assert_draft_only_denials(session: ClientSession, grants: list[str] | None, draft: Any) -> None:
    if grants != ["draft"]:
        return
    assert draft.structuredContent is not None
    draft_target = {
        "account_name": "alice",
        "email_id": draft.structuredContent["email_id"],
        "expected_revision": draft.structuredContent["revision"],
    }
    update = await session.call_tool("update_draft", {**draft_target, "body": "no permission"})
    assert update.isError and "requires both draft and delete permissions" in _text_content(update)
    assert "no changes made" in _text_content(update)
    denied_send = await session.call_tool("send_draft", draft_target)
    assert denied_send.isError and "requires both send and delete permissions" in _text_content(denied_send)
    assert "nothing was sent" in _text_content(denied_send)
    assert _message_count(ALICE, "Drafts") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("grants", [None, [], ["draft"], ["send"], ["append"], ["append", "delete"], ["organize"]])
async def test_account_mutation_grants_against_greenmail(tmp_path: Path, grants: list[str] | None) -> None:
    """Keep read/write defaults while account restrictions govern real effects."""
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["INBOX", "Drafts", "Sent", "Junk"])
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    subject = f"mutation-grants-{uuid.uuid4().hex}"
    _seed_message_as(BOB, ALICE[0], subject, "Synthetic source")
    source = _wait_for_message(ALICE, "INBOX", subject)
    account_fields = 'drafts_mailbox = "Drafts"\n'
    if grants is not None:
        account_fields += f"allowed_mutations = {json.dumps(grants)}\n"
    config = CONFIG_TEMPLATE.replace('account_name = "alice"\n', f'account_name = "alice"\n{account_fields}')
    # A non-empty account override replaces even a read-only global policy.
    if grants is not None:
        config = "allowed_mutations = []\n" + config
    config_path = tmp_path / "config.toml"
    config_path.write_text(config)
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
    })
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            tool_names = {tool.name for tool in (await session.list_tools()).tools}
            assert {"save_draft", "save_to_mailbox", "send_email", "set_email_flags"} <= tool_names
            accounts = (await _call_tool(session, "list_available_accounts", {}))["result"]
            alice = next(account for account in accounts if account["account_name"] == "alice")
            assert alice["allowed_mutations"] == (
                sorted(grants) if grants is not None else ["append", "delete", "draft", "organize", "send"]
            )
            assert alice["can_send"] == (grants is None or "send" in grants)
            assert (await _metadata_for_subject(session, "alice", subject))["email_id"] == source.uid

            draft_subject = f"draft-{subject}"
            draft = await session.call_tool(
                "save_draft",
                arguments={"account_name": "alice", "subject": draft_subject, "body": "Recipientless draft"},
            )
            if grants is None or "draft" in grants:
                assert draft.isError is not True, _text_content(draft)
                observed = _wait_for_message(ALICE, "Drafts", draft_subject)
                assert r"\Draft" in observed.flags
                assert not any(address for _, address in getaddresses(observed.message.get_all("To", [])))
                await _assert_draft_only_denials(session, grants, draft)
            else:
                assert draft.isError is True and "requires the draft permission; no changes made" in _text_content(
                    draft
                )
                assert _find_message(ALICE, "Drafts", draft_subject) is None

            send_subject = f"send-{subject}"
            sent = await session.call_tool(
                "send_email",
                arguments={
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "subject": send_subject,
                    "body": "A send-only grant also permits this Sent copy",
                },
            )
            if grants is None or "send" in grants:
                assert sent.isError is not True, _text_content(sent)
                _wait_for_message(BOB, "INBOX", send_subject)
                _wait_for_message(ALICE, "Sent", send_subject)
            else:
                assert sent.isError is True
                assert _find_message(BOB, "INBOX", send_subject) is None
                assert _find_message(ALICE, "Sent", send_subject) is None

            append_subject = f"append-{subject}"
            appended = await session.call_tool(
                "save_to_mailbox",
                arguments={
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "subject": append_subject,
                    "body": "General append",
                    "mailbox": "INBOX",
                },
            )
            marked = await session.call_tool(
                "set_email_flags",
                arguments={"account_name": "alice", "email_ids": [source.uid], "operation": "add", "flags": [r"\Seen"]},
            )
            if grants is None or "append" in grants:
                assert appended.isError is not True, _text_content(appended)
                _wait_for_message(ALICE, "INBOX", append_subject)
            else:
                assert appended.isError is True
                assert _find_message(ALICE, "INBOX", append_subject) is None
            if grants is None or "organize" in grants:
                assert marked.isError is not True, _text_content(marked)
                assert r"\Seen" in _wait_for_message(ALICE, "INBOX", subject).flags
            else:
                assert marked.isError is True
                assert r"\Seen" not in _wait_for_message(ALICE, "INBOX", subject).flags

            deleted_subject = f"deleted-append-{subject}"
            deleted_append = await session.call_tool(
                "save_to_mailbox",
                arguments={
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "subject": deleted_subject,
                    "body": "Only this new message receives the Deleted flag",
                    "mailbox": "INBOX",
                    "flags": [r"\Deleted"],
                },
            )
            if grants is None or {"append", "delete"} <= set(grants):
                assert deleted_append.isError is not True, _text_content(deleted_append)
                assert r"\Deleted" in _wait_for_message(ALICE, "INBOX", deleted_subject).flags
            else:
                assert deleted_append.isError is True
                assert _find_message(ALICE, "INBOX", deleted_subject) is None
            assert r"\Deleted" not in _wait_for_message(ALICE, "INBOX", subject).flags

            moved = await session.call_tool(
                "move_emails",
                arguments={
                    "account_name": "alice",
                    "email_ids": [source.uid],
                    "source_mailbox": "INBOX",
                    "destination_role": "junk",
                },
            )
            if grants is None or "organize" in grants:
                assert moved.isError is not True, _text_content(moved)
                assert _find_message(ALICE, "INBOX", subject) is None
                _wait_for_message(ALICE, "Junk", subject)
                junk_metadata = await _metadata_for_subject_in_mailbox(session, "alice", "Junk", subject)
                restored = await _call_tool(
                    session,
                    "move_emails",
                    {
                        "account_name": "alice",
                        "email_ids": [junk_metadata["email_id"]],
                        "source_mailbox": "Junk",
                        "destination_mailbox": "INBOX",
                    },
                )
                assert restored["result"] == "Successfully moved 1 email(s) to INBOX"
                assert _find_message(ALICE, "Junk", subject) is None
                _wait_for_message(ALICE, "INBOX", subject)
            else:
                assert moved.isError is True
                assert _find_message(ALICE, "Junk", subject) is None
                assert _wait_for_message(ALICE, "INBOX", subject).uid == source.uid

            initial = await _call_tool(session, "list_mailboxes", {"account_name": "alice"})
            delimiter = next(mailbox["delimiter"] for mailbox in initial["result"] if mailbox["name"] == "INBOX")
            assert delimiter
            parent = f"Projects-{uuid.uuid4().hex[:8]}"
            folder = f"{parent}{delimiter}create"
            unicode_folder = f"Účty-{uuid.uuid4().hex[:8]}"
            created = await session.call_tool("create_mailbox", {"account_name": "alice", "mailbox": parent})
            if grants is None or "organize" in grants:
                assert created.isError is not True, _text_content(created)
                assert created.structuredContent["status"] == "created"
                created = await session.call_tool("create_mailbox", {"account_name": "alice", "mailbox": folder})
                assert created.isError is not True, _text_content(created)
                assert created.structuredContent == {
                    "mailbox": folder,
                    "status": "created",
                    "reconciliation_needed": False,
                }
                again = await _call_tool(session, "create_mailbox", {"account_name": "alice", "mailbox": folder})
                assert again["status"] == "already_exists"
                unicode_created = await _call_tool(
                    session, "create_mailbox", {"account_name": "alice", "mailbox": unicode_folder}
                )
                assert unicode_created["status"] == "created"
                listed = await _call_tool(session, "list_mailboxes", {"account_name": "alice"})
                names = {mailbox["name"] for mailbox in listed["result"]}
                assert {parent, folder, unicode_folder} <= names
                trailing_parent = f"{parent}-trailing"
                rejected = await session.call_tool(
                    "create_mailbox", {"account_name": "alice", "mailbox": f"{trailing_parent}{delimiter}"}
                )
                assert rejected.isError is True
                assert "must not end with the server's hierarchy delimiter" in _text_content(rejected)
                repeated = await session.call_tool(
                    "create_mailbox", {"account_name": "alice", "mailbox": f"{trailing_parent}{delimiter}"}
                )
                assert repeated.isError is True
                assert _text_content(repeated) == _text_content(rejected)
                listed = await _call_tool(session, "list_mailboxes", {"account_name": "alice"})
                assert trailing_parent not in {mailbox["name"] for mailbox in listed["result"]}
            else:
                assert created.isError is True
                listed = await _call_tool(session, "list_mailboxes", {"account_name": "alice"})
                assert parent not in {mailbox["name"] for mailbox in listed["result"]}


@pytest.mark.asyncio
async def test_current_stdio_server_against_greenmail(tmp_path: Path) -> None:
    """Exercise the current public MCP/CLI/config boundary against real mail sockets."""
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["INBOX", "Sent", "Drafts", "Archive"])
    _ensure_empty_mailboxes(BOB, ["INBOX", "Drafts", "Archive", "Junk"])

    run_id = uuid.uuid4().hex
    sent_subject = f"mcp-e2e-send-{run_id}"
    sent_body = f"Body produced through MCP stdio {run_id}"
    root_message_id = f"<root-{run_id}@example.test>"
    parent_message_id = f"<parent-{run_id}@example.test>"
    references = f"{root_message_id} {parent_message_id}"
    attachment_bytes = b"greenmail attachment roundtrip\x00\xff\n"
    attachment_source = tmp_path / "roundtrip.bin"
    attachment_source.write_bytes(attachment_bytes)
    attachment_download = tmp_path / "downloaded.bin"

    config_path = tmp_path / "config.toml"
    config_path.write_text(CONFIG_TEMPLATE)
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_CREDENTIAL_STORAGE": "plaintext",
        "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING",
    })
    console_script = Path(sys.executable).with_name("mcp-email-server")
    assert console_script.is_file(), f"Installed console script not found: {console_script}"
    server = StdioServerParameters(
        command=str(console_script),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )

    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(
            read_stream,
            write_stream,
            read_timeout_seconds=timedelta(seconds=15),
        ) as session:
            initialized = await session.initialize()
            assert initialized.serverInfo.name == "email"
            assert initialized.serverInfo.version == importlib.metadata.version("mcp-email-server")

            tools = await session.list_tools()
            tool_names = {tool.name for tool in tools.tools}
            assert {
                "list_available_accounts",
                "list_emails_metadata",
                "get_emails_content",
                "send_email",
                "forward_email",
                "save_to_mailbox",
                "delete_emails",
                "set_email_flags",
                "mark_emails_as_read",
                "move_emails",
                "archive_emails",
                "list_mailboxes",
                "download_attachment",
                "get_attachment_content",
                "list_email_tags",
                "set_email_tags",
            } <= tool_names

            accounts = await _call_tool(session, "list_available_accounts", {})
            assert {account["account_name"] for account in accounts["result"]} == {"alice", "bob"}

            send_result = await _call_tool(
                session,
                "send_email",
                {
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "subject": sent_subject,
                    "body": sent_body,
                    "attachments": [str(attachment_source)],
                    "in_reply_to": parent_message_id,
                    "references": references,
                },
            )
            assert send_result["delivery"] == [{"status": "succeeded", "target": BOB[0], "detail": None}]
            reported_message_id = send_result["message_id"]

            delivered = _wait_for_message(BOB, "INBOX", sent_subject)
            # The reported identifier must be the one the recipient actually received,
            # so a caller's send journal can cite it without a second lookup.
            assert str(delivered.message["Message-ID"]) == reported_message_id
            assert sent_body in (delivered.message.get_body(preferencelist=("plain",)).get_content())
            delivered_from = delivered.message["From"]
            assert delivered_from is not None
            assert [(address.display_name, address.addr_spec) for address in delivered_from.addresses] == [
                ("alice@example.test", "alice@example.test")
            ]
            assert str(delivered.message["In-Reply-To"]) == parent_message_id
            assert str(delivered.message["References"]) == references
            delivered_attachments = list(delivered.message.iter_attachments())
            assert len(delivered_attachments) == 1
            assert delivered_attachments[0].get_filename() == attachment_source.name
            assert delivered_attachments[0].get_payload(decode=True) == attachment_bytes

            sent_copy = _wait_for_message(ALICE, "Sent", sent_subject)
            assert sent_body in sent_copy.message.get_body(preferencelist=("plain",)).get_content()
            sent_copy_from = sent_copy.message["From"]
            assert sent_copy_from is not None
            assert [(address.display_name, address.addr_spec) for address in sent_copy_from.addresses] == [
                ("alice@example.test", "alice@example.test")
            ]
            sent_copy_metadata = await _metadata_for_subject_in_mailbox(session, "alice", "Sent", sent_subject)
            sent_copy_content = await _call_tool(
                session,
                "get_emails_content",
                {
                    "account_name": "alice",
                    "mailbox": "Sent",
                    "email_ids": [sent_copy_metadata["email_id"]],
                },
            )
            assert sent_copy_content["emails"][0]["in_reply_to"] == parent_message_id
            assert sent_copy_content["emails"][0]["references"] == references

            denied_subject = f"mcp-e2e-denied-send-{run_id}"
            denied_recipient = f"missing-{run_id}@example.test"
            denied_send = await session.call_tool(
                "send_email",
                arguments={
                    "account_name": "alice",
                    "to": [BOB[0], denied_recipient],
                    "subject": denied_subject,
                    "body": "Recipient policy must reject before SMTP",
                },
            )
            assert denied_send.isError is True
            assert "not in allowlist" in _text_content(denied_send)
            assert _find_message(BOB, "INBOX", denied_subject) is None
            assert _find_message(ALICE, "Sent", denied_subject) is None

            forward_source_subject = f"mcp-e2e-forward-source-{run_id}"
            forward_source_body = f"Original content that must survive the forward {run_id}"
            forwarded_attachment_bytes = b"forwarded attachment bytes \x00\xfe\n"
            forwarded_attachment_name = "forwarded-report.pdf"
            _seed_message_with_attachment_as(
                BOB,
                ALICE[0],
                forward_source_subject,
                forward_source_body,
                filename=forwarded_attachment_name,
                payload=forwarded_attachment_bytes,
                maintype="application",
                subtype="pdf",
            )
            _wait_for_message(ALICE, "INBOX", forward_source_subject)
            forward_source_metadata = await _metadata_for_subject(session, "alice", forward_source_subject)
            tagged = await _call_tool(
                session,
                "set_email_tags",
                {
                    "account_name": "alice",
                    "email_ids": [forward_source_metadata["email_id"]],
                    "operation": "add",
                    "tags": ["todo"],
                },
            )
            assert tagged["result"] == "Successfully added configured tags on 1 email(s)"
            source_with_tag = _wait_for_message(ALICE, "INBOX", forward_source_subject)
            assert "$label4" in {flag.casefold() for flag in source_with_tag.flags}
            tagged_metadata = await _metadata_for_subject(session, "alice", forward_source_subject)
            assert "$label4" in {keyword.casefold() for keyword in tagged_metadata["provider_keywords"]}
            assert tagged_metadata["semantic_tags"] == ["todo"]

            attachment_content = await session.call_tool(
                "get_attachment_content",
                arguments={
                    "account_name": "alice",
                    "email_id": forward_source_metadata["email_id"],
                    "attachment_name": forwarded_attachment_name,
                },
            )
            assert attachment_content.isError is not True
            assert attachment_content.structuredContent is None
            assert len(attachment_content.content) == 1
            embedded = attachment_content.content[0]
            assert isinstance(embedded, EmbeddedResource)
            assert isinstance(embedded.resource, BlobResourceContents)
            assert embedded.resource.mimeType == "application/pdf"
            assert embedded.resource.blob == base64.b64encode(forwarded_attachment_bytes).decode("ascii")
            assert embedded.meta == {
                "filename": forwarded_attachment_name,
                "size": len(forwarded_attachment_bytes),
            }

            untagged = await _call_tool(
                session,
                "set_email_tags",
                {
                    "account_name": "alice",
                    "email_ids": [forward_source_metadata["email_id"]],
                    "operation": "remove",
                    "tags": ["todo"],
                },
            )
            assert untagged["result"] == "Successfully removed configured tags on 1 email(s)"
            source_without_tag = _wait_for_message(ALICE, "INBOX", forward_source_subject)
            assert "$label4" not in {flag.casefold() for flag in source_without_tag.flags}
            untagged_metadata = await _metadata_for_subject(session, "alice", forward_source_subject)
            assert "$label4" not in {keyword.casefold() for keyword in untagged_metadata["provider_keywords"]}
            assert untagged_metadata["semantic_tags"] == []

            forward_note = f"Please review this {run_id}"
            forward_result = await _call_tool(
                session,
                "forward_email",
                {
                    "account_name": "alice",
                    "email_id": forward_source_metadata["email_id"],
                    "to": [BOB[0]],
                    "body": forward_note,
                },
            )
            assert forward_result["delivery"] == [{"status": "succeeded", "target": BOB[0], "detail": None}]
            reported_forward_message_id = forward_result["message_id"]

            # Read the delivered forward back over plain imaplib rather than trusting
            # the server's own report of what it claims to have sent.
            forwarded_subject = f"Fwd: {forward_source_subject}"
            forwarded = _wait_for_message(BOB, "INBOX", forwarded_subject)
            assert str(forwarded.message["Message-ID"]) == reported_forward_message_id
            forwarded_text = forwarded.message.get_body(preferencelist=("plain",)).get_content()
            assert forward_note in forwarded_text
            assert "---------- Forwarded message ----------" in forwarded_text
            assert f"From: {BOB[0]}" in forwarded_text
            assert f"Recipients: {ALICE[0]}" in forwarded_text
            assert f"Subject: {forward_source_subject}" in forwarded_text
            assert forward_source_body in forwarded_text
            forwarded_parts = list(forwarded.message.iter_attachments())
            assert len(forwarded_parts) == 1
            assert forwarded_parts[0].get_content_type() == "application/pdf"
            assert forwarded_parts[0].get_filename() == forwarded_attachment_name
            assert forwarded_parts[0].get_payload(decode=True) == forwarded_attachment_bytes

            # The source read is a pure peek: forwarding must not mark the
            # source message as read.
            source_after_forward = _find_message(ALICE, "INBOX", forward_source_subject)
            assert source_after_forward is not None
            assert r"\Seen" not in source_after_forward.flags

            forwarded_sent_copy = _wait_for_message(ALICE, "Sent", forwarded_subject)
            forwarded_sent_text = forwarded_sent_copy.message.get_body(preferencelist=("plain",)).get_content()
            assert forward_note in forwarded_sent_text
            assert forward_source_body in forwarded_sent_text
            assert [part.get_filename() for part in forwarded_sent_copy.message.iter_attachments()] == [
                forwarded_attachment_name
            ]

            denied_forward_subject = f"mcp-e2e-forward-denied-{run_id}"
            _seed_message_as(BOB, ALICE[0], denied_forward_subject, "This forward must never leave the process")
            _wait_for_message(ALICE, "INBOX", denied_forward_subject)
            denied_forward_metadata = await _metadata_for_subject(session, "alice", denied_forward_subject)
            denied_forward = await session.call_tool(
                "forward_email",
                arguments={
                    "account_name": "alice",
                    "email_id": denied_forward_metadata["email_id"],
                    "to": [denied_recipient],
                },
            )
            assert denied_forward.isError is True
            assert "not in allowlist" in _text_content(denied_forward)
            assert _find_message(BOB, "INBOX", f"Fwd: {denied_forward_subject}") is None
            assert _find_message(ALICE, "Sent", f"Fwd: {denied_forward_subject}") is None

            sent_metadata = await _metadata_for_subject(session, "bob", sent_subject)
            assert sent_metadata["sender"].endswith("<alice@example.test>") or sent_metadata["sender"] == ALICE[0]
            assert BOB[0] in sent_metadata["to"]
            # Metadata intentionally excludes thread headers and attachment names; the full-content path supplies them.
            assert "attachments" not in sent_metadata
            assert "in_reply_to" not in sent_metadata
            assert "references" not in sent_metadata

            content = await _call_tool(
                session,
                "get_emails_content",
                {"account_name": "bob", "email_ids": [sent_metadata["email_id"]]},
            )
            assert content["requested_count"] == 1
            assert content["retrieved_count"] == 1
            assert content["failed_ids"] == []
            assert content["emails"][0]["in_reply_to"] == parent_message_id
            assert content["emails"][0]["references"] == references
            assert content["emails"][0]["attachments"] == [attachment_source.name]
            assert sent_body in content["emails"][0]["body"]

            mark_result = await _call_tool(
                session,
                "mark_emails_as_read",
                {"account_name": "bob", "email_ids": [sent_metadata["email_id"]]},
            )
            assert mark_result["result"] == "Successfully marked 1 email(s) as read"
            assert r"\Seen" in _wait_for_message(BOB, "INBOX", sent_subject).flags

            download = await _call_tool(
                session,
                "download_attachment",
                {
                    "account_name": "bob",
                    "email_id": sent_metadata["email_id"],
                    "attachment_name": attachment_source.name,
                    "save_path": str(attachment_download),
                },
            )
            assert download["attachment_name"] == attachment_source.name
            assert download["size"] == len(attachment_bytes)
            assert Path(download["saved_path"]) == attachment_download
            assert attachment_download.read_bytes() == attachment_bytes

            # A report can be the entire MIME message, with no multipart wrapper.
            report_subject = f"mcp-e2e-single-part-{run_id}"
            report_bytes = b"PK\x03\x04single-part report\x00\xff"
            report = EmailMessage()
            report["From"] = ALICE[0]
            report["To"] = BOB[0]
            report["Subject"] = report_subject
            report.set_content(
                report_bytes, maintype="application", subtype="zip", disposition="attachment", filename="report.zip"
            )
            assert not report.is_multipart()
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=5) as smtp:
                smtp.login(*ALICE)
                smtp.send_message(report)
            received_report = _wait_for_message(BOB, "INBOX", report_subject)
            assert not received_report.message.is_multipart()
            report_metadata = await _metadata_for_subject(session, "bob", report_subject)
            report_content = await _call_tool(
                session,
                "get_emails_content",
                {"account_name": "bob", "email_ids": [report_metadata["email_id"]], "mark_as_read": False},
            )
            assert report_content["emails"][0]["attachments"] == ["report.zip"]
            report_arguments = {
                "account_name": "bob",
                "email_id": report_metadata["email_id"],
                "attachment_name": "report.zip",
            }
            report_attachment = await session.call_tool("get_attachment_content", arguments=report_arguments)
            assert report_attachment.isError is not True, _text_content(report_attachment)
            report_resource = report_attachment.content[0]
            assert isinstance(report_resource, EmbeddedResource)
            assert isinstance(report_resource.resource, BlobResourceContents)
            assert report_resource.resource.mimeType == "application/zip"
            assert base64.b64decode(report_resource.resource.blob) == report_bytes
            report_destination = tmp_path / "report.zip"
            report_download = await _call_tool(
                session,
                "download_attachment",
                {**report_arguments, "save_path": str(report_destination)},
            )
            assert report_download["size"] == len(report_bytes)
            assert report_destination.read_bytes() == report_bytes
            assert "\\Seen" not in _wait_for_message(BOB, "INBOX", report_subject).flags

            # Structured attachments remain downloadable as complete MIME trees.
            package_subject = f"mcp-e2e-attachment-tree-{run_id}"
            inner = EmailMessage()
            inner["Subject"] = "Inner report"
            inner.set_content("Inner body")
            inner.add_attachment(b"INNER", maintype="application", subtype="zip", filename="report.zip")
            gallery = EmailMessage()
            gallery.set_content("<p>Gallery</p>", subtype="html")
            gallery.add_related(b"IMAGE", maintype="image", subtype="png", filename="photo.png")
            gallery.add_header("Content-Disposition", "attachment", filename="gallery.mhtml")
            package = EmailMessage()
            package["From"] = ALICE[0]
            package["To"] = BOB[0]
            package["Subject"] = package_subject
            package.set_content("Outer body")
            package.add_attachment(inner, filename="report.eml")
            package.attach(gallery)
            package.add_attachment(b"OUTER", maintype="application", subtype="zip", filename="report.zip")
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=5) as smtp:
                smtp.login(*ALICE)
                smtp.send_message(package)
            _wait_for_message(BOB, "INBOX", package_subject)
            package_metadata = await _metadata_for_subject(session, "bob", package_subject)
            package_content = await _call_tool(
                session,
                "get_emails_content",
                {"account_name": "bob", "email_ids": [package_metadata["email_id"]], "mark_as_read": False},
            )
            assert package_content["emails"][0]["attachments"] == ["report.eml", "gallery.mhtml", "report.zip"]
            for filename, mime_type in (
                ("report.eml", "message/rfc822"),
                ("gallery.mhtml", "multipart/related"),
                ("report.zip", "application/zip"),
            ):
                arguments = {
                    "account_name": "bob",
                    "email_id": package_metadata["email_id"],
                    "attachment_name": filename,
                }
                content_result = await session.call_tool("get_attachment_content", arguments=arguments)
                assert content_result.isError is not True, _text_content(content_result)
                resource = content_result.content[0]
                assert isinstance(resource, EmbeddedResource)
                assert isinstance(resource.resource, BlobResourceContents)
                assert resource.resource.mimeType == mime_type
                content_bytes = base64.b64decode(resource.resource.blob)
                destination = tmp_path / f"package-{filename}"
                downloaded = await _call_tool(
                    session, "download_attachment", {**arguments, "save_path": str(destination)}
                )
                assert destination.read_bytes() == content_bytes
                assert downloaded["size"] == len(content_bytes) > 0
                if filename == "report.zip":
                    assert content_bytes == b"OUTER"
                else:
                    restored = BytesParser(policy=policy.default).parsebytes(content_bytes)
                    if filename == "report.eml":
                        assert restored["Subject"] == "Inner report"
                        assert (
                            next(part for part in restored.walk() if part.get_filename() == "report.zip").get_payload(
                                decode=True
                            )
                            == b"INNER"
                        )
                    else:
                        assert restored.get_content_type() == "multipart/related"
                        assert (
                            next(part for part in restored.walk() if part.get_filename() == "photo.png").get_payload(
                                decode=True
                            )
                            == b"IMAGE"
                        )
            assert "\\Seen" not in _wait_for_message(BOB, "INBOX", package_subject).flags

            move_result = await _call_tool(
                session,
                "move_emails",
                {
                    "account_name": "bob",
                    "email_ids": [sent_metadata["email_id"]],
                    "source_mailbox": "INBOX",
                    "destination_mailbox": "Archive",
                },
            )
            assert move_result["result"] == "Successfully moved 1 email(s) to Archive"
            assert _find_message(BOB, "INBOX", sent_subject) is None
            _wait_for_message(BOB, "Archive", sent_subject)

            archive_subject = f"mcp-e2e-archive-{run_id}"
            _seed_message(archive_subject, "Archive this message")
            _wait_for_message(BOB, "INBOX", archive_subject)
            archive_metadata = await _metadata_for_subject(session, "bob", archive_subject)
            archive_result = await _call_tool(
                session,
                "archive_emails",
                {"account_name": "bob", "email_ids": [archive_metadata["email_id"]]},
            )
            assert archive_result["result"] == "Successfully archived 1 email(s) to Archive"
            assert _find_message(BOB, "INBOX", archive_subject) is None
            _wait_for_message(BOB, "Archive", archive_subject)

            junk_subject = f"mcp-e2e-junk-{run_id}"
            _seed_message(junk_subject, "Move this message to Junk and restore it")
            original = _wait_for_message(BOB, "INBOX", junk_subject)
            junk_metadata = await _metadata_for_subject(session, "bob", junk_subject)
            assert junk_metadata["email_id"] == original.uid
            junk_result = await _call_tool(
                session,
                "move_emails",
                {
                    "account_name": "bob",
                    "email_ids": [junk_metadata["email_id"]],
                    "source_mailbox": "INBOX",
                    "destination_role": "junk",
                },
            )
            assert junk_result["result"] == "Successfully moved 1 email(s) to Junk"
            assert _find_message(BOB, "INBOX", junk_subject) is None
            _wait_for_message(BOB, "Junk", junk_subject)
            # MOVE assigns destination-scoped UIDs; re-list before restoring.
            restore_metadata = await _metadata_for_subject_in_mailbox(session, "bob", "Junk", junk_subject)
            restore_result = await _call_tool(
                session,
                "move_emails",
                {
                    "account_name": "bob",
                    "email_ids": [restore_metadata["email_id"]],
                    "source_mailbox": "Junk",
                    "destination_mailbox": "INBOX",
                },
            )
            assert restore_result["result"] == "Successfully moved 1 email(s) to INBOX"
            assert _find_message(BOB, "Junk", junk_subject) is None
            _wait_for_message(BOB, "INBOX", junk_subject)

            draft_subject = f"mcp-e2e-draft-{run_id}"
            draft_body = "Draft body created through MCP"
            save_result = await _call_tool(
                session,
                "save_to_mailbox",
                {
                    "account_name": "alice",
                    "to": [BOB[0]],
                    "subject": draft_subject,
                    "body": draft_body,
                    "mailbox": "Drafts",
                },
            )
            assert save_result["status"] == "succeeded" and save_result["mailbox"] == "Drafts"
            draft = _wait_for_message(ALICE, "Drafts", draft_subject)
            assert draft_body in draft.message.get_body(preferencelist=("plain",)).get_content()
            assert {r"\Draft", r"\Seen"} <= draft.flags

            draft_metadata = await _metadata_for_subject_in_mailbox(session, "alice", "Drafts", draft_subject)
            delete_draft = await _call_tool(
                session,
                "delete_emails",
                {
                    "account_name": "alice",
                    "email_ids": [draft_metadata["email_id"]],
                    "mailbox": "Drafts",
                },
            )
            assert delete_draft["result"] == "Successfully deleted 1 email(s)"
            assert _find_message(ALICE, "Drafts", draft_subject) is None

            # Another IMAP client may already have left an unrelated message with
            # \\Deleted set. A message-scoped MCP delete must expunge only its own
            # target rather than silently committing the other client's deletion.
            pending_subject = f"mcp-e2e-unrelated-pending-delete-{run_id}"
            delete_subject = f"mcp-e2e-scoped-delete-{run_id}"
            _seed_message(pending_subject, "Leave this message pending deletion")
            _seed_message(delete_subject, "Delete only this message")
            pending = _wait_for_message(BOB, "INBOX", pending_subject)
            _wait_for_message(BOB, "INBOX", delete_subject)
            delete_metadata = await _metadata_for_subject(session, "bob", delete_subject)
            _mark_deleted_without_expunge(BOB, "INBOX", pending.uid)
            assert r"\Deleted" in _wait_for_message(BOB, "INBOX", pending_subject).flags

            scoped_delete = await _call_tool(
                session,
                "delete_emails",
                {
                    "account_name": "bob",
                    "email_ids": [delete_metadata["email_id"]],
                    "mailbox": "INBOX",
                },
            )
            assert scoped_delete["result"] == "Successfully deleted 1 email(s)"
            assert _find_message(BOB, "INBOX", delete_subject) is None
            still_pending = _wait_for_message(BOB, "INBOX", pending_subject)
            assert r"\Deleted" in still_pending.flags

            # Native MOVE must preserve the same unrelated pending deletion too.
            move_pending_subject = f"mcp-e2e-unrelated-pending-move-{run_id}"
            move_target_subject = f"mcp-e2e-scoped-move-{run_id}"
            _seed_message(move_pending_subject, "Leave this message pending while another moves")
            _seed_message(move_target_subject, "Move only this message")
            move_pending = _wait_for_message(BOB, "INBOX", move_pending_subject)
            _wait_for_message(BOB, "INBOX", move_target_subject)
            move_target_metadata = await _metadata_for_subject(session, "bob", move_target_subject)
            _mark_deleted_without_expunge(BOB, "INBOX", move_pending.uid)

            scoped_move = await _call_tool(
                session,
                "move_emails",
                {
                    "account_name": "bob",
                    "email_ids": [move_target_metadata["email_id"]],
                    "source_mailbox": "INBOX",
                    "destination_mailbox": "Archive",
                },
            )
            assert scoped_move["result"] == "Successfully moved 1 email(s) to Archive"
            assert _find_message(BOB, "INBOX", move_target_subject) is None
            _wait_for_message(BOB, "Archive", move_target_subject)
            still_pending_after_move = _wait_for_message(BOB, "INBOX", move_pending_subject)
            assert r"\Deleted" in still_pending_after_move.flags

            mailboxes = await _call_tool(session, "list_mailboxes", {"account_name": "alice"})
            mailbox_names = {mailbox["name"] for mailbox in mailboxes["result"]}
            assert {"INBOX", "Sent", "Drafts", "Archive"} <= mailbox_names


@pytest.mark.asyncio
async def test_protocol_primitives_over_stdio_against_greenmail(tmp_path: Path) -> None:
    """A real COPY has no copy business service; existing focused tools coexist."""
    _wait_until_ready()
    subject = f"protocol-{uuid.uuid4().hex}"
    destination = f"Protocol-{uuid.uuid4().hex[:8]}"
    renamed = destination + "-Renamed"
    _seed_message_as(BOB, ALICE[0], subject, "Synthetic protocol source")
    source = _wait_for_message(ALICE, "INBOX", subject)
    config = CONFIG_TEMPLATE.replace(
        'account_name = "alice"\n', 'account_name = "alice"\nallow_protocol_commands = true\n'
    ).replace('allowed_recipients = ["bob@example.test"]', 'allowed_recipients = ["*"]')
    config_path = tmp_path / "config.toml"
    config_path.write_text(config)
    config_path.chmod(0o600)
    env = _server_environment()
    env.update({"MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path), "MCP_EMAIL_SERVER_LOG_LEVEL": "DEBUG"})
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")), args=["stdio"], env=env, cwd=Path.cwd()
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert len(tools) == 23
            assert {"create_mailbox", "email_command", "update_draft", "send_draft"} <= tools.keys()
            help_result = await _call_tool(session, "email_command", {"commands": [{"command": "HELP UID COPY"}]})
            assert help_result["results"][0]["code"] == "HELP"
            await _call_tool(session, "create_mailbox", {"account_name": "alice", "mailbox": destination})
            await _metadata_for_subject(session, "alice", subject)
            copied = await _call_tool(
                session,
                "email_command",
                {
                    "account_name": "alice",
                    "commands": [
                        {"command": 'SELECT "INBOX"'},
                        {"command": f'UID COPY {source.uid} "{destination}"'},
                        {"command": f'RENAME "{destination}" "{renamed}"'},
                        {"command": f'SUBSCRIBE "{renamed}"'},
                    ],
                },
            )
            assert copied["status"] == "completed"
            assert [step["code"] for step in copied["results"]] == ["OK"] * 4
            assert _wait_for_message(ALICE, "INBOX", subject).uid == source.uid
            _wait_for_message(ALICE, renamed, subject)
            independent = await session.call_tool(
                "email_command", {"account_name": "alice", "commands": [{"command": f"UID COPY {source.uid} INBOX"}]}
            )
            assert independent.isError and independent.structuredContent["results"][0]["status"] == "error"
            refused = await session.call_tool(
                "email_command", {"account_name": "bob", "commands": [{"command": "NOOP"}]}
            )
            assert refused.isError and "protocol_disabled" in _text_content(refused)
            data = f"From: {ALICE[0]}\r\nTo: {BOB[0]}\r\nSubject: append-{subject}\r\n\r\nProtocol body.\r\n"
            await _call_tool(
                session,
                "email_command",
                {"account_name": "alice", "commands": [{"command": f'APPEND "{renamed}"', "data": data}]},
            )
            appended = _wait_for_message(ALICE, renamed, f"append-{subject}")
            fetched = await _call_tool(
                session,
                "email_command",
                {
                    "account_name": "alice",
                    "commands": [
                        {"command": f'EXAMINE "{renamed}"'},
                        {"command": f"UID FETCH {appended.uid} (BODY.PEEK[])"},
                    ],
                },
            )
            assert any(block["kind"] == "literal" for block in fetched["results"][1]["responses"])
            await _call_tool(
                session,
                "email_command",
                {
                    "account_name": "alice",
                    "protocol": "smtp",
                    "commands": [
                        {"command": f"MAIL FROM:<{ALICE[0]}>"},
                        {"command": f"RCPT TO:<{BOB[0]}>"},
                        {"command": "DATA", "data": data.replace("append-", "smtp-", 1)},
                    ],
                },
            )
            _wait_for_message(BOB, "INBOX", f"smtp-{subject}")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "managed"])
async def test_pgp_read_and_ciphertext_forward_over_stdio(tmp_path: Path, mode, pgp_encrypt, pgp_envelope) -> None:
    _wait_until_ready()
    token = uuid.uuid4().hex
    subject = f"PGP/MIME-{token}"
    sentinel = f"decrypted-only-{token}"
    inner = EmailMessage(policy=policy.SMTP)
    inner["Subject"] = f"{sentinel} subject"
    inner["Reply-To"] = "ignored-inner@example.test"
    inner.set_content(sentinel + "\n" + "📧" * 92_000)
    attachment_name = f"{sentinel}.bin"
    payload = b"inner attachment bytes\x00\xff"
    inner.add_attachment(payload, maintype="application", subtype="octet-stream", filename=attachment_name)
    ciphertext = pgp_encrypt(inner.as_bytes(), armor=True)
    raw = pgp_envelope(ciphertext, subject=subject).as_bytes()
    with _imap_session(ALICE) as client:
        status, _ = client.append("INBOX", None, None, raw)
        assert status == "OK"

    console_script = Path(sys.executable).with_name("mcp-email-server")
    config_path = tmp_path / "config.toml"
    catalog = tmp_path / "catalog.sqlite3"
    temp_area = tmp_path / "temp-results"
    temp_area.mkdir(mode=0o700)
    env = _server_environment()
    env.update({
        "MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path),
        "MCP_EMAIL_SERVER_LOG_LEVEL": "DEBUG",
        "MCP_EMAIL_SERVER_E2E_KEYRING_PATH": str(tmp_path / "e2e-keyring.sqlite3"),
        "PYTHON_KEYRING_BACKEND": "dev.greenmail.file_keyring.FileKeyring",
        "PYTHONPATH": str(Path.cwd()),
        "TMPDIR": str(temp_area),
    })
    if mode == "managed":
        _run_cli(console_script, env, ["config", "init", "--database", str(catalog)])
        _run_cli(
            console_script,
            env,
            [
                "account",
                "add",
                "alice",
                "--email",
                ALICE[0],
                "--full-name",
                "Alice",
                "--imap-host",
                IMAP_HOST,
                "--imap-port",
                str(IMAP_PORT),
                "--imap-user",
                ALICE[0],
                "--no-imap-ssl",
                "--smtp-host",
                SMTP_HOST,
                "--smtp-port",
                str(SMTP_PORT),
                "--smtp-user",
                ALICE[0],
                "--no-smtp-ssl",
                "--password-stdin",
            ],
            stdin=f"{ALICE[1]}\n{ALICE[1]}\n",
        )
        current = json.loads(_run_cli(console_script, env, ["config", "policy", "--json"]))["data"]
        assert current["enable_pgp_decryption"] is False
        _run_cli(
            console_script,
            env,
            [
                "config",
                "update-policy",
                "--expected-revision",
                str(current["revision"]),
                "--enable-attachment-download",
                "--enable-attachment-content",
                "--allowed-recipients",
                BOB[0],
            ],
        )
        env["MCP_EMAIL_SERVER_ENABLE_PGP_DECRYPTION"] = "true"  # ignored in managed mode
    else:
        config_path.write_text(CONFIG_TEMPLATE + "\n", encoding="utf-8")
        config_path.chmod(0o600)
        env["MCP_EMAIL_SERVER_CREDENTIAL_STORAGE"] = "plaintext"

    for enabled in (False, True):
        if enabled:
            if mode == "managed":
                current = json.loads(_run_cli(console_script, env, ["config", "policy", "--json"]))["data"]
                _run_cli(
                    console_script,
                    env,
                    [
                        "config",
                        "update-policy",
                        "--expected-revision",
                        str(current["revision"]),
                        "--enable-pgp-decryption",
                    ],
                )
            else:
                env["MCP_EMAIL_SERVER_ENABLE_PGP_DECRYPTION"] = "true"
        server = StdioServerParameters(command=str(console_script), args=["stdio"], env=env, cwd=Path.cwd())
        with (tmp_path / f"stdio-{enabled}.log").open("w+") as log:
            async with (
                stdio_client(server, errlog=log) as (reader, writer),
                ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=45)) as session,
            ):
                await session.initialize()
                metadata = await _metadata_for_subject(session, "alice", subject)
                assert "attachments" not in metadata
                uid = metadata["email_id"]
                result = await _call_tool(session, "get_emails_content", {"account_name": "alice", "email_ids": [uid]})
                item = result["emails"][0]
                assert item["pgp_status"] == ("decrypted" if enabled else "disabled")
                assert item["body"].startswith(sentinel) if enabled else item["body"] == ""
                assert item["subject"] == subject
                assert item["headers"] == [{"name": "Reply-To", "value": "outer-reply@example.test"}]
                filename = attachment_name if enabled else "encrypted.asc"
                assert item["attachments"] == [filename]
                assert "\\Seen" not in _wait_for_message(ALICE, "INBOX", subject).flags

                arguments = {"account_name": "alice", "email_id": uid, "attachment_name": filename}
                attached = await session.call_tool("get_attachment_content", arguments=arguments)
                assert not attached.isError
                embedded = attached.content[0]
                assert isinstance(embedded, EmbeddedResource) and isinstance(embedded.resource, BlobResourceContents)
                expected = payload if enabled else ciphertext
                assert base64.b64decode(embedded.resource.blob) == expected
                destination = tmp_path / f"downloaded-{enabled}"
                await _call_tool(session, "download_attachment", {**arguments, "save_path": str(destination)})
                assert destination.read_bytes() == expected
                if enabled:
                    await _call_tool(
                        session,
                        "forward_email",
                        {"account_name": "alice", "email_id": uid, "to": [BOB[0]], "body": "forward note"},
                    )
                    sent = _wait_for_message(BOB, "INBOX", "Fwd: " + subject).message
                    assert sentinel.encode() not in sent.as_bytes()
                    assert [
                        part.get_payload(decode=True) for part in sent.walk() if part.get_filename() == "encrypted.asc"
                    ] == [ciphertext]
                    if mode == "managed":
                        too_large = await session.call_tool(
                            "get_emails_content",
                            arguments={"account_name": "alice", "email_ids": [uid] * 24, "max_body_length": 100000},
                        )
                        assert too_large.isError is True
                        assert "limit_exceeded" in _text_content(too_large)
                    assert not list(temp_area.glob("mcp-email-server-results-*"))
                for db in tmp_path.glob("*.sqlite3*"):
                    assert sentinel.encode() not in db.read_bytes()
            log.seek(0)
            assert sentinel not in log.read()


@pytest.mark.asyncio
async def test_sender_aliases_over_stdio_against_greenmail(tmp_path: Path) -> None:
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["INBOX", "Sent", "Drafts"])
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        CONFIG_TEMPLATE.replace(
            'account_name = "alice"',
            'account_name = "alice"\ndrafts_mailbox = "Drafts"\nallowed_from_addresses = [{ address="support@alias.example", full_name="Acme Support" }]',
        )
    )
    config_path.chmod(0o600)
    server_env = _server_environment()
    server_env.update({"MCP_EMAIL_SERVER_CONFIG_PATH": str(config_path), "MCP_EMAIL_SERVER_LOG_LEVEL": "WARNING"})
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")),
        args=["stdio"],
        env=server_env,
        cwd=Path.cwd(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=15)) as session:
            await session.initialize()
            arguments = {
                "account_name": "alice",
                "from_address": "support@alias.example",
                "body": "Synthetic sender policy test",
                "to": [BOB[0]],
            }
            for tool, target, mailbox in [("send_email", BOB, "INBOX"), ("save_draft", ALICE, "Drafts")]:
                subject = f"alias-{uuid.uuid4().hex}"
                await _call_tool(session, tool, {**arguments, "subject": subject})
                message = _wait_for_message(target, mailbox, subject).message
                assert getaddresses(message.get_all("From", [])) == [("Acme Support", "support@alias.example")]
                assert str(message["Message-ID"]).endswith("@alias.example>")
            subject = f"denied-{uuid.uuid4().hex}"
            rejected = await session.call_tool(
                "send_email", arguments={**arguments, "subject": subject, "from_address": "other@alias.example"}
            )
            assert rejected.isError and "allowed_from_addresses" in _text_content(rejected)
            assert _find_message(BOB, "INBOX", subject) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["disabled", "restricted"])
async def test_local_attachment_source_policy_over_stdio(tmp_path: Path, mode: str) -> None:
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["Drafts", "Sent", "Imported"])
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    directories = [tmp_path / f"department-{number:02d}" for number in range(20)]
    account_directories = [path / "outbox" for path in directories]
    root = account_directories[-1]
    root.mkdir(parents=True)
    source = root / "report.bin"
    source.write_bytes(b"attachment bytes\x00\xff")
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"must not leave the host")
    config = tmp_path / "source-policy.toml"
    config.write_text(
        f'local_attachment_access = "{mode}"\n'
        f"attachment_source_directories = {json.dumps([str(path) for path in directories])}\n"
        + CONFIG_TEMPLATE.replace(
            'account_name = "alice"',
            'account_name = "alice"\ndrafts_mailbox = "Drafts"\n'
            f"attachment_source_directories = {json.dumps([str(path) for path in account_directories])}",
        ),
        encoding="utf-8",
    )
    config.chmod(0o600)
    env = {**_server_environment(), "MCP_EMAIL_SERVER_CONFIG_PATH": str(config)}
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")), args=["stdio"], env=env
    )
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        draft = await _call_tool(
            session, "save_draft", {"account_name": "alice", "to": [BOB[0]], "subject": "Original", "body": "Draft"}
        )
        update = {"email_id": draft["email_id"], "expected_revision": draft["revision"]}
        compose = {"subject": "Attachment policy", "body": "Synthetic body"}
        calls = (
            ("send_email", {**compose, "to": [BOB[0]]}, "attachments"),
            ("save_draft", compose, "attachments"),
            ("save_to_mailbox", {**compose, "mailbox": "Imported", "to": [BOB[0]]}, "attachments"),
            ("update_draft", update, "add_attachments"),
        )
        denied_path = str(source if mode == "disabled" else outside)
        for name, arguments, field in calls:
            denied = await session.call_tool(name, {"account_name": "alice", **arguments, field: [denied_path]})
            error = _text_content(denied)
            assert denied.isError and denied_path not in error
            expected = "disabled by policy" if mode == "disabled" else "outside the allowed source directories"
            assert expected in error
        assert _message_count(BOB, "INBOX") == 0
        assert [_message_count(ALICE, mailbox) for mailbox in ("Sent", "Imported", "Drafts")] == [0, 0, 1]
        if mode == "disabled":
            assert (await _call_tool(session, "update_draft", {"account_name": "alice", **update, "body": "Revised"}))[
                "status"
            ] == "succeeded"
            return

        relative = await session.call_tool(
            "send_email", {"account_name": "alice", **compose, "to": [BOB[0]], "attachments": [source.name]}
        )
        assert relative.isError and "require an absolute path" in _text_content(relative)
        results = {}
        for name, arguments, field in calls:
            results[name] = await _call_tool(
                session, name, {"account_name": "alice", **arguments, field: [str(source)]}
            )
        assert results["send_email"]["delivery"] == [{"status": "succeeded", "target": BOB[0], "detail": None}]
        for credentials, mailbox in ((BOB, "INBOX"), (ALICE, "Imported")):
            message = _wait_for_message(credentials, mailbox, compose["subject"]).message
            [attachment] = message.iter_attachments()
            assert attachment.get_filename() == source.name
            assert attachment.get_payload(decode=True) == source.read_bytes()
        assert [_message_count(ALICE, mailbox) for mailbox in ("Sent", "Imported", "Drafts")] == [1, 1, 2]
        for name in ("save_draft", "update_draft"):
            assert results[name]["attachment_details"][0]["filename"] == source.name
        updated = results["update_draft"]
        part = await session.call_tool(
            "get_attachment_content",
            {
                "account_name": "alice",
                "mailbox_role": "drafts",
                "email_id": updated["email_id"],
                "attachment_id": updated["attachment_details"][0]["attachment_id"],
                "attachment_name": source.name,
            },
        )
        assert not part.isError
        [resource] = part.content
        assert isinstance(resource, EmbeddedResource) and isinstance(resource.resource, BlobResourceContents)
        assert base64.b64decode(resource.resource.blob) == source.read_bytes()


@pytest.mark.asyncio
async def test_draft_lifecycle_over_stdio(tmp_path: Path) -> None:
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["Drafts", "Sent"])
    _ensure_empty_mailboxes(BOB, ["INBOX"])
    config = tmp_path / "lifecycle.toml"
    config.write_text(
        CONFIG_TEMPLATE.replace('account_name = "alice"', 'account_name = "alice"\ndrafts_mailbox = "Drafts"'),
        encoding="utf-8",
    )
    config.chmod(0o600)
    env = _server_environment()
    env["MCP_EMAIL_SERVER_CONFIG_PATH"] = str(config)
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("mcp-email-server")), args=["stdio"], env=env
    )
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        created = await _call_tool(
            session,
            "save_draft",
            {
                "account_name": "alice",
                "bcc": [BOB[0]],
                "subject": "Draft lifecycle start",
                "body": "Original text",
                "html_body": "<p>Original HTML</p>",
                "reply_to": ALICE[0],
            },
        )
        assert created["status"] == "succeeded"
        assert created["email_id"] and created["revision"]
        assert created["subject"] == "Draft lifecycle start" and created["has_html"]
        stored = await _call_tool(
            session,
            "get_emails_content",
            {"account_name": "alice", "mailbox": created["mailbox"], "email_ids": [created["email_id"]]},
        )
        assert stored["emails"][0]["revision"] == created["revision"]
        assert created["to"] == [] and created["cc"] == [] and created["bcc"] == [BOB[0]]
        assert created["attachment_details"] == [] and "previous_email_id" not in created
        for tool, arguments, error in (
            (
                "save_draft",
                {"recipients": [BOB[0]], "subject": "Legacy", "body": "Rejected"},
                "recipients was renamed to to",
            ),
            (
                "save_draft",
                {"to": [BOB[0]], "recipients": [], "subject": "Legacy", "body": "Rejected"},
                "recipients was renamed to to",
            ),
            (
                "update_draft",
                {
                    "email_id": created["email_id"],
                    "expected_revision": created["revision"],
                    "recipients": [],
                    "body": "Rejected",
                },
                "recipients was renamed to to",
            ),
            ("save_draft", {"html": True, "subject": "Legacy", "body": "Rejected"}, "html was replaced by html_body"),
        ):
            rejected = await session.call_tool(tool, {"account_name": "alice", **arguments})
            assert rejected.isError and f"invalid_input: {error}; no changes made" in _text_content(rejected)
        assert _message_count(ALICE, "Drafts") == 1
        first_update = await _call_tool(
            session,
            "update_draft",
            {
                "account_name": "alice",
                "email_id": created["email_id"],
                "expected_revision": created["revision"],
                "subject": "Draft lifecycle checkpoint",
            },
        )
        assert first_update["cleanup_status"] in ("replaced", "deleted")

        # A browser client rewrites the draft as mixed/alternative with a PDF and new UID.
        edited = EmailMessage()
        edited["From"] = ALICE[0]
        edited["Bcc"] = BOB[0]
        edited["Subject"] = "Draft lifecycle webmail"
        edited["Message-Id"] = make_msgid(domain="example.test")
        edited["X-Webmail"] = "keep"
        edited["References"] = "<ancestor@example.test>"
        edited.set_content("Webmail text")
        edited.add_alternative("<p>Webmail HTML</p>", subtype="html")
        edited.add_attachment(b"%PDF-1.4 test", "application", "pdf", filename="example.pdf")
        with _imap_session(ALICE) as imap:
            assert imap.append("Drafts", r"(\Draft)", None, edited.as_bytes(policy=policy.SMTP))[0] == "OK"
            assert imap.select("Drafts")[0] == "OK"
            assert imap.uid("store", first_update["email_id"], "+FLAGS.SILENT", r"(\Deleted)")[0] == "OK"
            assert imap.uid("expunge", first_update["email_id"])[0] == "OK"

        metadata = await _call_tool(
            session, "list_emails_metadata", {"account_name": "alice", "mailbox_role": "drafts"}
        )
        assert metadata["mailbox"] == "Drafts"
        uid = metadata["emails"][0]["email_id"]
        content = await _call_tool(
            session,
            "get_emails_content",
            {
                "account_name": "alice",
                "mailbox_role": "drafts",
                "email_ids": [uid],
                "include_html": True,
                "include_attachment_details": True,
            },
        )
        assert content["mailbox"] == "Drafts"
        observed = content["emails"][0]
        assert observed["has_html"] and r"\Draft" in observed["flags"]
        assert observed["bcc"] == [BOB[0]]
        assert observed["attachment_details"][0]["attachment_id"] == "outer:1"
        revised = await _call_tool(
            session,
            "update_draft",
            {
                "account_name": "alice",
                "email_id": uid,
                "expected_revision": observed["revision"],
                "subject": "Draft lifecycle delivered",
                "body": "Final text",
                "html_body": "<p>Final HTML</p>",
            },
        )
        assert revised["cleanup_status"] in ("replaced", "deleted")
        assert revised["previous_email_id"] == uid
        assert revised["subject"] == "Draft lifecycle delivered" and revised["has_html"]
        assert revised["attachment_details"] == observed["attachment_details"]
        assert revised["bcc"] == observed["bcc"] and "attachments" not in metadata["emails"][0]
        selector = {
            "account_name": "alice",
            "mailbox_role": "drafts",
            "email_id": revised["email_id"],
            "attachment_id": "outer:1",
            "attachment_name": "example.pdf",
        }
        attached = await session.call_tool("get_attachment_content", selector)
        assert not attached.isError
        [resource] = attached.content
        assert isinstance(resource, EmbeddedResource) and isinstance(resource.resource, BlobResourceContents)
        assert base64.b64decode(resource.resource.blob) == b"%PDF-1.4 test"
        destination = tmp_path / "draft.pdf"
        await _call_tool(session, "download_attachment", {**selector, "save_path": str(destination)})
        assert destination.read_bytes() == b"%PDF-1.4 test"
        for tool in ("get_attachment_content", "download_attachment"):
            ambiguous = await session.call_tool(tool, {**selector, "mailbox": "Drafts"})
            assert ambiguous.isError and "Specify mailbox or mailbox_role, not both" in _text_content(ambiguous)
        sent = await _call_tool(
            session,
            "send_draft",
            {"account_name": "alice", "email_id": revised["email_id"], "expected_revision": revised["revision"]},
        )
        assert sent["delivery"] == [{"status": "succeeded", "target": BOB[0], "detail": None}]
        assert sent["draft_cleanup_status"] == "deleted"
        assert sent["sent_copy"]["status"] == "succeeded"
        assert _message_count(ALICE, "Drafts") == 0
        received = _wait_for_message(BOB, "INBOX", "Draft lifecycle delivered").message
        copied = _wait_for_message(ALICE, "Sent", "Draft lifecycle delivered")
        assert sent["sent_copy"]["email_id"] == copied.uid
        [public_copy] = (
            await _call_tool(
                session,
                "get_emails_content",
                {
                    "account_name": "alice",
                    "mailbox_role": "sent",
                    "email_ids": [copied.uid],
                },
            )
        )["emails"]
        assert "revision" not in public_copy and public_copy["bcc"] == [BOB[0]]
        copied = copied.message
        assert received.get("Bcc") is None and str(copied["Bcc"]) == BOB[0]
        assert str(received["X-Webmail"]) == "keep" and str(received["References"]) == "<ancestor@example.test>"
        pdf = next(part for part in received.walk() if part.get_filename() == "example.pdf")
        assert pdf.get_payload(decode=True) == b"%PDF-1.4 test"


@pytest.mark.asyncio
async def test_concurrent_webmail_edit_survives_fallback_cleanup_over_stdio(tmp_path: Path) -> None:
    _wait_until_ready()
    _ensure_empty_mailboxes(ALICE, ["Drafts"])
    config = tmp_path / "lifecycle.toml"
    config.write_text(
        CONFIG_TEMPLATE.replace('account_name = "alice"', 'account_name = "alice"\ndrafts_mailbox = "Drafts"'),
        encoding="utf-8",
    )
    config.chmod(0o600)
    env = _server_environment()
    env["MCP_EMAIL_SERVER_CONFIG_PATH"] = str(config)
    # Hook exactly between proved APPEND and cleanup in the isolated stdio child.
    # Both the injected edit and the lifecycle's verification/cleanup use real GreenMail.
    launcher = tmp_path / "race.py"
    launcher.write_text(
        f"""import imaplib
from email.message import EmailMessage
from email.policy import SMTP
from mcp_email_server.emails import draft_imap
from mcp_email_server.cli import app

verify = draft_imap._verify_written_copy
async def edit_after_append(*args, **kwargs):
    evidence = await verify(*args, **kwargs)
    if kwargs.get("creating"):
        return evidence
    assert evidence.cleanup_verified
    msg = EmailMessage()
    msg["From"] = {ALICE[0]!r}
    msg["Subject"] = "Concurrent webmail edit"
    msg.set_content("New user content")
    with imaplib.IMAP4("127.0.0.1", {IMAP_PORT}) as client:
        assert client.login(*{ALICE!r})[0] == "OK"
        assert client.select("Drafts")[0] == "OK"
        status, data = client.uid("search", None, "HEADER", "Subject", '"Original draft"')
        assert status == "OK" and data[0]
        old_uid = data[0]
        assert client.append("Drafts", r"(\\Draft)", None, msg.as_bytes(policy=SMTP))[0] == "OK"
        assert client.uid("store", old_uid, "+FLAGS.SILENT", r"(\\Deleted)")[0] == "OK"
        assert client.uid("expunge", old_uid)[0] == "OK"
    return evidence

draft_imap._verify_written_copy = edit_after_append
app()
""",
        encoding="utf-8",
    )
    server = StdioServerParameters(command=sys.executable, args=[str(launcher), "stdio"], env=env)
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        created = await _call_tool(
            session, "save_draft", {"account_name": "alice", "body": "hello", "subject": "Original draft"}
        )
        updated = await _call_tool(
            session,
            "update_draft",
            {
                "account_name": "alice",
                "email_id": created["email_id"],
                "expected_revision": created["revision"],
                "subject": "Agent edit",
            },
        )
        assert updated["status"] == "succeeded"
        assert updated["cleanup_status"] == "skipped_conflict" and updated["reconciliation_needed"]
        assert _message_count(ALICE, "Drafts") == 2
        webmail = _wait_for_message(ALICE, "Drafts", "Concurrent webmail edit")
        assert r"\Draft" in webmail.flags and r"\Deleted" not in webmail.flags
