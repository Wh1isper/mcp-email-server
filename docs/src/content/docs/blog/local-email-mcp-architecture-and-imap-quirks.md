---
title: "Why a Local Email MCP Must Never Touch Credentials: V2 Architecture and Real-World IMAP Quirks"
description: "How mcp-email-server V2 isolates credentials from MCP stdio, enforces default-deny recipient allowlists and UIDPLUS safety, and solves NetEase, QQ Mail, and CJK IMAP quirks."
date_published: "2026-12-18"
heading: "Why a Local Email MCP Must Never Touch Credentials: V2 Architecture and Real-World IMAP Quirks"
headingId: why-a-local-email-mcp-must-never-touch-credentials-v2-architecture-and-real-world-imap-quirks
---

An assistant needs permission to work with your mailbox. It doesn't need your mailbox password. Put an app password in chat or an MCP tool call and it can end up in conversation history or tool logs. The message body poses a different problem: it's untrusted input that can try to talk an assistant into forwarding private mail. These are separate failure modes, and V2 handles them at separate boundaries.

## Separate account management from mail operations {#separate-account-management-from-mail-operations}

We removed `add_email_account` in V2. The local UI and interactive CLI own account setup and credential changes; MCP stdio exposes bounded mail operations. The server resolves only the selected account's credential for the requested role when it constructs the provider client. The MCP caller sees account names and authorized mail results, never the credentials. Local execution doesn't mean mail results stay on the device: a connected client can pass those results to its model.

```mermaid
flowchart TD
    subgraph Control["User-operated control plane"]
        UI["127.0.0.1 UI: bootstrap, session, CSRF"]
        CLI["Interactive CLI: account add or set-secret"]
    end
    subgraph Data["Mail data plane"]
        Client["MCP client"] --> Stdio["Local stdio: bounded mail tools"]
        Stdio --> Service["Account policy and provider access"]
    end
    subgraph Store["Protected local state"]
        Catalog["SQLite: accounts, policy, and rebuildable metadata"]
        Secrets["SecretStore: Keychain or private SQLite"]
    end
    UI --> Catalog
    UI --> Secrets
    CLI --> Catalog
    CLI --> Secrets
    Service --> Catalog
    Service --> Secrets
    Service --> Mail["Provider or local bridge: IMAP and optional SMTP"]
```

