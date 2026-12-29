---
title: "iCloud 邮件 MCP 配置：Apple App 专用密码与收发用户名"
description: "在 Windows、Linux 和 macOS 上直连 iCloud 邮件。创建 Apple App 专用密码，分别配置 IMAP 和 SMTP 用户名，并按需开放草稿或发信。"
heading: "将 iCloud 邮件接入 MCP 客户端"
headingId: icloud-mcp
---

`mcp-email-server` 在 Windows、Linux 和 macOS 上通过 `imap.mail.me.com` 直连 iCloud 邮件，不用 AppleScript 操作 macOS 的「邮件」App。遇到登录失败时，先核对用户名和 Apple App 专用密码：IMAP 通常填 `@` 前的部分，不行再试完整邮箱地址；可选的 SMTP 则填完整地址。不要用 Apple 账户的登录密码。

## 生成 Apple App 专用密码 {#apple-app}

先为 Apple 账户开启双重认证，再按 [Apple 支持文档](https://support.apple.com/zh-cn/102654)生成 App 专用密码。请在本地管理界面或交互式终端的密码提示中输入，不要使用 Apple 账户的登录密码，也不要放进聊天或 MCP 启动配置。

## 分别设置收信与发信用户名 {#\_1}

在自己的终端运行 `uvx mcp-email-server@latest ui`，选择 **Accounts → Add account → iCloud**。账户邮箱填完整 iCloud 地址。展开 **Incoming server** 单独设置 IMAP 用户名；如果开启 **Outgoing mail (SMTP)**，还要设置 SMTP 用户名。

| 方向         | 主机               | 端口和连接方式    | 用户名                                                       |
| ------------ | ------------------ | ----------------- | ------------------------------------------------------------ |
| IMAP         | `imap.mail.me.com` | `993`（TLS）      | 通常是 `@` 前的部分；如果 Apple 拒绝短用户名，再试完整地址。 |
| SMTP（可选） | `smtp.mail.me.com` | `587`（STARTTLS） | 完整的 iCloud 邮箱地址，单独填入同一个 App 专用密码。        |

保持证书校验开启。用 CLI 添加账户时，先[初始化托管配置（英文）](https://mcp-email-server.wh1isper.top/configuration/#managed-cli-setup)，再用 `--imap-user` 和 `--smtp-user` 分别填写用户名。以下示例为新账户配置 SMTP，但先不给写权限：

```bash
uvx mcp-email-server@latest account add icloud \
  --email reader@icloud.example --full-name "iCloud Reader" \
  --imap-host imap.mail.me.com --imap-user reader \
  --smtp-host smtp.mail.me.com --smtp-port 587 --no-smtp-ssl --smtp-starttls \
  --smtp-user reader@icloud.example --allowed-mutations=""
```

请把示例邮箱和用户名换成自己的。如果只读或只存草稿，省略所有 SMTP 参数。参数也可查 [Apple 的服务器设置](https://support.apple.com/zh-cn/102525)和[服务商总览的 iCloud 条目](/zh/providers/#icloud)。

## 验证连接并选择权限 {#\_2}

```bash
uvx mcp-email-server@latest account test icloud incoming
uvx mcp-email-server@latest account test icloud outgoing
```

仅配置了 SMTP 才执行第二行；它验证登录和 `MAIL FROM`，不会发出邮件。IMAP 验证失败时，先核对短用户名和完整地址，再确认 App 专用密码仍有效。

- **只读**：关闭 SMTP，显式设置 `allowed_mutations = []`。
- **仅草稿**：关闭 SMTP，只授予 `draft`。无法通过 `\Drafts` 识别时手动指定文件夹。助手可保存无收件人的草稿，由你在邮件客户端检查、填地址并发送。
- **白名单发信**：启用 SMTP，授予 `send`，并明确允许目标收件人地址或域名。详见[只读与草稿权限组合](/zh/security/#permission-recipes)。

在 [Claude Desktop](/zh/clients/claude-desktop/)、[Claude Code](/zh/clients/claude-code/)、[Codex](/zh/clients/codex/)、[Cursor](/zh/getting-started/#cursor)、[OpenClaw](/zh/clients/openclaw/) 或 [Hermes Agent](/zh/clients/hermes-agent/) 中注册本地 stdio，然后将账户昵称传给 `list_emails_metadata`，验证能读取收件箱。
