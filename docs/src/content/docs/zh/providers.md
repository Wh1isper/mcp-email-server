---
title: "邮箱 MCP 服务商配置：Gmail、iCloud、QQ、163 和企业邮箱"
description: "查找 Gmail、iCloud、Fastmail、Yahoo、Zoho、Proton Mail Bridge、QQ、网易及企业邮箱的 IMAP 和 SMTP 参数。"
heading: "邮箱服务商总览"
headingId: _1
---

运行 `uvx mcp-email-server@latest ui`，在 **账号 → 添加账号** 选择预设，或填写自定义主机。公司域名通常需要手动选中服务商以保留正确设置。凭据填在 **Password or app password**，可能是应用专用密码或客户端授权码，而不是网页登录密码。**TLS** 表示一开始就加密，**STARTTLS** 表示先建立连接再升级。公网邮件服务器应保持证书校验开启。

**已发送副本.** 下列服务器的收发登录名相同时，**默认** 不额外保存 IMAP 副本；指定文件夹后默认保存。选择 **始终保存** 可保留密送（Bcc）收件人，服务商副本可能不含这些信息。选择 **关闭** 则即使指定文件夹也不追加。

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

服务商设置可能不同。`account test work outgoing` 不发送 `DATA`，无法验证归档。

## Gmail {#gmail}

