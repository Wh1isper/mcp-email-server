---
title: "本地邮箱 MCP 安全：凭据存储、回环界面与收件人允许列表"
description: "了解 macOS Keychain、Linux 0600 SQLite 和 Windows NTFS 受保护 DACL 如何保护凭据，以及本地界面、邮件权限和允许列表的边界。"
heading: "邮箱接入安全指南"
headingId: _1
---

此服务能读取私密邮件，也能在获得授权后写入邮箱、发送邮件或访问本地附件。先决定客户端可以接触哪些账户和操作，再逐项开放权限。只连接你信任的 MCP 客户端：即使服务在本地运行，客户端仍可收到邮件内容。

[V2 架构实录](/zh/blog/local-email-mcp-architecture-and-imap-quirks/)解释了为什么账户管理与 MCP stdio 分开，以及这条边界如何约束发信、草稿和邮箱写操作。

## 安全控制一览 {#\_2}

| 控制       | 默认行为与保护措施                                                                                                                    |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| 凭据与账户 | MCP 不暴露凭据或账户管理；V2 已移除 `add_email_account`。仅在本地界面或交互式终端输入凭据。                                           |
| 托管存储   | macOS 使用系统 Keychain；Linux 使用检查归属、权限为 `0600` 的 SQLite；Windows 使用本地固定 NTFS 上有句柄校验和受保护 DACL 的 SQLite。 |
| 邮件权限   | 可以设置账户只读；发件人允许列表过滤来信，收件人允许列表约束邮件发送和相关写入。                                                      |
| 管理界面   | 只绑定 `127.0.0.1`；单次引导链接换取会话，写操作同时校验 Host、Origin、会话及 CSRF。                                                  |
| 删除与移动 | 精确删除需要 `UIDPLUS` 与 `UID EXPUNGE`；移动优先用原生 `MOVE`，否则使用同样限定 UID 的路径。                                         |
| 附件       | 下载默认关闭，写入前验证目标与路径；将附件传到 MCP 是另一项独立配置。                                                                 |

## 本地管理界面 {#local-management-ui-security}

`mcp-email-server ui` 只监听 IPv4 `127.0.0.1`，默认使用动态端口。没有远程、共享、调试或 CORS 模式。启动时的一次性引导值放在 URL 片段中，不随普通 HTTP 请求发送；前端读取后移除片段，再通过请求头提交。引导值五分钟过期、限制尝试次数，只能兑换一次。手动获取链接时仅在交互式终端显示，不应转发或记入日志。

成功兑换后建立仅当前进程有效的随机会话，使用限制在该进程路径的 `HttpOnly`、`SameSite=Strict` cookie。写操作同时要求与启动地址完全一致的 Host 和 Origin、合法的同源 Fetch Metadata（若存在）、JSON 请求、会话 cookie 和独立 CSRF 请求头。前端只在内存中保留 CSRF 值。退出、停止或重启进程会使原会话失效。界面不提供读邮件或任意文件的 HTTP 路由；连接诊断用 `account test`。

界面只会在当前源（含端口）的 `localStorage` 中用 `mcp-email-server:ui-language` 保存手动选择的语言代码（`en`、`zh-Hans`、`zh-Hant`、`ja`、`ko`、`de`、`fr`、`es` 或 `pt-BR`）。切换语言不会调用 API，切回「自动（浏览器）」会清除此项。账号配置、凭据、引导值、会话和 CSRF 值都不会写入 `localStorage` 或 `sessionStorage`。

## 托管模式的凭据存储 {#managed-credential-storage}

- **macOS：** 通过 Python `keyring` 使用系统 Keychain。SQLite 目录存放账户与策略配置，托管邮箱密码不写入该目录。
- **Linux：** `SecretStore` 将凭据存入检查所有者且权限为 `0600` 的私有 SQLite 文件。不依赖桌面 Keyring 服务。
- **Windows：** `SecretStore` 使用本地固定 NTFS 上的 SQLite 文件；用句柄检查对象身份和重解析点，并使用受保护的 DACL。不能把目录放在卷根、UNC 或映射网络路径、设备命名空间、备用数据流或非 NTFS 卷上。

