---
title: "Proton Mail Bridge 本地邮箱 MCP 配置与 TLS 排障"
description: "使用 Bridge 提供的邮箱专用密码连接本机 IMAP 和 SMTP，核对回环地址、端口和 TLS 模式，排查证书验证及登录错误。"
heading: "通过 Proton Mail Bridge 接入邮箱"
headingId: proton-mail-bridge
---

[Proton Mail（ProtonMail）Bridge](https://proton.me/mail/bridge)在本机回环地址提供 IMAP 和 SMTP。Bridge 和 `mcp-email-server` 必须能访问同一个 `127.0.0.1`，容器里的回环不是宿主机的回环。最简单的方式是两者都直接在同一主机运行。先确认你的 Proton 套餐包含 Bridge。

## 从 Bridge 复制邮箱连接参数 {#bridge}

安装并登录 Bridge，选中正确的地址，打开 **Mailbox details**。执行 `uvx mcp-email-server@latest ui`，在 **Accounts → Add account** 中选择 **Proton Bridge**。按界面实际值填写：

| 账户编辑项         | 应填写的值                                                    |
| ------------------ | ------------------------------------------------------------- |
| 邮箱地址           | 对应的 Proton 地址                                            |
| IMAP 主机和端口    | `127.0.0.1`，通常为 `1143`                                    |
| SMTP 主机和端口    | `127.0.0.1`，通常为 `1025`；仅在需要发送时启用                |
| 两端的登录名和密码 | Bridge 显示的用户名和专用邮箱密码，不是 Proton 登录密码       |
| 加密模式           | Bridge 显示 STARTTLS 时选 **STARTTLS**，显示 SSL 时选 **TLS** |

## 核对证书与连接 {#\_1}

Bridge 可能使用自签名证书。能通过本地信任配置验证时，保留 **Verify the server certificate**。仅当确认目标是你控制的本机 Bridge，且确实无法验证它的证书时，才依照[本地连接例外](/zh/security/#tls-certificate-verification)清除该端点的复选框。仍要使用 TLS 或 STARTTLS；公网服务绝不适用此例外。

```bash
uvx mcp-email-server@latest account test proton incoming
uvx mcp-email-server@latest account test proton outgoing
```

把 `proton` 改成真实账户昵称，未配置 SMTP 就跳过第二行。测试不会发出邮件。实际发送还需 `send` 权限和收件人允许列表。

| 现象                     | 检查方法                                                          |
| ------------------------ | ----------------------------------------------------------------- |
| 连接被拒绝               | 检查 Bridge 是否运行、端口有无变化，以及 MCP 进程是否共享本机回环 |
| TLS 或 STARTTLS 握手失败 | 检查 Bridge 实际设置，并确认没有把 IMAP 与 SMTP 两个端口填反      |
| 证书无法验证             | 确认连接对象，再按上文信任预期证书或使用受控回环例外              |
| 登录失败                 | 从正确地址的 **Mailbox details** 重新复制用户名和专用密码         |
