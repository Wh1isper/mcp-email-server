---
title: "Gmail MCP 服务器配置：应用专用密码与多个 Gmail 账户"
description: "使用应用专用密码连接多个个人 Gmail 或 Workspace 账户。按账户昵称选择收件箱，验证 IMAP 和 SMTP，并避免重复保存已发送邮件。"
---

# 用本地 IMAP 和 SMTP 接入一个或多个 Gmail 账户

`mcp-email-server` 用 Google 应用专用密码登录 Gmail，可在同一个本地目录里管理 Gmail、iCloud、Fastmail 和其他标准 IMAP 邮箱。若 Google Workspace 禁止 IMAP 或要求 OAuth，改用[谷歌的 Gmail MCP 服务](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)或组织认可的 Gmail API 工具；它与本项目的本地 IMAP 方式不同，需要授予相应 OAuth 权限。

## 创建应用专用密码

在 Google 账户启用两步验证，按[谷歌的说明](https://support.google.com/accounts/answer/185833?hl=zh-Hans)生成应用专用密码。不要用网页登录密码。个人 Gmail 的 IMAP 保持开启；Workspace 还须允许 IMAP 及应用专用密码。若无法生成密码，本项目不会退回到 OAuth。

## 添加账户并测试连接

在自己的终端运行 `uvx mcp-email-server@latest ui`，选择 **Accounts → Add account → Gmail**，使用完整 Gmail 或 Workspace 地址和应用专用密码。即使公司邮箱不是 `gmail.com`，也要明确选择 Gmail 预设，不要让程序按域名猜测服务器。

| 方向 | 主机             | 端口和连接方式                   |
| ---- | ---------------- | -------------------------------- |
| IMAP | `imap.gmail.com` | `993`（TLS）                     |
| SMTP | `smtp.gmail.com` | `465`（TLS）或 `587`（STARTTLS） |

保持证书校验开启。只读不必开 SMTP；需要发信时，在账户中授予 `send` 并在 **Settings → Access & safety** 加入目标收件人。用自己的账户昵称替换 `work-gmail`；没配 SMTP 就跳过第二行。

```bash
uvx mcp-email-server@latest account test work-gmail incoming
uvx mcp-email-server@latest account test work-gmail outgoing
```

## 同时连接多个 Gmail 账户

逐个添加账户，每个单独生成应用专用密码，分别起名，例如 `personal-gmail` 和 `work-gmail`。在 [Claude Desktop](../clients/claude-desktop.md)、[Claude Code](../clients/claude-code.md)、[Codex](../clients/codex.md)、[Cursor](../getting-started.md#cursor)或 [OpenClaw](../clients/openclaw.md)中，调用邮件工具时显式传入 `account_name`，例如只查 `work-gmail` 的 `INBOX`。

## 避免重复的已发送邮件

Gmail SMTP 会保存已发送邮件；通常不必再开 **Save copies in Sent**，否则可能产生重复邮件。邮箱文件夹名称可以本地化。Gmail 会通过 IMAP 返回 `\Sent`、`\Trash`、`\Junk` 等特殊用途标记；本项目识别 `\Sent` 来查找已发送文件夹，移动垃圾邮件时可以识别 `\Junk`。工具要求明确指定目标时，使用列出的实际文件夹名称。