- **User-operated credential entry.** The browser UI binds to `127.0.0.1` on an ephemeral port by default. The launch URL carries a single-use `#bootstrap=` fragment, which the browser doesn't attach to HTTP requests. The frontend strips it with `history.replaceState`, then explicitly presents the value once to the same-origin bootstrap endpoint. The server issues a route-scoped `HttpOnly`, `SameSite=Strict` session cookie and a CSRF token the frontend keeps in memory. Writes require the expected Host and Origin, the session, and a separate CSRF header. For terminal setup, `account add` and `account set-secret` take credentials through user-controlled input, not command arguments.
- **Managed credential storage.** On macOS, `SecretStore` uses the system Keychain via Python `keyring`. On Linux, it uses a private SQLite catalog whose owner UID is checked and whose file mode is `0600`. Windows uses a catalog on local fixed NTFS with handle-bound identity checks, reparse-point rejection, and a protected DACL limited to the current user, LocalSystem, and built-in Administrators. Linux and Windows catalog backups contain plaintext secrets; protect them as you would the credentials themselves.
- **Default-deny recipients.** An empty `allowed_recipients` list blocks `send_email`, `forward_email`, and `save_to_mailbox`. Any To, CC, or BCC address supplied to `save_draft` must also match the allowlist. With the `draft` grant, `save_draft` can still take `to=[]` with no CC or BCC and append a recipientless message to the mailbox's Drafts folder via IMAP, without SMTP. The user adds recipients and sends it from their mail client. To let MCP send, configure SMTP, grant `send`, and allow the intended addresses or domain patterns in **Settings → Access & safety**.
- **Scope mailbox mutations to the requested UIDs.** A bare `EXPUNGE` can remove messages another client marked `\Deleted`. The focused delete workflow requires [`UIDPLUS` (RFC 4315)](https://www.rfc-editor.org/rfc/rfc4315.html) and uses `UID EXPUNGE` against the selected UIDs. A move prefers the server's native [`UID MOVE` (RFC 6851)](https://www.rfc-editor.org/rfc/rfc6851.html); if unavailable, it uses `UID COPY`, `UID STORE`, and a scoped `UID EXPUNGE` with `UIDPLUS`. The focused tools never fall back to a mailbox-wide expunge.

## Local IMAP/SMTP, provider OAuth, or a hosted agent inbox? {#compare-email-integration-models}

These options differ in whose mailbox the agent uses and what enforces its permissions. This is a comparison of integration models, not a side-by-side service test.

| Decision          | Local IMAP/SMTP MCP (`mcp-email-server`)                                                                            | Provider-native OAuth/API (e.g. Gmail MCP or Claude's Gmail connector)                                                                                                                                                                                                                                                                                                        | Hosted agent inbox (e.g. AgentMail)                                                                                            |
| ----------------- | ------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Mailbox           | Existing personal or work inbox at its current provider.                                                            | Existing mailbox at the provider that owns the API.                                                                                                                                                                                                                                                                                                                           | [An address provisioned for the agent](https://docs.agentmail.to/inboxes), on the service or a verified custom domain.         |
| Credentials       | In managed mode, the mailbox credential stays on the stdio host in Keychain or private SQLite.                      | The authorized client or integration handles delegated OAuth tokens; Google defines which access scopes can be requested.                                                                                                                                                                                                                                                     | The agent runtime or integration holds a service API key; the service hosts the inbox.                                         |
| Provider coverage | One local catalog can connect several compatible IMAP providers; SMTP is optional per account.                      | Gmail's API covers Gmail/Workspace; unrelated providers need separate connectors.                                                                                                                                                                                                                                                                                             | Operates on mail delivered to the provisioned inbox; not a direct connection to an existing external IMAP inbox.               |
| Read, draft, send | Per-account grants; revision-checked edits need `draft` and `delete`; sending requires SMTP and allowed recipients. | [Google OAuth scopes](https://developers.google.com/workspace/gmail/api/auth/scopes), the exposed tools, and host approvals determine what is allowed. Check [Gmail MCP](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server) and [Claude's connector](https://support.claude.com/en/articles/10166901-use-google-workspace-connectors) separately. | [API-key permissions](https://docs.agentmail.to/permissions) can distinguish reading, creating or editing drafts, and sending. |
| Inbound events    | On-demand MCP calls; no incoming-mail webhook or automatic agent wake-up.                                           | The [Gmail API can publish changes via Google Cloud Pub/Sub](https://developers.google.com/workspace/gmail/api/guides/push); that is a separate integration, not a promise made by a connector.                                                                                                                                                                               | [Webhooks](https://docs.agentmail.to/webhooks-overview) can notify your application when mail arrives.                         |
| Skip it when…     | The account requires OAuth, or you need a new inbox or built-in arrival triggers.                                   | You need one connection for mailboxes across unrelated providers.                                                                                                                                                                                                                                                                                                             | The task is to work in an existing mailbox in place, using its current credentials and folders.                                |

## Three IMAP quirks that show up with Chinese mail {#three-imap-quirks-that-show-up-with-chinese-mail}

### NetEase: login works, but mailbox selection says `Unsafe Login` {#netease-login-works-but-mailbox-selection-says-unsafe-login}

With NetEase personal mail (`163.com`, `126.com`, or `yeah.net`), `LOGIN` can succeed and `SELECT INBOX` can still return `NO SELECT Unsafe Login` if the server hasn't accepted client identification. When the server advertises `ID`, we send one compact [RFC 2971](https://www.rfc-editor.org/rfc/rfc2971.html) command after login. `aioimaplib` normally pads the inside of the parentheses, as in `( "name" "client" )`. RFC 2971's grammar doesn't allow that whitespace, and a strict NetEase server can reject it. We send the compact list on the first attempt:

```text
ID ("name" "mcp-email-server" "version" "1.0.0")
```

If server-side `SEARCH` misses known Chinese subjects or senders, set `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE=local` in the server process environment and restart the client. The default is `server`; selecting a NetEase preset doesn't change it. Local mode matches decoded `Subject`, `From`, and `To` headers from a qualified metadata cache or a bounded IMAP header read. Cache qualification checks the server's `UIDVALIDITY` (the UID epoch) and `UIDNEXT` (the allocation watermark) to guard against stale results. Local mode searches headers, not bodies, and can return `query_too_broad` if a bounded read can't establish complete coverage.

### QQ Mail: UTF-8 search needs a different wire format {#qq-mail-utf-8-search-needs-a-different-wire-format}

Most hosts get non-ASCII `UID SEARCH` terms as synchronizing UTF-8 literals: the client announces the byte count and waits for a continuation before sending the text. `imap.qq.com` can misparse that form and return incorrect matches. The default `auto` encoding mode detects this host and sends a quoted UTF-8 string under the same `CHARSET` command:

```text
UID SEARCH CHARSET UTF-8 SUBJECT "会议"
```

The encoder escapes quotes and backslashes and rejects CR or LF before writing the command. Other hosts still get synchronizing literals in `auto` mode. This workaround changes how a server-side search term is framed; the local-header setting above changes where matching happens.

### Legacy MIME: decode the bytes, not just the label {#legacy-mime-decode-the-bytes-not-just-the-label}

A message labeled `gb2312` may contain GBK characters such as `镕` or `啰`, which Python's strict GB2312 decoder rejects. A message labeled `gbk` may contain four-byte GB18030 characters. Blanket codec replacement would fix some mail and corrupt other mail, so we use two rules:

- **Widen GB2312 labels at lookup.** The [WHATWG Encoding Standard](https://encoding.spec.whatwg.org/#names-and-labels) groups `gb2312` and aliases such as `gb_2312-80` under GBK and [defines the GBK decoder as GB18030](https://encoding.spec.whatwg.org/#gbk-decoder). We resolve those labels to Python's `gb18030` codec process-wide so both [RFC 2047](https://www.rfc-editor.org/rfc/rfc2047.html) encoded headers and MIME bodies benefit.
- **Try the declared codec first for GBK and Big5 bodies.** On a decoding error, `gbk` or `cp936` falls back to `gb18030`, and `big5` falls back to `big5hkscs`. Big5 headers stay strict: Big5-HKSCS maps some of the same byte pairs to different characters, so a global alias would change valid Big5 text such as kana and Cyrillic letters.

## Connect multiple accounts in three steps {#connect-multiple-accounts-in-three-steps}

1. **Add accounts in your own terminal.** With `uv` installed, run `uvx mcp-email-server@latest ui`. Under **Accounts → Add account**, give each mailbox a distinct nickname and enter its app password or authorization code in the local UI. See the [QQ Mail and NetEase guide](/providers/qq-netease-mail/) for the personal and enterprise presets. For a read-only first pass, set the account's mutation permissions to an explicit empty list and leave SMTP off.
2. **Register the local stdio server.** [Claude Desktop](/clients/claude-desktop/) and [Cursor](/getting-started/#cursor) can run `uvx mcp-email-server@latest stdio` from their MCP configuration. [Claude Code](/clients/claude-code/) and [Codex](/clients/codex/) can use the project plugin or register stdio directly. For [OpenClaw](/clients/openclaw/), register the same command with the local Gateway. The client launch entries need no mailbox credentials.
3. **Verify reads before granting writes.** Call `list_available_accounts`, then use a specific `account_name` with `list_emails_metadata` to confirm recent mail without downloading message bodies or marking them read. Repeat for each account. Use the [security guide](/security/) to choose grants and the [workflow guides](/guides/) to enable drafts or sending only where needed.
