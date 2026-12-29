---
title: "Claude Code Email MCP Plugin Installation and Local Setup"
description: "Install, update, or remove the Claude Code email plugin, or register stdio directly. Keep account credentials in your local browser or terminal."
heading: "Connect email to Claude Code"
headingId: connect-email-to-claude-code
---

The project plugin bundles one local stdio MCP server and the `safe-email-operations` skill. Use the plugin for guided local setup, or register the server directly if you only want the tools. Choose one path to avoid loading the same server twice.

## Install and manage the plugin {#install-and-manage-the-plugin}

Install [uv](https://docs.astral.sh/uv/) and make `uvx` available to Claude Code. Review the plugin and marketplace manifests in the [project repository](https://github.com/Wh1isper/mcp-email-server) before installing. In a local Claude Code session, run:

```text
/plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
/plugin install mcp-email-server@mcp-email-server
/plugin list
```

You can also check the **Installed** tab under `/plugin` or run `claude plugin list` in a terminal. Verify the marketplace source and the `safe-email-operations` skill. To refresh the marketplace listing and apply a reviewed plugin update, run:

```text
/plugin marketplace update mcp-email-server
/reload-plugins
```

To remove both the plugin and the marketplace:

```text
/plugin uninstall mcp-email-server@mcp-email-server
/plugin marketplace remove mcp-email-server
```

See [Claude Code's plugin management reference](https://code.claude.com/docs/en/plugins/install) for scopes and reload behavior.

## Alternative: register a local stdio server directly {#alternative-register-a-local-stdio-server-directly}

Run this in your terminal from the project where you want the registration:

```bash
claude mcp add --transport stdio mcp-email-server -- uvx mcp-email-server@latest stdio
```

Everything after `--` is the server command and its arguments. This path does not install the skill. See [Claude Code's MCP setup guide](https://code.claude.com/docs/en/mcp) for other configuration scopes.

## Add an account without sharing credentials {#add-an-account-without-sharing-credentials}

Run `uvx mcp-email-server@latest ui` in **your own terminal**, then add the account with the [local UI](/getting-started/#configure-an-account-with-the-ui) or use the [managed CLI](/configuration/#managed-cli-setup) yourself to set or rotate credentials.

The plugin launches `uvx --from mcp-email-server@latest mcp-email-server-plugin`. Legacy 0.x packages lack that entry point: launch fails rather than falling back to the legacy MCP surface. The plugin's version tracks the bundled manifests and skill; the Python package version changes independently.

The skill never launches the management UI for you or asks for or accepts a password, token, or `#bootstrap=` URL in chat. It hands account and credential setup back to your terminal or browser. Beyond checking the package version, its shell diagnostics are limited to validated `config status --json` and `config doctor --json` output. MCP exposes mail operations, not account management.

Use the [read-only and draft permission recipes](/guides/#imap-only-accounts) before allowing Claude Code to write or send.

## Verify the inbox before enabling writes {#verify-the-inbox-before-enabling-writes}

1. Run `/mcp` in Claude Code and check that the server connected.
2. Call `list_available_accounts()` and choose a nickname with `can_receive=true`. Call `list_emails_metadata(account_name="work", mailbox="INBOX", page_size=5)`, substituting that nickname. Neither call changes your mail.
3. Enable only the [per-account write grants](/configuration/#mail-mutation-permissions) you need. For sending, configure SMTP, grant `send`, and set the recipient allowlist under **Settings → Access & safety**. An empty recipient list blocks sending.