在 Google 账户启用两步验证并[生成应用专用密码](https://support.google.com/accounts/answer/185833)。登录名为完整 Gmail 或 Workspace 地址。IMAP 用 `imap.gmail.com:993`（TLS）；SMTP 用 `smtp.gmail.com:465`（TLS）或 `587`（STARTTLS）。有自定义域名时明确选择 Gmail 预设。如果组织禁用 IMAP 或只允许 OAuth，请使用管理员认可的 Gmail API 方案。参见 [Gmail 专题](/zh/providers/gmail-imap/)。

## iCloud {#icloud}

使用 [Apple App 专用密码](https://support.apple.com/zh-cn/102654)。IMAP 用 `imap.mail.me.com:993`（TLS），登录名通常是 `@` 前的部分，不行时再试完整地址；SMTP 用 `smtp.mail.me.com:587`（STARTTLS），登录名为完整地址。通过 IMAP/SMTP 直接连接 iCloud 邮件，不依赖 macOS 上的 `Mail.app` 或 AppleScript，在 Windows 和 Linux 上也可用。可对每个账户限制写操作并配置收件人允许列表。

收发用户名与命令行设置详见 [iCloud 邮件接入指南](/zh/providers/icloud-mail/)。

## Yahoo {#yahoo}

在 Yahoo 账户安全页面生成应用密码。使用完整 Yahoo 地址，IMAP 为 `imap.mail.yahoo.com:993`（TLS），SMTP 为 `smtp.mail.yahoo.com:465`（TLS）。可与 Gmail 或 iCloud 一起添加到同一个本地目录，调用工具时按昵称选择账户。

## Fastmail {#fastmail}

在 Fastmail 中生成具备邮件权限的应用密码，使用真实的 Fastmail 登录地址而非发件别名。IMAP 为 `imap.fastmail.com:993`（TLS），SMTP 为 `smtp.fastmail.com:465`（TLS）或 `587`（STARTTLS）。单一服务商的 Fastmail MCP server 适合专用流程；需要与其他邮箱共用本地配置和收件人策略时，可用本项目统一接入。

套餐、应用密码及发件别名设置详见 [Fastmail 接入指南](/zh/providers/fastmail/)。

## Zoho {#zoho}

套餐和组织策略必须允许 IMAP。常见个人主机为 `imap.zoho.com`、`smtp.zoho.com`；部分组织使用 `imappro.zoho.com`、`smtppro.zoho.com`。在 Zoho 账户中确认实际数据中心的主机，使用完整地址。IMAP 通常是 `993`（TLS），SMTP 是 `465`（TLS）或 `587`（STARTTLS）。启用双重验证时，按 Zoho 指引生成应用专用密码。

## Proton Mail Bridge {#proton-mail-bridge}

Bridge 需要支持该功能的 Proton 套餐。在同一网络环境运行 Bridge 与 MCP 进程，用 **Mailbox details** 显示的用户名、专用密码、端口和连接方式。常见端口为回环地址 `127.0.0.1` 上的 IMAP `1143` 和 SMTP `1025`。详见 [Bridge 配置与排查](/zh/providers/proton-mail-bridge/)。

## Outlook.com 与 Microsoft 365 {#outlook-microsoft-365}

要求 OAuth2 的 Outlook / Microsoft 365 IMAP 无法用本项目的口令方式直接连接。选择管理员认可的 OAuth 客户端或其它受批准的接口；不要反复尝试网页登录密码。

## QQ 邮箱 {#qq-mail}

在 QQ 邮箱网页端开启 IMAP/SMTP，取得客户端授权码。个人邮箱用完整地址，IMAP 为 `imap.qq.com:993`，SMTP 为 `smtp.qq.com:465`，均为 TLS。腾讯企业邮箱使用独立的配置。参见 [QQ 邮箱与网易邮箱专题](/zh/providers/qq-netease-mail/)。

## 网易 163、126 与 Yeah 邮箱 {#netease}

在网页端启用 IMAP/SMTP 并生成授权密码。使用完整地址，根据域名选择 `imap.163.com` / `smtp.163.com`、`imap.126.com` / `smtp.126.com` 或 `imap.yeah.net` / `smtp.yeah.net`。IMAP 用 `993`、SMTP 用 `465`，均为 TLS。中文主题查不到时查看[本地邮件头搜索](/zh/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search)。

## 阿里邮箱 {#aliyun-mail}

中国大陆的常用服务器为 `imap.qiye.aliyun.com:993` 和 `smtp.qiye.aliyun.com:465`（均为 TLS）。用完整企业地址，并按管理员要求开启客户端访问和设置客户端凭据。其他区域或企业配置以管理员给出的主机为准。

[阿里邮箱原生 MCP 服务](https://help.aliyun.com/zh/document_detail/2925708.html)由阿里云提供，用来授权智能体调用阿里邮箱的工具。本项目则在本机通过 IMAP/SMTP 接入，可把阿里邮箱与 Gmail、QQ、网易 163 放在同一个账户目录里。
**邮件头搜索。** 在 [#355](https://github.com/Wh1isper/mcp-email-server/issues/355) 中，`imap.qiye.aliyun.com` 对带邮件头条件的 IMAP `SEARCH` 返回了 `BAD`。该主机与[阿里云文档列出的旧地址](https://help.aliyun.com/en/document_detail/36576.html) `imap.mxhichina.com` 默认使用 `local` 筛选主题、发件人和收件人；其他主机默认使用 `server`。可将 `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` 或旧版账户字段 `imap_search_mode` 显式设为 `server` 或 `local`，覆盖默认值。

## 腾讯企业邮箱 {#tencent-exmail}

企业邮箱使用 `imap.exmail.qq.com:993` 和 `smtp.exmail.qq.com:465`（均为 TLS）。选 **Tencent Exmail** 预设，输入完整企业邮箱地址和管理员允许的客户端凭据；不要套用个人 QQ 邮箱主机。

## 自定义 IMAP 与 SMTP {#custom-imap-smtp}

`mcp-email-server` 是访问现有自建邮箱的邮件客户端。使用 Dovecot（搭配 SMTP 提交服务）、Mailcow 或 Stalwart 时，按管理员提供的 IMAP 和 SMTP 客户端地址、端口及认证方式连接。它不创建邮箱、不配置邮件域名，也不负责邮件服务器管理。

Namecheap Private Email（`mail.privateemail.com`）、Purelymail、Migadu、Hostinger 或 Titan 邮箱，以及自建邮箱，都可以按服务商或管理员提供的参数手动添加。必须允许口令式 IMAP；SMTP 仅在需要发信时配置。核对主机、端口、用户名、TLS 方式和应用密码，不要仅凭域名猜测。保存后用 `uvx mcp-email-server@latest account test work incoming` 验证收信，按需再测 `outgoing`。

使用 [Free Custom Domain Email](https://freecustomdomain.email/#setup) 时，选择
自定义 IMAP/SMTP。在 Freemail 的 **Mail apps** 中生成应用密码，并复制页面显示的
服务器名。默认服务器为 `mail.freecustomdomain.email`。IMAP 使用 993 端口和 TLS，
以完整邮箱地址和应用密码登录。如需发信，SMTP 使用相同的认证信息，可选择
465 端口的 TLS 或 587 端口的 STARTTLS。
