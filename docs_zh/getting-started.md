---
title: "快速开始：本地邮箱 MCP 安装、账户配置与客户端连接"
description: "用 uvx 和本地管理界面添加邮箱，连接 Claude、Codex、Cursor、OpenClaw 或 Hermes Agent，并了解容器运行和旧配置迁移。"
---

# 快速开始

本页从添加一个邮箱开始，用本地 stdio 连接 MCP 客户端。需要 [uv](https://docs.astral.sh/uv/) 和 Python 3.11 或更高版本。先在[服务商指南](providers.md)确认 IMAP 凭据；只有发信才需要 SMTP。

## 在本地界面添加账户

```bash
uvx mcp-email-server@latest ui
```

保持终端打开，在自动打开的本机浏览器中选择 **Accounts → Add account**。如果要手动打开浏览器，在交互式终端给上面的命令加 `--no-open`，然后在本机浏览器打开终端打印的一次性链接。

选用服务商预设或填写自定义配置。给账户设一个容易区分的昵称，如 `work`。在 **Incoming server** 中核对主机、端口、TLS 方式和用户名，并在本地填入凭据。需要发送时才启用 **Outgoing mail (SMTP)**。在 **Permissions & tags** 下限制写操作，保存后关闭不再使用的管理界面。

### 从源码检出运行 { #version-availability }

`uvx …@latest` 运行 PyPI 发布版，不会运行当前工作目录中的源码。要试用尚未发布的版本，从同一个检出目录分别运行 `uv run mcp-email-server ui` 和 `uv run mcp-email-server stdio`。管理界面、CLI 和 MCP 客户端应使用同一版本，尤其是在升级本地目录之后。

## 连接客户端

[Claude Desktop](clients/claude-desktop.md)和其他使用 `mcpServers` 的客户端可以将下列条目合并到现有配置。客户端重启后，启动的是一个本地 stdio 进程。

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

使用 [Claude Code](clients/claude-code.md) 或 [Codex](clients/codex.md) 时，可安装项目插件或手动注册服务器，二选一。使用 [OpenClaw](clients/openclaw.md) 时，通过 Gateway 的 MCP 注册表添加。

### Cursor { #cursor }

全局使用时写入 `~/.cursor/mcp.json`；只用于当前项目时，写入项目根目录的 `.cursor/mcp.json`。保留现有的 `mcpServers` 条目，重载 Cursor 后检查服务器是否已连接。

### Hermes Agent { #hermes-agent }

将以下条目合并到 `~/.hermes/config.yaml`；设置了 `HERMES_HOME` 时，使用该目录下的 `config.yaml`：

```yaml
mcp_servers:
  mcp-email-server:
    command: uvx
    args: ["mcp-email-server@latest", "stdio"]
```

启动新会话或执行 `/reload mcp`。先用 `list_emails_metadata` 筛选邮件，再按需用 `get_emails_content` 读取正文。这样可以减小工具结果，降低触发 Hermes Agent MCP 结果大小上限的概率。

## 验证连接 { #verify-the-connection }

1. 让客户端调用 `list_available_accounts`，选一个 `can_receive=true` 的账户。
2. 用昵称作为 `account_name`，调用 `list_emails_metadata` 查看 `INBOX` 的近期邮件摘要。此操作不会标记已读。
3. 如果配了 SMTP，先用 `uvx mcp-email-server@latest account test work outgoing` 检查连接，将 `work` 换成自己的昵称。该命令验证登录和 `MAIL FROM`，不提交 `RCPT TO` 或 `DATA`，因此不会发出邮件，也不能证明最终可投递。真正发信前须允许 `send`，并在 **Settings → Access & safety** 中加入目标收件人。

如果列表为空，检查设置与客户端是否以同一个系统用户运行。如果能看到账号但操作报错，核对 IMAP/SMTP 主机、用户名和 TLS 模式，或查看[故障排查（英文）](https://mcp-email-server.wh1isper.top/troubleshooting/)。

## 升级到 Local Email App V2 { #upgrading-to-local-email-app-v2 }

V2 已移除 `add_email_account`，没有替代的 MCP 账户管理工具。删除调用它的提示词和自动化，升级后重启客户端以刷新工具列表。旧 TOML 环境仍可按 legacy 模式使用；若要转入托管模式，在界面选择 **Import legacy settings**，先看预览再确认导入。导入不修改原 TOML 或旧 Keyring 条目。已有托管目录升级时，先停止旧进程并保留一致的私密备份，再同时升级 UI、CLI、MCP；不要把只降级 Python 包当成目录回滚。

## 运行官方容器镜像 { #run-the-official-container-image }

官方 Linux `amd64` 和 `arm64` 镜像位于 `ghcr.io/wh1isper/mcp-email-server`。可以先验证镜像中的版本：

```bash
docker run --rm ghcr.io/wh1isper/mcp-email-server:latest --version
```

在需要可重复部署时固定版本。容器的 `127.0.0.1` 与宿主机不同。请按[官方镜像说明（英文）](https://mcp-email-server.wh1isper.top/getting-started/#run-the-official-container-image)选择数据挂载和运行模式；不要把本地管理界面暴露到公网上。

## 无浏览器时设置账户 { #configure-without-the-ui }

在自己的终端使用[托管 CLI（英文）](https://mcp-email-server.wh1isper.top/configuration/#managed-cli-setup)初始化配置并添加账户，使用交互式提示输入密码。迁移旧配置时，先创建独立目标并检查导入计划：

```bash
uvx mcp-email-server@latest config init --database ~/.config/mcp-email-server/managed.sqlite3
uvx mcp-email-server@latest config import-legacy
uvx mcp-email-server@latest config import-legacy --apply
```

示例路径适用于 POSIX shell；Windows 应选受控的本地固定 NTFS 目录。确认应用提示后再导入，随后测试账户并重启 MCP 客户端。不要通过聊天、MCP 参数或命令行参数传递真实凭据。
