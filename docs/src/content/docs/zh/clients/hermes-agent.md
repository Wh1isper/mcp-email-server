---
title: "Hermes Agent 邮箱 MCP 配置：接入 Gmail 和其他 IMAP 邮箱"
description: "在 Hermes Agent 中注册本地 stdio 邮箱服务，用账户昵称区分 Gmail 与工作邮箱，并通过小页摘要和分段读取控制结果大小。"
heading: "把现有邮箱接入 Hermes Agent"
headingId: hermes-agent
---

Hermes Agent 在本机运行 `uvx mcp-email-server@latest stdio`，按需查询、整理现有 Gmail 或工作邮箱，也可以按账户权限保存草稿或向白名单收件人发信。[Himalaya](https://github.com/pimalaya/himalaya) 是从终端运行的邮件客户端；这里用的是有账户策略约束的结构化 MCP 工具。它不会分配新的托管邮箱地址，也不会通过入站 webhook 在收到邮件时唤醒 Hermes。

## 在自己的终端添加邮箱 {#\_1}

```bash
uvx mcp-email-server@latest ui
```

在 **Accounts → Add account** 添加邮箱，只在本地界面或[本地 CLI](/zh/getting-started/#configure-without-the-ui)输入凭据，不要放进 Hermes 对话或 YAML。例如，把[个人 Gmail](/zh/providers/gmail-imap/)存为 `personal-gmail`，关闭 SMTP 并显式清空写权限。把工作 IMAP 邮箱存为 `work-imap`，关闭 SMTP，只保留 `draft`。如果无法通过 `\Drafts` 发现草稿箱，就手动设置 `drafts_mailbox`。参照[只读与草稿权限组合](/zh/security/#permission-recipes)设置权限，再按需开放发信。

## 注册并重载本地 stdio 服务 {#stdio}

在 `~/.hermes/config.yaml` 中合并下列条目；如果设置了 `HERMES_HOME`，使用 `$HERMES_HOME/config.yaml`：

```yaml
mcp_servers:
  mcp-email-server:
    command: "uvx"
    args: ["mcp-email-server@latest", "stdio"]
```

让 Hermes 用配置账户时的同一个系统用户运行，并确保其 `PATH` 能找到 `uvx`。启动新会话或执行 `/reload mcp` 加载工具。配置和重载说明见 [Hermes Agent 的 MCP 文档](https://hermesagent.com/docs/user-guide/features/mcp)。

## 小批量读邮件，分别验证两个账户 {#\_2}

Hermes 会在结果进入模型上下文前[应用 MCP 工具结果预算](https://github.com/NousResearch/hermes-agent/blob/main/tools/budget_config.py)。先用元数据定位邮件，再按需分段读取正文：

1. 调用 `list_available_accounts()`，确认两个昵称都出现，且均为 `can_receive: true`、`can_send: false`。
2. 调用 `list_emails_metadata(account_name="personal-gmail", mailbox="INBOX", page_size=5)`。将 `account_name` 换成 `work-imap` 再查一次。读取元数据不会标记已读。
3. 从结果取一个 `email_id`，传给 `get_emails_content` 的 `email_ids` 数组，同时传入相同的 `account_name` 和 `mailbox`、`max_body_length=2000`、`body_offset=0`、`mark_as_read=false`。如果正文末尾出现 `...[TRUNCATED]`，用 `body_offset=2000` 继续读；结果仍太大就缩短分段。偏移量按正文字符计算。
4. 用测试邮箱确认草稿权限：`save_draft(account_name="work-imap", to=[], subject="草稿验证", body="合成示例，请勿发送。")`。在邮件客户端的草稿箱检查它没有收件人，个人邮箱则保持只读。需要发信时，再配置 SMTP、授予 `send` 并明确允许目标收件人。
