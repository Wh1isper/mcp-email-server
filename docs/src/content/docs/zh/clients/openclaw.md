---
title: "OpenClaw 接入 Gmail、QQ、163 等本地 IMAP 和 SMTP 邮箱"
description: "将现有邮箱接入 OpenClaw，配置本地 Gateway 注册和连接探测，先验证读取，再按需开启 SMTP 并限制收件人。"
heading: "将邮箱和 Gmail 接入 OpenClaw"
headingId: gmail-openclaw
---

OpenClaw 在本机运行 `uvx mcp-email-server@latest stdio`，接入已有的 [Gmail](/zh/providers/gmail-imap/)、[QQ 邮箱和网易 163](/zh/providers/qq-netease-mail/)、[阿里邮箱](/zh/providers/#aliyun-mail)或其他 IMAP 邮箱。OpenClaw 可按账户权限按需查询、整理、写草稿，或向允许的收件人发信。它不会像 [AgentMail](https://docs.agentmail.to/messages) 那样为智能体开设托管邮箱，也不提供新邮件监听或入站 webhook 来触发任务。OpenClaw 能看到工具返回的邮件内容，请只接入你信任它读取的账户。

## 先在本机添加邮箱 {#\_1}

在运行 Gateway 的主机上安装 [uv](https://docs.astral.sh/uv/)。以将要启动 MCP 进程的系统用户运行：

```bash
uvx mcp-email-server@latest ui
```

在浏览器选择 **Accounts → Add account**，按[服务商指南](/zh/providers/)输入密码、应用专用密码或授权码，也可以用[本地 CLI](/zh/getting-started/#configure-without-the-ui)配置。凭据及一次性界面链接应留在自己的终端或浏览器，不要放进 OpenClaw 对话或持久化的 MCP 环境变量。使用 Proton 邮件时，Bridge 和服务器需共享同一个网络环境。

## 将服务器加入 Gateway 注册表 {#gateway}

Gateway 停止时，可以正常添加并由 OpenClaw 探测：

```bash
openclaw mcp add mcp-email-server --command uvx --arg mcp-email-server@latest --arg stdio
```

Gateway 正在运行时，在命令末尾加 `--no-probe`。`openclaw mcp status --verbose` 可查看已保存的配置，不会启动探测进程。如需从 CLI 实际探测，先停止 Gateway，再运行 `openclaw mcp doctor mcp-email-server --probe`。也可在控制界面选择 **Settings → MCP → Configured servers → Add server**，类型选 **Stdio**，命令填 `uvx`，参数依次填 `mcp-email-server@latest`、`stdio`。另见 [OpenClaw MCP 注册表（英文）](https://docs.openclaw.ai/cli/mcp/registry)。

## 从只读工具开始 {#\_2}

在 OpenClaw 会话中先调用 `list_available_accounts()`，从 `can_receive=true` 的账户中选择昵称，用它替换 `list_emails_metadata(account_name="work", mailbox="INBOX", page_size=5)` 中的 `work`，查看收件箱。按照[只读与草稿权限组合](/zh/security/#permission-recipes)设置权限；只读或存草稿时保持 SMTP 关闭。确需发送或转发时才配置 SMTP、授予 `send`，并在 **Settings → Access & safety** 加入目标地址。空的[收件人允许列表](/zh/security/#recipient-allowlist)会阻止发送和转发。
