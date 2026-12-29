---
title: "为什么本地邮箱 MCP 绝不能让大模型碰授权码：V2 安全架构与国内邮箱 IMAP 踩坑实录"
description: "拆解 mcp-email-server V2 凭据隔离、默认拒发允许列表与 UIDPLUS 设计，以及网易 IMAP ID、QQ 中文搜索与 GB2312 编码兼容的根因修复。"
date_published: "2026-12-18"
heading: "为什么本地邮箱 MCP 绝不能让大模型碰授权码：V2 安全架构与国内邮箱 IMAP 踩坑实录"
headingId: mcp-v2-imap
---

把邮箱接入 Claude Desktop、Claude Code、Codex、Cursor 或 OpenClaw 时，让助手处理邮件，并不意味着要把授权码交给它。凭据一旦进入聊天或 MCP 工具参数，就可能留在模型上下文、会话记录或调用日志里。邮件正文又是另一条风险路径：一封外部邮件就可能冒充指令，诱导助手转发私密内容。`mcp-email-server` V2 把凭据管理和邮件操作分开，并在邮件操作真正执行前检查权限。

## 一、凭据与控制面隔离：从 MCP 移除 `add_email_account` {#mcp-add_email_account}

早期版本曾提供 `add_email_account`。V2 移除了这个工具：账户和凭据由用户在本地管理界面或交互式终端操作，MCP stdio 只提供受限的邮件工作流。服务端在构造邮件客户端时，才读取选定账户及当前收信或发信角色所需的凭据。MCP 调用方能拿到的是账户名称和获准返回的邮件数据，不是授权码。服务在本地运行，接入的客户端仍可能把这些邮件数据发给它使用的模型。

```mermaid
flowchart TD
    subgraph Control["用户操作的管理面"]
        UI["127.0.0.1 回环 UI<br/>引导、会话、CSRF"]
        CLI["交互式终端<br/>account add 或<br/>set-secret"]
    end
    subgraph Data["邮件工作流数据面"]
        Client["MCP 客户端"] --> Stdio["本地 stdio<br/>受限的邮件工具"]
        Stdio --> Service["账户策略与服务商访问"]
    end
    subgraph Store["本地受保护存储"]
        Catalog["SQLite：账户、策略<br/>和可重建的元数据"]
        Secrets["SecretStore<br/>Keychain 或<br/>私有 SQLite"]
    end
    UI --> Catalog
    UI --> Secrets
    CLI --> Catalog
    CLI --> Secrets
    Service --> Catalog
    Service --> Secrets
    Service --> Mail["邮件服务商或<br/>本地 Bridge<br/>IMAP 和可选的 SMTP"]
```

