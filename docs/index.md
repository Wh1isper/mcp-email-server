---
title: "Local IMAP and SMTP Email MCP Server for Claude, Codex, and More"
description: "Connect multiple email accounts to Claude, Codex, Cursor, or OpenClaw through a local IMAP and SMTP server. Read, draft, and send with per-account controls."
---

# Local email MCP server

Connect multiple email accounts to Claude Desktop, Claude Code, Codex, or Cursor
with `mcp-email-server`. Read and search inboxes over IMAP, organize messages,
save drafts, and send threaded replies over SMTP on Windows, macOS, and Linux.

The local server connects directly to your configured mail provider or bridge.
Email credentials stay out of MCP calls and model context: you enter them in the
local management UI or your terminal. Your MCP client can still receive mail
content, so connect only a host you trust with your email.

![Local Accounts screen showing two fictional email accounts and their receive and send capabilities](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-accounts.png)

_Fictional demo data._

## Quickstart

### 1. Add an account and choose permissions

Install [uv](https://docs.astral.sh/uv/), then run this in your own terminal:

```bash
uvx mcp-email-server@latest ui
```

Choose **Accounts → Add account** and use the [provider guide](providers.md) to
find the right password, app password, or authorization code. Configure IMAP
and add **Outgoing mail (SMTP)** only if this account should send. Use
**Permissions & tags** to set the per-account mutation grants you need.
For a machine without a browser, follow [Managed CLI setup](configuration.md#managed-cli-setup).

### 2. Connect your MCP client

=== "Claude Desktop / Cursor"

    In Claude Desktop, open **Settings → Developer → Edit Config**. In Cursor,
    use `~/.cursor/mcp.json` or `.cursor/mcp.json` in your project. Merge this
    entry into `mcpServers` and restart the client:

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

=== "Claude Code"

    Run these commands inside Claude Code to install the project plugin:

    ```text
    /plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
    /plugin install mcp-email-server@mcp-email-server
    ```

    For a direct connection without the plugin, run this in a terminal instead:

    ```bash
    claude mcp add --transport stdio mcp-email-server -- uvx mcp-email-server@latest stdio
    ```

=== "Codex"

    Add the project marketplace with the Codex CLI:

    ```bash
    codex plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
    ```

    Open the Plugins Directory in the ChatGPT desktop app, select the
    `mcp-email-server` marketplace, and install `mcp-email-server`.

=== "OpenClaw"

    ```bash
    openclaw mcp add mcp-email-server --command uvx --arg mcp-email-server@latest --arg stdio
    ```

    If the Gateway is running, add `--no-probe` and verify from an agent session.

See the setup guides for [Claude Desktop](clients/claude-desktop.md), [Claude Code](clients/claude-code.md), [Codex](clients/codex.md), [Cursor](getting-started.md#cursor), [OpenClaw](clients/openclaw.md), or [Hermes Agent](clients/hermes-agent.md) for configuration paths and troubleshooting.

The [project plugin](guides.md#optional-codex-and-claude-code-plugin) bundles a
local stdio server and a skill that hands account and credential changes back to
you. Use your own UI or terminal for those changes; never paste credentials or
the one-time UI link into chat.

### 3. Check your inbox and enable sending

Ask the client: **“List my email accounts and show recent messages.”** Use an
account with `can_receive=true`. To send, choose an SMTP-enabled account with
the `send` grant and add the intended address in **Settings → Access & safety**.
An empty recipient allowlist blocks sending. See [Verify the connection](getting-started.md#verify-the-connection)
for provider checks and next steps.

## Architecture and security at a glance

| Area                      | Behavior                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Managed credentials       | macOS uses OS Keychain via `keyring`. Linux stores credentials through `SecretStore` in owner-checked `0600` SQLite; Windows uses the same SQLite secret store on local fixed NTFS, with handle-bound identity checks and protected DACLs. Linux and Windows database copies contain credentials. See [managed credential storage](security.md#managed-credential-storage). |
| Legacy compatibility      | Existing TOML settings, environment overrides, and legacy keyring credentials remain usable in legacy mode. Move them into managed mode with a [reviewed import](configuration.md#import-stored-legacy-configuration).                                                                                                                                                      |
| MCP credential boundary   | Neither mode exposes account or credential management tools. Local Email App V2 removed `add_email_account`. Enter managed secrets through the authenticated `127.0.0.1` UI or your own terminal.                                                                                                                                                                           |
| Mail permissions          | Each account can inherit or override `draft`, `append`, `organize`, `delete`, and `send` grants. IMAP-only accounts cannot send through SMTP. Inbound sender and outbound recipient allowlists are separate, and each account sends from its primary address unless you [allow additional sender addresses](configuration.md#sender-addresses).                             |
| Scoped mailbox operations | Focused delete requires RFC 4315 `UIDPLUS` and uses `UID EXPUNGE` on selected messages only. Move uses native `MOVE` or a scoped `UIDPLUS` fallback. Neither uses mailbox-wide `EXPUNGE`.                                                                                                                                                                                   |
| Mail workflows            | Select an account for each operation, search message metadata, read bodies in bounded chunks, save IMAP drafts, and preserve reply threads with `In-Reply-To` and `References`. Attachment downloads use guarded filesystem writes; attachment transfer over MCP is a separate opt-in.                                                                                      |
| Advanced protocol access  | [`email_command`](tools.md#email_command-advanced-protocol-operations) is a separate per-account opt-in with broader IMAP/SMTP authority and its own policy checks.                                                                                                                                                                                                         |

## Supported email providers

Use the provider guides for [Gmail](providers.md#gmail), [iCloud Mail](providers/icloud-mail.md),
[Yahoo](providers.md#yahoo), [Fastmail](providers/fastmail.md), [Zoho](providers.md#zoho),
[Proton Mail Bridge](providers.md#proton-mail-bridge), [QQ Mail](providers.md#qq-mail),
[NetEase](providers.md#netease), [Alibaba Mail](providers.md#aliyun-mail),
[Tencent Exmail](providers.md#tencent-exmail), or [custom IMAP/SMTP](providers.md#custom-imap-smtp).
[Outlook.com and Microsoft 365](providers.md#outlook-microsoft-365) require OAuth2
for IMAP and cannot connect directly using the server's password-based login.

For full setup and troubleshooting, see [Gmail over IMAP and SMTP](providers/gmail-imap.md), [Proton Mail Bridge](providers/proton-mail-bridge.md), or [QQ Mail and NetEase](providers/qq-netease-mail.md).

## Documentation guide

- [Getting Started](getting-started.md): setup, connection checks, and upgrades.
- [MCP Tools](tools.md): operations, parameters, permission checks, and limits.
- [Security](security.md): credential storage, allowlists, and filesystem protections.
- [Configuration](configuration.md): local UI, managed CLI, and legacy settings.
- [Guides](guides.md): draft, reply, attachment, and account workflows.
- [Transports](transports.md): local stdio and optional HTTP transports.
- [Troubleshooting](troubleshooting.md): diagnose client, provider, or storage errors.
