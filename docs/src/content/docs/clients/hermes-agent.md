---
title: "Connect Gmail and IMAP to Hermes Agent with a Local MCP Server"
description: "Register a local stdio server in Hermes Agent, select a mailbox by account name, and read long messages in chunks without overloading tool results."
heading: "Connect your existing email to Hermes Agent"
headingId: connect-your-existing-email-to-hermes-agent
---

Hermes Agent launches `uvx mcp-email-server@latest stdio` locally to search, organize, draft, or send from your existing Gmail or work IMAP accounts on demand. The server applies each account's permissions and the recipient allowlist. [Himalaya](https://github.com/pimalaya/himalaya) is a mail CLI you can use from a shell; this integration exposes structured MCP tools instead. Unlike a hosted agent inbox or an inbound webhook integration, it does not provision a new address or wake Hermes when mail arrives.

## Set up the accounts locally {#set-up-the-accounts-locally}

From your own terminal, run:

```bash
uvx mcp-email-server@latest ui
```

Choose **Accounts → Add account** and enter credentials only in your local UI or the [managed CLI](/configuration/#managed-cli-setup). Keep them out of Hermes chat and YAML. For example, add a [Gmail account](/providers/gmail-imap/) as `personal-gmail` with SMTP off and an explicit empty mutation list. Add your existing IMAP account as `work-imap` with SMTP off and only the `draft` grant. Set `drafts_mailbox` if the server cannot discover the mailbox via `\Drafts`. Use the [read-only and draft permission recipes](/guides/#imap-only-accounts) to choose grants before enabling writes.

## Register and reload the local stdio server {#register-and-reload-the-local-stdio-server}

Merge this entry into `~/.hermes/config.yaml` (or `$HERMES_HOME/config.yaml` if configured):

```yaml
mcp_servers:
  mcp-email-server:
    command: "uvx"
    args: ["mcp-email-server@latest", "stdio"]
```

Run Hermes under the same OS user as your account setup and ensure its process can find `uvx` on `PATH`. Start a new session or run `/reload mcp` to discover the tools. See [Hermes Agent's MCP documentation](https://hermesagent.com/docs/user-guide/features/mcp) for configuration and reload behavior.

## Verify both accounts with small tool results {#verify-both-accounts-with-small-tool-results}

Hermes [budgets MCP results before putting them in model context](https://github.com/NousResearch/hermes-agent/blob/main/tools/budget_config.py). Ask for a few headers at a time, and read only the bodies you actually need:

1. Call `list_available_accounts()`; check that both nicknames have `can_receive: true` and `can_send: false`.
2. Call `list_emails_metadata(account_name="personal-gmail", mailbox="INBOX", page_size=5)`. Repeat with `account_name="work-imap"` to verify the other mailbox. Metadata reads do not mark messages as read.
3. Take an `email_id` from those results and call `get_emails_content` with the same `account_name` and `mailbox`, that UID in `email_ids`, `max_body_length=2000`, `body_offset=0`, and `mark_as_read=false`. If the body ends in `...[TRUNCATED]`, fetch the next chunk with `body_offset=2000`. Adjust the chunk size down if needed; see [reading long messages in chunks](/guides/#read-a-long-message-in-chunks).
4. On a test mailbox, verify the draft grant with `save_draft(account_name="work-imap", to=[], subject="Draft check", body="Synthetic test; do not send.")`. Open Drafts in your mail client and check that the message has no recipients. Leave `personal-gmail` read-only. If you later enable sending, configure SMTP, grant `send`, and explicitly allow the intended recipients.
