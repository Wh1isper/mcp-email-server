---
title: "Set Up the Codex Email MCP Plugin or Connect via CLI"
description: "Install the local email plugin from the Codex marketplace or configure stdio in Codex CLI. Verify account access and control where the client can send."
heading: "Connect email to Codex"
headingId: connect-email-to-codex
---

Use the project plugin in a local Codex session, or configure the stdio server directly in Codex CLI. Both start a process on your machine and connect to the providers you configured. They do not register a public cloud connector or make the server available to web-only or cloud sessions.

## Install the plugin from the local marketplace {#install-the-plugin-from-the-local-marketplace}

Install [uv](https://docs.astral.sh/uv/) and review the plugin source in the [project repository](https://github.com/Wh1isper/mcp-email-server). In your terminal, register the marketplace and check that it appears in the list:

```bash
codex plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
codex plugin marketplace list
```

Open the **Plugins Directory** in the ChatGPT desktop app. Select the `mcp-email-server` marketplace, review the `safe-email-operations` skill and bundled stdio server, and install `mcp-email-server`. Use a local session. To refresh a reviewed marketplace source, run:

```bash
codex plugin marketplace upgrade mcp-email-server
```

To remove it, uninstall the plugin in the Plugins Directory, then run:

```bash
codex plugin marketplace remove mcp-email-server
```

See OpenAI's [local plugin and marketplace guide](https://developers.openai.com/plugins/build/plugins) for details. The plugin's `@latest` launch resolves the Python package independently of the plugin version.

## Alternative: configure stdio in Codex CLI {#alternative-configure-stdio-in-codex-cli}

If you only want the server tools, add this TOML table to `~/.codex/config.toml` (or `$CODEX_HOME/config.toml` if you changed Codex's home):

```toml
[mcp_servers.mcp-email-server]
command = "uvx"
args = ["mcp-email-server@latest", "stdio"]
```

Start a new Codex session to load the entry. Do not enable the plugin and add a manual server entry in the same session. The manual path does not install the skill. See OpenAI's [Codex MCP configuration](https://developers.openai.com/codex/mcp) for other configuration scopes.

## Set up an account and check the tools {#set-up-an-account-and-check-the-tools}

1. Run `uvx mcp-email-server@latest ui` in your own terminal. Add an account in the browser using your [provider's instructions](/providers/) or use the [managed CLI](/configuration/#managed-cli-setup) in your own terminal. The `safe-email-operations` skill hands credential entry and rotation back to you; do not put credentials or the one-time UI link into chat or MCP configuration.
2. Call `list_available_accounts()` and choose a nickname with `can_receive=true`. Call `list_emails_metadata(account_name="work", mailbox="INBOX", page_size=5)`, substituting that nickname. Check the [read-only and draft permission recipes](/guides/#imap-only-accounts) before enabling writes.
3. For sending, enable SMTP on that account, grant `send`, and add intended recipients under **Settings → Access & safety**. The recipient allowlist is separate from per-account [mutation permissions](/configuration/#mail-mutation-permissions); both must allow the send.

For connection checks and version mismatches, see [Getting Started](/getting-started/#verify-the-connection).
