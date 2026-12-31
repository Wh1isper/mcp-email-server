---
title: "QQ 邮箱与网易 163、126 邮箱 MCP 配置：授权码与中文搜索"
description: "用客户端授权码连接 QQ 邮箱或网易邮箱，核对收发服务器，并了解 IMAP 客户端识别、中文主题搜索和本地邮件头搜索的区别。"
heading: "接入 QQ 邮箱和网易邮箱"
headingId: qq
---

用 **QQ Mail** 或 **NetEase** 预设，将已有 QQ 邮箱或网易 163、126、Yeah 邮箱接入 MCP。授权码只在本地界面或交互式终端输入，不要发到聊天或交给 MCP。默认编码模式下，QQ 邮箱的非 ASCII 搜索词以带引号的 UTF-8 发送；连接网易时，若服务端声明支持 `ID`，客户端会按 RFC 2971 发送识别信息。服务端漏掉已知主题或地址时，可显式启用本地邮件头搜索。 企业邮箱使用各自的服务器设置；请填写完整邮箱地址，保持 TLS 证书校验开启。

| 邮箱                                               | IMAP（993，TLS）       | SMTP（465，TLS）       |
| -------------------------------------------------- | ---------------------- | ---------------------- |
| QQ 邮箱                                            | `imap.qq.com`          | `smtp.qq.com`          |
| 网易 163                                           | `imap.163.com`         | `smtp.163.com`         |
| 网易 126                                           | `imap.126.com`         | `smtp.126.com`         |
| 网易 Yeah                                          | `imap.yeah.net`        | `smtp.yeah.net`        |
| [腾讯企业邮箱](/zh/providers/#tencent-exmail)      | `imap.exmail.qq.com`   | `smtp.exmail.qq.com`   |
| [阿里邮箱](/zh/providers/#aliyun-mail)（中国大陆） | `imap.qiye.aliyun.com` | `smtp.qiye.aliyun.com` |

## 获取授权码，验证账户 {#\_1}

- **QQ 邮箱：** 在网页端打开设置，找到 **POP3/IMAP/SMTP** 或第三方客户端服务，启用 IMAP/SMTP 后按提示生成**授权码**。界面变动时可查 [QQ 邮箱帮助](https://service.mail.qq.com/)。
- **网易邮箱：** 在网页端设置找到 **POP3/SMTP/IMAP**，启用后生成客户端**授权密码**。若网页要求手机或身份验证，先在网页端完成。

运行 `uvx mcp-email-server@latest ui`，选预设并核对上表，把授权码或授权密码填到本地密码框，不要使用网页登录密码。保存后用 `uvx mcp-email-server@latest account test inbox incoming` 检查收信；若配置了 SMTP，再测试 `outgoing`，两处 `inbox` 均换成自己的昵称。

关于搜索和客户端识别的指令格式，以及旧邮件的编码修复，见 [V2 架构与国内邮箱 IMAP 踩坑实录](/zh/blog/local-email-mcp-architecture-and-imap-quirks/)。

## 已发送邮件重复或缺失 {#sent-copy}

收发登录名相同时，`smtp.qq.com`、`smtp.163.com`、`smtp.126.com`、`smtp.yeah.net` 和网易企业邮箱 `smtp.qiye.163.com` 的默认设置是 **默认（关闭）**，应用不再额外追加副本。实际归档取决于网页邮箱设置。升级后如果出现两份，请在发件服务器设置里清空自定义目录，选择 **默认** 并保存。若服务商未归档，或需要保留密送（Bcc）收件人，请选 **始终保存**。指定目录会让默认值变为开启；显式选择 **关闭** 则不追加。`account test work outgoing` 只用 `MAIL FROM` 和 `RSET` 检查发信，不发送 `DATA`，无法验证归档。

## QQ 邮箱：中文主题搜索 {#qq_1}

默认的非 ASCII 搜索编码为 `auto`。对 `imap.qq.com`，服务器将中文关键词作为带引号的 UTF-8 发送，例如 `UID SEARCH CHARSET UTF-8 SUBJECT "会议"`。其他主机默认使用同步 UTF-8 字面量。QQ 邮箱可能误解字面量并返回错误结果；这与下面的本地邮件头搜索是两项不同的设置。

## 网易邮箱：IMAP 客户端识别与本地邮件头搜索 {#netease-imap-identification-and-local-header-search}

当服务器声明支持 `ID` 时，项目在登录后发送一条紧凑的 [RFC 2971](https://www.rfc-editor.org/rfc/rfc2971.html) IMAP `ID` 命令。它符合网易对参数格式的要求，有助于避免缺少客户端识别导致的 `Unsafe Login`。如果仍无法选中邮箱，检查 IMAP 是否开启以及授权密码是否有效。

如果服务端搜索漏掉已知的中文主题或发件人，可以给 **MCP 服务进程**设置 `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local`，重启客户端。默认是 `server`，连接网易时不会自动切换。`local` 从符合条件的元数据缓存或有限的 IMAP 读取中，匹配已解码的 `Subject`、`From` 和 `To`；`To` 不含 `Cc`，也不搜索正文。正文等仅服务端支持的过滤条件应分开查询。读取不完整或超过上限时可能返回 `query_too_broad`，并不表示没有匹配邮件。另见[搜索故障排查（英文）](https://mcp-email-server.wh1isper.top/troubleshooting/#metadata-index-warnings-or-query_too_broad)。

## 通过 IMAP 保存和继续编辑草稿 {#imap-draft-recovery}

邮箱服务可能改写已保存的草稿：例如，网易会在部分多段 MIME 草稿末尾追加换行，QQ 邮箱可能插入或重命名追踪头。验证通过时，`save_draft` 和 `update_draft` 返回实际存储内容的 `revision`。若更新只返回 `candidate_email_id`，旧草稿会保留。请到响应中指定的邮箱文件夹读取候选草稿，核对 `message_id` 和内容，再用读取结果的 `revision` 继续编辑。不要重复已确认成功的写入。参见[草稿工具参考（英文）](/tools/#update_draft)。
