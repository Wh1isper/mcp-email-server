# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/brand-mark-dark.png"><img src="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/brand-mark-light.png" width="40" height="40" alt="" align="absmiddle"></picture> mcp-email-server

<!-- mcp-name: io.github.Wh1isper/mcp-email-server -->

English | [简体中文](https://github.com/Wh1isper/mcp-email-server/blob/main/README.zh-CN.md) · [Documentation](https://mcp-email-server.wh1isper.top/) · [中文文档](https://mcp-email-server.wh1isper.top/zh/)

[![Release](https://img.shields.io/github/v/release/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Wh1isper/mcp-email-server/main.yml?branch=main)](https://github.com/Wh1isper/mcp-email-server/actions/workflows/main.yml)
[![Docs](https://img.shields.io/badge/docs-online-blue)](https://mcp-email-server.wh1isper.top/)
[![Python](https://img.shields.io/pypi/pyversions/mcp-email-server)](https://pypi.org/project/mcp-email-server/)
[![License](https://img.shields.io/github/license/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/blob/main/LICENSE)
[![Glama](https://glama.ai/mcp/servers/Wh1isper/mcp-email-server/badges/score.svg)](https://glama.ai/mcp/servers/Wh1isper/mcp-email-server)

**Local multi-account IMAP/SMTP email MCP server for Claude Desktop, Claude Code, Codex, Cursor, OpenClaw, and Hermes Agent.**

- Search existing inboxes, handle attachments, save drafts with `save_draft`, revise verified drafts with `update_draft`, and send threaded replies.
- Control writes per account. MCP exposes neither account management (`add_email_account` was removed) nor credentials. The connected model can still see mail returned by tools.
- Managed credentials are stored in macOS Keychain or hardened local SQLite on Linux and Windows.

| Capability                  | Boundary                                                                                                                                                                               |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Scope                       | Connects existing IMAP/SMTP mailboxes; does not host an agent inbox or connect directly to OAuth-only Microsoft 365.                                                                   |
| Read-only vs. draft-only    | Keep SMTP off. Set `allowed_mutations = []` for strict read-only or grant `draft` to save drafts. Revision-checked `update_draft` also requires `delete`, which permits deleting mail. |
| Controlled sending          | Requires SMTP, the `send` grant, and an explicit recipient allowlist. An empty allowlist blocks sending.                                                                               |
| Local credentials & privacy | Enter credentials in the local UI (`uvx mcp-email-server@latest ui`) or an interactive terminal, never in chat or MCP.                                                                 |

Open Fold is the visual identity of mcp-email-server (Wh1isper/mcp-email-server).

![Accounts view with two fictional email accounts and their receive and send capabilities](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-accounts.png)

_Fictional demo data. See also [Add account](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-add-account.png) and [Settings](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-settings.png)._

**Quick links:** [Multi-account Gmail & safety](https://mcp-email-server.wh1isper.top/providers/gmail-imap/) · [Read-only & draft-only recipes](https://mcp-email-server.wh1isper.top/guides/#imap-only-accounts) · [iCloud Mail](https://mcp-email-server.wh1isper.top/providers/icloud-mail/) · [Fastmail](https://mcp-email-server.wh1isper.top/providers/fastmail/) · [Hermes Agent](https://mcp-email-server.wh1isper.top/clients/hermes-agent/) · [Architecture & IMAP quirks](https://mcp-email-server.wh1isper.top/blog/local-email-mcp-architecture-and-imap-quirks/)

<details open>
<summary><strong>Sponsor</strong></summary>
<br/>
<a href="https://www.unipile.com/communication-api/email-api/?utm_source=partner&amp;utm_medium=referral&amp;utm_campaign=mcp-email-server">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/unipile-banner-email-dark.png">
    <img src="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/unipile-banner-email-light.png" alt="Unipile: One API for every inbox — Fully hosted email API and MCP for developers" width="100%">
  </picture>
</a>

> [**Unipile**](https://www.unipile.com/communication-api/email-api/?utm_source=partner&utm_medium=referral&utm_campaign=mcp-email-server): fully hosted email API and MCP for Gmail, Microsoft and IMAP. GDPR, SOC 2 Type II, no CASA Tier 2 audit needed to get started. WhatsApp and LinkedIn also available.

</details>

## Quickstart

### 1. Add an email account

With [uv](https://docs.astral.sh/uv/) installed, run:

```bash
uvx mcp-email-server@latest ui
```

In **Accounts**, choose **Add account**. Enter your email address and the password,
app password, or authorization code from the [provider guide](https://mcp-email-server.wh1isper.top/providers/).

### 2. Connect your MCP client

In **Claude Desktop**, **Cursor**, or another client that uses `mcpServers`, add this local stdio server:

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

In **Claude Code**, install the project plugin from inside the client:

```text
/plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
/plugin install mcp-email-server@mcp-email-server
```

For **Codex**, add the project marketplace from a terminal:

```bash
codex plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
```

Then install `mcp-email-server` from that marketplace in the ChatGPT desktop
Plugins Directory. The [plugin](https://mcp-email-server.wh1isper.top/guides/#optional-codex-and-claude-code-plugin)
hands account and credential setup back to your local UI or terminal. Keep
credentials and the one-time UI link out of chat.

For **OpenClaw**, register the local stdio server from a terminal:

```bash
openclaw mcp add mcp-email-server --command uvx --arg mcp-email-server@latest --arg stdio
```

If the Gateway is running, add `--no-probe`. See the [OpenClaw guide](https://mcp-email-server.wh1isper.top/clients/openclaw/) for setup and verification.

### 3. Check your inbox

Restart the client and ask: **“List my email accounts and show recent messages.”**
To send mail, use an SMTP-enabled account with the `send` grant and add an
allowed recipient in **Settings → Access & safety**.

## Email providers

[Gmail](https://mcp-email-server.wh1isper.top/providers/#gmail) · [iCloud](https://mcp-email-server.wh1isper.top/providers/#icloud) · [Yahoo](https://mcp-email-server.wh1isper.top/providers/#yahoo) · [Fastmail](https://mcp-email-server.wh1isper.top/providers/#fastmail) · [Zoho](https://mcp-email-server.wh1isper.top/providers/#zoho) · [Proton Mail Bridge](https://mcp-email-server.wh1isper.top/providers/#proton-mail-bridge) · [QQ Mail](https://mcp-email-server.wh1isper.top/providers/#qq-mail) · [NetEase](https://mcp-email-server.wh1isper.top/providers/#netease) · [Alibaba Mail](https://mcp-email-server.wh1isper.top/providers/#aliyun-mail) · [Tencent Exmail](https://mcp-email-server.wh1isper.top/providers/#tencent-exmail) · [Custom IMAP/SMTP](https://mcp-email-server.wh1isper.top/providers/#custom-imap-smtp)

[Outlook / Microsoft 365](https://mcp-email-server.wh1isper.top/providers/#outlook-microsoft-365) requires OAuth2 for IMAP.

## Other ways to run

- [Docker images](https://mcp-email-server.wh1isper.top/getting-started/#run-the-official-container-image)
- [Headless CLI](https://mcp-email-server.wh1isper.top/configuration/#managed-cli-setup) or [HTTP transports](https://mcp-email-server.wh1isper.top/transports/)

## Documentation

[Getting started](https://mcp-email-server.wh1isper.top/getting-started/) · [Configuration](https://mcp-email-server.wh1isper.top/configuration/) · [MCP tools](https://mcp-email-server.wh1isper.top/tools/) · [Security](https://mcp-email-server.wh1isper.top/security/) · [Troubleshooting](https://mcp-email-server.wh1isper.top/troubleshooting/) · [Architecture & IMAP quirks](https://mcp-email-server.wh1isper.top/blog/local-email-mcp-architecture-and-imap-quirks/)

**Client guides:** [Claude Desktop](https://mcp-email-server.wh1isper.top/clients/claude-desktop/) · [Claude Code](https://mcp-email-server.wh1isper.top/clients/claude-code/) · [Codex](https://mcp-email-server.wh1isper.top/clients/codex/) · [OpenClaw](https://mcp-email-server.wh1isper.top/clients/openclaw/) · [Hermes Agent](https://mcp-email-server.wh1isper.top/clients/hermes-agent/)

<details>
<summary>Upgrading from 0.x?</summary>

Existing settings stay in use until you choose to import them. In the UI,
choose **Import legacy settings**. For a headless migration, initialize the
managed destination and review the import before applying:

```bash
uvx mcp-email-server@latest config init --database ~/.config/mcp-email-server/managed.sqlite3
uvx mcp-email-server@latest config import-legacy
uvx mcp-email-server@latest config import-legacy --apply
```

See the [upgrade guide](https://mcp-email-server.wh1isper.top/getting-started/#upgrading-to-local-email-app-v2).

</details>

## Development and license

[Contributing](https://github.com/Wh1isper/mcp-email-server/blob/main/CONTRIBUTING.md) · [License](https://github.com/Wh1isper/mcp-email-server/blob/main/LICENSE)
