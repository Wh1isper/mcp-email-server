---
title: "Claude Desktop Email Setup: Read, Draft, and Send via MCP"
description: "Connect local IMAP and SMTP to Claude Desktop on macOS or Windows. Read inboxes, save drafts without sending, and permit sending only to approved recipients."
heading: "Connect email to Claude Desktop"
headingId: connect-email-to-claude-desktop
---

Claude Desktop can start `mcp-email-server` on macOS or Windows and connect to personal or work mailboxes that support password-based IMAP and, for sending, SMTP. The server connects directly to your provider or local bridge without a cloud email relay or third-party OAuth token. Claude can receive the mail data returned by its tools, so connect only accounts you trust the client to access.

## 1. Add your account and choose permissions {#1-add-your-account-and-choose-permissions}

Install [uv](https://docs.astral.sh/uv/), then open the local management UI from your own terminal:

```bash
uvx mcp-email-server@latest ui
```

Choose **Accounts → Add account** and follow your [provider's setup instructions](/providers/). Enter the provider credential in the local browser, not in Claude. Configure IMAP first and use **Permissions & tags** to restrict mailbox writes. For a machine without a browser, use the [managed CLI setup](/configuration/#managed-cli-setup) in your own terminal.

Use the [three permission recipes](/guides/#imap-only-accounts) to choose strict read-only, IMAP drafts without sending, or SMTP sending to allowed recipients.

## 2. Register the stdio server {#2-register-the-stdio-server}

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

## 3. Verify with read-only tools, then enable sending if needed {#3-verify-with-read-only-tools-then-enable-sending-if-needed}

1. Ask Claude to list your configured accounts. This calls `list_available_accounts`. Choose a nickname with `can_receive=true`.
2. Ask Claude to show recent Inbox metadata for that `account_name` using `list_emails_metadata`. This check does not mark messages read or change the mailbox.
3. For sending, enable **Outgoing mail (SMTP)** on the account, give it the effective `send` grant, and add the intended addresses to the **Allowed recipients** list under **Settings → Access & safety**. An empty list blocks sending. Check `can_send=true` before asking Claude to send.

## Can Claude read, draft, and send emails safely? {#can-claude-read-draft-and-send-emails-safely}

Claude can use multiple personal or work inboxes in one local catalog: Gmail, iCloud, Fastmail, Yahoo Mail, Proton Mail Bridge, QQ Mail, or NetEase. Decide what Claude may do per account:

- **Read only:** Start with `list_available_accounts`, `list_emails_metadata`, and `get_emails_content` with `mark_as_read=false`. Set `allowed_mutations` to `[]` for an account that must remain read-only.
- **Draft without sending:** Grant `draft` so `save_draft` can store a draft over IMAP. SMTP is not required. A recipientless draft is allowed even with an empty recipient list.
- **Send only to approved recipients:** `allowed_recipients` starts empty. This blocks `send_email` and `forward_email` until you add specific addresses or supported domain patterns in **Settings → Access & safety**, configure SMTP, and grant `send`.

Claude may see the returned message content. See [Security](/security/) before connecting a sensitive mailbox.

## Troubleshooting {#troubleshooting}

- **Claude Desktop cannot find `uvx`:** GUI apps may get a different `PATH` than your terminal. Find `uvx` with `which uvx` on macOS or `where.exe uvx` on Windows. Use the absolute executable path as `command`, escaping backslashes in JSON on Windows, then fully restart Claude Desktop.
- **Wrong integration surface:** This entry starts a local stdio process in Claude Desktop. The [Claude Code plugin](/clients/claude-code/) is a separate installation, and a remote Claude connector will not read this local config.
- **Account configured but missing from MCP:** Run setup and the client as the same OS user. Keep `ui` and `stdio` on the same release, especially after catalog migrations; if you pin a package version, pin both. See [running from a checkout](/getting-started/#version-availability) for local source builds.
