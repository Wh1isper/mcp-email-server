# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/brand-mark-dark.png"><img src="https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/brand-mark-light.png" width="40" height="40" alt="" align="absmiddle"></picture> mcp-email-server

[English](https://github.com/Wh1isper/mcp-email-server/blob/main/README.md) | 简体中文 · [中文文档](https://mcp-email-server.wh1isper.top/zh/) · [English Docs](https://mcp-email-server.wh1isper.top/)

[![Release](https://img.shields.io/github/v/release/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/Wh1isper/mcp-email-server/main.yml?branch=main)](https://github.com/Wh1isper/mcp-email-server/actions/workflows/main.yml)
[![Docs](https://img.shields.io/badge/docs-online-blue)](https://mcp-email-server.wh1isper.top/)
[![Python](https://img.shields.io/pypi/pyversions/mcp-email-server)](https://pypi.org/project/mcp-email-server/)
[![License](https://img.shields.io/github/license/Wh1isper/mcp-email-server)](https://github.com/Wh1isper/mcp-email-server/blob/main/LICENSE)
[![Glama](https://glama.ai/mcp/servers/Wh1isper/mcp-email-server/badges/score.svg)](https://glama.ai/mcp/servers/Wh1isper/mcp-email-server)

**本地多账户 IMAP/SMTP 邮箱 MCP 服务器，适用于 Claude Desktop、Claude Code、Codex、Cursor、OpenClaw 与 Hermes Agent。**

- 搜索多个现有邮箱、处理附件，用 `save_draft` 保存草稿、用 `update_draft` 修改已校验的草稿，也可在原线程中回复邮件。
- 按账户控制写操作。MCP 不提供账户管理（已移除 `add_email_account`），也不暴露凭据；连接的模型仍可看到工具返回的邮件内容。
- 托管凭据在 macOS 上存入系统 Keychain，在 Linux 和 Windows 上存入经过安全加固的本地 SQLite 数据库。

| 能力             | 使用边界                                                                                                                                                  |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 接入范围         | 连接现有 IMAP/SMTP 邮箱；不托管智能体邮箱，也不直接连接仅支持 OAuth 的 Microsoft 365。                                                                    |
| 严格只读与仅草稿 | 保持 SMTP 关闭。设 `allowed_mutations = []` 即严格只读；授予 `draft` 可保存草稿。`update_draft` 会校验草稿版本，还需授予 `delete`，该权限也允许删除邮件。 |
| 受控发信         | 需要配置 SMTP、授予 `send`，并明确配置收件人允许列表。空列表会阻止发信。                                                                                  |
| 本地凭据与隐私   | 只在本地界面（`uvx mcp-email-server@latest ui`）或交互式终端输入凭据，不通过聊天或 MCP 传递。                                                             |

Open Fold 是 mcp-email-server（Wh1isper/mcp-email-server）的视觉品牌标识。

![账户列表，展示两个虚构邮箱的收发能力](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-accounts.png)

_示例使用虚构数据。另见[添加账户](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-add-account.png)与[设置](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-settings.png)。_

**常用指南：** [多账号 Gmail 与安全边界](https://mcp-email-server.wh1isper.top/zh/providers/gmail-imap/) · [QQ 与网易 163 邮箱](https://mcp-email-server.wh1isper.top/zh/providers/qq-netease-mail/) · [只读与仅草稿配方](https://mcp-email-server.wh1isper.top/zh/security/#permission-recipes) · [iCloud 邮箱](https://mcp-email-server.wh1isper.top/zh/providers/icloud-mail/) · [Fastmail](https://mcp-email-server.wh1isper.top/zh/providers/fastmail/) · [Hermes Agent](https://mcp-email-server.wh1isper.top/zh/clients/hermes-agent/) · [架构与 IMAP 踩坑长文](https://mcp-email-server.wh1isper.top/zh/blog/local-email-mcp-architecture-and-imap-quirks/)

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

[快速开始](https://mcp-email-server.wh1isper.top/zh/getting-started/) · [Docker 镜像](https://mcp-email-server.wh1isper.top/zh/getting-started/#run-the-official-container-image) · [无界面 CLI](https://mcp-email-server.wh1isper.top/zh/getting-started/#configure-without-the-ui) · [安全](https://mcp-email-server.wh1isper.top/zh/security/) · [MCP 工具（英文）](https://mcp-email-server.wh1isper.top/tools/) · [HTTP 传输（英文）](https://mcp-email-server.wh1isper.top/transports/) · [架构与 IMAP 踩坑长文](https://mcp-email-server.wh1isper.top/zh/blog/local-email-mcp-architecture-and-imap-quirks/)

**客户端指南：** [Claude Desktop](https://mcp-email-server.wh1isper.top/zh/clients/claude-desktop/) · [Claude Code](https://mcp-email-server.wh1isper.top/zh/clients/claude-code/) · [Codex](https://mcp-email-server.wh1isper.top/zh/clients/codex/) · [OpenClaw](https://mcp-email-server.wh1isper.top/zh/clients/openclaw/) · [Hermes Agent](https://mcp-email-server.wh1isper.top/zh/clients/hermes-agent/)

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
