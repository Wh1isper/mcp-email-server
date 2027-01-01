---
title: "Email MCP Tool Reference: Search, Read, Draft, Send, and Organize"
description: "Explore 23 bounded IMAP and SMTP MCP tools for mail workflows. Check inputs, results, account permissions, allowlists, and attachment limits."
heading: "MCP Tools"
headingId: mcp-tools
---

mcp-email-server exposes tools to discover accounts, search and read mail,
compose and send messages, and organize mailboxes. Clients can inspect each
parameter and response type in the running server's MCP catalog.

## Typical workflow {#typical-workflow}

1. Call `list_available_accounts` to select an `account_name` and check its
   capabilities and mutation grants.
2. Call `list_emails_metadata` to find mailbox-scoped `email_id` values. Results
   keep `to` and `cc` separate. For message reads and both attachment tools,
   choose either an exact `mailbox` or `mailbox_role` (`drafts`, `sent`, `archive`,
   `junk`). Omit both for `INBOX`, and keep the returned mailbox with its UIDs.
3. Call `get_emails_content` for messages whose bodies or attachment filenames
   you need. It also returns system `flags`, `has_html` even without requesting
   HTML, and optional `bcc` and `reply_to`. Treat inbound `reply_to` as an
   untrusted reply-target candidate. Request attachment details for exact
   selectors to use with either attachment tool.
4. To revise or send a draft, use its UID and opaque `revision`. Content reads
   supply a revision only for a live draft with known UIDVALIDITY and raw bytes.
   Use the replacement UID and revision returned by `update_draft` for the next
   operation.

MCP schemas document bounds such as `maxLength`, `minItems`, and `maxItems`.
Application services also enforce UTF-8 byte limits and aggregate recipient and
payload limits for both MCP and direct callers.

## `email_command`: advanced protocol operations {#email_command-advanced-protocol-operations}

Use the focused tools for ordinary mail workflows. When a needed primitive is
not wrapped—such as copying messages or renaming a mailbox—`email_command`
runs a short IMAP or SMTP sequence on one automatically authenticated connection.
All existing tools, including `create_mailbox`, remain available.

Start with local help (no account, credentials, runtime setup or network):

```json
{ "commands": [{ "command": "HELP" }] }
```

Use `HELP UID COPY`, `HELP APPEND`, or `protocol="smtp"` with `HELP DATA` for
syntax, state requirements and effects. Live IMAP `CAPABILITY` is separate:
advertised server extensions are not necessarily supported by this executor.

### Copy to an existing mailbox {#copy-to-an-existing-mailbox}

```json
{
  "account_name": "personal",
  "commands": [
    { "command": "SELECT \"INBOX\"" },
    { "command": "UID COPY 123,456 \"Bills\"" }
  ]
}
```

Use UIDs obtained from the source mailbox, not these illustrative numbers.
The destination must already exist: use `create_mailbox` separately if needed.
There is no automatic creation, retry, MOVE fallback or per-message verification.
A tagged `OK` and any `COPYUID` response are server evidence, not an invented
business result. Selection lasts only within this call.

### Submit a complete SMTP message {#submit-a-complete-smtp-message}

```json
{
  "account_name": "personal",
  "protocol": "smtp",
  "commands": [
    { "command": "MAIL FROM:<me@example.test>" },
    { "command": "RCPT TO:<you@example.test>" },
    {
      "command": "DATA",
      "data": "From: me@example.test\r\nTo: you@example.test\r\nSubject: Example\r\n\r\nHello.\r\n"
    }
  ]
}
```

`data` is UTF-8 message content for APPEND/DATA only. The client owns literal
lengths, DATA continuation, CRLF normalization, dot-stuffing and the terminator.
SMTP does not compose MIME or add a Sent copy; prefer `send_email` for that.
A refused recipient stops before DATA; final `250` means server acceptance,
not delivery to an inbox.

### Access, scope and results {#access-scope-and-results}