- **凭据只在用户操作界面录入。** `uvx mcp-email-server@latest ui` 绑定 `127.0.0.1`，默认使用动态端口。一次性引导值放在 URL 的 `#bootstrap=` 片段中，浏览器不会把片段随 HTTP 请求发送。前端用 `history.replaceState` 清除片段，再把引导值提交给同源端点兑换会话。会话 cookie 使用 `HttpOnly` 和 `SameSite=Strict`；CSRF 令牌只留在前端内存，写操作还要校验 Host、Origin 和独立的 CSRF 请求头。使用 CLI 时，授权码由用户在交互式终端输入，不放进命令参数。Claude Code 和 Codex 的项目插件也会把凭据设置交回给用户。
- **跨平台托管 SecretStore。** macOS 通过 Python `keyring` 使用系统 Keychain；Linux 使用校验当前 UID、文件权限为 `0600` 的私有 SQLite，不依赖桌面 Keyring；Windows 要求本地固定 NTFS 卷，使用句柄核验文件身份并拒绝重解析点，受保护的 DACL 只允许当前用户、LocalSystem 和内置 Administrators。Linux 和 Windows 的目录备份包含明文凭据，须按密钥材料保管。
- **默认阻断外发。** `allowed_recipients` 默认为空列表，阻止 `send_email`、`forward_email` 和 `save_to_mailbox`。`save_draft` 里提供的任何 To、CC 或 BCC 地址也必须匹配允许列表。有 `draft` 权限时，助手仍可用 `to=[]` 且不传 CC、BCC，通过 IMAP 把不含收件人的草稿存进邮箱的 Drafts 文件夹，无须配置 SMTP。收件人由用户在邮件客户端补填，再由用户发送。若要允许 MCP 发信，需配置 SMTP、授予 `send` 权限，并在 **Settings → Access & safety** 添加允许的准确地址或域名模式（如 `*@company.com`）。
- **删除和移动只针对指定 UID。** 普通 `EXPUNGE` 可能清掉其他客户端早已标记 `\Deleted` 的邮件。专用删除工具要求 [RFC 4315 `UIDPLUS`](https://www.rfc-editor.org/rfc/rfc4315.html)，用 `UID EXPUNGE` 只清除指定 UID。移动优先使用[原生 `UID MOVE`](https://www.rfc-editor.org/rfc/rfc6851.html)；服务端不支持时，才走 `UID COPY`、`UID STORE` 和 `UIDPLUS` 的定向清除路径，不回退到全邮箱 `EXPUNGE`。

## 本地 IMAP/SMTP、服务商 OAuth，还是智能体托管邮箱？ {#compare-email-integration-models}

三种方式的差别在于智能体使用谁的邮箱，以及由哪一层限制权限。下表比较的是接入方式，不是三项服务的实测横评。

| 判断依据         | 本地 IMAP/SMTP MCP（`mcp-email-server`）                                                    | 服务商原生 OAuth/API（以 Gmail MCP、Claude 的 Gmail 连接器为例）                                                                                                                                                                                                                                                              | 智能体托管邮箱（以 AgentMail 为例）                                                                  |
| ---------------- | ------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| 邮箱归属         | 使用个人或组织在原服务商已有的邮箱。                                                        | 使用该 API 所属服务商的现有邮箱。                                                                                                                                                                                                                                                                                             | [为智能体开设地址](https://docs.agentmail.to/inboxes)，可用服务商域名或已验证的自有域名。            |
| 凭据位置         | 托管模式把邮箱凭据留在运行 stdio 的主机上，存入 Keychain 或私有 SQLite。                    | 授权客户端或集成持有委托 OAuth 令牌；可请求的范围由 Google 定义。                                                                                                                                                                                                                                                             | 智能体运行环境或集成持有服务 API 密钥；邮箱由该服务托管。                                            |
| 多服务商         | 同一个本地目录可接入多个支持 IMAP 的服务商；SMTP 按账户配置。                               | Gmail API 仅覆盖 Gmail 和 Workspace 邮箱，其他服务商需要独立连接器。                                                                                                                                                                                                                                                          | 处理投递到托管地址的邮件，不是直连已有的外部 IMAP 邮箱。                                             |
| 读、写草稿和发信 | 按账户授予写权限；修改草稿需 `draft` 和 `delete` 并校验版本；发信需 SMTP 和收件人允许列表。 | 由 [Google OAuth 授权范围](https://developers.google.com/workspace/gmail/api/auth/scopes)、可用工具及客户端审批决定；分别查看 [Gmail MCP](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)和 [Claude 连接器](https://support.claude.com/en/articles/10166901-use-google-workspace-connectors)。 | 可用 [API 密钥权限](https://docs.agentmail.to/permissions)分别限制读信、创建或修改草稿、发信等操作。 |
| 来信触发         | 按需调用 MCP 工具；不提供来信 webhook，也不会自动唤醒智能体。                               | [Gmail API 可以通过 Google Cloud Pub/Sub 发布邮箱变更](https://developers.google.com/workspace/gmail/api/guides/push)，这是独立集成，不代表每个连接器都支持。                                                                                                                                                                 | 可通过 [webhook](https://docs.agentmail.to/webhooks-overview)在收到邮件时通知应用。                  |
| 何时不选         | 账户只能用 OAuth，或需要新地址和内建的来信触发。                                            | 需要一个连接同时访问多个不同服务商的邮箱。                                                                                                                                                                                                                                                                                    | 必须在现有邮箱内操作，并沿用原凭据与文件夹。                                                         |

## 二、国内邮箱的三个协议坑与根因修复 {#\_1}

### 1. 网易 163、126、Yeah：登录成功，选信箱却报 `Unsafe Login` {#1-163126yeah-unsafe-login}

接入网易个人邮箱（`163.com`、`126.com`、`yeah.net`）时，如果服务端没有接受客户端标识，即便 `LOGIN` 成功，`SELECT INBOX` 也可能返回 `NO SELECT Unsafe Login`。服务端声明支持 `ID` 时，项目会在登录后发送一条 [RFC 2971](https://www.rfc-editor.org/rfc/rfc2971.html) `ID` 命令。

问题出在参数的序列化：`aioimaplib` 默认在括号内侧各加一个空格，得到 `( "name" "client" )`。RFC 2971 的语法不允许这两处空格，严格解析的网易服务器会拒绝它。我们直接发送紧凑格式，不先试错再重发：

```text
ID ("name" "mcp-email-server" "version" "1.0.0")
```

如果服务端 `SEARCH` 漏掉已知的中文主题或发件人，可为 MCP 服务进程设置 `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local`，再重启客户端。默认是 `server`，网易预设不会自动切换。`local` 从符合条件的元数据缓存或有上限的 IMAP 邮件头读取中，对解码后的 `Subject`、`From`、`To` 做子串匹配。缓存复用要核对服务端的 `UIDVALIDITY`（UID 所属代次）和 `UIDNEXT`（下一个 UID 的分配水位），避免用过期结果回答查询。它不搜正文；有限读取无法证明覆盖完整时，可能返回 `query_too_broad`。

### 2. QQ 邮箱：中文搜索的同步字面量会被误解 {#2-qq}

搜索 `会议` 这样的非 ASCII 主题时，通常可以用 `UID SEARCH CHARSET UTF-8` 加同步字面量：先发送字节数，等服务器确认后再发送文本。`imap.qq.com` 可能误解这种格式，导致匹配结果不对。

默认 `auto` 模式按主机选择格式：对 `imap.qq.com`，搜索词改用带引号的 UTF-8，发出前转义双引号和反斜杠，并拒绝 CR 和 LF；其他主机默认保留同步字面量：

```text
UID SEARCH CHARSET UTF-8 SUBJECT "会议"
```

这个修复改变的是搜索词在线路上的格式，匹配仍在服务端完成；上节的本地邮件头搜索则改变了匹配的位置。

### 3. 历史中文邮件：MIME 字符集标签和实际字节不一致 {#3-mime}

旧邮件的正文或 [RFC 2047](https://www.rfc-editor.org/rfc/rfc2047.html) 编码词可能标成 `gb2312`，却包含 `镕`、`啰` 等 GBK 字符。标为 `gbk` 的正文也可能掺入四字节 GB18030 字符。Python 的严格解码器遇到超出其字符集的字节就会报错，最后可能只剩替换符。这里不能把所有相关标签一律改成看起来更大的编码：

- **在查找编码器时拓宽 GB2312 标签。** [WHATWG Encoding Standard](https://encoding.spec.whatwg.org/#names-and-labels) 把 `gb2312`、`gb_2312-80` 等标签归入 GBK，而 [GBK 解码使用 GB18030](https://encoding.spec.whatwg.org/#gbk-decoder)。项目在进程内把这些标签映射到 Python 的 `gb18030`，让邮件头的编码词和正文同时受益。
- **GBK 和 Big5 正文先严格解码，再回退。** `gbk` 或 `cp936` 解码失败时改试 `gb18030`，`big5` 解码失败时改试 `big5hkscs`。邮件头里的 `big5` 保持严格：Big5-HKSCS 会把某些本来有效的字节对映射成别的字符，如果全局替换，原有的假名和西里尔字母就可能变样。

## 三、三步接入多个邮箱，先验证只读 {#\_2}

1. **在自己的终端添加账户。** 安装 `uv` 后运行 `uvx mcp-email-server@latest ui`，在 **Accounts → Add account** 中为每个邮箱选预设、起不同昵称，并在本地密码框录入授权码。个人 QQ 与腾讯企业邮箱使用不同预设，企业自定义域名应显式选择对应服务商，详见 [QQ 邮箱与网易邮箱配置](/zh/providers/qq-netease-mail/)。只读试用时，把账户写权限设为空列表，先不配置 SMTP。
2. **在 MCP 客户端注册本地 stdio。** [Claude Desktop](/zh/clients/claude-desktop/) 和 [Cursor](/zh/getting-started/#cursor) 在 MCP 配置中运行 `uvx mcp-email-server@latest stdio`；[Claude Code](/zh/clients/claude-code/) 和 [Codex](/zh/clients/codex/) 可安装项目插件，也可直接配置 stdio；[OpenClaw](/zh/clients/openclaw/) 则在本地 Gateway 注册同一条命令。客户端启动配置不需要邮箱凭据。
3. **验证每个账户，再按需开放写权限。** 先调用 `list_available_accounts` 确认已启用的账户，再为 `list_emails_metadata` 指定 `account_name`，查看近期元数据，不下载正文，也不把未读邮件标为已读。完整配置见[快速开始](/zh/getting-started/)，权限与收件人策略见[安全指南](/zh/security/)。
