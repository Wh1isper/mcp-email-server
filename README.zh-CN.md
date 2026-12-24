# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/brand-mark-dark.png"><img src="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/brand-mark-light.png" width="40" height="40" alt="" align="absmiddle"></picture> mcp-email-server

[English](https://github.com/Wh1isper/mcp-email-server/blob/main/README.md) | 简体中文 · [中文文档](https://mcp-email-server.wh1isper.top/zh/) · [English Docs](https://mcp-email-server.wh1isper.top/)

[![Release](https://img.shields.io/github/v/release/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Wh1isper/mcp-email-server/main.yml?branch=main)](https://github.com/Wh1isper/mcp-email-server/actions/workflows/main.yml)
[![Docs](https://img.shields.io/badge/docs-online-blue)](https://mcp-email-server.wh1isper.top/)
[![Python](https://img.shields.io/pypi/pyversions/mcp-email-server)](https://pypi.org/project/mcp-email-server/)
[![License](https://img.shields.io/github/license/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/blob/main/LICENSE)
[![Glama](https://glama.ai/mcp/servers/Wh1isper/mcp-email-server/badges/score.svg)](https://glama.ai/mcp/servers/Wh1isper/mcp-email-server)

**在 MCP 客户端读取、搜索、整理和发送邮件。**

- 在 Windows、macOS 或 Linux 上，把多个现有邮箱接入本地服务器。用 IMAP 阅读邮件、处理附件和存草稿，用 SMTP 发送邮件及在线程中回复。
- 可按账户限制写操作，并用收件人允许列表约束发送。空列表会阻止 `send_email`、`forward_email` 和 `save_to_mailbox`；具备 `draft` 权限时仍可用 `save_draft` 保存不含收件人的草稿。
- 托管凭据在 macOS 上通过 `keyring` 存于系统 Keychain，在 Linux 上存于检查所有者且权限为 `0600` 的 SQLite，在 Windows 上存于有句柄身份检查和受保护 DACL 的本地固定 NTFS SQLite。Linux 和 Windows 的目录备份含凭据。MCP 不暴露凭据或账户管理；V2 已移除 `add_email_account`。客户端仍可看到工具返回的邮件内容。

![账户列表，展示两个虚构邮箱的收发能力](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-accounts.png)

_示例使用虚构数据。另见[添加账户](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-add-account.png)与[设置](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-settings.png)。_

<details open>
<summary><strong>赞助商</strong></summary>
<br/>
<a href="https://www.unipile.com/communication-api/email-api/?utm_source=partner&amp;utm_medium=referral&amp;utm_campaign=mcp-email-server">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/unipile-banner-email-dark.png">
    <img src="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/unipile-banner-email-light.png" alt="Unipile：面向开发者的托管邮箱 API 和 MCP" width="100%">
  </picture>
</a>

> [**Unipile**](https://www.unipile.com/communication-api/email-api/?utm_source=partner&utm_medium=referral&utm_campaign=mcp-email-server): 提供用于 Gmail、Microsoft 和 IMAP 的全托管邮箱 API 和 MCP。支持 GDPR、SOC 2 Type II 合规要求，开始使用无需 CASA Tier 2 审核；也提供 WhatsApp 和 LinkedIn 接口。

</details>

## 快速开始

### 1. 在本地添加邮箱

装好 [uv](https://docs.astral.sh/uv/) 后，在自己的终端运行：

```bash
uvx mcp-email-server@latest ui
```

保持终端打开，在自动打开的本机浏览器中选择 **Accounts → Add account**，按[邮箱服务商指南](https://mcp-email-server.wh1isper.top/zh/providers/)输入邮箱登录信息；需要发信时再配置 SMTP。不要把凭据或一次性链接发到聊天。

### 2. 连接 MCP 客户端

在 **Claude Desktop**、**Cursor** 或其他使用 `mcpServers` 的客户端中添加：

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

在 **Claude Code** 内执行：

```text
/plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
/plugin install mcp-email-server@mcp-email-server
```

使用 **Codex** 时，在终端添加 marketplace，再到 ChatGPT 桌面端 **Plugins Directory** 安装 `mcp-email-server`：

```bash
codex plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
```

使用 **OpenClaw** 时，从终端注册；如果 Gateway 正在运行，附加 `--no-probe`。详见 [OpenClaw 指南](https://mcp-email-server.wh1isper.top/zh/clients/openclaw/)。

```bash
openclaw mcp add mcp-email-server --command uvx --arg mcp-email-server@latest --arg stdio
```

### 3. 验证邮箱

重启客户端后，先让它列出账户，再检查一个收件箱的近期邮件摘要。若要发送，选择已配置 SMTP 且具有 `send` 权限的账户，并在 **Settings → Access & safety** 加入目标收件人。

## 邮箱服务商

[Gmail](https://mcp-email-server.wh1isper.top/zh/providers/#gmail) · [iCloud](https://mcp-email-server.wh1isper.top/zh/providers/#icloud) · [Yahoo](https://mcp-email-server.wh1isper.top/zh/providers/#yahoo) · [Fastmail](https://mcp-email-server.wh1isper.top/zh/providers/#fastmail) · [Zoho](https://mcp-email-server.wh1isper.top/zh/providers/#zoho) · [Proton Mail Bridge](https://mcp-email-server.wh1isper.top/zh/providers/#proton-mail-bridge) · [QQ 邮箱](https://mcp-email-server.wh1isper.top/zh/providers/#qq-mail) · [网易邮箱](https://mcp-email-server.wh1isper.top/zh/providers/#netease) · [阿里邮箱](https://mcp-email-server.wh1isper.top/zh/providers/#aliyun-mail) · [腾讯企业邮箱](https://mcp-email-server.wh1isper.top/zh/providers/#tencent-exmail) · [自定义 IMAP/SMTP](https://mcp-email-server.wh1isper.top/zh/providers/#custom-imap-smtp)

[Outlook / Microsoft 365](https://mcp-email-server.wh1isper.top/zh/providers/#outlook-microsoft-365) 的 IMAP 要求 OAuth2，无法用本项目的口令方式直接连接。

## 运行方式与文档

[快速开始](https://mcp-email-server.wh1isper.top/zh/getting-started/) · [Docker 镜像](https://mcp-email-server.wh1isper.top/zh/getting-started/#run-the-official-container-image) · [无界面 CLI](https://mcp-email-server.wh1isper.top/zh/getting-started/#configure-without-the-ui) · [安全](https://mcp-email-server.wh1isper.top/zh/security/) · [MCP 工具（英文）](https://mcp-email-server.wh1isper.top/tools/) · [HTTP 传输（英文）](https://mcp-email-server.wh1isper.top/transports/)

<details>
<summary>从 0.x 升级</summary>

旧配置仍可使用。要切换到托管模式，在界面选择 **Import legacy settings**，或在本地终端初始化目标并预览，确认后再导入：

```bash
uvx mcp-email-server@latest config init --database ~/.config/mcp-email-server/managed.sqlite3
uvx mcp-email-server@latest config import-legacy
uvx mcp-email-server@latest config import-legacy --apply
```

详见[升级指南](https://mcp-email-server.wh1isper.top/zh/getting-started/#upgrading-to-local-email-app-v2)。

</details>

## 开发与许可证

[贡献指南（英文）](https://github.com/Wh1isper/mcp-email-server/blob/main/CONTRIBUTING.md) · [许可证](https://github.com/Wh1isper/mcp-email-server/blob/main/LICENSE)
