---
title: "Set Up a Local Email MCP Server with uvx, the UI, or Docker"
description: "Use uvx and the local UI to set up email for Claude, Codex, Cursor, OpenClaw, or Hermes Agent. Verify the connection, migrate accounts, or run Docker."
heading: "Getting Started"
headingId: getting-started
---

This guide configures one email account and connects it to an MCP client over
stdio. See [Configuration](/configuration/) for headless environments,
multiple accounts, and advanced email server settings.

## Requirements {#requirements}

- Python 3.11 or later. This source tree is tested on Python 3.11 through 3.15.
- IMAP credentials for the email account. Find them in [Email Providers](/providers/).
- SMTP credentials if the account must send email.
- An MCP-compatible client.

[`uv`](https://docs.astral.sh/uv/) is recommended because `uvx` can run the
newest published PyPI package without a permanent installation.

## Configure an account with the UI {#configure-an-account-with-the-ui}

Run the latest published release with [`uv`](https://docs.astral.sh/uv/):

```bash
uvx mcp-email-server@latest ui
```

Keep the terminal open while you use the local browser tab. The command listens
on `127.0.0.1` and opens a one-time link. Use `--no-open` to print the link to an
attached terminal or `--port PORT` to choose the loopback port.

Use the top bar to switch languages without losing unsaved work. Choose
**Auto (Browser)** or select English, 简体中文, 繁體中文, 日本語, 한국어, Deutsch,
Français, Español, or Português (Brasil). Auto uses the first supported language
in your browser preferences and falls back to English. To keep a
manual choice between launches, open the UI in the same browser profile and
reuse the same loopback port with `--port PORT`; the default chooses a temporary
port each time.

1. Under **Accounts**, choose **Add account**. Pick your provider or enter an
   email address to match a known domain. For a custom company address, select
   your provider to apply its server settings. Follow **Setup guide** for the
   password, app password, or authorization code. The first run prepares private
   local storage. If earlier settings are found,
   choose **Import legacy settings** to review and copy them.
2. Check the suggestions under **Incoming server**. For sending, enable
   **Outgoing mail (SMTP)** and enter that service's credential. **Default** shows whether the app will save an extra [Sent copy](/configuration/#saving-sent-email). Add an allowed
   recipient under **Settings → Access & safety**; an empty recipient list
   disables sending. New managed setups also block adding files from the server.
   If you need them, choose **Attach files from this server → Allowed directories
   only** in the same panel and add a dedicated folder. Choose it on the
   computer running the management UI or enter its absolute path. See
   [attachment source settings](/configuration/#local-attachment-sources).
3. Save. Use **Password** to change a credential later, or **Permissions & tags**
   in the account editor to customize permissions, set a Drafts mailbox, or edit
   IMAP tags. **Settings → Diagnostics & setup** shows local account and search
   checks. Use the CLI connectivity check below to verify provider login.

### Running from a checkout {#version-availability}

Run `uv sync`, then `uv run mcp-email-server ui`. Use that checkout's
`uv run --directory /absolute/path/to/mcp-email-server mcp-email-server stdio`
in your MCP client. Keep the UI and MCP process on the same version, especially
when a release migrates the local database schema.

## Configure an account with the managed CLI {#configure-an-account-with-the-managed-cli}

For an explicit SQLite-backed catalog, install the command at a stable path and
run the direct workflow:

```bash
mcp-email-server config init \
  --database ~/.config/mcp-email-server/catalog.sqlite3
mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com
mcp-email-server account test work incoming
```

The account command reads the password through user-controlled terminal input
without placing it in argv. `account test` is the retained low-level,
agent-readable connectivity diagnostic; running it does not authorize any other
management operation. Managed mode requires the platform filesystem-security profile described in
[Security](/security/). POSIX uses owner/mode, no-follow, identity, and locking
primitives. Windows requires an ordinary local fixed NTFS drive-letter path and
uses handle-bound reparse/identity/DACL checks to protect both catalog state and
managed secrets. Managed mode does not fall back to legacy TOML plaintext or
weaker filesystem checks. Fresh initialization selects managed immediately unless existing v1
configuration needs reviewed import. Restart the MCP client when `config status`
reports that it is required. See
[Managed CLI setup](/configuration/#managed-cli-setup) for SMTP, stdin,
diagnostics, disablement, and switching back to legacy mode.

## Configure the MCP client {#configure-the-mcp-client}

Add this server definition to the MCP client:

```json
{
  "mcpServers": {
    "mcp-email-server": {
      "command": "uvx",
      "args": ["mcp-email-server@latest", "stdio"]
    }
  }
}
```

Restart the client after changing its configuration.

The JSON configuration above works with [Claude Desktop](/clients/claude-desktop/) and other clients that use `mcpServers`. For plugin or direct stdio setup in a coding client, see [Claude Code](/clients/claude-code/) or [Codex](/clients/codex/). For other local hosts, see [Cursor](#cursor), [Hermes Agent](#hermes-agent), or [OpenClaw](/clients/openclaw/). Use the local UI or your own terminal to manage accounts and credentials.

### Cursor {#cursor}

For local Cursor sessions, put the JSON entry above in `~/.cursor/mcp.json` for all projects or `.cursor/mcp.json` at the project root for that project only. Merge it into `mcpServers` if the file already exists. Reload Cursor and check that `mcp-email-server` appears among the MCP servers. See [Cursor's MCP setup guide](https://cursor.com/guides/coding-agent-mcp) for configuration scope.

### Hermes Agent {#hermes-agent}

See [Connect email to Hermes Agent](/clients/hermes-agent/) for the local YAML configuration, `/reload mcp`, and small results for multi-account mail workflows.

## Verify the connection {#verify-the-connection}

After restarting the client:

1. Ask it to list available email accounts. This calls
   `list_available_accounts`; select an entry with `can_receive=true` and require
   `can_send=true` before sending. If the list is empty, the agent should hand
   setup back to you and must not ask for a credential.
2. Ask it to list recent messages for the configured account. This calls
   `list_emails_metadata`.
3. If SMTP is configured through the managed workflow, make a non-destructive
   connectivity check with `mcp-email-server account test ACCOUNT outgoing`
   before asking the client to send. It authenticates, submits the configured
   account email address in `MAIL FROM`, and resets the transaction without
   `RCPT TO` or `DATA`; success does not prove final delivery. This CLI diagnostic
   remains available even though the Web UI has no Test connection action or
   route. Add the intended address to the allowed-recipient policy first; an empty recipient collection
   disables sending. `send_email` is always present in the static MCP tool
   catalog.

If the account is listed but a mail operation fails, check the IMAP or SMTP
host, port, TLS mode, username, and password. See
[Troubleshooting](/troubleshooting/) for common failures.

## Upgrading to Local Email App V2 {#upgrading-to-local-email-app-v2}

PyPI 0.16.0 and earlier expose the historical `add_email_account` MCP tool,
which accepts account credentials and writes legacy TOML configuration. Local
Email App V2 intentionally removes that tool; it is not renamed or replaced by
another MCP management tool. Account and credential changes must be completed
by the user through the authenticated loopback UI or interactive CLI.

Before upgrading, remove prompts, automation, and client allowlist entries that
invoke `add_email_account`. After upgrading, restart each MCP client so it
refreshes `tools/list`; a stale caller will no longer find that tool.

Existing TOML accounts remain available in `legacy` mode. To adopt managed mode,
initialize the migration destination, preview and explicitly apply `config
import-legacy`, test the accounts, and restart the MCP client when requested.
Preparation keeps legacy selected. A complete successful import automatically
selects managed mode when every source account type is supported; a failure or
unsupported provider keeps legacy selected. Import never modifies the source
TOML or its legacy keyring entries. The preview uses the effective
legacy view, so a complete environment account and environment policy overrides
are included with the same replacement/precedence rules used by legacy runtime.
Credential values remain absent from preview and are read only during confirmed
apply. Do not pass them through MCP or chat.

### Upgrading an existing managed catalog {#upgrading-an-existing-managed-catalog}

Managed v3–v10 catalogs migrate to v11 on first access. Existing Sent copy choices are preserved;
no account re-entry is required. Stop all older catalog users, keep a private
consistent backup, and upgrade UI, CLI, and MCP together before restarting the
clients. An older runtime cannot read v11, so a package-only downgrade is not a
rollback. See the [managed upgrade steps](/configuration/#upgrading-a-managed-catalog-to-v9).
Legacy TOML/environment users are not automatically switched to managed mode.

If your mailbox stores OpenPGP/MIME, see [local PGP/MIME decryption](/configuration/#local-pgpmime-decryption)
for the optional stdio-only setting.

## Install the package permanently {#install-the-package-permanently}

Instead of `uvx`, install the package into a managed Python environment:

```bash
pip install mcp-email-server
mcp-email-server ui
```

Then configure the client to invoke the installed executable:

```json
{
  "mcpServers": {
    "mcp-email-server": {
      "command": "mcp-email-server",
      "args": ["stdio"]
    }
  }
}
```

If the executable is not on the client's `PATH`, replace
`mcp-email-server` with the absolute path returned by:

```bash
which mcp-email-server
```

On Windows, use `where mcp-email-server` instead. Managed storage must remain on
a local fixed NTFS drive under a validated parent directory; do not place the
catalog or configuration authority directly in the volume root or on a UNC path,
mapped network drive, FAT/exFAT volume, device namespace, or alternate data
stream.

## Run the official container image {#run-the-official-container-image}

Release 1.6.2 and later publish Linux `amd64` and `arm64` images to the current
canonical registry path:

```text
ghcr.io/wh1isper/mcp-email-server
```

Use a version tag for a controlled deployment or `latest` to follow the newest
release:

```bash
docker pull ghcr.io/wh1isper/mcp-email-server:1.6.2
docker run --rm ghcr.io/wh1isper/mcp-email-server:1.6.2 --version
```

The former `ghcr.io/ai-zerolab/mcp-email-server` package is historical and is
not updated by the current repository. The image entrypoint is
`mcp-email-server` and its default command is `stdio`. Keep stdin attached when
using it from an MCP client:

```json
{
  "mcpServers": {
    "mcp-email-server": {
      "command": "docker",
      "args": [
        "run",
        "--rm",
        "-i",
        "--env-file",
        "/absolute/path/to/mcp-email-server.env",
        "ghcr.io/wh1isper/mcp-email-server:1.6.2"
      ]
    }
  }
}
```

The env file uses the variables described in
[Configure without the UI](#configure-without-the-ui). Keep it outside the
source tree, restrict its permissions, and do not pass credentials as Docker
build arguments. Environment-only accounts do not require persistent container
storage.

For managed CLI configuration on a POSIX Docker host, bind a private host
directory, run with the host user's numeric identity, and select an explicit
container configuration path. This preserves the owner-only storage contract
instead of creating root-owned host files:

```bash
install -d -m 700 "$HOME/.config/mcp-email-server-container"
docker run --rm -it \
  --user "$(id -u):$(id -g)" \
  --env HOME=/config \
  --env MCP_EMAIL_SERVER_CONFIG_PATH=/config/config.toml \
  --mount "type=bind,src=$HOME/.config/mcp-email-server-container,dst=/config" \
  ghcr.io/wh1isper/mcp-email-server:1.6.2 \
  config init --database /config/managed.sqlite3
```

Reuse the same user, environment, and mount arguments for subsequent `account`
and server commands. Do not bind a host directory owned by a different user;
the managed storage preflight rejects it rather than weakening its ownership
checks. The local management UI intentionally binds only to container loopback and is not made
remote by publishing a Docker port; run the UI from a host installation or use
the managed CLI inside the container.

For Streamable HTTP, override the default command and configure the wildcard
bind plus the exact external Host/Origin values:

```bash
docker run --rm -p 8000:8000 \
  --env-file /absolute/path/to/mcp-email-server.env \
  -e MCP_HOST=0.0.0.0 \
  -e MCP_PORT=8000 \
  -e MCP_ALLOWED_HOSTS='localhost:8000,127.0.0.1:8000' \
  -e MCP_ALLOWED_ORIGINS='http://localhost:8000' \
  ghcr.io/wh1isper/mcp-email-server:1.6.2 streamable-http
```

Review the reverse-proxy and authentication boundary in
[Transports](/transports/#reverse-proxies) before exposing HTTP beyond the
local machine. Maintainers can build and run the same image verification locally
with `make container-check`.

## Configure without the UI {#configure-without-the-ui}

For containers, CI, and headless systems, pass account settings as environment
variables in the MCP server definition. A minimal IMAP account looks like this:

```json
{
  "mcpServers": {
    "mcp-email-server": {
      "command": "uvx",
      "args": ["mcp-email-server@latest", "stdio"],
      "env": {
        "MCP_EMAIL_SERVER_ACCOUNT_NAME": "work",
        "MCP_EMAIL_SERVER_EMAIL_ADDRESS": "john@example.com",
        "MCP_EMAIL_SERVER_PASSWORD": "your-password",
        "MCP_EMAIL_SERVER_IMAP_HOST": "imap.example.com"
      }
    }
  }
}
```

Add `MCP_EMAIL_SERVER_SMTP_HOST` to enable sending. See the complete
[environment variable reference](/configuration/#environment-variable-reference)
before deploying credentials this way.

The password in this example remains plaintext in the MCP client configuration
and process environment; `credential_storage` does not protect it. Prefer the
client, CI, or container platform's secret injection mechanism. If a literal
value is unavoidable, restrict the configuration file's permissions and keep
it out of version control and diagnostic output. Environment-composited legacy
accounts are runtime compatibility inputs; migrate them explicitly rather than
pasting their secrets into chat or asking an MCP client to manage accounts.

## Next steps {#next-steps}

- [Configure multiple accounts or advanced TLS settings](/configuration/)
- [Review the available MCP tools](/tools/)
- [Apply recipient or sender allowlists](/security/)
- [Run an HTTP transport](/transports/)

To send as an alias, add it under **Account details → Sender addresses**. See [sender addresses](/configuration/#sender-addresses) for patterns and CLI examples.
