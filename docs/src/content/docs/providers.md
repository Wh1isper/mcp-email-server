---
title: "Email MCP Provider Settings: Gmail, iCloud, QQ Mail, and More"
description: "Find IMAP and SMTP settings for Gmail, Apple iCloud Mail, Fastmail, Yahoo, Zoho, Proton Mail Bridge, QQ Mail, NetEase 163, and custom servers."
heading: "Email providers"
headingId: email-providers
---

Get an IMAP credential from your provider, then open `mcp-email-server ui` and
choose **Accounts → Add account**. Pick your provider or type your email address
to match a known domain. For a company address, pick the provider explicitly to
keep its server defaults. Use **Setup guide** for the matching instructions and
enter the credential in **Password or app password**, including an authorization
code or client password where required. Review **Incoming server**, and enable
**Outgoing mail (SMTP)** only if you want to send. Add an allowed recipient under **Settings → Access &
safety** to turn on sending.

In the tables, **TLS** means encryption from connection start (sometimes
labeled SSL/TLS by the provider). **STARTTLS** upgrades an open connection to
TLS. Keep **Verify the server certificate** checked for public mail servers.
For a custom domain, use your provider's published hosts rather than assuming
that `imap.<domain>` and `smtp.<domain>` are correct.

After saving, run `mcp-email-server account test <account> incoming`, replacing
`<account>` with your account nickname. Add an `outgoing` check if you set up SMTP;
that check authenticates without sending a message. Then list recent messages in
your MCP client. See [connection troubleshooting](/troubleshooting/#managed-mode-does-not-start)
if authentication or TLS fails. Enter credentials in the local UI or CLI prompt.

**Sent copies.** **Default** skips the extra IMAP copy on matching logins at the hosts below. A custom folder turns it on. **Always save** keeps Bcc recipients, which a provider copy may omit. **Off** skips the app copy even with a custom folder.

`smtp.163.com`, `smtp.qiye.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qq.com`, `smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, `smtp.gmail.com` + `imap.gmail.com`.

Provider settings vary. `account test work outgoing` sends no `DATA` and cannot verify archiving.

## Gmail {#gmail}

See the [Gmail IMAP and SMTP guide](/providers/gmail-imap/) for setup, OAuth alternatives, and duplicate Sent copies.

**Requirements.** A Google account with 2-Step Verification and access to App
Passwords. For Google Workspace, check the organization's IMAP and authentication
policies. Personal Gmail does not need an IMAP enable switch.

**Get credentials.** In your Google Account, open [App passwords](https://support.google.com/accounts/answer/185833),
name the app `mcp-email-server`, and generate a password. If the option is
unavailable, check with your Workspace admin; an OAuth-only policy cannot use
this password-based setup.

| Service | Host             | Port and security       | Login name                      |
| ------- | ---------------- | ----------------------- | ------------------------------- |
| IMAP    | `imap.gmail.com` | 993 TLS                 | Full Gmail or Workspace address |
| SMTP    | `smtp.gmail.com` | 465 TLS or 587 STARTTLS | Full Gmail or Workspace address |

**Notes & verification.** Select **Gmail** for a Workspace custom domain. [Google's Gmail client settings](https://support.google.com/mail/answer/7126229)
and [SMTP settings](https://support.google.com/a/answer/176600) provide more detail.
Run `mcp-email-server account test <account> incoming`.

## iCloud {#icloud}

An Apple Mail MCP wrapper that drives `Mail.app` through AppleScript needs macOS and the app. To connect iCloud Mail itself from Windows, macOS, or Linux, use an Apple App-Specific Password with `imap.mail.me.com` and `smtp.mail.me.com`. This server connects directly and lets you set per-account mutation grants and a recipient allowlist.

**Requirements.** iCloud Mail and two-factor authentication for your Apple Account.

**Get credentials.** Sign in to your Apple Account, then open **Sign-In and
Security → App-Specific Passwords** and [generate a password](https://support.apple.com/en-us/102654).
Use it for both connections.

| Service | Host               | Port and security | Login name                                                         |
| ------- | ------------------ | ----------------- | ------------------------------------------------------------------ |
| IMAP    | `imap.mail.me.com` | 993 TLS           | Usually the part before `@`; try the full iCloud address if needed |
| SMTP    | `smtp.mail.me.com` | 587 STARTTLS      | Full iCloud Mail address                                           |

**Notes & verification.** The address and the login name are separate fields;
change the IMAP login if your account needs the shorter form. See [Apple's mail
server settings](https://support.apple.com/en-us/102525), then run
`mcp-email-server account test <account> incoming`.

For split IMAP and SMTP usernames and CLI setup, see [Connect iCloud Mail](/providers/icloud-mail/).

## Yahoo {#yahoo}

Connect Yahoo Mail alongside Gmail or iCloud in Claude Desktop, Claude Code, Codex, Cursor, or OpenClaw. Add it as a separate account and identify the mailbox by nickname in tool calls.

**Requirements.** A Yahoo Mail account eligible to create app passwords.

**Get credentials.** Open **Yahoo Account Security → External connections →
Create app password**. Name the app and generate a password. See [Yahoo's app
password instructions](https://help.yahoo.com/kb/SLN15241.html) if creation is
unavailable.

| Service | Host                  | Port and security | Login name         |
| ------- | --------------------- | ----------------- | ------------------ |
| IMAP    | `imap.mail.yahoo.com` | 993 TLS           | Full Yahoo address |
| SMTP    | `smtp.mail.yahoo.com` | 465 TLS           | Full Yahoo address |

**Notes & verification.** Use the app password for both services. Delete the app
password in Yahoo Account Security if you need to revoke it. See [Yahoo's server
settings](https://help.yahoo.com/kb/SLN4075.html) and run
`mcp-email-server account test <account> incoming`.

## Fastmail {#fastmail}

Use `mcp-email-server` when you want Fastmail and other IMAP accounts in one local catalog, with the same mailbox permissions and recipient policy. If you only need Fastmail, use a dedicated Fastmail MCP server instead, or keep one for Fastmail-specific workflows and choose the server explicitly when both are installed.

**Requirements.** A Fastmail plan with IMAP and SMTP access. Basic plans do not
include these protocols.

**Get credentials.** Open Fastmail **Settings → Privacy & Security** and add an
app password with **Mail** access. Use that password for both services.

| Service | Host                | Port and security       | Login name                  |
| ------- | ------------------- | ----------------------- | --------------------------- |
| IMAP    | `imap.fastmail.com` | 993 TLS                 | Full Fastmail login address |
| SMTP    | `smtp.fastmail.com` | 465 TLS or 587 STARTTLS | Full Fastmail login address |

**Notes & verification.** Sign in with the actual Fastmail login address, not a
sending alias. See [Fastmail's server names and ports](https://www.fastmail.help/hc/en-us/articles/1500000278342-Server-names-and-ports).
Run `mcp-email-server account test <account> incoming`.

For plan eligibility and sending aliases, see [Connect Fastmail](/providers/fastmail/).

## Zoho {#zoho}

**Requirements.** A Zoho Mail plan and organization policy that allow IMAP.

**Get credentials.** In Zoho Mail, open your mailbox's **Mail Accounts**
settings and enable IMAP access. If you use two-factor authentication or a
federated sign-in, generate an application password in **Zoho Accounts →
Security → App Passwords**.

| Service | Personal (US data center) | Paid organization with custom domain (US data center) | Port and security       |
| ------- | ------------------------- | ----------------------------------------------------- | ----------------------- |
| IMAP    | `imap.zoho.com`           | `imappro.zoho.com`                                    | 993 TLS                 |
| SMTP    | `smtp.zoho.com`           | `smtppro.zoho.com`                                    | 465 TLS or 587 STARTTLS |

**Notes & verification.** Use your full Zoho address for both logins. Copy the
server names shown for your account; they can differ by region and account type.
See [Zoho's IMAP and SMTP settings](https://www.zoho.com/mail/help/imap-access.html)
and run `mcp-email-server account test <account> incoming`.

## Proton Mail Bridge {#proton-mail-bridge}

See the [Bridge setup and troubleshooting guide](/providers/proton-mail-bridge/) to map **Mailbox details**, match TLS settings, and test both connections.

**Requirements.** A [Proton Mail plan with Bridge](https://proton.me/mail/bridge).
Run Bridge and the MCP process in the same environment: the host's `127.0.0.1`
is not the same as a container's `127.0.0.1`.

**Get credentials.** Install Bridge, sign in, select the address, and open
**Mailbox details**. Copy the Bridge username, password, ports, and connection
mode for the address. The Bridge password is separate from the Proton password.

| Service | Usual host  | Default port | Security and login name                             |
| ------- | ----------- | ------------ | --------------------------------------------------- |
| IMAP    | `127.0.0.1` | 1143         | TLS or STARTTLS as shown by Bridge; Bridge username |
| SMTP    | `127.0.0.1` | 1025         | TLS or STARTTLS as shown by Bridge; Bridge username |

**Notes & verification.** The **Proton Bridge** preset suggests the local
STARTTLS defaults. Enter the Bridge username and verify the ports and security
mode against **Mailbox details**. Bridge uses a
[self-signed certificate](https://proton.me/support/bridge-ssl-connection-issue).
If validation fails, see the [trusted loopback bridge exception](/security/#tls-certificate-verification)
before changing certificate verification. Use the [ports shown in Bridge](https://proton.me/support/port-already-occupied-error),
then run `mcp-email-server account test <account> incoming`.

## Outlook.com and Microsoft 365 {#outlook-microsoft-365}

**Requirements.** Outlook.com, Hotmail, Live, and Exchange Online IMAP use
OAuth2. `mcp-email-server` uses password-based IMAP login and cannot connect to
these mailboxes directly.

**Get credentials.** An app password does not replace OAuth2 for these IMAP
endpoints. If your organization runs a separate password-capable IMAP service,
ask the administrator for that service's settings and use [manual setup](#custom-imap-smtp).

| Mailbox                         | IMAP                            | SMTP                                 | Login name           |
| ------------------------------- | ------------------------------- | ------------------------------------ | -------------------- |
| Outlook.com, Hotmail, Live      | `outlook.office365.com:993` TLS | `smtp-mail.outlook.com:587` STARTTLS | Full mailbox address |
| Microsoft 365 / Exchange Online | `outlook.office365.com:993` TLS | `smtp.office365.com:587` STARTTLS    | Full mailbox address |

**Notes & verification.** Enabling SMTP AUTH on a tenant does not restore
password-based IMAP access. See [Outlook.com settings](https://support.microsoft.com/en-us/outlook/pop-imap-and-smtp-settings-for-outlook-com)
and [Exchange Online authentication](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online).
Run `mcp-email-server account test <account> incoming` only for an administrator-provided
password-capable endpoint.

## QQ Mail {#qq-mail}

See the [QQ Mail and NetEase guide](/providers/qq-netease-mail/) for authorization codes and Chinese-language search behavior.

**Requirements.** A QQ Mail account with third-party IMAP/SMTP access enabled.

**Get credentials.** In QQ webmail, open **Settings → Accounts**, locate
**POP3/IMAP/SMTP** or third-party client access, and enable IMAP/SMTP. Complete the
verification prompt to generate a client authorization code (授权码). Use it in
the password fields. See the [QQ Mail help center](https://service.mail.qq.com/).

| Service | Host          | Port and security | Login name           |
| ------- | ------------- | ----------------- | -------------------- |
| IMAP    | `imap.qq.com` | 993 TLS           | Full QQ Mail address |
| SMTP    | `smtp.qq.com` | 465 TLS           | Full QQ Mail address |

**Notes & verification.** Non-ASCII IMAP searches on `imap.qq.com` automatically
use quoted UTF-8. See [IMAP search troubleshooting](/troubleshooting/#metadata-index-warnings-or-query_too_broad)
if searches fail. Run `mcp-email-server account test <account> incoming`.

## NetEase 163, 126, and Yeah Mail {#netease}

See the [QQ Mail and NetEase guide](/providers/qq-netease-mail/#netease-imap-identification-and-local-header-search) for IMAP identification and local header search.

**Requirements.** A NetEase webmail account with IMAP/SMTP enabled. Enterprise
mail has its own settings.

**Get credentials.** In webmail settings, open **POP3/SMTP/IMAP**, enable
IMAP/SMTP, and generate a [client authorization code](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac2a5feb28b66796d3b).
Use it as the password for both services.

| Domain     | IMAP (993 TLS)  | SMTP (465 TLS)  | Login name           |
| ---------- | --------------- | --------------- | -------------------- |
| `163.com`  | `imap.163.com`  | `smtp.163.com`  | Full NetEase address |
| `126.com`  | `imap.126.com`  | `smtp.126.com`  | Full NetEase address |
| `yeah.net` | `imap.yeah.net` | `smtp.yeah.net` | Full NetEase address |

**Notes & verification.** The server sends a compact IMAP `ID` automatically
when the provider advertises support. If subject, From, or To searches miss
known messages, see [local header search](/troubleshooting/#metadata-index-warnings-or-query_too_broad)
for `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local` and its limits. Run
`mcp-email-server account test <account> incoming`. See [NetEase's server table](https://help.mail.126.com/faqDetail.do?code=d7a5dc8471cd0c0e8b4b8f4f8e49998b374173cfe9171305fa1ce630d7f67ac22b85ac2e7c90cd63).

## Alibaba Mail (Aliyun) {#aliyun-mail}

**Requirements.** An Alibaba Mail mailbox with third-party client access
allowed by the administrator.

**Get credentials.** Sign in to webmail and check the third-party client and
security settings. If the organization requires a separate client security
password, generate one there and use it in place of your webmail password.

| Service | Mainland China host    | Port and security | Login name           |
| ------- | ---------------------- | ----------------- | -------------------- |
| IMAP    | `imap.qiye.aliyun.com` | 993 TLS           | Full mailbox address |
| SMTP    | `smtp.qiye.aliyun.com` | 465 TLS           | Full mailbox address |

**Notes & verification.** Select **Alibaba Mail** for your company domain.
Use [Alibaba's regional host table](https://www.alibabacloud.com/help/zh/alibaba-mail/latest/alibaba-mail-imap-pop-smtp-address-and-port-information)
for mailboxes hosted elsewhere. Run `mcp-email-server account test <account> incoming`.

[Alibaba Mail's own cloud MCP service](https://help.aliyun.com/en/document_detail/2925708.html) authorizes an agent against Alibaba's mailbox tools. This local integration instead uses IMAP/SMTP and lets Alibaba Mail share a catalog with Gmail, QQ Mail, and NetEase 163.
**Header search.** `imap.qiye.aliyun.com` returned `BAD` for IMAP header `SEARCH` in [#355](https://github.com/Wh1isper/mcp-email-server/issues/355). That host and `imap.mxhichina.com`, [Alibaba’s documented legacy address](https://help.aliyun.com/en/document_detail/36576.html), default to `local` for subject, from, and to filters. Other hosts keep `server` by default. Set `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` or the legacy account field `imap_search_mode` explicitly to `server` or `local` to override the default.

## Tencent Exmail {#tencent-exmail}

**Requirements.** The administrator must allow third-party IMAP/SMTP for your
mailbox. Enable that service in the webmail send/receive settings.

**Get credentials.** For accounts with secure login enabled, open the webmail
account binding/security settings and generate a client-specific password
(客户端专用密码). Otherwise use the mailbox credential specified by your administrator.

| Service | Host                 | Port and security | Login name                   |
| ------- | -------------------- | ----------------- | ---------------------------- |
| IMAP    | `imap.exmail.qq.com` | 993 TLS           | Full company mailbox address |
| SMTP    | `smtp.exmail.qq.com` | 465 TLS           | Full company mailbox address |

**Notes & verification.** Select **Tencent Exmail** for your company domain;
the personal **QQ Mail** preset is separate. See [Tencent's enterprise mail client settings](https://main.qcloudimg.com/raw/document/product/pdf/613_46019_cn.pdf#page=25)
and run `mcp-email-server account test <account> incoming`.

## Custom IMAP and SMTP {#custom-imap-smtp}

`mcp-email-server` is a mail client for existing self-hosted inboxes. For Dovecot (with a companion SMTP submission service), Mailcow, or Stalwart, use your administrator's authenticated IMAP and SMTP client endpoints. The MCP server does not provision mailboxes, configure mail domains, or administer the mail server.

You can enter standard IMAP and SMTP settings for [Namecheap Private Email](https://www.namecheap.com/support/knowledgebase/article.aspx/1179/2175/general-private-email-configuration-for-mail-clients-and-mobile-devices/) (`mail.privateemail.com`), [Purelymail](https://purelymail.com/docs/setup/technical), [Migadu](https://www.migadu.com/guides/), [Hostinger or Titan Email](https://www.hostinger.com/support/1583644-does-hostinger-support-pop3-imap-and-smtp/), or a self-hosted mailbox. Use the provider or administrator's published hosts, ports, TLS modes, and mailbox or app credentials. The provider or administrator must allow password-based IMAP access and SMTP submission if you need to send.

**Requirements.** A password-capable IMAP endpoint and, for sending, an SMTP
submission endpoint reachable from the MCP process.

**Get credentials.** Ask the administrator for the mailbox login name and
password or app password for each service. The two services may use different
logins and credentials.

| Service | Host                   | Common combinations     | Login name                   |
| ------- | ---------------------- | ----------------------- | ---------------------------- |
| IMAP    | From the administrator | 993 TLS or 143 STARTTLS | Provider-supplied IMAP login |
| SMTP    | From the administrator | 465 TLS or 587 STARTTLS | Provider-supplied SMTP login |

**Notes & verification.** Match the actual server hostname, port, security mode,
and certificate. For Sent or Drafts issues, inspect the returned names and flags
with `list_mailboxes`; see [mailbox guides](/guides/#save-messages-to-a-custom-sent-folder).
Run `mcp-email-server account test <account> incoming` and, if configured, the
`outgoing` check.

For [Free Custom Domain Email](https://freecustomdomain.email/#setup), choose
**Custom IMAP/SMTP**. Open **Mail apps** in Freemail to create a mail app password
and copy the server hostname shown there. The default is
`mail.freecustomdomain.email`. Use the full mailbox address and the app password
for IMAP on port 993 with TLS. If you set up sending, use the same login for
SMTP on port 465 with TLS or port 587 with STARTTLS.
