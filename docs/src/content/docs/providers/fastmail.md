---
title: "Fastmail MCP Setup: IMAP, App Passwords, and Sending Aliases"
description: "Connect a Fastmail mailbox to a local MCP server. Check plan eligibility, use the primary login for IMAP and SMTP, and authorize verified sending aliases."
heading: "Connect Fastmail over IMAP and SMTP"
headingId: connect-fastmail-over-imap-and-smtp
---

Use a Fastmail app password with **Mail (IMAP/POP/SMTP)** access to connect Fastmail alongside Gmail, iCloud, and other IMAP accounts. A Fastmail JMAP API token is for a JMAP integration, not this IMAP/SMTP login. Sign in with the real account address; to send from a Fastmail-authorized alias, add it to `allowed_from_addresses`. Sender permission does not bypass the recipient allowlist.

## Create a Mail app password on an eligible plan {#create-a-mail-app-password-on-an-eligible-plan}

[Fastmail Basic plans exclude IMAP and SMTP](https://www.fastmail.help/hc/en-us/articles/1500000278342-Server-names-and-ports). If your plan includes them, open **Settings → Privacy & Security** in Fastmail and [create an app password](https://www.fastmail.help/hc/en-us/articles/360058752854-App-passwords) with **Mail (IMAP/POP/SMTP)** access. A [JMAP API token](https://www.fastmail.help/hc/en-us/articles/5254602856719-API-tokens) or your normal Fastmail password is not an IMAP/SMTP credential.

## Set the login address, not an alias {#set-the-login-address-not-an-alias}

Run `uvx mcp-email-server@latest ui` and select **Accounts → Add account → Fastmail**. Select the Fastmail preset explicitly for a custom domain rather than relying on automatic detection. Use your full Fastmail login address for both server usernames, not a sending alias or a Masked Email address. Enter the Mail app password in the local UI. Keep certificate verification enabled.

| Role            | Host                | Port and encryption                             |
| --------------- | ------------------- | ----------------------------------------------- |
| IMAP            | `imap.fastmail.com` | `993` (TLS)                                     |
| SMTP (optional) | `smtp.fastmail.com` | `465` (TLS, preset default) or `587` (STARTTLS) |

If Fastmail has authorized another address as a [sending identity](https://www.fastmail.help/hc/en-us/articles/1500000280401-Identities), keep the login username unchanged. Add the verified address under **Account details → Sender addresses** (`allowed_from_addresses`), then pass it as `from_address` when sending. This is separate from the recipient allowlist and does not grant permission at Fastmail. See [sender address configuration](/configuration/#sender-addresses) and the [Fastmail provider entry](/providers/#fastmail).

## Test the account before granting writes {#test-the-account-before-granting-writes}

If the account nickname is `fastmail`, run:

```bash
uvx mcp-email-server@latest account test fastmail incoming
uvx mcp-email-server@latest account test fastmail outgoing
```

Skip `outgoing` if SMTP is off. It checks connection, authentication, and `MAIL FROM`, not delivery to a recipient. If login fails, verify that your plan includes IMAP, that you entered the real login address, and that the app password includes Mail access.

Start **read-only** with SMTP off and `allowed_mutations = []`. For **draft-only**, leave SMTP off, grant `draft`, and set `drafts_mailbox` if automatic discovery fails. For **allowlisted sending**, add SMTP, grant `send`, and allow your intended recipients explicitly. Follow the [permission recipes](/guides/#imap-only-accounts), then use `account_name="fastmail"` in your client to verify the right inbox.
