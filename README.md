# mcp-email-server

[![Release](https://img.shields.io/github/v/release/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Wh1isper/mcp-email-server/main.yml?branch=main)](https://github.com/Wh1isper/mcp-email-server/actions/workflows/main.yml)
[![Docs](https://img.shields.io/badge/docs-online-blue)](https://mcp-email-server.wh1isper.top/)
[![Python](https://img.shields.io/pypi/pyversions/mcp-email-server)](https://pypi.org/project/mcp-email-server/)
[![License](https://img.shields.io/github/license/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/blob/main/LICENSE)

**Read, search, organize, and send email from your MCP client.**

- Connect multiple IMAP inboxes. Add SMTP to the accounts that send mail.
- Search mail, work with attachments, save drafts, and reply in the original thread.
- Manage accounts, passwords, and access rules in a local UI on Windows, macOS, and Linux.

![Accounts view with two fictional email accounts and their receive and send capabilities](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-accounts.png)

_Fictional demo data. See also [Add account](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-add-account.png) and [Settings](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-settings.png)._

## Quickstart

### 1. Add an email account

With [uv](https://docs.astral.sh/uv/) installed, run:

```bash
uvx mcp-email-server@latest ui
```

In **Accounts**, choose **Add account**. Enter your email address and the password,
app password, or authorization code from the [provider guide](https://mcp-email-server.wh1isper.top/providers/).

### 2. Connect your MCP client

Add this local stdio server to your client's MCP configuration:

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

### 3. Check your inbox

Restart the client and ask: **“List my email accounts and show recent messages.”**
To send mail, configure SMTP and add an allowed recipient in **Settings → Access & safety**.

## Email providers

[Gmail](https://mcp-email-server.wh1isper.top/providers/#gmail) · [iCloud](https://mcp-email-server.wh1isper.top/providers/#icloud) · [Yahoo](https://mcp-email-server.wh1isper.top/providers/#yahoo) · [Fastmail](https://mcp-email-server.wh1isper.top/providers/#fastmail) · [Zoho](https://mcp-email-server.wh1isper.top/providers/#zoho) · [Proton Mail Bridge](https://mcp-email-server.wh1isper.top/providers/#proton-mail-bridge) · [QQ Mail](https://mcp-email-server.wh1isper.top/providers/#qq-mail) · [NetEase](https://mcp-email-server.wh1isper.top/providers/#netease) · [Alibaba Mail](https://mcp-email-server.wh1isper.top/providers/#aliyun-mail) · [Tencent Exmail](https://mcp-email-server.wh1isper.top/providers/#tencent-exmail) · [Custom IMAP/SMTP](https://mcp-email-server.wh1isper.top/providers/#custom-imap-smtp)

See [Outlook / Microsoft 365](https://mcp-email-server.wh1isper.top/providers/#outlook-microsoft-365) for the OAuth2 requirement.

## Other ways to run

- [Codex and Claude Code plugin](https://mcp-email-server.wh1isper.top/guides/#optional-codex-and-claude-code-plugin)
- [Docker images](https://mcp-email-server.wh1isper.top/getting-started/#run-the-official-container-image)
- [Headless CLI](https://mcp-email-server.wh1isper.top/configuration/#managed-cli-setup) or [HTTP transports](https://mcp-email-server.wh1isper.top/transports/)

## Documentation

[Getting started](https://mcp-email-server.wh1isper.top/getting-started/) · [Configuration](https://mcp-email-server.wh1isper.top/configuration/) · [MCP tools](https://mcp-email-server.wh1isper.top/tools/) · [Security](https://mcp-email-server.wh1isper.top/security/) · [Troubleshooting](https://mcp-email-server.wh1isper.top/troubleshooting/)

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
