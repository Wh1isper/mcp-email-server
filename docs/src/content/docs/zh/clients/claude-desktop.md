---
title: "Claude Desktop 接入本地邮箱 MCP：读取、草稿与发信"
description: "在 macOS 或 Windows 上让 Claude Desktop 连接本地 IMAP 和 SMTP。验证只读访问、保存不发送的草稿，并限制允许的收件人。"
heading: "将邮箱接入 Claude Desktop"
headingId: claude-desktop
---

在 macOS 或 Windows 上，Claude Desktop 可以启动本地 `mcp-email-server`。个人和工作邮箱可以一起接入：例如 Gmail、iCloud、Fastmail、Yahoo、Proton Mail Bridge、QQ 邮箱及网易邮箱。服务器直连邮件服务商或 Bridge，不另设邮件中转；Claude 仍能看到工具返回的内容。

## 添加账户 {#\_1}

安装 [uv](https://docs.astral.sh/uv/)，在自己的终端运行 `uvx mcp-email-server@latest ui`。在本地浏览器选择 **Accounts → Add account**，按[服务商指南](/zh/providers/)填入 IMAP 登录信息；也可以用[本地 CLI](/zh/getting-started/#configure-without-the-ui)配置。不要在 Claude 对话中粘贴凭据或一次性界面链接。需要限制写入时，使用 **Permissions & tags**。

## 注册本地 stdio {#stdio}

在 Claude Desktop 打开 **Settings → Developer → Edit Config**，也可以直接打开配置文件：macOS 为 `~/Library/Application Support/Claude/claude_desktop_config.json`，Windows 为 `%APPDATA%\Claude\claude_desktop_config.json`。保留现有服务器，并合并此条目：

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

彻底退出并重新启动 Claude Desktop。若找不到 `uvx`，在 macOS 用 `which uvx`，在 Windows 用 `where.exe uvx` 查找路径，填入 `command`；Windows 路径的反斜杠要按 JSON 规则转义。Claude Desktop 的本地配置不同于远程 Claude 连接器，也不同于 [Claude Code 插件](/zh/clients/claude-code/)。

参照[只读与草稿权限组合](/zh/security/#permission-recipes)，先决定允许哪些写操作，再按需开放发信。

## 选择读取、草稿或发信权限 {#\_2}

- **只读：** 调用 `list_available_accounts()` 找到 `can_receive=true` 的账户，再调用 `list_emails_metadata(account_name="work", mailbox="INBOX", page_size=5)` 检查收件箱，把 `work` 换成实际昵称。需要查看正文时，用 `get_emails_content` 并指定 `mark_as_read=false`。把账户的 `allowed_mutations` 设为 `[]` 可禁止写操作。
- **只存草稿：** 授予 `draft` 后，`save_draft` 通过 IMAP 保存，不需要 SMTP，也不发送邮件。即使没有允许收件人，也可以保存不带收件人的草稿。
- **发信：** 开启 **Outgoing mail (SMTP)**、授予 `send`，并在 **Settings → Access & safety** 加入指定地址或受支持的域名规则。空 `allowed_recipients` 会阻止 `send_email` 和 `forward_email`。

若 Claude 找不到已经配置的账户，确认 UI 和客户端以同一系统用户、同一应用版本运行。详见[快速开始](/zh/getting-started/#verify-the-connection)和[安全](/zh/security/)。
