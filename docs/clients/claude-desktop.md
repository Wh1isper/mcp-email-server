---
title: Connect Email to Claude Desktop with Local IMAP & SMTP MCP
---

# Connect email to Claude Desktop

Claude Desktop can start `mcp-email-server` on macOS or Windows and connect to personal or work mailboxes that support password-based IMAP and, for sending, SMTP. The server connects directly to your provider or local bridge without a cloud email relay or third-party OAuth token. Claude can receive the mail data returned by its tools, so connect only accounts you trust the client to access.

## 1. Add your account and choose permissions

Install [uv](https://docs.astral.sh/uv/), then open the local management UI from your own terminal:

```bash
uvx mcp-email-server@latest ui
```

Choose **Accounts → Add account** and follow your [provider's setup instructions](../providers.md). Enter the provider credential in the local browser, not in Claude. Configure IMAP first and use **Permissions & tags** to restrict mailbox writes. For a machine without a browser, use the [managed CLI setup](../configuration.md#managed-cli-setup) in your own terminal.

## 2. Register the stdio server

In Claude Desktop, open **Settings → Developer → Edit Config**, or open `claude_desktop_config.json` directly:

| OS      | Configuration file                                                |
| ------- | ----------------------------------------------------------------- |
| macOS   | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json`                     |

Merge this entry into the existing `mcpServers` object. Keep other server entries and leave email credentials out of the file.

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

Fully quit Claude Desktop and reopen it. Closing only the window may leave the app and its server running with the old config. See the [MCP SDK's Claude Desktop setup](https://py.sdk.modelcontextprotocol.io/get-started/real-host/) for the host's configuration and restart behavior.

## 3. Verify with read-only tools, then enable sending if needed

1. Ask Claude to list your configured accounts. This calls `list_available_accounts`. Choose a nickname with `can_receive=true`.
2. Ask Claude to show recent Inbox metadata for that `account_name` using `list_emails_metadata`. This check does not mark messages read or change the mailbox.
3. For sending, enable **Outgoing mail (SMTP)** on the account, give it the effective `send` grant, and add the intended addresses to the **Allowed recipients** list under **Settings → Access & safety**. An empty list blocks sending. Check `can_send=true` before asking Claude to send.

## Troubleshooting

- **Claude Desktop cannot find `uvx`:** GUI apps may get a different `PATH` than your terminal. Find `uvx` with `which uvx` on macOS or `where.exe uvx` on Windows. Use the absolute executable path as `command`, escaping backslashes in JSON on Windows, then fully restart Claude Desktop.
- **Wrong integration surface:** This entry starts a local stdio process in Claude Desktop. The [Claude Code plugin](claude-code.md) is a separate installation, and a remote Claude connector will not read this local config.
- **Account configured but missing from MCP:** Run setup and the client as the same OS user. Keep `ui` and `stdio` on the same release, especially after catalog migrations; if you pin a package version, pin both. See [running from a checkout](../getting-started.md#version-availability) for local source builds.
