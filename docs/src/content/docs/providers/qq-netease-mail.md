---
title: "Set Up QQ Mail and NetEase 163, 126, or Yeah Mail via MCP"
description: "Use client authorization codes to connect QQ and NetEase mailboxes. Diagnose Chinese search issues, IMAP client identification, and local header search."
heading: "Connect QQ Mail and NetEase Mail"
headingId: connect-qq-mail-and-netease-mail
---

Connect existing QQ Mail and NetEase 163, 126, or Yeah accounts through their IMAP presets. Enter the provider authorization code only in the local UI or interactive terminal, never in chat or MCP. In `auto` encoding mode, QQ uses quoted UTF-8 for non-ASCII searches. For NetEase, IMAP `ID` is sent when advertised (RFC 2971); if server search misses a known header, enable local header search explicitly. Enterprise mail uses separate settings; use the full login address and keep TLS certificate verification on.

| Mailbox                                                   | UI preset      | IMAP, port 993 TLS     | SMTP, port 465 TLS     |
| --------------------------------------------------------- | -------------- | ---------------------- | ---------------------- |
| Personal `qq.com`                                         | QQ Mail        | `imap.qq.com`          | `smtp.qq.com`          |
| Personal `163.com`                                        | NetEase        | `imap.163.com`         | `smtp.163.com`         |
| Personal `126.com`                                        | NetEase        | `imap.126.com`         | `smtp.126.com`         |
| Personal `yeah.net`                                       | NetEase        | `imap.yeah.net`        | `smtp.yeah.net`        |
| [Tencent Exmail](/providers/#tencent-exmail)              | Tencent Exmail | `imap.exmail.qq.com`   | `smtp.exmail.qq.com`   |
| [Alibaba Mail](/providers/#aliyun-mail) in mainland China | Alibaba Mail   | `imap.qiye.aliyun.com` | `smtp.qiye.aliyun.com` |

## 1. Generate a client authorization code {#1-generate-a-client-authorization-code}

- **QQ Mail:** In webmail, open **Settings → Accounts**, find **POP3/IMAP/SMTP** or third-party client access, and enable IMAP and SMTP. Complete the verification prompt to generate a client authorization code (授权码). See [QQ Mail Help](https://service.mail.qq.com/).
- **NetEase:** Open webmail settings, find **POP3/SMTP/IMAP**, and enable IMAP/SMTP. Follow the [NetEase guide](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b) to generate a client authorization code (授权密码).

## 2. Add and test the account {#2-add-and-test-the-account}

Run `uvx mcp-email-server@latest ui` in your own terminal. Under **Accounts → Add account**, choose the preset and verify the hosts in the table. Use the generated code in the password fields instead of the webmail login password. Enable **Outgoing mail (SMTP)** only if you need sending, then save. Check incoming access and, if configured, outgoing access with your account nickname:

```bash
uvx mcp-email-server@latest account test inbox incoming
uvx mcp-email-server@latest account test inbox outgoing
```

For the wire formats behind these workarounds and the related MIME decoding fixes, see the [V2 engineering article](/blog/local-email-mcp-architecture-and-imap-quirks/).

## Duplicate or missing Sent copies {#sent-copy}

For matching IMAP and SMTP logins, **Default (Off)** skips the extra copy on
`smtp.qq.com`, `smtp.163.com`, `smtp.126.com`, `smtp.yeah.net`, and NetEase
Enterprise `smtp.qiye.163.com`. Check your webmail settings: automatic archiving
can vary by account. If an older account saves twice, clear any custom folder,
select **Default** in **Outgoing mail (SMTP)**, and save. If the provider does
not archive mail, or you need Bcc recipients, choose **Always save**. A custom
folder enables saving by default. **Off** skips the app copy regardless of folder.
The outgoing test uses `MAIL FROM` and `RSET`, not `DATA`, so it cannot verify
archiving. See [Sent settings](/configuration/#saving-sent-email).

## QQ Mail: searching Chinese subjects {#qq-mail-searching-chinese-subjects}

In the default `auto` encoding mode, searches against `imap.qq.com` send non-ASCII values as quoted UTF-8, for example `UID SEARCH CHARSET UTF-8 SUBJECT "会议"`. Other hosts use synchronizing UTF-8 literals by default. QQ Mail can misparse the literal form and return incorrect matches. This encoding choice is separate from the local header search mode below.

## NetEase: IMAP identification and local header search {#netease-imap-identification-and-local-header-search}

After login, `mcp-email-server` sends one compact [RFC 2971](https://www.rfc-editor.org/rfc/rfc2971.html) IMAP `ID` when the server advertises it. The compact list avoids a syntax rejection on strict NetEase servers and helps the session proceed where missing client identification can lead to `Unsafe Login` at mailbox selection. If login or mailbox selection still fails, confirm that IMAP is enabled and the authorization code is current.

If server-side `SEARCH` misses a known Chinese subject or sender, set `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local` in the **server process** environment and restart the MCP client so the server inherits it. The default is `server`; NetEase hosts do not automatically switch to `local`. Local mode matches decoded `Subject`, `From`, and `To` headers from a qualified metadata cache or a bounded IMAP header read. `To` does not include `Cc`. It does not index message bodies: run body and other server-only filters in a separate request from the local header filters. Incomplete or over-limit reads can return `query_too_broad` instead of an empty result. See [search troubleshooting](/troubleshooting/#metadata-index-warnings-or-query_too_broad) for bounds and cache behavior.

## Drafts saved through IMAP {#imap-draft-recovery}

Some draft writes change the stored bytes: the reported NetEase case appends
line endings to multipart mail, and QQ Mail can add or rename its own message
tracking headers. When the stored draft is verified, `save_draft` and
`update_draft` return its observed revision. If an update returns
`candidate_email_id`, the original is kept. Read the candidate from the exact
mailbox in the response and compare its Message-ID and content before editing
it. Do not repeat an acknowledged write. See the [draft tool reference](/tools/#update_draft).
