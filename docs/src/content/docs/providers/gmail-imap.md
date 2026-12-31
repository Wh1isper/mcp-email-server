---
title: "Gmail MCP Server: Connect One or Multiple Accounts over IMAP and SMTP"
description: "Connect one or more personal Gmail or Google Workspace accounts with App Passwords. Test IMAP and SMTP and avoid duplicate Sent copies."
heading: "Connect Gmail over IMAP and SMTP"
headingId: connect-gmail-over-imap-and-smtp
---

Use `mcp-email-server` to give Claude Desktop or Claude Code local stdio access to several existing Gmail inboxes, each with its own nickname, Google App Password, and permissions. Gmail can share the catalog with iCloud, Fastmail, and other IMAP providers.

## Is it safe to connect Claude to Gmail? {#is-it-safe-to-connect-claude-to-gmail}

Choose based on what Claude should be allowed to read or change, and on your organization's policy:

| Connection                                                                                                             | Authentication and access boundary                                                                                                                                                                                                  |
| ---------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Claude's Google Workspace connector](https://support.claude.com/en/articles/10166901-use-google-workspace-connectors) | Authorize Claude through Google's OAuth consent screen. Review the connector's available actions and your Workspace admin policy.                                                                                                   |
| [Google's remote Gmail MCP server](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)      | Connect a supported MCP client to Google's hosted Gmail endpoint and authorize the relevant Google scopes. This is separate from Claude's built-in connector.                                                                       |
| Local IMAP/SMTP with `mcp-email-server`                                                                                | Each Gmail account uses its own App Password and write grants; SMTP is optional and sending requires an explicit recipient allowlist. Managed credentials stay in macOS Keychain or the private `SecretStore` on Linux and Windows. |

If your Workspace organization requires OAuth or disables IMAP, use a remote Gmail OAuth connector your administrator approves. The local server has no OAuth fallback. Local credential storage does not keep emails returned by tools out of the connected model's context. Start with SMTP off and `allowed_mutations = []`; see the [read-only and draft recipes](/guides/#imap-only-accounts).

## 1. Create an App Password {#1-create-an-app-password}

Enable 2-Step Verification for the Google account, then follow [Google's App Password instructions](https://support.google.com/accounts/answer/185833) to generate a password for `mcp-email-server`. Use that password instead of your Google sign-in password. [Personal Gmail keeps IMAP on](https://support.google.com/mail/answer/7126229); for Workspace, check that your administrator allows IMAP and App Passwords. If App Passwords are unavailable, there is no OAuth fallback in this server.

## 2. Add Gmail to the local UI {#2-add-gmail-to-the-local-ui}

Run `uvx mcp-email-server@latest ui` from your own terminal. Choose **Accounts → Add account → Gmail**. Select the **Gmail** preset explicitly for a custom-domain Workspace address so the UI uses Gmail hosts rather than guesses based on the domain. Use the full Gmail or Workspace address as the login name, enter the App Password locally, and keep certificate verification enabled.

| Direction                    | Host             | Port | Security |
| ---------------------------- | ---------------- | ---- | -------- |
| Incoming (IMAP)              | `imap.gmail.com` | 993  | TLS      |
| Outgoing (SMTP), if needed   | `smtp.gmail.com` | 465  | TLS      |
| Outgoing (SMTP), alternative | `smtp.gmail.com` | 587  | STARTTLS |

If you enable [outgoing mail](https://developers.google.com/workspace/gmail/imap/imap-smtp), allow `send` for this account and add intended addresses under **Settings → Access & safety**. Save the account.

## 3. Test both connections {#3-test-both-connections}

Use your account nickname in these commands. The outgoing test is only needed if SMTP is configured; it checks the SMTP session and sender without delivering mail.

```bash
uvx mcp-email-server@latest account test work incoming
uvx mcp-email-server@latest account test work outgoing
```

Then ask your MCP client to list recent Inbox metadata for the `work` account.

## Use one or multiple Gmail accounts in Claude, Claude Code, Codex, Cursor, and OpenClaw {#use-one-or-multiple-gmail-accounts-in-claude-claude-code-codex-cursor-and-openclaw}

Run `uvx mcp-email-server@latest ui` in your terminal and add each account separately. Give them distinct nicknames, such as `personal-gmail` and `work-gmail`, and enter the App Password for that account. For a custom-domain Google Workspace account, select **Gmail** explicitly to keep Gmail's server settings. The accounts share a local catalog but have separate settings and permissions.

Connect [Claude Desktop](/clients/claude-desktop/), [Claude Code](/clients/claude-code/), [Codex](/clients/codex/), [Cursor](/getting-started/#cursor), or [OpenClaw](/clients/openclaw/) to the local MCP server. Pass the exact `account_name` in mail tool calls. For example, ask Claude to list recent Inbox metadata for `work-gmail`, not to search all Gmail accounts at once.

For example, configure a synthetic two-account setup:

1. **`personal-gmail`: strict read-only.** On an eligible personal Google account, enable 2-Step Verification and create an App Password. In the local account settings, leave SMTP off and set `allowed_mutations = []`.
2. **`work-gmail`: draft-only.** If the Workspace admin permits both IMAP and App Passwords, create a separate App Password and explicitly choose the Gmail preset. Leave SMTP off and grant only `draft`; use the provider's `\Drafts` mailbox or configure `drafts_mailbox`.
3. Using your regular mail client, seed the test inboxes with distinct subjects: `Personal inbox probe` in `personal-gmail` and `Work inbox probe` in `work-gmail`. Call `list_available_accounts()` and check that both nicknames have `can_receive: true` and `can_send: false`.
4. Call `list_emails_metadata(account_name="personal-gmail", mailbox="INBOX", subject="Personal inbox probe", page_size=1)` and check `emails[0].subject`. Repeat with `account_name="work-gmail"` and `subject="Work inbox probe"`. Each call targets one inbox and returns metadata, not message bodies.
5. On these test accounts, call `save_draft(account_name="personal-gmail", to=[], subject="Draft check", body="Synthetic example.")`. Expect a tool error containing `requires the draft permission; no changes made`. Repeat with `account_name="work-gmail"` and check for `status: "succeeded"`, then review the draft in your regular mail client. No SMTP sending is involved.

## Sent copies and localized folders {#sent-copies-and-localized-folders}

For matching logins on `imap.gmail.com` and `smtp.gmail.com` without a custom folder, leave **Outgoing mail (SMTP)** at **Default (Off)**. On older accounts, use **Use default** to reset an explicit override. [Gmail SMTP already keeps a Sent copy](https://support.google.com/mail/answer/78892), commonly shown as `[Gmail]/Sent Mail` over IMAP. Enabling the extra IMAP append can create a duplicate.

[Gmail's IMAP folder listing](https://developers.google.com/workspace/gmail/imap/imap-extensions) includes RFC 6154 special-use flags such as `\Sent`, `\Trash`, and `\Junk` even when the displayed folder names are localized. When saving a Sent copy is enabled, `mcp-email-server` looks for `\Sent` in addition to checking common folder names. Its spam move workflow can discover `\Junk`. Use the actual listed name when an operation asks for a mailbox explicitly.
