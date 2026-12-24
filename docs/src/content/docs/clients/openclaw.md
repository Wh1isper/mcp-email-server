---
title: "Connect Gmail and Other IMAP Inboxes to OpenClaw via MCP"
description: "Connect existing inboxes to OpenClaw with a local stdio server. Configure Gateway registration and probing, then verify reads before enabling SMTP."
heading: "Connect email to OpenClaw"
headingId: connect-email-to-openclaw
---

Connect an existing Gmail or IMAP mailbox to OpenClaw over local `stdio`. When you ask, the server can query, organize, draft, or send to allowed recipients according to the account's grants. It does not provision a hosted agent inbox like [AgentMail](https://docs.agentmail.to/messages), or provide a watch trigger or inbound webhook that starts a run when mail arrives. OpenClaw can see mail content returned by the tools, so only connect accounts you trust it to access.

## 1. Configure your mailbox locally {#1-configure-your-mailbox-locally}

Install [uv](https://docs.astral.sh/uv/) on the machine that runs the Gateway. Run the setup UI as the same OS user that will launch the stdio server:

```bash
uvx mcp-email-server@latest ui
```

Choose **Accounts → Add account**, follow the [provider guide](/providers/), and enter the mailbox password, App Password, or authorization code yourself in the browser. Keep credentials and the one-time UI link out of OpenClaw chat and saved MCP environment variables. For Proton Mail, run [Bridge](/providers/proton-mail-bridge/) in the same network environment as the stdio process.

## 2. Register the stdio server {#2-register-the-stdio-server}

With the local Gateway stopped, add the server and let OpenClaw probe it before saving:

```bash
openclaw mcp add mcp-email-server --command uvx --arg mcp-email-server@latest --arg stdio
```

If the Gateway is running, append `--no-probe`. Inspect the saved entry with `openclaw mcp status --verbose`; this does not launch a probe. For a live CLI probe, stop the Gateway and run `openclaw mcp doctor mcp-email-server --probe` before starting it again. Alternatively, in the Control UI go to **Settings → MCP → Configured servers → Add server**. Choose **Stdio**, set the command to `uvx`, and enter `mcp-email-server@latest` and `stdio` as the two arguments. See the [OpenClaw MCP registry reference](https://docs.openclaw.ai/cli/mcp/registry) and [Control UI setup guide](https://docs.openclaw.ai/tools/mcp).

## 3. Verify read access before enabling writes {#3-verify-read-access-before-enabling-writes}

1. In an OpenClaw session, ask for `list_available_accounts` and choose a nickname with `can_receive=true`.
2. Ask for `list_emails_metadata` in `INBOX` with that exact `account_name`. This does not mark messages read.
3. Leave SMTP off if you only read mail or save IMAP drafts. To send or forward, configure SMTP, allow the `send` grant, and list intended recipients in **Settings → Access & safety**. Empty `allowed_recipients` blocks sending and forwarding. See [Security](/security/#recipient-allowlist) for how recipient rules apply to writes.
