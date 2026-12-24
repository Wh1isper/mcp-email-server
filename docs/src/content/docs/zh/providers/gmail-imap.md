---
title: "Gmail MCP 服务器配置：应用专用密码与多个 Gmail 账户"
description: "使用应用专用密码连接多个个人 Gmail 或 Workspace 账户。按账户昵称选择收件箱，验证 IMAP 和 SMTP，并避免重复保存已发送邮件。"
heading: "用本地 IMAP 和 SMTP 接入一个或多个 Gmail 账户"
headingId: imap-smtp-gmail
---

`mcp-email-server` 用 Google 应用专用密码登录 Gmail，可在同一个本地目录里管理 Gmail、iCloud、Fastmail 和其他标准 IMAP 邮箱。若 Google Workspace 禁止 IMAP 或要求 OAuth，改用[谷歌的 Gmail MCP 服务](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)或组织认可的 Gmail API 工具；它与本项目的本地 IMAP 方式不同，需要授予相应 OAuth 权限。

## 把 Gmail 接入 Claude 安全吗？ {#gmail-claude}

先决定 Claude 需要读哪些邮件、能否写入或发送，再看组织允许哪种连接：

| 方式             | 凭据存放位置                                                                                                                                                                                                                                                                                                                 | 权限边界                                                                                                        |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| 远程 Gmail OAuth | 在 Google 授权页面确认范围；[Claude 的 Google Workspace 连接器](https://support.claude.com/en/articles/10166901-use-google-workspace-connectors)使用委托 OAuth 令牌。[Google 的远程 Gmail MCP](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)是支持相应连接的客户端可用的另一种 OAuth 方案。 | Google 和 Workspace 管理员控制可以授权的应用及范围。连接前核对授权页面和连接器的操作权限。                      |
| 本地 IMAP/SMTP   | 托管模式将应用专用密码保存在 macOS Keychain 或 Linux、Windows 的私有 `SecretStore`，不进入对话或 MCP 工具参数。                                                                                                                                                                                                              | 按账户授予写权限，发信受收件人允许列表约束。本机 stdio 与 Claude 或 Cowork 使用的远程连接器是两种不同接入方式。 |

如果 Workspace 组织只允许 OAuth 或禁用了 IMAP，就用管理员批准的 Gmail OAuth 连接器；本项目没有 OAuth 回退。本地保管凭据不等于本地处理邮件：工具返回的邮件内容仍可能进入连接模型的上下文。建议先关闭 SMTP，显式设置 `allowed_mutations = []`，详见[三种权限组合](/zh/security/#permission-recipes)。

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
3. 先调用 `list_available_accounts`，再用 `list_emails_metadata(account_name="personal-gmail", mailbox="INBOX", page_size=5)` 查个人邮箱；把 `account_name` 换为 `work-gmail` 就明确选中工作邮箱。`save_draft(account_name="work-gmail", recipients=[], subject="草稿验证", body="合成示例。")` 只保存草稿，不发信。到自己的邮件客户端检查工作邮箱的草稿箱；个人邮箱没有草稿权限。

## 避免重复的已发送邮件 {#\_3}

Gmail SMTP 会保存已发送邮件；通常不必再开 **Save copies in Sent**，否则可能产生重复邮件。邮箱文件夹名称可以本地化。Gmail 会通过 IMAP 返回 `\Sent`、`\Trash`、`\Junk` 等特殊用途标记；本项目识别 `\Sent` 来查找已发送文件夹，移动垃圾邮件时可以识别 `\Junk`。工具要求明确指定目标时，使用列出的实际文件夹名称。