Linux 和 Windows 的目录备份包含真实凭据，应按密钥材料保存；文件权限不等于静态加密。托管模式没有写回旧 TOML 的回退路径。只在自己的本地浏览器或交互式终端录入和轮换密码，不要通过聊天、MCP、命令行参数或共享配置传递。

### 旧配置与迁移 {#\_3}

托管目录升级到 v11 会保留已发送副本设置，事务提交前会检查账户、端点和凭据绑定之间的引用。应用副本会保留密送收件人，选择共享目录时请留意谁能读取。

旧模式可以从 TOML、环境变量或系统 Keyring 读取凭据。旧模式 `auto` 在没有可用 Keyring 时可回退到 TOML；这不适用于托管模式。导入先给出不含凭据的预览，并要求用户明确确认，不修改原 TOML 或原 Keyring 条目。失败时保留原运行模式。了解[迁移步骤](/zh/getting-started/#upgrading-to-local-email-app-v2)和[高级配置（英文）](https://mcp-email-server.wh1isper.top/configuration/)。

## 收件人允许列表 {#recipient-allowlist}

在 **设置 → 访问与安全** 添加明确的邮箱地址，或在确有需要时用 `*@example.com` 限制为一个域。每个 To、Cc、Bcc 地址都要匹配。`allowed_recipients` 为空时，`send_email`、`forward_email` 和 `save_to_mailbox` 被阻止；不要将空列表理解为不限收件人。配置 `*` 则是明确开放所有合法收件人，尽量使用更窄的规则。发送同时需要 SMTP 和账户的 `send` 权限。

### 写操作权限与只读账户 {#mutation-grants-and-read-only-accounts}

`allowed_mutations` 控制 `draft`、`append`、`organize`、`delete` 和 `send`。为账户显式设为 `[]` 即只读；省略账户级设置则继承策略。读取正文时保留 `mark_as_read=false`，避免尝试标已读。允许 `draft` 时，即使收件人允许列表为空，也可用 `save_draft` 保存不带收件人的草稿；保存草稿不通过 SMTP，也不发送。

使用 `save_draft` 创建草稿需要 `draft`。使用 `update_draft` 修改草稿还需要 `delete`，用于清理被替换的版本。使用 `send_draft` 发送草稿需要 `send` 和 `delete`。修改和发送均会校验当前草稿，并重新检查发件人和收件人策略。只有具备足够 IMAP 证据的有效草稿才会返回 `revision`；它绑定账户、文件夹、UIDVALIDITY、UID 及邮件原始版本，本身不授予权限。SMTP 部分成功或结果不明时保留草稿，重试前先核对。

转发需要 `send`。SMTP 接受转发后，给原邮件加上标准 IMAP 关键字 `$Forwarded` 还需要 `organize`；缺少该权限时会跳过标记，不影响投递结果。该标记不依赖 `set_email_tags` 使用的 `imap_keywords` 映射。共享邮箱里的其他用户可能看到邮件已被转发。

### 四种权限组合：只读、创建草稿、修改草稿与白名单发信 {#permission-recipes}

| 模式                         | SMTP | 账户权限与行为                                                                                                                |
| ---------------------------- | ---- | ----------------------------------------------------------------------------------------------------------------------------- |
| 严格只读                     | 关闭 | 显式设置 `allowed_mutations = []`。只关闭 SMTP 不会禁用 IMAP 写入；省略该设置会继承策略。                                     |
| 只能创建草稿                 | 关闭 | 设置 `allowed_mutations = ["draft"]`。`save_draft` 可传 `to=[]` 且不传 Cc、Bcc，即使允许列表为空也能保存；不能通过 MCP 修改。 |
| 可校验版本并修改草稿，不发信 | 关闭 | 设置 `allowed_mutations = ["draft", "delete"]`。`update_draft` 校验版本后才保存替换稿；`delete` 权限也允许删除其他邮件。      |
| 白名单发信                   | 开启 | 授予 `send`，在 **设置 → 访问与安全** 配置 `allowed_recipients`。使用 `send_draft` 还需 `delete` 以及草稿当前的 UID 和版本。  |

草稿工具使用指定的 `drafts_mailbox`，或唯一带 `\Drafts` 标记的文件夹。传入的 To、Cc、Bcc 地址都必须匹配允许列表。使用虚构邮箱按[关闭 SMTP 的草稿验证流程（英文）](/guides/#verify-draft-edits-with-smtp-off)操作：先用 `save_draft` 保存，再用 `get_emails_content` 读取草稿版本；用同一版本调用 `update_draft`，再给替换稿传旧版本以验证冲突。无 `send` 权限时，`send_email` 先报权限错误；有 `send` 权限但未配置 SMTP 时，则报 SMTP 未配置。两种情况都不会连接邮件服务商。工具返回的邮件内容仍可能进入连接模型的上下文。

## 发件人允许列表 {#sender-allowlist}

`allowed_senders` 是来信过滤，不是 SMTP 发件身份授权。设置后，相关邮件读取和操作按解析后的发件地址匹配，不能把它当成邮件真实性验证。使用精确邮件工具撰写、转发或发送时，发件别名另受 `allowed_from_addresses` 约束，修改邮件头不能绕过此限制。详见[配置参考（英文）](https://mcp-email-server.wh1isper.top/configuration/)。

## 删除、附件及大结果 {#\_4}

精确邮件工具按选中的 UID 删除或移动，不用针对整个邮箱的 `EXPUNGE`。服务器不支持 `UIDPLUS` 所需的安全删除操作时，客户端应停止并由用户决定如何处理。有关具体的工具和返回值，见[工具参考（英文）](https://mcp-email-server.wh1isper.top/tools/)。

只给确需下载的账户授予对应权限，并使用安全的本地目录。路径检查拒绝不安全的链接和目标；写入使用私有临时文件和经过身份校验的替换，POSIX 与 Windows 分别依靠相应的文件系统保护。嵌入 MCP 响应的附件另需授权。大型邮件结果可能写入本地私有临时文件，返回准确路径、字节数和摘要，不提供公开 URL 或任意文件访问。正常退出会清理临时文件；强制结束可能留下包含私密邮件的文件，应保持目录私密。

### 附加此服务器上的文件 {#local-attachment-sources}

新建托管目录默认禁止附加服务器上的文件。如有需要，在 **设置 → 访问与安全 → 附加此服务器上的文件** 中选择 **仅允许指定目录**，并添加专用目录。

从旧版升级的托管目录、未显式配置此策略的旧模式，保留不限制目录的路径范围。账户只能缩小全局范围。只有一个有效目录时，相对路径从该目录开始；有多个时，必须提供绝对路径。不限制目录时，相对路径以服务器进程的工作目录为准。

服务器先验证权限和收件人，再访问文件。仅允许无额外硬链接的普通文件，不跟随符号链接或接合点。Windows 仅支持本地固定 NTFS 卷。已存在的 MIME 附件和转发附件不受影响。

[附加此服务器上的文件](/configuration/#local-attachment-sources)

## 日志与高级协议权限 {#\_5}

服务商日志按受控信息记录并处理敏感内容；不要把诊断日志当成共享邮件内容或凭据的渠道。排查时只提交必要的非敏感错误信息，尤其不要粘贴提供商登录信息或完整认证报文。

`email_command` 是按账户明确启用的高级通道，默认关闭，普通写权限不会自动开启它。IMAP 要求相应权限并与来信过滤及附件策略兼容；SMTP 要求 `send` 和显式的 `*` 收件人授权。它可发送获准的底层协议命令，其中可能包含删文件夹或批量清除等操作，不享有精确邮件工具的范围限制。此通道直接转发 SMTP 命令和邮件数据，不执行精确邮件工具的 `allowed_from_addresses` 检查；邮件服务商仍可拒绝未授权的发件身份。优先使用精确工具，若命令超时且结果不明，不要自动重试。

## TLS 证书验证 {#tls-certificate-verification}

公网 IMAP/SMTP 应开启 **验证服务器证书**（`verify_ssl = true`），并使用隐式 TLS 或 STARTTLS。只有在确认自己控制的回环 Bridge 无法正常验证自签名证书时，才可针对该端点关闭证书验证，仍保持加密。参见 [Proton Mail Bridge](/zh/providers/proton-mail-bridge/)。不要把这一例外用于公开网络。

如果另行使用 HTTP MCP，而不是本地 stdio，先阅读[传输安全（英文）](https://mcp-email-server.wh1isper.top/transports/)。默认 Host 和 Origin 校验不替代网络访问控制和认证。
