---
title: "Codex 邮箱 MCP 插件与 CLI 配置指南"
description: "在 Codex 安装本地邮箱插件，或在 CLI 中配置 stdio 服务器。按账户验证邮件读取，并设置发信权限和允许的收件人。"
heading: "将邮箱接入 Codex"
headingId: codex
---

使用本地 Codex 会话。可以安装项目插件，也可以在 Codex CLI 手动注册 stdio；这两种方式都不会创建一个公共连接器，也不会让纯网页或云端会话自动获得本地邮箱。

## 安装本地插件 {#\_1}

安装 [uv](https://docs.astral.sh/uv/)，检查[插件来源](https://github.com/Wh1isper/mcp-email-server)，再在自己的终端运行：

```bash
codex plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
codex plugin marketplace list
```

在 ChatGPT 桌面端的 **Plugins Directory** 选择 `mcp-email-server` marketplace，核对内置 stdio 服务和 `safe-email-operations` 技能，安装插件后使用本地会话。要刷新已核对的来源，运行 `codex plugin marketplace upgrade mcp-email-server`。移除时，先在桌面端卸载插件，再执行 `codex plugin marketplace remove mcp-email-server`。插件版本与通过 `@latest` 运行的 Python 包版本独立。

## 备选：手动配置 Codex CLI {#codex-cli}

如果只需要邮件工具，在 `~/.codex/config.toml` 中增加这段；若设置过 `CODEX_HOME`，以该目录为准：

```toml
[mcp_servers.mcp-email-server]
command = "uvx"
args = ["mcp-email-server@latest", "stdio"]
```

启动新会话，不要同时开启插件中的同名服务器。需要其他作用域时，查阅 [Codex MCP 配置（英文）](https://developers.openai.com/codex/mcp)。

## 添加账户并验证 {#\_2}

在自己的终端运行 `uvx mcp-email-server@latest ui`，参照[服务商设置](/zh/providers/)在浏览器输入凭据，也可以用[本地 CLI](/zh/getting-started/#configure-without-the-ui)配置。不要把凭据或一次性界面链接发给 Codex。调用 `list_available_accounts()` 找到 `can_receive=true` 的账户，再调用 `list_emails_metadata(account_name="work", mailbox="INBOX", page_size=5)`，把 `work` 换成实际昵称。先按[只读与草稿权限组合](/zh/security/#permission-recipes)选择权限，再开放写入。发信需同时启用 SMTP、授予 `send` 并配置[收件人允许列表](/zh/security/#recipient-allowlist)。
