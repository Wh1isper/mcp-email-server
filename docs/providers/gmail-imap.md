---
title: "Gmail MCP Server: Connect One or Multiple Accounts over IMAP and SMTP"
description: "Connect one or more personal Gmail or Google Workspace accounts with App Passwords. Test IMAP and SMTP and avoid duplicate Sent copies."
---

# Connect Gmail over IMAP and SMTP

`mcp-email-server` connects to Gmail with a Google App Password. It can put Gmail, iCloud, Fastmail, Proton Mail through Bridge, and other IMAP accounts in one local catalog. If your Google Workspace administrator requires OAuth or turns off IMAP, use an administrator-approved Gmail API integration instead.

| Choose                                                                                                     | When it fits                                                                                                 | What you configure                                                                                                    |
| ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| Local IMAP/SMTP with `mcp-email-server`                                                                    | You want Gmail alongside other IMAP accounts, with local per-account write grants and a recipient allowlist. | An App Password and a local account. No Google Cloud OAuth project is needed.                                         |
| [Google's Gmail MCP server](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server) | You want Gmail API tools, or your organization requires OAuth or does not allow IMAP.                        | A remote Gmail MCP connection with authorized OAuth scopes. Check Google's setup options and your Workspace policies. |

## 1. Create an App Password

Enable 2-Step Verification for the Google account, then follow [Google's App Password instructions](https://support.google.com/accounts/answer/185833) to generate a password for `mcp-email-server`. Use that password instead of your Google sign-in password. [Personal Gmail keeps IMAP on](https://support.google.com/mail/answer/7126229); for Workspace, check that your administrator allows IMAP and App Passwords. If App Passwords are unavailable, there is no OAuth fallback in this server.

## 2. Add Gmail to the local UI

Run `uvx mcp-email-server@latest ui` from your own terminal. Choose **Accounts → Add account → Gmail**. Select the **Gmail** preset explicitly for a custom-domain Workspace address so the UI uses Gmail hosts rather than guesses based on the domain. Use the full Gmail or Workspace address as the login name, enter the App Password locally, and keep certificate verification enabled.

| Direction                    | Host             | Port | Security |
| ---------------------------- | ---------------- | ---- | -------- |
| Incoming (IMAP)              | `imap.gmail.com` | 993  | TLS      |
| Outgoing (SMTP), if needed   | `smtp.gmail.com` | 465  | TLS      |
| Outgoing (SMTP), alternative | `smtp.gmail.com` | 587  | STARTTLS |

If you enable [outgoing mail](https://developers.google.com/workspace/gmail/imap/imap-smtp), allow `send` for this account and add intended addresses under **Settings → Access & safety**. Save the account.

## 3. Test both connections

Use your account nickname in these commands. The outgoing test is only needed if SMTP is configured; it checks the SMTP session and sender without delivering mail.

```bash
uvx mcp-email-server@latest account test work incoming
uvx mcp-email-server@latest account test work outgoing
```

Then ask your MCP client to list recent Inbox metadata for the `work` account.

## Use one or multiple Gmail accounts in Claude, Claude Code, Codex, Cursor, and OpenClaw

Run `uvx mcp-email-server@latest ui` in your terminal and add each account separately. Give them distinct nicknames, such as `personal-gmail` and `work-gmail`, and enter the App Password for that account. For a custom-domain Google Workspace account, select **Gmail** explicitly to keep Gmail's server settings. The accounts share a local catalog but have separate settings and permissions.

Connect [Claude Desktop](../clients/claude-desktop.md), [Claude Code](../clients/claude-code.md), [Codex](../clients/codex.md), [Cursor](../getting-started.md#cursor), or [OpenClaw](../clients/openclaw.md) to the local MCP server. Pass the exact `account_name` in mail tool calls. For example, ask Claude to list recent Inbox metadata for `work-gmail`, not to search all Gmail accounts at once.

## Sent copies and localized folders

Turn off **Save copies in Sent** under **Outgoing mail (SMTP)** for Gmail. [Gmail SMTP already keeps a Sent copy](https://support.google.com/mail/answer/78892), commonly shown as `[Gmail]/Sent Mail` over IMAP. Enabling the extra IMAP append can create a duplicate.

[Gmail's IMAP folder listing](https://developers.google.com/workspace/gmail/imap/imap-extensions) includes RFC 6154 special-use flags such as `\Sent`, `\Trash`, and `\Junk` even when the displayed folder names are localized. When saving a Sent copy is enabled, `mcp-email-server` looks for `\Sent` in addition to checking common folder names. Its spam move workflow can discover `\Junk`. Use the actual listed name when an operation asks for a mailbox explicitly.
