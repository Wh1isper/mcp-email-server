---
title: "Fastmail MCP 配置：IMAP、应用密码和发件别名"
description: "核对 Fastmail 套餐是否支持 IMAP 和 SMTP，用主登录地址和邮件应用密码完成连接，再按需授权已验证的发件别名。"
heading: "将 Fastmail 通过 IMAP 和 SMTP 接入 MCP"
headingId: fastmail-imap-smtp-mcp
---

使用具有 **Mail (IMAP/POP/SMTP)** 权限的 Fastmail 应用密码，即可把 Fastmail 和 Gmail、iCloud 等现有邮箱一起接入。JMAP API 令牌用于专用的 JMAP 集成，不能登录这里的 IMAP 或 SMTP。登录时填实际账户地址；如需用 Fastmail 已授权的别名发信，将它加入 `allowed_from_addresses`，收件人仍须匹配允许列表。

## 确认套餐支持 IMAP，并生成邮件应用密码 {#imap}

[Fastmail Basic 套餐不支持 IMAP 和 SMTP](https://www.fastmail.help/hc/en-us/articles/1500000278342-Server-names-and-ports)。如果套餐支持这两项协议，在 Fastmail 打开 **Settings → Privacy & Security**，[生成应用密码](https://www.fastmail.help/hc/en-us/articles/360058752854-App-passwords)并选择 **Mail (IMAP/POP/SMTP)** 权限。普通登录密码和 [JMAP API 令牌](https://www.fastmail.help/hc/en-us/articles/5254602856719-API-tokens)都不能用来登录这里的 IMAP 或 SMTP。

## 用主地址登录，用已验证的别名发信 {#\_1}

运行 `uvx mcp-email-server@latest ui`，选择 **Accounts → Add account → Fastmail**。自定义域名也要手动选择 **Fastmail** 预设，不要依赖域名识别。收发服务器的用户名都填实际的完整 Fastmail 登录地址，不要填发件别名或 Masked Email 地址。只在本地界面输入应用密码，保持证书校验开启。

| 方向         | 主机                | 端口和连接方式                             |
| ------------ | ------------------- | ------------------------------------------ |
| IMAP         | `imap.fastmail.com` | `993`（TLS）                               |
| SMTP（可选） | `smtp.fastmail.com` | `465`（TLS，预设默认）或 `587`（STARTTLS） |

如需用 Fastmail 已授权的[发件身份](https://www.fastmail.help/hc/en-us/articles/1500000280401-Identities)，不必改登录用户名。在 **Account details → Sender addresses** 中加入已验证的别名（`allowed_from_addresses`），调用发信工具时用 `from_address` 指定它。这个设置不代替 Fastmail 的授权，也不放宽收件人允许列表。另见[发件人允许列表](/zh/security/#sender-allowlist)和[服务商总览的 Fastmail 条目](/zh/providers/#fastmail)。

## 先验证连接，再开放写权限 {#\_2}

若账户昵称是 `fastmail`，运行：

```bash
uvx mcp-email-server@latest account test fastmail incoming
uvx mcp-email-server@latest account test fastmail outgoing
```

未开启 SMTP 时跳过第二行。出站测试会验证连接、登录和 `MAIL FROM`，不会投递。若登录失败，依次核对套餐、实际登录地址和应用密码的 Mail 权限。

**只读**：关闭 SMTP，显式设 `allowed_mutations = []`。**仅草稿**：同样关闭 SMTP，只授予 `draft`；无法自动识别草稿箱时设置 `drafts_mailbox`。**白名单发信**：配置 SMTP、授予 `send`，明确允许目标收件人。参照[只读与草稿权限组合](/zh/security/#permission-recipes)，然后在客户端用 `account_name="fastmail"` 查收件箱，确认没有选错账户。
