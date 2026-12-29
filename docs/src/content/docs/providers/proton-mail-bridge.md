---
title: "Set Up Proton Mail Bridge for Local Email MCP"
description: "Connect Proton Mail Bridge to local IMAP and SMTP using its mailbox password. Match the loopback host, ports, and TLS settings and troubleshoot errors."
heading: "Connect Proton Mail Bridge"
headingId: connect-proton-mail-bridge
---

[Proton Mail Bridge](https://proton.me/mail/bridge) exposes an existing Proton account over local IMAP and optional SMTP; `mcp-email-server` does not sign in directly to Proton's web or API service. Use the Bridge-generated login, not your Proton Account password. If the client reports a refused connection, check that Bridge is running and that `127.0.0.1` refers to the same network namespace as the stdio server. A container's loopback is not the host's loopback. Check that your plan includes Bridge.

## 1. Copy the address's Mailbox details into the local UI {#1-copy-the-addresss-mailbox-details-into-the-local-ui}

[Install and sign in to Bridge](https://proton.me/support/protonmail-bridge-install), select your account and address, and open **Mailbox details**. Run `uvx mcp-email-server@latest ui` in your own terminal and select **Proton Bridge** under **Accounts → Add account**.

| In the `mcp-email-server` account editor | Use this value from Bridge                                                                             |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Email address                            | Your Proton address for this account.                                                                  |
| Incoming server host and port            | `127.0.0.1` and the displayed IMAP port, normally `1143`.                                              |
| Outgoing mail (SMTP) host and port       | `127.0.0.1` and the displayed SMTP port, normally `1025`. Enable SMTP only if you need to send.        |
| Login name for each endpoint             | The Bridge username shown for the selected address.                                                    |
| Password for each endpoint               | The Bridge-generated mailbox password, not the password you use to sign in to Proton.                  |
| Security                                 | **STARTTLS** if Bridge shows STARTTLS; **TLS** if Bridge shows SSL, meaning TLS from connection start. |

The preset suggests STARTTLS and Bridge's default ports. Use the actual values in Bridge, especially if you [changed the ports](https://proton.me/support/port-already-occupied-error). Enter credentials only in your local browser or terminal.

## 2. Verify the local TLS connection {#2-verify-the-local-tls-connection}

[Bridge generates a self-signed certificate](https://proton.me/support/bridge-ssl-connection-issue). Keep **Verify the server certificate** on if the Bridge certificate is trusted. If the certificate is not trusted and you have confirmed the affected endpoint is your own Bridge on controlled loopback, the [local bridge exception](/security/#tls-certificate-verification) permits clearing that checkbox for that endpoint only. Leave TLS or STARTTLS enabled. Keep verification enabled for all public mail servers.

## 3. Test incoming and outgoing access {#3-test-incoming-and-outgoing-access}

Save the account, leave Bridge running, and substitute your account nickname for `proton`:

```bash
uvx mcp-email-server@latest account test proton incoming
uvx mcp-email-server@latest account test proton outgoing
```

Skip the outgoing check if you did not configure SMTP. It does not send a message. For actual sending, enable the `send` grant and add the intended recipients under **Settings → Access & safety**.

| Symptom                         | Likely cause                                                                                   | Fix                                                                                                                                            |
| ------------------------------- | ---------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| Connection refused              | Bridge is not listening at that address and port from the MCP process.                         | Start Bridge, verify the ports in **Mailbox details**, and check that both processes share the same loopback.                                  |
| TLS handshake or STARTTLS fails | The client and Bridge use different security modes, or the port belongs to the other protocol. | Match the displayed IMAP/SMTP ports and the Bridge connection mode.                                                                            |
| Certificate verification fails  | Bridge's self-signed certificate is not trusted by the client.                                 | Confirm the endpoint, then trust the expected certificate using your local trust configuration or use the controlled loopback exception above. |
| Authentication fails            | The username or password is from the Proton sign-in screen or a different Bridge address.      | Copy the username and generated password from the correct **Mailbox details** and re-enter them locally.                                       |
