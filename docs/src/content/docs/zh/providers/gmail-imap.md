---
title: "Gmail MCP 服务器配置：应用专用密码与多个 Gmail 账户"
description: "使用应用专用密码连接多个个人 Gmail 或 Workspace 账户。按账户昵称选择收件箱，验证 IMAP 和 SMTP，并避免重复保存已发送邮件。"
heading: "用本地 IMAP 和 SMTP 接入一个或多个 Gmail 账户"
headingId: imap-smtp-gmail
---

用 `mcp-email-server` 可以让 Claude Desktop 或 Claude Code 通过本地 stdio 接入多个现有 Gmail 邮箱。每个账户使用独立的昵称、Google 应用专用密码和写权限，也可以和 iCloud、Fastmail 等 IMAP 邮箱共用同一个本地目录。

## 把 Gmail 接入 Claude 安全吗？ {#gmail-claude}

先决定 Claude 需要读哪些邮件、能否写入或发送，再看组织允许哪种连接：

| 方式                                                                                                                 | 登录与权限边界                                                                                                                                                     |
| -------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [Claude 的 Google Workspace 连接器](https://support.claude.com/en/articles/10166901-use-google-workspace-connectors) | 在 Google 页面向 Claude 授权。核对连接器可用操作和 Workspace 管理策略。                                                                                            |
| [Google 的远程 Gmail MCP 服务](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)        | 由支持的 MCP 客户端连接 Google 托管的 Gmail 端点，并授予所需 OAuth 范围；这不是 Claude 自带的连接器。                                                              |
| 本地 IMAP/SMTP（`mcp-email-server`）                                                                                 | 每个 Gmail 账户使用自己的应用专用密码和写权限；可关闭 SMTP，开启后仍须明确指定允许的收件人。托管凭据保存在 macOS Keychain 或 Linux、Windows 的私有 `SecretStore`。 |

如果 Workspace 组织只允许 OAuth 或禁用了 IMAP，就用管理员批准的 Gmail OAuth 连接器；本项目没有 OAuth 回退。本地保管凭据不等于本地处理邮件：工具返回的邮件内容仍可能进入连接模型的上下文。建议先关闭 SMTP，显式设置 `allowed_mutations = []`，详见[只读与草稿权限组合](/zh/security/#permission-recipes)。

## 创建应用专用密码 {#\_1}

在 Google 账户启用两步验证，按[谷歌的说明](https://support.google.com/accounts/answer/185833?hl=zh-Hans)生成应用专用密码。不要用网页登录密码。个人 Gmail 的 IMAP 保持开启；Workspace 还须允许 IMAP 及应用专用密码。若无法生成密码，本项目不会退回到 OAuth。

## 添加账户并测试连接 {#\_2}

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

## 同时连接多个 Gmail 账户 {#gmail}

逐个添加账户，每个单独生成应用专用密码，分别起名，例如 `personal-gmail` 和 `work-gmail`。在 [Claude Desktop](/zh/clients/claude-desktop/)、[Claude Code](/zh/clients/claude-code/)、[Codex](/zh/clients/codex/)、[Cursor](/zh/getting-started/#cursor)或 [OpenClaw](/zh/clients/openclaw/)中，调用邮件工具时显式传入 `account_name`，例如只查 `work-gmail` 的 `INBOX`。

以下是一个使用虚构账户昵称的验证流程：

1. **`personal-gmail`：严格只读。** 个人账户开启两步验证，确认能生成应用专用密码。添加后关闭 SMTP，并显式设置 `allowed_mutations = []`。
2. **`work-gmail`：仅草稿。** 先确认 Workspace 管理员允许 IMAP 和应用专用密码，再生成独立密码并明确选择 Gmail 预设。关闭 SMTP，只授予 `draft`。草稿箱由 `\Drafts` 识别，识别不到时设置 `drafts_mailbox`。
3. 用普通邮件客户端给两个测试收件箱放入主题分别为 `Personal inbox probe` 和 `Work inbox probe` 的测试邮件。调用 `list_available_accounts()`，确认两个昵称都显示 `can_receive: true`、`can_send: false`。
4. 调用 `list_emails_metadata(account_name="personal-gmail", mailbox="INBOX", subject="Personal inbox probe", page_size=1)`，核对 `emails[0].subject`；再换成 `account_name="work-gmail"` 和 `subject="Work inbox probe"` 重查。每次只查一个收件箱，只返回元数据，不读取正文。
5. 在测试账户上调用 `save_draft(account_name="personal-gmail", to=[], subject="草稿验证", body="测试内容。")`，预期收到含 `requires the draft permission; no changes made` 的工具错误。换成 `account_name="work-gmail"` 重试，确认 `status: "succeeded"`，再到普通邮件客户端查看草稿；没有通过 SMTP 发信。

## 避免重复的已发送邮件 {#\_3}

`imap.gmail.com` 和 `smtp.gmail.com` 使用同一登录名且没有自定义目录时，应用的已发送副本为 **默认（关闭）**。若旧账户出现重复副本，选择 **恢复默认** 并保存。邮箱文件夹名称可以本地化。Gmail 会通过 IMAP 返回 `\Sent`、`\Trash`、`\Junk` 等特殊用途标记；本项目识别 `\Sent` 来查找已发送文件夹，移动垃圾邮件时可以识别 `\Junk`。工具要求明确指定目标时，使用列出的实际文件夹名称。
