---
title: "Claude Code 邮箱 MCP 插件安装与安全配置指南"
description: "在 Claude Code 中安装、更新或卸载邮箱插件，或手动注册本地 stdio 服务。通过自己的浏览器或终端录入邮箱凭据。"
heading: "将邮箱接入 Claude Code"
headingId: claude-code
---

项目插件包含本地 stdio 服务器和 `safe-email-operations` 技能。若只需要工具，也可以手动注册，不必装插件。两个方式二选一，避免同一个服务被加载两次。

## 安装、更新和移除插件 {#\_1}

安装 [uv](https://docs.astral.sh/uv/)，从[项目仓库](https://github.com/Wh1isper/mcp-email-server)核对 marketplace 和插件清单。在本地 Claude Code 会话中执行：

```text
/plugin marketplace add https://github.com/Wh1isper/mcp-email-server.git
/plugin install mcp-email-server@mcp-email-server
/plugin list
```

在 `/plugin` 的已安装列表核对来源、技能和 stdio 服务。确认要更新时执行 `/plugin marketplace update mcp-email-server`，再执行 `/reload-plugins`。移除时先执行 `/plugin uninstall mcp-email-server@mcp-email-server`，再执行 `/plugin marketplace remove mcp-email-server`。

## 备选：手动注册 {#\_2}

在想使用此配置的项目终端中运行：

```bash
claude mcp add --transport stdio mcp-email-server -- uvx mcp-email-server@latest stdio
```

`--` 之后是服务命令及其参数。手动注册不会安装安全技能。有关配置作用域，参见 [Claude Code MCP 文档（英文）](https://code.claude.com/docs/en/mcp)。

参照[三种权限组合](/zh/security/#permission-recipes)，选择严格只读、只存 IMAP 草稿或只向允许的收件人发信。

## 本地设置与验证 {#\_3}

在自己的终端运行 `uvx mcp-email-server@latest ui`，按[服务商指南](/zh/providers/)添加邮箱。插件把凭据录入交还给用户操作，不会替你启动管理界面或索要密码、令牌和一次性链接。插件入口为 `uvx --from mcp-email-server@latest mcp-email-server-plugin`，旧版缺少入口时会启动失败，不会退回旧的账户管理工具；插件版本与 Python 包版本独立。

在 Claude Code 运行 `/mcp` 确认服务器状态，再用 `list_available_accounts` 和 `list_emails_metadata` 验证读取。需要发送时再配置 SMTP、`send` 权限和[收件人允许列表](/zh/security/#recipient-allowlist)。
