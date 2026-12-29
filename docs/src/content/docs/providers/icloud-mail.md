---
title: "iCloud Mail MCP Setup: Apple App-Specific Passwords and IMAP/SMTP"
description: "Connect iCloud Mail to Claude, Codex, or other MCP clients on Windows, Linux, and macOS. Set separate IMAP and SMTP usernames and verify access."
heading: "Connect iCloud Mail to an MCP client"
headingId: connect-icloud-mail-to-an-mcp-client
---

`mcp-email-server` connects Claude and other MCP clients directly to `imap.mail.me.com` on Windows, Linux, and macOS. It does not control macOS Mail.app through AppleScript or require Automation permission. If login fails, check the username and use an Apple App-Specific Password, not the Apple Account password: IMAP usually takes the part before `@` (try the full address if rejected), while optional SMTP takes the full address.

## Create an Apple App-Specific Password {#create-an-apple-app-specific-password}

Turn on two-factor authentication for your Apple Account, then [generate an App-Specific Password](https://support.apple.com/en-us/102654). Use it instead of your Apple Account password. Enter it yourself in the local UI or at a masked CLI prompt, not in chat or the MCP launch configuration.

## Set separate incoming and outgoing usernames {#set-separate-incoming-and-outgoing-usernames}

Run `uvx mcp-email-server@latest ui`, then select **Accounts → Add account → iCloud**. Enter the full iCloud Mail address as the account email. In **Incoming server**, set the username separately; if you enable **Outgoing mail (SMTP)**, enter the full address as its username.

| Role            | Host               | Port and encryption | Username                                                                                     |
| --------------- | ------------------ | ------------------- | -------------------------------------------------------------------------------------------- |
| IMAP            | `imap.mail.me.com` | `993` (TLS)         | Usually the part before `@`; try the full address if Apple rejects the short name.           |
| SMTP (optional) | `smtp.mail.me.com` | `587` (STARTTLS)    | Full iCloud Mail address. Use the same App-Specific Password in the outgoing password field. |

Keep certificate verification enabled. For interactive CLI setup, [initialize managed mode](/configuration/#managed-cli-setup), then use separate `--imap-user` and `--smtp-user` options. For example, on a new account with SMTP configured but no write permissions yet:

```bash
uvx mcp-email-server@latest account add icloud \
  --email reader@icloud.example --full-name "iCloud Reader" \
  --imap-host imap.mail.me.com --imap-user reader \
  --smtp-host smtp.mail.me.com --smtp-port 587 --no-smtp-ssl --smtp-starttls \
  --smtp-user reader@icloud.example --allowed-mutations=""
```

Replace the illustrative address and username with your own. For a read-only or draft-only account, omit the SMTP options entirely. See [Apple's server settings](https://support.apple.com/en-us/102525) and the [iCloud entry in the provider matrix](/providers/#icloud).

## Verify access and choose what the assistant can do {#verify-access-and-choose-what-the-assistant-can-do}

```bash
uvx mcp-email-server@latest account test icloud incoming
uvx mcp-email-server@latest account test icloud outgoing
```

Run the second command only if SMTP is configured. It tests SMTP login and `MAIL FROM` without delivering a message. If IMAP authentication fails, check the short-versus-full username first, then check that the App-Specific Password is current.

- **Read-only:** Turn SMTP off and explicitly set `allowed_mutations = []`.
- **Draft-only:** Leave SMTP off, grant only `draft`, and set the drafts folder if it cannot be discovered via `\Drafts`. The assistant can save a recipientless draft for you to open and send in your mail client.
- **Allowlisted sending:** Configure SMTP, grant `send`, and allow only the destination addresses or domains you intend. See the [permission recipes](/guides/#imap-only-accounts).

Register the same local stdio server in [Claude Desktop](/clients/claude-desktop/), [Claude Code](/clients/claude-code/), [Codex](/clients/codex/), [Cursor](/getting-started/#cursor), [OpenClaw](/clients/openclaw/), or [Hermes Agent](/clients/hermes-agent/). Then use the account nickname with `list_emails_metadata` to check your inbox.
