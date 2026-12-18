---
title: "本地邮箱 MCP 服务器：连接 Claude、Codex、Cursor 和 OpenClaw"
description: "把多个现有邮箱接入 Claude、Codex、Cursor 或 OpenClaw，在本机通过 IMAP 搜索和整理邮件、保存草稿，并用 SMTP 向允许的收件人发信。"
---

# 本地邮箱 MCP 服务器

在 Windows、macOS 或 Linux 上，把现有邮箱接入 Claude Desktop、Claude Code、Codex、Cursor 或 OpenClaw。`mcp-email-server` 直接连接邮件服务商或本地 Bridge，通过 IMAP 读取、搜索和整理邮件，通过 SMTP 发送和回复。可以在同一个本地目录中管理多个邮箱，并单独限制每个账户可执行的操作。

![本地账户页面，展示两个虚构邮箱及其收发能力](https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-accounts.png)

## 快速开始

1. 安装 [uv](https://docs.astral.sh/uv/)，在自己的终端运行 `uvx mcp-email-server@latest ui`。在自动打开的本机浏览器中选择 **Accounts → Add account**。从[邮箱服务商总览](providers.md)查找主机、端口和凭据类型。
2. 按客户端指南注册本地 stdio 服务器：[Claude Desktop](clients/claude-desktop.md)、[Claude Code](clients/claude-code.md)、[Codex](clients/codex.md)、[Cursor](getting-started.md#cursor)、[OpenClaw](clients/openclaw.md)或 [Hermes Agent](clients/hermes-agent.md)。服务器进程应与账户设置使用同一个系统用户。
3. 让客户端列出可用账户，然后读取一个账户的近期邮件摘要。需要发信时，再启用 SMTP、授予 `send`，并将目标地址加入收件人允许列表。

查看[完整配置步骤](getting-started.md)，包括无浏览器环境、容器运行和从 0.x 迁移。

## 支持哪些邮箱？

- [Gmail](providers/gmail-imap.md)：用 Google 应用专用密码连接个人或工作账户。受组织策略限制时，使用管理员认可的 OAuth 方案。
- [Proton Mail Bridge](providers/proton-mail-bridge.md)：连接本机 Bridge 提供的 IMAP 和 SMTP，使用 Bridge 生成的密码。
- [QQ 邮箱与网易邮箱](providers/qq-netease-mail.md)：使用客户端授权码，按需处理中文搜索和 NetEase IMAP 客户端识别。
- [iCloud 邮件](providers/icloud-mail.md)：用 Apple App 专用密码接入，分别填写收信和发信用户名。
- [Fastmail](providers/fastmail.md)：核对套餐与应用密码，按需启用已验证的发件别名。
- [其他邮箱](providers.md)：包括 Yahoo、Zoho、阿里邮箱、腾讯企业邮箱及自定义 IMAP/SMTP。要求 OAuth2 的 Outlook / Microsoft 365 IMAP 无法直接接入。

## 邮件和凭据由谁访问？

在本机浏览器或交互式终端输入凭据，不要将密码、应用专用密码、授权码或一次性界面链接发到聊天。MCP 提供邮件操作，不提供账户管理或凭据读取；V2 已移除 `add_email_account`。本地运行不限制客户端看到工具返回的邮件内容，请只连接你信任的客户端。

可将每个邮箱设为只读，或单独允许保存草稿、整理、删除和发送。默认收件人允许列表为空，不能发信。了解[凭据存储、访问控制和本地界面保护](security.md)。