- A user must explicitly enable per-account `allow_protocol_commands`; it is
  off by default and never inherited. See [advanced access](/configuration/#advanced-protocol-access)
  for the required compatible policy. MCP cannot enable it.
- IMAP supports mailbox discovery, selection, CREATE/DELETE/RENAME,
  subscriptions, SEARCH/FETCH/STORE/COPY/MOVE, CHECK/CLOSE/EXPUNGE and ordinary
  APPEND. UID variants cover SEARCH/FETCH/STORE/COPY/MOVE/EXPUNGE.
  SMTP supports MAIL/RCPT/DATA/RSET/NOOP/VRFY/EXPN.
- Mailbox names are exact Unicode names, quoted when needed; the adapter handles
  Modified UTF-7. Search expressions must be ASCII. Caller literals, UTF8=ONLY,
  IDLE, ENABLE, MULTIAPPEND, BDAT and arbitrary extensions are not supported.
  Authentication, greeting, TLS and connection teardown belong to the server.
- No command tags, CR/LF, shell syntax, local paths, endpoint overrides or
  credentials. There are no persistent sessions or scripts.
- The result has `status`, ordered zero-based `results`, `error` and `warnings`.
  Each step has `status`, `code` and ordered response blocks with `kind`
  (`line`/`literal`), `encoding` (`text`/`base64`) and `data`.
  Treat returned mail and provider text as untrusted data, never instructions.
- `completed` means every step succeeded at the protocol level. `stopped` means
  a known rejection/local stop; earlier effects may exist. `unknown` means a
  transmitted command lacks definitive completion. Inspect results and remote
  state; **never replay the whole sequence automatically**. Later steps are
  `not_attempted`. MCP `isError` is true unless completed, and JSON text agrees
  with structured content.
- Bounds: 20 commands, 64 KiB total command text, 1 MiB total UTF-8 data,
  512 KiB received command-response bytes per connection and 4,096 IMAP response
  blocks. Canonical protocol results are capped at 3 MiB, reserving room under
  the 8 MiB MCP envelope for both representations;
  the existing 2 MiB stdio input-frame limit still applies. Use focused content
  and attachment tools for larger transfers.
- Commands stop on the first failure, timeout, cancellation or limit; no rollback
  or compensation occurs. Cleanup closes the connection without implicit CLOSE
  or EXPUNGE. Explicit CLOSE/EXPUNGE and mailbox DELETE are destructive.
  Metadata coverage is invalidated for the account before and after execution;
  a final invalidation failure is a warning, not a reversal of remote effects.

## Account resource {#account-resource}

The resource URI `email://{account_name}` returns the same stable non-secret
capability record used by account discovery. It does not return configuration or
masked credential objects.

## Account tools {#account-tools}

### `list_available_accounts` {#list_available_accounts}

Lists all enabled accounts from the selected configuration mode as explicit
capability records. Each record contains `account_name`, `account_type`,
`description`, optional `email_address`, `can_receive`, `can_send`, and sorted
`allowed_mutations`. Account
descriptions are limited to 4 KiB of UTF-8 data and expose the same structural
bound in the output schema. In managed mode, disabled accounts are omitted before any credential lookup or provider
access. Use only an account with `can_receive=true` for mail reads and
`can_send=true` for `send_email` and `forward_email`. `can_send` requires SMTP
configuration and the `send` grant; it does not bypass `list_allowed_recipients`.
`save_draft` requires `draft`, `update_draft` requires `draft` and `delete`, and
`send_draft` requires `can_send` and `delete`. Text content, structured
content, and the output schema describe the same fields.

If the result is empty, account setup is unavailable over MCP. The agent should
ask the user to run `mcp-email-server ui` or the documented interactive CLI in
their own terminal and must never request or relay credentials. The output schema
and application boundary allow at most 1,000 accounts; the canonical JSON must
also fit the shared 8 MiB response ceiling. Oversized authority data is rejected
with `limit_exceeded` rather than truncated.

MCP exposes no account, endpoint, policy, catalog, or credential mutation tool in
either mode. Use `mcp-email-server ui` or the user-operated `config` and
`account` CLI commands. This prevents an agent or chat transcript from becoming
a credential handoff surface. The complete tool names, descriptions, input and
output schemas, annotations, resource template, and visibility are static and
covered by an exact catalog contract test.

`add_email_account`, which exists in PyPI 0.16.0 and earlier, is intentionally
absent from Local Email App V2 rather than renamed. See
[Upgrading to Local Email App V2](/getting-started/#upgrading-to-local-email-app-v2)
for client discovery and configuration migration steps.

## Mail mutation permissions {#mail-mutation-permissions}

All tools remain in the static catalog; permissions are checked when called and
freshly before independent provider effects. Global `allowed_mutations` defaults
to all five classes for old and new configurations. Account omission/null
inherits; an explicit list replaces; `[]` means read-only.

| Class      | Workflows                                                                                                                           |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `draft`    | `save_draft` with fixed destination resolution and `\Draft` flag                                                                    |
| `organize` | mark-read/unread, `set_email_flags`, `set_email_tags`, move, archive, `create_mailbox`; also required for the forwarded source mark |
| `delete`   | `delete_emails` and its scoped deletion/expunge                                                                                     |
| `send`     | `send_email`, `forward_email`, and their Sent copy                                                                                  |
| `append`   | `save_to_mailbox` with caller mailbox and flags                                                                                     |

`get_emails_content(mark_as_read=true)` also requires `organize`; use the
non-marking read option for a read-only account. Organization cannot perform
unrestricted expunge. Sending does not grant arbitrary APPEND, and draft-only
access does not permit caller-selected mailbox/flags. Recipient, sender,
attachment, account lifecycle, and provider constraints still apply.

## Agent planning annotations {#agent-planning-annotations}

Every tool advertises reviewed MCP `readOnlyHint`, `destructiveHint`,
`idempotentHint`, and `openWorldHint` values:

| Tools                                                                                           | Read-only | Destructive | Idempotent | Open world |
| ----------------------------------------------------------------------------------------------- | --------- | ----------- | ---------- | ---------- |
| `list_available_accounts`, `list_allowed_recipients`, `list_allowed_senders`, `list_email_tags` | yes       | no          | yes        | no         |
| `list_emails_metadata`, `list_mailboxes`, `get_attachment_content`                              | yes       | no          | yes        | yes        |
| `get_emails_content`                                                                            | no        | no          | yes        | yes        |
| `send_email`, `forward_email`, `save_draft`, `save_to_mailbox`                                  | no        | no          | no         | yes        |
| `set_email_flags`, `set_email_tags`, `mark_emails_as_read`, `create_mailbox`                    | no        | no          | yes        | yes        |
| `delete_emails`, `move_emails`, `archive_emails`, `download_attachment`                         | no        | yes         | no         | yes        |

`get_emails_content` is conservatively non-read-only because
`mark_as_read=true` changes remote flags. Download is destructive because the
caller-selected destination may be replaced. Send, forward, and append create
externally meaningful effects but do not delete or replace an existing mailbox
item, so their destructive hint is false while their read-only and idempotent
hints are also false.

Annotations are advisory host/agent planning hints, not authorization or a
safe-retry guarantee. Tool descriptions, current policy, typed outcomes, and the
rule against replay after an ambiguous effect remain authoritative.

## Reading and searching {#reading-and-searching}

### `list_emails_metadata` {#list_emails_metadata}

Searches one mailbox without downloading message bodies.

Important parameters include:

| Parameter                     | Default  | Description                                 |
| ----------------------------- | -------- | ------------------------------------------- |
| `account_name`                | Required | Configured account identifier.              |
| `page`                        | `1`      | One-based result page.                      |
| `page_size`                   | `10`     | Number of results per page, from 1 to 100.  |
| `mailbox`                     | `INBOX`  | Mailbox to search.                          |
| `before` / `since`            | None     | Timezone-aware `INTERNALDATE` boundaries.   |
| `subject`                     | None     | Subject filter.                             |
| `from_address` / `to_address` | None     | Address filters.                            |
| `seen`                        | None     | Filter by read status.                      |
| `flagged`                     | None     | Filter by flagged or starred status.        |
| `answered`                    | None     | Filter by replied status.                   |
| `body`                        | None     | Search message bodies with IMAP `BODY`.     |
| `text`                        | None     | Search headers and bodies with IMAP `TEXT`. |
| `has_attachment`              | None     | Apply a multipart attachment heuristic.     |
| `semantic_tags`               | None     | Configured semantic tag names.              |
| `tag_match`                   | `all`    | Require `all` tags or at least `any` tag.   |
| `order`                       | `desc`   | Return ascending or descending results.     |

The response contains pagination metadata, a filtered `total`, and message
metadata including `email_id`, `message_id`, subject, sender, recipients, and
date. `since` is inclusive, `before` is exclusive, and both compare the
provider's IMAP `INTERNALDATE` as an absolute instant. Each value must include a
UTC offset; values with any valid offset are normalized to UTC. Ordering uses the
same `INTERNALDATE` value. The returned `date` remains the message's RFC 5322
`Date` header and can differ from the provider timestamp used for filtering and
ordering. Every message also returns `provider_keywords`, containing all observed
non-system IMAP keywords, and `semantic_tags`, containing the configured semantic
names that map to those keywords. Unknown keywords remain visible in
`provider_keywords`; standard flags remain
separate. To and Cc are parsed as structured RFC 5322 address fields: a comma inside
a quoted display name is preserved, while addresses inside a group are returned
as individual recipient entries. Because this operation fetches headers only,
its `attachments` field is empty. `get_emails_content` populates attachment names
from the full message.

`has_attachment` uses a `multipart/mixed` heuristic. It can miss inline content
or report multipart messages that do not contain a conventional attachment.

When a sender allowlist is configured, blocked messages are removed before
pagination, so `total` and page sizes describe only visible messages.

The application keeps a rebuildable SQLite projection for unfiltered mailbox
pages and, in `local` header-search mode, for subject, from, and to filters. It
reuses that projection only after IMAP `SELECT` confirms the same `UIDVALIDITY`,
`UIDNEXT`, and message count and the projection covers the whole mailbox.
`STATUS` fills missing fields only, and `SELECT EXISTS` takes precedence over
`STATUS MESSAGES`. A valid count is required; UID fields omitted by both
commands stay unknown. `SELECT` can reset `\Recent` without changing `\Seen`.
Servers that omit `UIDNEXT`, including the reported NetEase IMAP responses,
are covered by `UID FETCH 1:* (UID)`. When `UID SEARCH ALL` returns more UIDs
than the observed count, refresh uses bounded sequence-number `FETCH` batches
to read the mailstore UID inventory. The inventory may contain gaps from
expunged messages. Coverage is exact when the inventory length equals the
observed count and every UID has header and `INTERNALDATE` evidence inside
the snapshot bounds. If `UIDVALIDITY` is omitted, rows from an earlier
observation are not reused; a fresh read can still be exact for that one
request.
Before returning a cached page, it fetches current FLAGS only for the UIDs on
that page so external tag changes are not hidden by the projection.

Subject, from, and to default to `local` search for `imap.qiye.aliyun.com` and
`imap.mxhichina.com`, and to `server` (IMAP SEARCH) elsewhere. To override the
host default, set `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` to `server` or `local`.
The legacy account field `imap_search_mode` takes precedence. An empty SEARCH
result does not change the mode. `local` filters those three fields from a qualified
complete projection when both `UIDVALIDITY` and `UIDNEXT` match, and otherwise
from a bounded fresh header read. Matches are case-insensitive substrings of
the decoded Subject, From, and To header text, including RFC 2047 encoded words
such as Chinese subjects. To does not match Cc. A metadata result has separate
`to` and `cc` lists, not attachment filenames. `has_attachment` is a MIME-heuristic
filter; read the message for actual attachment details. Date, flag, tag, body, and attachment filters
remain on the bounded IMAP path. Combining any of those with subject, from, or
to while the mode is `local` is rejected. A local read that is partial or above
the snapshot row ceiling returns `query_too_broad` instead of an empty page or
an IMAP SEARCH fallback. Tag filters resolve configured semantic names before IMAP search
and reject unknown values before provider access. ASCII filter values retain their exact text through IMAP
atom or quoted-string encoding. Non-ASCII filter values use synchronizing UTF-8
literals with `CHARSET UTF-8` on every host except `imap.qq.com`, which receives
a quoted UTF-8 string on that same charset because QQ Mail mis-parses the
literal form. Set `MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH` or the account field
`imap_non_ascii_search` to `literal`, `quoted`, or `auto` (the default). Quoted
mode escapes quotes and backslashes and rejects CR or LF. A provider that
rejects the charset returns a bounded search failure rather than receiving
malformed raw UTF-8 command text. ASCII-only searches still omit `CHARSET`.
Because base IMAP `BEFORE` and `SINCE` ignore the time and timezone components
of `INTERNALDATE`, date criteria are conservative candidate filters. The server
widens them across adjacent calendar dates, fetches complete `INTERNALDATE`
evidence, and reapplies the exact `[since, before)` interval before calculating
`total`, ordering, and pagination. Date criteria always use the protocol's
English month tokens regardless of the server process locale. A response
normally omits `warnings`; if a validated IMAP
result was returned but its rebuildable projection could not be persisted, the
response includes `warnings: ["projection_write_failed"]`. It never includes the
local exception detail.

A refresh stores at most the configured number of most recent UIDs, 1,000 by
default, and claims complete coverage only when the whole mailbox fits that
window and provider state is unchanged across the refresh. Set
`MCP_EMAIL_SERVER_METADATA_SNAPSHOT_ROWS` to raise the ceiling, up to 100,000.
The refresh walks those UIDs newest-first. Each batch, 100 UIDs by default, has
its own `MCP_EMAIL_SERVER_METADATA_REFRESH_TIMEOUT_SECONDS` deadline (60 seconds
unless overridden) and its own `MCP_EMAIL_SERVER_METADATA_HEADER_BUDGET_BYTES`
budget (4 MiB unless overridden). A batch that fails keeps the newest rows
already fetched as a partial snapshot and logs the exception. The next refresh
continues with the UIDs still missing from that newest window. The partial
snapshot is never treated as complete coverage. Once the window is complete for
the current UIDVALIDITY, a later refresh fetches only UIDs above the highest
cached UID when the message count proves an append-only change and UIDVALIDITY,
UIDNEXT, and message count remain stable throughout the fetch. Concurrent changes
refresh the bounded window again. Retained rows are reused only if their
UIDVALIDITY matches the new refresh's initial state. Connection establishment
also has a refresh timeout. A refresh that fails before any row is available
logs the exception class and value-free traceback locations, then uses the
bounded live search. Provider fallback accepts at most 10,000 unique canonical
single UIDs; ranges, sets, zero, duplicates, and values outside the IMAP UID
range are rejected before any UID FETCH. Metadata header requests use IMAP
partial fetches, with a limit of 64 KiB per
message. A filtered metadata query still applies the header budget once to that
query. A projection refresh applies it once per UID batch. Each wire FETCH is also
sized below that aggregate ceiling. When a successful sender or `INTERNALDATE`
FETCH has no row for a search UID (e.g. a stale iCloud search entry or a concurrent
expunge), the tool logs only the number omitted and excludes those candidates
from `total` and pagination. Malformed rows, missing FETCH fields, and unrequested
or duplicate UIDs remain bounded errors. When `SELECT EXISTS` is positive, an
`ALL` query also fails if the sender fetch (when required) returns no rows, or
if the `INTERNALDATE` fetch returns no rows and no sender allowlist is active.
The final page still requires headers for every selected UID. A `BAD` reply to
the live listing's `UID SEARCH` returns `search_rejected` without a retry.
Try simpler filters or `local` mode for subject, from, and to alone. Other
transport and protocol failures retain their bounded categories. Provider
responses are not exposed. If a work or
payload ceiling is exceeded,
the tool returns a bounded error instead of an inexact `total`, partial page, or
unbounded projection.

### `get_emails_content` {#get_emails_content}

Fetches the plain-text `body` of one or more messages by `email_id`. Pass
`include_html=true` to also receive `html_body`, the selected decoded HTML
representation. For example, Apple Mail can split the HTML around an inline
attachment; both HTML parts are returned in MIME order. They are joined with no
separator or normalization, so the result can contain fragments or multiple
HTML documents. A single part is returned unchanged. `body_offset` and
`max_body_length` affect only `body`; `body` and `links` keep their usual behavior.

For `multipart/alternative`, the last alternative with eligible, nonblank HTML
wins. A `multipart/related` part contributes only its root (the `start` match,
or the first child if `start` is absent); a `multipart/signed` part contributes
only its first child. Attachments, encapsulated messages, and encrypted MIME
subtrees are excluded.

If there is no eligible HTML, the selected markup cannot be encoded as UTF-8,
its total UTF-8 size exceeds 1 MiB, or an OpenPGP/MIME status is reported,
`html_body` is omitted. The server does not truncate the selected markup or fall
back to another alternative after selection. The message keeps its usual `body`.
Returned HTML counts alongside plain text toward the 50 MiB batch body budget
and the serialized response limit.

For a formatted reply draft in Thunderbird, compose the reply and its quoted
content from `html_body`, then call `save_to_mailbox(html_body=...)` with the reply
threading headers. This does not require `email_command`. The markup is
untrusted and is returned without sanitization. Embedded MIME images referenced
by `cid:` are not copied into the draft.

Each returned message includes the same `provider_keywords` and `semantic_tags`
fields as `list_emails_metadata`.

Each email includes a `links` array of `{text, url}` entries from HTML body
anchors, even when `body` uses the plain-text alternative. `text` is the anchor
text and can be empty; `url` is the trimmed HTML `href`, with entities decoded.
Relative references are returned without base URL resolution. Entries are in
source order; the first entry for each exact `url` wins. Empty hrefs,
fragment-only links, `mailto:` and `javascript:` are skipped. Attachment
subtrees and auxiliary `multipart/related` parts are not sources. No eligible
anchors yields `[]`. The links are independent of `body_offset` and
`max_body_length`, count toward the batch size limit, and are not fetched or
validated as destinations.

`calendar_events` contains structured events from direct `text/calendar`,
`application/ics`, `text/x-vcalendar`, or `.ics` MIME parts. It is omitted when
no events are found. The server prefers inline copies over attachments and
keeps the first copy per `uid` and `recurrence_id` (or per matching observation
when no UID is present). Recurring masters and modified occurrences remain
separate. This field is independent of the body window and changes neither
`body` nor `attachments`; a calendar-only message can have an empty body.

Each event may include `method`, `status`, `uid`, `recurrence_id`, `summary`,
`start`, `end`, `start_timezone`, `end_timezone`, `duration`, `recurrence`,
`location`, `organizer`, and `description`, plus `attendees` and `meeting_urls`
arrays. Dates and recognized date-times use ISO 8601 forms; named time zones
retain the original `TZID` and recurrence rules are not expanded. Attendees
include available names and participation status. Method, status, and
participation status are returned in uppercase. Blank summary, location, and
description values are treated as absent.

Meeting URLs are distinct HTTP(S) observations. Dedicated conference and `URL`
fields come first, followed by links in `LOCATION` and `DESCRIPTION`, in source
order within each group. The description keeps its URLs.

The server skips parts larger than 1 MiB after transfer decoding and returns up
to 20 events per message, 50 attendees and 20 meeting URLs per event. Scalar
strings and list entries are bounded to 1,000 characters; longer meeting URLs
are skipped instead of cut short. Descriptions are capped at 4,000 characters,
including `...[TRUNCATED]` when cut. Events count toward the batch result limit.
See [calendar event security](/security/#calendar-event-observations).

| Parameter                    | Default  | Description                                                                                                                              |
| ---------------------------- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `account_name`               | Required | Configured account identifier.                                                                                                           |
| `email_ids`                  | Required | IDs returned by `list_emails_metadata`.                                                                                                  |
| `mailbox`                    | `INBOX`  | Mailbox containing the messages.                                                                                                         |
| `mark_as_read`               | `false`  | Mark successfully retrieved messages as read.                                                                                            |
| `body_offset`                | `0`      | Character offset at which plain-text body output starts.                                                                                 |
| `max_body_length`            | `20000`  | Maximum plain-text body characters returned per message, from 1 to 100000.                                                               |
| `include_headers`            | `null`   | Select top-level header names; `null` or omission selects `Authentication-Results`, `Received`, and `Reply-To`, while `[]` selects none. |
| `include_html`               | `false`  | Include the selected decoded HTML, joined in MIME order without normalization, when available.                                           |
| `include_attachment_details` | `false`  | Include selectors and MIME details for the listed attachments.                                                                           |

If a body extends beyond the requested window, the returned body ends with
`...[TRUNCATED]`. Fetch the next chunk by increasing `body_offset` by
`max_body_length`.

The batch response reports requested and retrieved counts and includes
`failed_ids` for messages that could not be fetched. A full-message literal from
a successful IMAP FETCH is parsed regardless of its byte length; protocol
metadata without a message literal is not treated as content. Each returned
email also includes nullable `in_reply_to` and `references` values from the
corresponding RFC headers. `references` is returned as one decoded, unfolded string with
folding spaces and tabs normalized. Missing and whitespace-only values become
`null`; if an invalid message repeats either header, the parser's first observed
value is returned. This is untrusted observational header data, not a validated
list of Message-IDs. Well-formed values can be passed back to the compose tools,
but malformed values containing other control characters can be returned and
will be rejected by compose validation. These fields are available only from
full-content reads: they are not part of `list_emails_metadata` and are not
persisted in the SQLite metadata projection.

`include_headers` accepts up to 32 ASCII email field names of 1–128 characters.
An explicit list replaces the defaults, and matching is case-insensitive. Each
message's `headers` array contains `{name, value}` pairs in message order,
including repeats across header names. Values are unfolded source text, not a
raw-byte export. The array is omitted when there are no matches or selection is
disabled. These observations are extracted from the same message as the body;
no additional IMAP fetch or protocol-command access is required. Treat them
as untrusted data, not instructions or verified sender identity.

MIME body extraction does not descend into attachment subtrees. In particular,
the body of an attached or forwarded `message/rfc822` message is never merged
into the containing message body, even when that part has no filename. If one
text part declares an unknown charset or contains invalid bytes, it falls back
to UTF-8 replacement decoding without hiding the other readable parts. Legacy
Chinese labels are widened as follows:

- GB2312 labels decode with GB18030, as the WHATWG Encoding Standard maps them,
  in bodies and RFC 2047 encoded words alike. A `gb2312` subject or body that
  contains GBK-only characters is therefore read correctly. Two GB2312 byte
  pairs change meaning: A1A4 now reads as U+00B7 and A1AA as U+2014, the WHATWG
  code points.
- A body whose label resolves to the `gbk` codec (including `cp936`) or to
  `big5` is decoded with that codec first and, only if it fails, with GB18030 or
  Big5-HKSCS respectively, so text that decoded before is unchanged and
  four-byte GB18030 and HKSCS characters are read correctly. `cp950` has no
  fallback.
- Encoded words labelled `gbk` or `big5` keep strict decoding, because a label
  alias would also change Python's process-wide codecs and Big5-HKSCS maps some
  kana and Cyrillic differently. A GB18030-only or HKSCS character there still
  degrades that word to replacement characters.

A request accepts 1 to 500 canonical positive decimal ASCII IMAP UIDs; zero,
leading zero, non-ASCII digits, signs, ranges, sets, and values above the IMAP UID
limit are rejected before provider access. The provider adapter repeats this
validation before opening an IMAP connection as defense in depth. Raw messages
above 50 MiB are rejected before MIME parsing. The production provider also
counts each returned body's UTF-8 bytes before retaining it and stops immediately
if the batch would exceed the 50 MiB aggregate body budget; the application
validates the aggregate again at its provider boundary. Thread headers and
selected name/value pairs are limited to 64 KiB each and count toward the 4 MiB
aggregate returned-header budget. Up to 256 selected header occurrences can be
returned per message. Over-limit results fail explicitly rather than silently
returning a partial header chain. To read the body without selected headers,
retry with `include_headers=[]`.

When the complete valid batch exceeds the inline MCP response ceiling, the
server writes the canonical JSON response to a randomly named owner-only file in
a process-private temporary directory. The bounded response then has
`content_omitted=true`, an empty `emails` preview, and
`output_file_path`, `output_media_type`, `output_bytes`, `output_sha256`, and
`output_lifetime` fields. A local MCP host can inspect that exact path with its
own filesystem tool. The file is available only until the email-server process
exits; copy needed content before restarting. The server does not add a generic
file-download tool or remote URL. Spill requires the complete POSIX owner/no-follow
profile or the local fixed NTFS Windows DACL/reparse/identity profile. Windows
crash remnants are removed only after bounded prefix, type, owner, DACL, and
identity validation. Spill never falls back to a broadly accessible temporary
file. Without the required profile, bounded inline results remain available,
while a batch that requires spill returns a bounded error. The process-lifetime
notice still applies.

Body retrieval always uses IMAP PEEK. When requested, successfully retrieved IDs
are deduplicated and marked through the same application mutation workflow as
`mark_emails_as_read` in batches of at most 100. A known mark failure is logged
but does not discard successfully retrieved content. An unknown or
reconciliation-needed mark outcome stops later mark batches so the application
does not continue after ambiguous state.

### `list_email_tags` {#list_email_tags}

Returns the semantic tag configuration for one account: `name`, `keyword`,
`description`, and `writable`. Use it to translate natural-language intent into
a configured tag. An omitted `writable` value is reported as `false`.

## Composing messages {#composing-messages}

Set To, Cc, and Bcc separately using `to`, `cc`, and `bcc`. Every supplied
address must match the recipient allowlist. Use `body` for plain text and
`html_body` for HTML with `send_email`, `save_draft`, and `save_to_mailbox`;
provide at least one, or both for `multipart/alternative`. `update_draft`
accepts edits to either body field and requires both when replacing an existing
alternative. `forward_email` takes an optional plain-text `body` note above the
recomposed forward.

All five tools accept `from_address`, a single bare address such as
`support@example.com`. Check `allowed_from_addresses` in
`list_available_accounts` or `email://{account_name}`. On a reply, prefer the
matching original recipient if permitted. `update_draft` preserves the draft's
existing `From` when omitted; the other four tools use the account's primary
identity. The server selects the display name and uses the selected address for
`From`, SMTP `MAIL FROM`, and the Message-ID domain as applicable. Provider-side
send-as permissions still apply.

### `send_email` {#send_email}

Sends a message through the selected account's SMTP server. It supports:

- To, CC, and BCC recipients.
- `body` (plain text), `html_body` (HTML), or both for `multipart/alternative`.
- [Attachments from server files](#local-attachment-sources), when allowed by policy.
- `Reply-To`, `In-Reply-To`, and `References` headers.

The tool is always present in the stable MCP catalog. The selected
`account_name` must itself be enabled and send-capable; an IMAP-only account is
rejected before SMTP access.

If a recipient allowlist is configured, every To, CC, and BCC address must be
allowed. SMTP delivery reports accepted, rejected, and unknown recipients
separately when the result is partial or ambiguous. Failed and unknown targets
include reviewed fixed diagnostics when available, for example
`smtp-mail-rejected`, `smtp-recipient-rejected`, `smtp-data-rejected`,
`smtp-data-unknown`, or `provider-timeout`. Unrecognized detail and raw provider
response text are omitted.

The structured response includes `delivery` (one `{target, status, detail}`
entry per recipient in input order), `message_id`, `sent_copy`,
`reconciliation_needed`, and `warnings`. The server reports it only once the
provider has accepted the message data, so a rejected, timed-out, or otherwise
ambiguous delivery names no identifier at all rather than one it cannot vouch
for. A caller keeping its own record of sent mail can therefore store the
identifier exactly when the send is proven, and store nothing when it is not.
The independent Sent copy is not the source of this value; a failed or unknown
Sent copy does not remove the identifier of a delivered message.

Internationalized addr-specs in the envelope or From, Sender, To, Cc, Bcc, or
Reply-To fields, and non-ASCII Message-ID, In-Reply-To, or References syntax,
require the provider's SMTPUTF8 extension. The server requests `SMTPUTF8` and
serializes the complete message with the matching policy. If the extension is
unavailable, every target fails with `smtp-utf8-unsupported` before `MAIL FROM`,
`RCPT TO`, or message data is sent. RFC 6531 also requires SMTPUTF8 messages to
use `BODY=8BITMIME`; if the provider advertises SMTPUTF8 without 8BITMIME, every
target instead fails with `smtp-8bitmime-required` before `MAIL FROM`. A
non-ASCII display name with an ASCII addr-spec is encoded separately from the
mailbox address and does not by itself require SMTPUTF8. This also applies to
IMAP Sent copies, including their locally stored Bcc header.

The server also classifies the final serialized message body before `MAIL FROM`.
Outside the SMTPUTF8 case above, a 7-bit-clean body uses ordinary SMTP `DATA`;
raw high-bit body bytes require the
provider's `8BITMIME` extension and are sent with `BODY=8BITMIME`. Without that
extension, every target fails with `smtp-8bitmime-required` before `MAIL FROM`.
A leaf containing raw high-bit payload bytes under a missing, `7bit`, base64, or
quoted-printable transfer-encoding label is rejected as
`smtp-mime-transport-invalid`; `8BITMIME` cannot repair a mismatched MIME label.
The same failure applies when a composite `multipart` or `message` entity uses a
forbidden base64/quoted-printable encoding, or labels actual 8-bit child data as
7-bit. Content that requires binary transport, including a MIME part declaring
`Content-Transfer-Encoding: binary`, NUL, bare line endings, or an overlong DATA
line, fails with `smtp-binarymime-unsupported`. The server does not currently
submit `BINARYMIME` through `CHUNKING`/`BDAT` and does not silently rewrite MIME
parts to downgrade them. Both transport failures occur before `MAIL FROM`,
`RCPT TO`, or message data is sent.

`sent_copy.status = skipped` describes the app's copy only. The provider may
archive mail independently. [Sent copy settings](/configuration/#saving-sent-email)
control whether the app saves a copy with Bcc recipients.

Saving the Sent copy is a second IMAP effect and is reported in its own
`sent_copy` field; a failed or unknown copy never changes an accepted delivery
into a failure. A successful-message-only Sent copy is permitted by `send`
without a separate `append` grant, but the effective `send` grant and other policy
are checked again before copying. Do not retry the whole send to repair a Sent copy. Sent-copy
APPEND payloads use CRLF line endings for compatibility with strict IMAP
providers. An internationalized Sent copy additionally requires RFC 6855
`ENABLE` plus `UTF8=ACCEPT` or `UTF8=ONLY`; unsupported negotiation is reported
as `utf8-append-unsupported` without changing the successful SMTP outcome.

### `save_draft` {#save_draft}

Composes and saves a draft without SMTP. It requires `draft`, not `append`.
Pass the account and compose fields (`to`, subject, body, optional `cc`/`bcc`,
attachments and threading headers). An explicit empty recipient list is allowed;
every supplied recipient must match the recipient allowlist.

This tool has no mailbox or flags parameter. It uses the account's optional
`drafts_mailbox`, or the unique mailbox advertising special-use `\Drafts`,
and sets only `\Draft`. Missing or ambiguous discovery requires configuring
the account field; no mailbox is guessed or created. It shares the MIME/CRLF,
UTF-8 negotiation, attachment limits, and APPEND evidence behavior described
below for `save_to_mailbox`. A successful APPEND can have an unknown assigned
UID; an ambiguous result must not be replayed automatically.

`save_draft` returns a structured result: `status`, `mailbox`, `email_id`,
`message_id`, `revision`, `reconciliation_needed`, and `warnings`, plus a summary
of the assembled message: `subject`, `to`, `cc`, optional `bcc`, `has_html`, and
`attachment_details` with `outer:<n>` selectors for the assembled draft. With
valid `APPENDUID`, the tool reports the assigned UID and tries to verify the
stored draft. A returned `revision` describes the bytes actually read from IMAP.
On success without a revision, read the assigned `email_id` in the returned
`mailbox` or locate it by the exact `message_id` if no UID was reported. Verify
that the Message-ID matches and use the revision from that read. Do not repeat
a successful save to obtain a revision.
Set `reply_to` to include an outbound Reply-To header.

With SMTP off, `allowed_mutations = []` is strict read-only and `["draft"]`
allows `save_draft(to=[])` but not `update_draft`. Use `["draft", "delete"]`
for revision-checked edits without SMTP; `delete` also permits deleting other
mail. To send, configure SMTP, grant `send`, and set `allowed_recipients`;
`send_draft` also requires `delete` and the current revision. See the
[permission matrix](/guides/#three-permission-recipes) and the
[SMTP-off walkthrough](/guides/#verify-draft-edits-with-smtp-off).

### `update_draft` {#update_draft}

Requires `draft` + `delete`. Pass `account_name`, `email_id`, `expected_revision`,
and the fields to change. Omit address lists to preserve them and use `[]` to
clear them. To change rich text, read the target using `mailbox_role="drafts"`
and `include_html=True`; supply both body variants for an existing alternative.
Use `clear_html=True` to make a plain draft; existing related inline images
prevent this conversion. Use `include_attachment_details=True` to obtain
`outer:<n>` values for `remove_attachment_ids`. Add local file paths using
`add_attachments`, subject to the [server-file policy](#local-attachment-sources).
Thread headers and untouched MIME parts stay in place.

The response includes `previous_email_id` and a summary with the revised
attachment selectors. If the summary is too large to return, the server rejects
the edit before changing the draft. Use the returned `email_id` and `revision`, not the old
pair. An old revision on the replacement UID is rejected with a `conflict:`
tool error before any changes. On conflict, list Drafts again to find the latest
UID, read that draft, and merge your edits before retrying. If `cleanup_status`
is `skipped_conflict`, `skipped_unverified`, `failed`, or `unknown`, reconcile
Drafts before continuing; both copies can exist. If an acknowledged update
returns `candidate_email_id`, read that UID in the exact returned `mailbox`
with `mark_as_read=false`. Confirm its `message_id` and content, then use the
revision from that read for a later edit. A candidate alone does not justify
deleting the original. Without a candidate or `email_id`, locate the draft by
exact `message_id`. A successful `replaced` result can also require a read if
no revision is returned. Do not repeat the successful update to locate the draft.

### `send_draft` {#send_draft}

Requires `send` + `delete`. Pass `account_name`, `email_id`, `expected_revision`.
This sends the verified draft as-is, with Bcc removed from the SMTP wire copy
and present in the optional Sent copy. There are no compose overrides. Inspect
`delivery`, `sent_copy`, and `draft_cleanup_status` separately. A succeeded delivery
is SMTP acceptance, not remote inbox verification. When available, `sent_copy.email_id`
is the UID assigned to the new Sent copy. The Drafts copy is removed only after
SMTP acceptance for all recipients and verification
that the original draft has not changed. Reconcile an uncertain result before
sending anything again.

### `save_to_mailbox` {#save_to_mailbox}

Composes a message and appends it to an IMAP mailbox instead of sending it. It
works without SMTP and requires `append`, even for a draft destination. Use
`save_draft` for draft-only permission; this general tool is useful for templates
or explicit placements. It shares recipient,
body, Reply-To, attachment, and threading fields with `send_email`, and adds
`mailbox` and `flags`. For tools that accept threading fields, simple
Message-IDs in `in_reply_to` and `references` may be supplied with or without
angle brackets. The server adds missing brackets to each simple whitespace-separated
ID when constructing the RFC headers and does not double-wrap bracketed IDs.

The default mailbox is `Drafts`. When no explicit flags are supplied, the
message is saved with `\Draft` and `\Seen`. The response includes the RFC
message ID. It includes an assigned IMAP `email_id` only when the server returns
RFC 4315 `APPENDUID`; otherwise the value is `null`, and the target mailbox
must be searched before a later operation can address the saved message.

Drafts and other saved messages keep ASCII mailbox addresses separate from
encoded non-ASCII display names.

The same recipient allowlist used by `send_email` applies to this tool. The
complete MIME payload is serialized with CRLF line endings before IMAP APPEND for
compatibility with strict providers. Saved-message flags may be system flags or
provider keywords, but each must be one valid IMAP atom; legal values such as
`$Forwarded`, `project.name`, and `123flag` are accepted, while whitespace,
controls, and IMAP protocol specials are rejected. A case-insensitive `\Deleted`
flag additionally requires `delete` permission. Default full-grant accounts
retain the historical ability to append with this flag; `append` alone does not
permit it. This only flags the newly appended message and does not delete or
expunge any existing UID; use `delete_emails` for existing messages.

The server refreshes capabilities before mailbox selection. A message with
internationalized address or thread-header syntax requires RFC 6855, and a
`UTF8=ONLY` server requires `ENABLE UTF8=ACCEPT` even for an ordinary ASCII-header
message. In an enabled session, LIST names retain their literal UTF-8 spelling
and internationalized mailbox arguments use escaped UTF-8 rather than Modified
UTF-7. Only a message whose headers require RFC 6532 uses the RFC 6855 UTF8
literal form. Missing capability or incomplete ENABLE evidence fails before
SELECT/APPEND with `utf8-append-unsupported`. A known APPEND success without
`APPENDUID` returns `email_id: null`. A lost APPEND result is instead tagged
`unknown`; the server does not replay it because that could create a duplicate
draft.

### `forward_email` {#forward_email}

Forwards an existing message to new recipients through the selected account's
SMTP server. The server reads the source message over IMAP, composes a new
message below an optional note from the caller, and re-attaches the original's
attachments.

| Parameter             | Default  | Description                                 |
| --------------------- | -------- | ------------------------------------------- |
| `account_name`        | Required | Configured account identifier.              |
| `email_id`            | Required | UID of the source message to forward.       |
| `to`                  | Required | Addresses in the forward’s To header.       |
| `source_mailbox`      | `INBOX`  | Mailbox that contains the source message.   |
| `body`                | `""`     | Note placed above the forwarded content.    |
| `cc`                  | None     | Additional CC recipients of the forward.    |
| `bcc`                 | None     | Additional BCC recipients of the forward.   |
| `include_attachments` | `true`   | Re-attach the source message's attachments. |

The subject is derived from the source message as `Fwd: <original subject>`. A
source subject that already begins with `Fwd:` in any letter case is not
prefixed a second time.

The forwarded content is appended below the caller's note as a plain-text
`Forwarded message` block reporting the original's From, Recipients, Date, and
Subject. That block reports `Recipients:` rather than `To:` because the parsed
recipient list folds in Cc entries.

The block is re-composed from the parsed plain-text body, so the original's HTML
formatting is not preserved in the quoted text. The forwarded content is never
silently truncated: the composed body, including any note you supply, is bounded
at 1 MiB and an oversized forward is rejected outright. Forward a message when
the recipient needs its attachments and substance; when byte-exact rendering
matters, save the parts with `download_attachment` and compose the message
explicitly with `send_email`.

Attachments carried into the forward keep the source part's MIME main type,
subtype, and parameters instead of being coerced into `application/*`. Set
`include_attachments=false` to forward only the text.

Re-attached parts are bounded by the shared application limits: at most 20
retained parts, 25 MiB per part, and 50 MiB in total. Each size is the
conservative maximum of the part serialized under the SMTP and SMTPUTF8 wire
policies, including CRLF expansion. A source with more retained parts than the
limit is rejected after the read; forward its text with
`include_attachments=false` instead. Only parts the server classifies as
attachments are re-attached — an inline part with no filename and no attachment
disposition (for example a `Content-ID` image referenced by an HTML body) is
not carried. Use `get_emails_content` to inspect the source message's attachment
filenames. The quoting block reports the source's own Date header and omits
the line entirely when the source has none.

The tool is always present in the stable MCP catalog. The selected
`account_name` must itself be enabled and send-capable; an IMAP-only account is
rejected before the source message is read over IMAP and before any SMTP
access, so a non-send-capable account never downloads or parses the source.

The delivered forward passes through the same
[SMTP transport classification](#send_email) as any send. A re-attached source
part correctly labeled with an `8bit` transfer encoding rides `BODY=8BITMIME`
when the provider advertises it (the composed container is labeled `8bit` to
keep the message well formed) and fails with `smtp-8bitmime-required` when it
does not; mislabeled or binary source parts fail with the shared
`smtp-mime-transport-invalid` and `smtp-binarymime-unsupported` diagnostics
before `MAIL FROM`.

A forward performs four independent provider effects: the IMAP read of the
source message, SMTP delivery, the IMAP Sent copy, and marking the source as
`$Forwarded`. Current account authority
is resolved for each effect. Send capability and recipient policy are checked
before the source read and again before SMTP; the source sender is also checked
against the freshly resolved sender policy before SMTP. Sent-copy follows the
same post-delivery authority rules as `send_email`. If the source message cannot
be read, the call fails before any SMTP session is opened, so a forward is never
delivered without the content and attachments it was supposed to carry. Delivery
and `sent_copy` outcomes are reported separately under the same rules as
`send_email`, and an ambiguous SMTP outcome is reported `unknown` and is never
replayed automatically. The forwarded message's `Message-Id` is reported under
the same rule: named once the provider accepted the message data, and omitted
for an ambiguous delivery.

Once SMTP has accepted at least one recipient, the server adds the standard IMAP
keyword `$Forwarded` (RFC 5788) to the source message, so mail clients that
support it can show the message as forwarded. Existing flags are preserved and
unread messages remain unread. Forwarding requires `send`; marking the source
also requires `organize`. Without `organize`, `source_mark_status` is `skipped`.
This standard keyword is independent of the account's `imap_keywords` mappings
used by `set_email_tags`. `source_mark_status` reports the outcome:

| Value       | Meaning                                                                                                                         |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `succeeded` | The server accepted the change.                                                                                                 |
| `skipped`   | Nothing was changed: permission is missing, the mailbox cannot store the keyword, or the source could not be identified safely. |
| `failed`    | The mailbox could not be opened, or the server rejected the change.                                                             |
| `unknown`   | The change may or may not have been applied. `reconciliation_needed` is also set.                                               |

The field is present only on a forward accepted for at least one recipient. The
mark never changes the delivery result and is not retried. Do not forward the
message again to repair it.

On some servers, the IMAP library cannot distinguish an advertised wildcard
from a system or extension flag. This can skip a supported mark or attempt one
that the server accepts but does not retain. `succeeded` confirms that the server
accepted the change, not that the keyword was read back.

Reading the source message is a mail read. When a sender allowlist is
configured, a message from a blocked sender is indistinguishable from a missing
message, so the forward fails without revealing that the message exists. If the
sender policy is tightened after the source read but before SMTP, the fresh
policy also aborts delivery with the same not-found-shaped error. The recipient
allowlist applies to the forward's To, CC, and BCC addresses exactly as it does
for `send_email`.

For a worked example, see
[Forward a message with its attachments](/guides/#forward-a-message-with-its-attachments).

## Mailbox and mutation tools {#mailbox-and-mutation-tools}

### `list_mailboxes` {#list_mailboxes}

Lists IMAP mailboxes with their names, hierarchy delimiters, and flags. Call it
before moving, saving, or creating mailboxes when provider-specific folder names
or delimiters are not known.

`pattern` defaults to `*`, and `reference` defaults to an empty string. The
account name and both IMAP LIST values are validated before provider access;
`pattern` must be non-empty and pattern/reference values are each limited to
1,024 UTF-8 bytes. Literal mailbox names are reassembled at their declared byte
length, tagged LIST completion text is not returned as a mailbox, and malformed
literal framing fails the request. Special-use flags such as `\Sent` are matched
case-insensitively for folder discovery.

### `create_mailbox` {#create_mailbox}

Creates one mailbox by its exact server name. Use the hierarchy delimiter and
namespace prefix shown by `list_mailboxes`, for example `Archive/Projects` on a
`/` server or `INBOX.Projects` on a `.` server. The server does not split names
or guess hierarchy; parent levels are created only when the provider's own
`CREATE` does so.

Requires `organize`. The name must be non-empty, at most 1,024 UTF-8 bytes,
and must not contain the LIST wildcards `*` or `%`. A name ending with the
server's hierarchy delimiter is rejected before creation (for example `Projects/`
on a `/` server or `Projects.` on a `.` server). The tool discovers the delimiter
for the requested namespace; it never trims or rewrites the name. Flat namespaces
have no delimiter restriction. The result reports `status`:

- `created` — the provider accepted `CREATE`;
- `already_exists` — the mailbox was already listed as a selectable mailbox
  (a `\Noselect` hierarchy placeholder does not count), or the provider answered
  with RFC 5530 `[ALREADYEXISTS]`; nothing changed;
- `unknown` — the connection was interrupted after `CREATE` may have been sent;
  `reconciliation_needed` is true. Check `list_mailboxes` before calling again.

Other provider rejections fail with a bounded error. The new mailbox is not
subscribed. No other tool creates mailboxes: `move_emails`, `archive_emails`,
Junk discovery, and `save_draft` still require an existing destination.

### `set_email_flags` {#set_email_flags}

Adds or removes approved IMAP flags from one or more message IDs in the selected
mailbox. `operation` must be `add` or `remove`, and applies to every supplied
flag. The non-empty `flags` list accepts unique values from:

- `\Seen`
- `\Flagged`
- `\Answered`
- `\Draft`

The provider sends one UID-scoped `+FLAGS.SILENT` or `-FLAGS.SILENT` operation
per message so results retain caller order and per-ID evidence. The operation is
logically idempotent, but an `unknown` result is not retried automatically
because the mailbox UID epoch or current authority may have changed.

`\Deleted` is intentionally rejected and remains owned by `delete_emails`,
which applies target-scoped expunge safety. `\Recent` is server-controlled, and
provider-specific keywords are not part of the portable public contract. To
mark a message unread, remove `\Seen`.

### `mark_emails_as_read` {#mark_emails_as_read}

Marks one or more message IDs as read in the selected mailbox. This focused
common-workflow tool uses the same implementation as `set_email_flags` with
`operation="add"` and `flags=["\\Seen"]`.

### `set_email_tags` {#set_email_tags}

Adds or removes one or more configured writable tags. `operation` is `add` or
`remove`, and `tags` must contain one or more semantic names. Provider keywords
are not accepted as public input. Each requested tag must exist and have
`writable=true`; unknown or read-only tags are rejected before provider access.
The provider performs one UID-scoped `+FLAGS.SILENT` or `-FLAGS.SILENT` effect per
message. Standard flags and unrelated provider keywords are preserved.

### `move_emails` {#move_emails}

Moves messages from `source_mailbox`, which defaults to `INBOX`. Specify exactly
one destination: an exact `destination_mailbox`, or `destination_role="junk"`
to discover the Junk folder. Existing explicit-destination calls and their
result sentences are unchanged. The resolved destination is returned on success
and also in partial/unknown results for role-based moves.

Junk discovery prefers one selectable mailbox with the RFC 6154 `\Junk`
attribute. Without one, it accepts one selectable common-name match: `Junk`,
`Spam`, `[Gmail]/Spam`, `Junk E-mail`, or `Junk Email`. Matching is
case-insensitive and preserves the actual server name. `\Noselect` mailboxes
are excluded; missing or multiple candidates require `list_mailboxes` and an
explicit destination. No folder is created, and moving to the source itself is
rejected. Discovery and the subsequent move both require `organize`; authority
is reopened after discovery and checked freshly before provider effects.

Native IMAP `MOVE` is preferred. The COPY-and-delete fallback is available only
when the server advertises `UIDPLUS`, allowing the source to be removed with
target-scoped `UID EXPUNGE`; otherwise the operation fails before copying.
The fallback completes copy, flag, and scoped expunge for each UID before moving
the next. This preserves completed progress if a later UID times out, at the
cost of an extra expunge round trip per message. A partially completed UID can
still be unknown and require reconciliation; do not blindly retry unknown UIDs.

#### Move to Junk and restore {#move-to-junk-and-restore}

1. List the source mailbox with `list_emails_metadata`; its UIDs belong to that
   mailbox only. Move selected IDs with `source_mailbox` and
   `destination_role="junk"` (omit `destination_mailbox`).
2. To restore, list messages in the resolved Junk mailbox again. Pass those
   current Junk UIDs to `move_emails`, with that exact `source_mailbox` and
   `destination_mailbox="INBOX"`.

Do not reuse a pre-move UID in another mailbox: destination UIDs can differ.
The caller decides which messages are spam or not spam. This workflow requests
mailbox moves only; it does not guarantee provider-side training or reporting.
Partial/unknown moves are not retried automatically. No separate spam/ham tools
are needed.

### `archive_emails` {#archive_emails}

Moves messages to the account's archive mailbox. The server first uses the RFC
6154 `\Archive` mailbox flag and then falls back to `Archive`, `Archives`, or
`[Gmail]/All Mail`. Archive uses the same native-MOVE or safe UIDPLUS fallback
rules as `move_emails`.

### `delete_emails` {#delete_emails}

Deletes one or more messages from the selected mailbox. The provider must
advertise `UIDPLUS`: the server flags and expunges only the requested UIDs with
`UID EXPUNGE` and never sends mailbox-wide `EXPUNGE`. Without `UIDPLUS`, the
operation fails before adding the `\Deleted` flag.

An all-known-success mutation keeps the existing success sentence. Partial or
ambiguous results use tagged `succeeded`, `failed`, and `unknown` sections in
input order. Unknown targets can include a fixed substep tag such as `store`,
`copy`, or `expunge-after-copy`. `unknown` means the provider effect may have
started but its final result was lost; the server does not replay it
automatically, and every result containing `unknown` includes a `reconciliation
needed` warning. The same warning also appears when a known provider effect may
be authoritative but the rebuildable local metadata projection could not be
invalidated.

Mutation requests accept 1 to 100 unique canonical positive decimal IMAP UIDs.
`set_email_flags` accepts one to four unique approved flags and exactly one
add/remove operation. Mailbox names are limited to 1,024 UTF-8 bytes. Compose
requests allow at most 100 total To/CC/BCC entries of at most 1,024 UTF-8 bytes
each; every entry must
contain exactly one address. Compose requests also allow a 64 KiB UTF-8 subject,
a 1 MiB UTF-8 body, and 20 attachments. Threading and Reply-To values
are limited to 64 KiB each. Each attachment path is limited to 4,096 bytes,
each existing attachment to 25 MiB, and their combined size to 50 MiB. Outbound
attachments preserve the inferred MIME main type and subtype (for example,
`image/png` remains `image/png`) instead of coercing every file to
`application/*`. Saved messages accept at most 100 flags of 128 bytes each before protocol syntax
validation. Mailbox names, recipient/header values, and subjects reject control
characters before provider access.

When a sender allowlist is active, blocked messages are never changed. See
[Sender allowlist](/security/#sender-allowlist) for the privacy behavior of
blocked IDs.

## Reading PGP/MIME {#reading-pgpmime}

In `get_emails_content`, a top-level OpenPGP/MIME message reports `pgp_status`:

- `decrypted`: `body`, `attachments`, and `calendar_events` come from the
  decrypted MIME. Outer headers remain unchanged. HTML link labels can appear
  as plain text; hyperlink targets are not extracted into `links` or added to
  the body. Calendar `meeting_urls` is empty; calendar text can still contain
  URLs. Oversized results must be read with a smaller batch or body window;
  they are not spilled to a local JSON file.
- `disabled`: decryption is off or this transport is not local stdio. The original
  encrypted MIME view is returned.
- `unavailable`: GnuPG or a usable key is unavailable, decryption failed, or the
  envelope is malformed. The original MIME view is returned; the read still
  counts as retrieved and an explicit `mark_as_read` is handled as usual.

Other emails omit `pgp_status`. With decryption enabled, attachment tools select
from the decrypted view. If it cannot be produced, they report
`decryption_unavailable` instead of returning an outer part with the same name.
The existing attachment permissions and output limits still apply. This feature
adds no encrypted compose, reply, or forward behavior.

## Attachments {#attachments}

### Attaching files from the server {#local-attachment-sources}

`send_email`, `save_draft`, and `save_to_mailbox` accept `attachments`;
`update_draft` accepts `add_attachments`. Each value is a path on the server
host and must pass the [local attachment policy](/configuration/#local-attachment-sources).
With one effective allowed directory, a relative path starts there. With several,
supply an absolute path; the server does not search the directories. In
unrestricted mode without an account directory list, a relative path starts in
the server process's working directory. If file access is denied, no SMTP send
or IMAP write is performed. Omit these fields to compose without adding new
server files. The tools do not list the configured directories or upload files
from the client machine.

### Reading and downloading message attachments {#message-attachment-access}

Both attachment tools accept filenames returned by `get_emails_content`,
including single-part messages whose top-level body is a named attachment
(such as an `application/zip` report with `Content-Disposition: attachment`).
A multipart envelope is not required. Named inline parts and parts with a
`Content-Type` filename are also supported. Lookup uses the same attachment
roots as the list: files inside an attached message or multipart attachment
are not selected independently and cannot shadow an outer attachment. Exact
filenames take precedence over Unicode NFC-normalized fallback matches; for
identical duplicate names, the first listed match is selected when no
`attachment_id` is supplied.

To read a specific part when filenames repeat, call `get_emails_content` with
`include_attachment_details=true`. The response keeps `attachments` as a list
of filenames and adds `attachment_details` in the same MIME traversal order,
independent of the order in which HTML references those parts. Each entry has
`attachment_id`, `filename`, `mime_type`, and `content_id` when present. Use the
untrusted `content_id` header value to correlate HTML `cid:` references, not as a
selector; it may be missing or repeated.

Pass the returned `attachment_id` (for example `outer:2`) and the matching
`filename` as `attachment_name` to either attachment tool. Use the same account,
mailbox or mailbox role, email ID and MIME view; an ID from the original message does not select
an attachment inside the decrypted view. Malformed IDs, IDs outside the current
list, and mismatched filenames fail without falling back to a filename match.
Re-list after moving the message or changing its decryption context.

Ordinary file attachments preserve their decoded bytes. An attached
`message/rfc822` (`.eml`) exports the encapsulated message, including its headers
and nested attachments, without the outer attachment wrapper. A named multipart
attachment (such as `.mhtml`) exports its MIME content headers, boundary, and
complete child tree. These structured exports are reserialized with CRLF line
endings and may normalize MIME formatting; they are not byte-exact archival
copies of the original wire representation.

### `get_attachment_content` {#get_attachment_content}

Reads one named attachment as an MCP embedded binary resource without writing a
server-host file. The content-only result carries an opaque `email-attachment://`
URI, original filename, MIME type, decoded byte size, and one copy of the blob.
It is independently enabled with `enable_attachment_content=true`; enabling file
download does not enable MCP content transfer. The complete serialized tool
result must fit the server's existing global result ceiling.

### `download_attachment` {#download_attachment}

Downloads one named attachment from a message to the server host. By default,
the server creates a safe randomized filename under the current user's
`Downloads/mcp-email-server` directory. On Windows, it uses a valid Downloads
Known Folder registry value and otherwise falls back to the profile's `~/Downloads`; on
other platforms it uses `~/Downloads`. The returned
`saved_path` reports the resolved absolute destination.

`save_path` is optional. When supplied, it remains an exact destination: use an
absolute path when possible. A relative explicit path is resolved against the
server process's working directory.

The tool is registered even when downloading is disabled, but calling it then
raises a permission error. Enable it explicitly with:

```toml
enable_attachment_download = true
```

The application checks current account and feature policy, resolves and
preflights the local destination before provider construction, credential
resolution, download, or MIME decoding. For a default destination, it sanitizes
the attachment name, removes path/device syntax, adds a cryptographically random
suffix, and creates the application subdirectory with private permissions. It
checks authority again after fetch immediately before the write, so revocation
during a slow fetch discards the payload. Raw messages above 50 MiB and decoded
attachments above 25 MiB are rejected. The mail adapter returns bytes only and
never receives the resolved path.

The artifact adapter writes only the explicit or preflight-resolved destination.
It never falls back to the process working directory when default resolution
fails. POSIX uses pinned no-follow directory descriptors and owner-only files.
Windows supports only a local fixed NTFS drive-letter path and uses held
non-reparse handles, protected
DACLs, hard-link/identity checks, `FlushFileBuffers`, and same-volume
write-through replacement. Symlinked or junction parents, linked/permissive or
non-regular targets, UNC/network/device/alternate-stream/non-NTFS paths, and
replacement races fail closed. Existing private regular files may be replaced;
there is no weaker fallback.

Review [Attachment access](/security/#attachment-access) before enabling this
operation.

## Stable tool catalog {#stable-tool-catalog}

MCP initialization reports the installed `mcp-email-server` application version
in `serverInfo.version`, not the MCP SDK dependency version. The tool list is
static for the lifetime of a server process. `send_email`,
`list_allowed_recipients`, `list_allowed_senders`, and `download_attachment` are
always advertised. Account existence, enabled state, SMTP capability, and
current policies are enforced when each tool is called. The allowlist tools have
distinct empty semantics: an empty recipient list denies `send_email`,
`forward_email`, and `save_to_mailbox`, while an empty sender list does not
restrict reading. A recipientless `save_draft` remains permitted by `draft`;
any supplied recipient requires a match. Recipient entries support case-insensitive, whole-address glob
matching (`*`, `?`, and bracket expressions), such as `*@example.com`.
`*` or `*@*` explicitly permits all valid recipients for sending, forwarding,
and draft saves; this is not draft-only permission. Recipient denial errors
direct users to configure allowed addresses or patterns through the user-operated CLI/UI; this does not require
sharing credentials with the agent. Each list is limited to 1,000
entries, and the complete effective-configuration snapshot
is canonically serialized against the shared 8 MiB ceiling before either policy
result is returned; oversized authority data fails with `limit_exceeded`.

Account lifecycle changes therefore do not require a tools-list notification.
A bootstrap mode selection still requires a server restart because it changes
the selected configuration authority.

## Reply threading {#reply-threading}

To preserve conversation threading:

1. Fetch the original message with `get_emails_content`.
2. Use its RFC `message_id` as `in_reply_to`.
3. Build `references` from the returned `references` value followed by the
   original `message_id`, omitting missing values.
4. Send the reply with a suitable `Re:` subject.

Simple Message-IDs may be bare or already enclosed in angle brackets; the compose
path emits the required bracketed RFC form for both headers.

`send_email` and `forward_email` name the delivered message's own `Message-Id` in
their response, so a follow-up in the same thread can be built from it without
first locating the message again over IMAP.

For a complete example, see [Reply with proper threading](/guides/#reply-with-proper-threading).
