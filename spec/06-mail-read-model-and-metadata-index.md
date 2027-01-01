# 06. Mail Read Model and Metadata Index

## Authority and Scope

IMAP is authoritative for mailbox membership, placement, flags, and message
metadata. SQLite is a bounded projection that can reduce provider work. It is
never a complete offline mailbox and may be rebuilt without changing provider
truth.

Read workflows are mailbox discovery, metadata listing/search, body retrieval,
attachment transfer, and attachment materialization. Each begins from a current operational account
snapshot and uses late credential resolution from spec 05.

Message flags are split at the public boundary. `provider_keywords` contains
every observed non-system IMAP keyword, including unknown provider keywords.
`semantic_tags` contains only configured semantic names whose provider keyword
is present. Standard system flags remain separate and never appear in either
field. The same fields are returned by metadata listing and full-content reads.
The projection stores the last bounded provider flag observation, but a page
answered from the projection refreshes current FLAGS for only its returned UIDs
before exposing keywords. Semantic names are resolved from the currently
selected account configuration when constructing a response, so a configuration
change never requires a projection rewrite.

## Mailbox Discovery

The public mailbox value contains only:

- canonical provider mailbox name;
- hierarchy delimiter when supplied;
- provider flags or attributes as bounded strings.

IMAP LIST does not prove UIDVALIDITY, UIDNEXT, message count, or observation time,
so those values MUST NOT be represented as discovery facts. They belong to a
separate selected-mailbox metadata observation when explicitly queried.

Mailbox discovery enforces both a count ceiling and aggregate normalized byte
ceiling. A provider response exceeding either is rejected or explicitly
truncated according to the public contract; it is never accumulated without
bound. LIST records are parsed as protocol-framed responses: tagged completion
text is not a mailbox, `{N}` and `~{N}` mailbox literals are reassembled only at
their exact declared byte length, and malformed or incomplete literals fail the
request. Special-use attributes are matched case-insensitively. Mailbox names are
treated as data and quoted safely for later commands.

Metadata, content, and both attachment tools accept either an exact `mailbox`
name or a `mailbox_role` (`drafts`, `sent`, `archive`, `junk`). With neither, use
`INBOX`. Metadata and content return the exact resolved `mailbox`, including spilled content
and empty pages. `drafts` uses the configured destination or unique selectable
`\Drafts` mailbox (the same resolution as spec 07); the other roles prefer a
unique selectable special-use mailbox, then a unique common-name match. Exclude
`\Noselect`; never create a mailbox. Reject missing or ambiguous resolution.

## Durable Placement and Qualification

A projection placement key is:

```text
account ID + canonical mailbox + UIDVALIDITY + UID
```

Before using cached rows, the service qualifies the logical mailbox with current
provider state. UIDVALIDITY mismatch invalidates the prior epoch before its rows
can answer the request. The current public numeric email ID remains a
compatibility UID-like value and is not advertised as epoch-bound provenance.

A logical mailbox observation records bounded qualification and coverage data,
such as current UIDVALIDITY, observation time, highest covered UID/range, and
whether the relevant query domain is complete. These are metadata-index facts,
not fields promised by mailbox LIST.

## Coverage and Exactness

An exact total or absence conclusion may come from the projection only when:

1. account and logical mailbox match;
2. current UIDVALIDITY matches the projected epoch;
3. freshness is within configured policy;
4. coverage is complete for the requested filter and range;
5. no stale marker overlaps the requested domain.

Otherwise the service queries IMAP, returns a provider-qualified result, and
updates the projection only with evidence actually observed. Partial scans,
bounded windows, failed refreshes, or interrupted fetches never delete rows by
absence and never produce an exact total claim.

Every mailbox state observation, including the start and final stability check
of a snapshot or UID delta, starts with `SELECT`. A failed `SELECT` fails the
observation. Use `EXISTS` as the message count (including zero) and read
`UIDVALIDITY` and `UIDNEXT` from the response codes, not flags or free text.
If all three are present, skip `STATUS`. Otherwise request `STATUS (UIDVALIDITY UIDNEXT MESSAGES)` to
fill missing fields only. The selected count wins even if `STATUS` omits
`MESSAGES` or reports a different count; a valid count from at least one
command is required. If both commands supply `UIDVALIDITY` or `UIDNEXT` and
disagree on either, fail the observation. A UID field omitted by both stays
unknown; it is not replaced with `max(uid) + 1` or a hash of the UID set.
`SELECT` can reset the session-relative `\Recent` status without changing
`\Seen`. Some servers, including the reported NetEase IMAP responses, omit
`UIDNEXT` and answer `UID SEARCH` with an empty set. The coverage rules below
handle that response shape on every host.

When `UIDNEXT` or `UIDVALIDITY` is unknown, mailbox membership for a snapshot
comes from `UID FETCH 1:* (UID)`, not from `UID SEARCH`. With both fields
present, use `UID SEARCH ALL` unless its validated result contains more UIDs
than the observed message count. In that case read the mailstore UID inventory
using bounded sequence-number `FETCH` batches; each inventory row must identify a
unique UID and an unrepeated sequence number within its batch. A zero count
requires no inventory command. The inventory may contain gaps left by expunged
messages. An exact result requires the inventory length to equal the observed
message count, every UID to lie in the IMAP range, and header plus
`INTERNALDATE` evidence for every inventoried UID, all inside the existing row,
byte, and time bounds. A short inventory, a failed batch, or a mailbox above
the snapshot ceiling is incomplete. It is not reported as an exact empty page.

When `UIDVALIDITY` is unknown, rows from another observation are not reused.
Retained refresh rows and a complete projection are both ineligible. The fresh
read may still return an exact result when the coverage rules above hold. That
observation is not stored as a reusable projection, because there is no provider
epoch to qualify on a later read. A mailbox reset that reissues the same UID
numbers therefore cannot return the previous subjects, senders, or Message-IDs.

A stored projection is reusable only when the current `UIDVALIDITY`, `UIDNEXT`,
and message count are all present and match the stored qualification.
Append-only extension requires those same provider fields and remains limited
to UIDs above the highest cached UID. The extension is complete only when the
provider message count equals the cached count plus those new UIDs and
`UIDVALIDITY`, `UIDNEXT`, and message count remain stable during the fetch.
`UIDVALIDITY` changes, deletions, gaps, a missing `UIDNEXT`, and a merged row
count above the snapshot ceiling fall back to a full bounded refresh. Partial
windows are not extended by that append-only path, because they are not a
prefix of the mailbox. A full refresh may resume from a partial same-epoch
window only when both observations carry the same provider `UIDVALIDITY`. The
retained rows are discarded when that value is missing or different. The
refresh fetches only UIDs still missing from the newest retained rows, and it
may mark the merged window complete when the message count, `UIDVALIDITY`, and
per-row evidence prove full coverage. Until that proof exists the rows stay
partial and cannot answer an exact total.
The snapshot ceiling defaults to 1,000 rows and is overridden by
`MCP_EMAIL_SERVER_METADATA_SNAPSHOT_ROWS` (an integer from 1 through 100,000).
A full refresh fetches that window newest-first. Each batch uses
`MCP_EMAIL_SERVER_METADATA_REFRESH_TIMEOUT_SECONDS` (default 60 seconds, from 1
to 3600) and `MCP_EMAIL_SERVER_METADATA_HEADER_BUDGET_BYTES` (default 4 MiB,
from 64 KiB through 64 MiB). `MCP_EMAIL_SERVER_METADATA_REFRESH_BATCH_SIZE`
(default 100, from 1 through 1000) is additionally capped so one batch of
maximum-size headers fits that budget. A failed batch stores the newest rows
already fetched as a partial snapshot. Connection establishment also has its
own refresh timeout, including cancellation cleanup. IMAP command timeouts must
honor the applicable refresh or ordinary provider budget rather than a shorter
library default. A timed-out or cancelled metadata command discards the
connection without waiting for logout; normal logout is bounded and releases
the transport on failure. A failed refresh logs the
causal exception class and at most 20 function-name/line-number traceback
locations, omitting exception text/chains, source lines, paths, and locals even
with diagnostic sinks. It then follows the existing legacy fallback or managed
fail-closed rule. The log is operational; the client-facing error stays the
sanitized provider failure.

Tag filters accept configured semantic names only, resolve them to provider
keywords, and issue IMAP `KEYWORD` search before sorting and pagination. `all`
requires every resolved keyword; `any` builds the exact nested IMAP `OR`
predicate. Name matching is ASCII-case-insensitive and unknown requested tags
fail before provider access. The projection never answers a tag-filtered query
because external clients may mutate keywords without changing UIDNEXT or message
count.

Metadata datetime boundaries are timezone-aware absolute instants. Any valid UTC
offset is normalized to UTC; an offset-free value fails before account authority
or provider access. `since` is inclusive and `before` is exclusive, forming the
interval `[since, before)`. Filtering and ordering use IMAP `INTERNALDATE` as the
authoritative provider timestamp. The public metadata `date` remains the RFC 5322
message-header value and can differ from `INTERNALDATE`.

Base IMAP `BEFORE` and `SINCE` disregard the time and timezone components of
`INTERNALDATE`, so they are conservative pushdowns rather than exact datetime
predicates. The provider widens their calendar dates enough to include every
accepted `INTERNALDATE` offset, fetches `INTERNALDATE` for the bounded
candidates, and reapplies the exact interval before total calculation,
ordering, and pagination. At a representable datetime edge where a widened date
cannot be formed, the provider omits that coarse criterion and relies on the
exact residual predicate. Candidate or evidence limits fail explicitly rather
than returning an approximate total or partial page.

## Metadata Query Flow

For subject, from, and to search, an explicit legacy `imap_search_mode` setting
wins over `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE`. Both accept `server` or `local`.
With neither set, trim whitespace and trailing dots from the IMAP host and
compare it case-insensitively. Only `imap.qiye.aliyun.com` and Alibaba's
legacy `imap.mxhichina.com` select `local`; all other hosts select `server`.

```mermaid
flowchart TD
    Q[Validate bounded query] --> A[Read current account snapshot]
    A --> M[Qualify mailbox at provider]
    M --> V{UIDVALIDITY matches?}
    V -- no --> X[Invalidate old epoch]
    V -- yes --> C{Fresh complete coverage?}
    X --> P[Bounded provider search/fetch]
    C -- yes --> D[Bounded index query]
    C -- no --> P
    P --> R{Candidate count within ceiling?}
    R -- no --> E[Bounded limit error]
    R -- yes --> F[Fetch bounded metadata batches]
    F --> U[Commit projection observation]
    U --> O[Return bounded result]
    D --> O
```

Provider candidate identifiers are canonicalized, deduplicated, sorted where
required, and rejected above a strict ceiling before metadata fetch. Basic IMAP
SEARCH has the documented pre-cardinality residual: it receives a command
deadline and its complete UID response is size/count checked immediately before
any further work.

An IMAP `BAD` reply to the live listing's `UID SEARCH` returns a sanitized
`search_rejected` error without retry. Other failures keep their existing
classification, including `BAD` from snapshot `UID SEARCH ALL` and delta
`UID SEARCH UID ...`.

On the live listing path, an `OK` sender or `INTERNALDATE` FETCH may omit
untagged rows for search candidates that no longer exist (RFC 3501 §6.4.8).
Log the omitted count without UIDs or message data and exclude those candidates
before filtering, sorting, and pagination. A non-`OK` command, a malformed row,
a missing field in a returned row, or an unrequested or duplicate UID fails the
observation. Read UID and the requested data from top-level FETCH attributes;
well-formed extension attributes do not affect the result. Accept both atom and
quoted `FROM` section names and a UID arriving after the header literal.
For an `ALL` query, an entirely omitted sender fetch fails if `SELECT` reported
positive `EXISTS`. The same check applies to `INTERNALDATE` only when no sender
allowlist is active; the date fetch over allowlisted UIDs can legitimately return
no rows even while other messages exist. Every UID selected for the final page
still requires a header row. Snapshot and delta coverage still require header
and `INTERNALDATE` evidence for every inventoried UID.

Headers, address lists, subjects, snippets, flags, provider errors, and aggregate
serialized results each have limits. RFC 5322 To and Cc fields are parsed as
structured address fields rather than split on commas, so quoted display names
and group syntax preserve and flatten their actual mailbox entries. Oversized
fields are rejected or truncated with an explicit marker according to their
contract; silent unlimited copying is forbidden.

Every IMAP SEARCH criterion preserves caller text without changing its semantics.
ASCII values use an atom/astring only when permitted by the complete IMAP
grammar and otherwise use a quoted string with exact quote and backslash
escaping. Non-ASCII values use synchronizing UTF-8 literals with `CHARSET UTF-8`
unless the account resolves quoted mode. Each literal waits for its own
continuation, and a definitive rejection sends no remaining literal bytes.
Quoted mode sends the same charset with one quoted UTF-8 string per value,
escapes `"` and `\`, and rejects CR or LF before the command is written.
The process default is `auto`: host `imap.qq.com` uses quoted mode because that
server mis-parses the synchronizing literal, and every other host keeps the
literal. An account field or `MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH` may force
`literal`, `quoted`, or `auto`. ASCII-only searches still omit `CHARSET`.
Cancellation, timeout, or transport failure while a synchronizing command is in
flight aborts the connection because its framing can no longer be reused safely.
IMAP dates use fixed English month tokens and never depend on the process locale.

## Body Retrieval

Body reads:

- accept a bounded non-empty identifier collection, with a public maximum of 500
  and potentially stricter aggregate limits;
- preserve caller order and return per-item typed outcomes;
- use IMAP PEEK semantics and do not mark messages read as a side effect;
- enforce a running UTF-8 body-byte budget in the provider adapter before each
  result is retained, then independently revalidate per-message and aggregate
  bytes at the application response boundary;
- when `include_html` is true, select decoded, nonblank `text/html` parts for
  `html_body`, independently of the plain-text body window and link selection.
  Prune attachment, `message/*`, and `multipart/encrypted` subtrees. In
  `multipart/related`, visit only the first child matching `start`, or the first
  child if `start` is absent; an unmatched `start` yields nothing. In
  `multipart/signed`, visit only the first child. In `multipart/alternative`,
  try direct children in reverse order and select the first subtree that yields
  nonblank HTML; skip empty candidates and use only the selected subtree. Visit
  the children of other multipart containers in MIME order;
- return one selected part exactly as decoded. For multiple parts, concatenate
  the exact decoded strings in MIME order with `"".join(parts)`, without
  sanitizing or normalizing them. Count UTF-8 bytes as the parts are consumed;
  omit `html_body` if it was not requested, no eligible part exists, any selected
  part cannot be encoded as UTF-8, the combined size exceeds 1 MiB, or the
  message has a recognized OpenPGP/MIME status. An encoding or size failure
  after selection omits the whole field without truncating it or falling back
  to another alternative. Keep the email item and plain-text body. The 1 MiB
  limit applies separately to each returned body format; count both toward the
  50 MiB aggregate body budget and serialized result limits;
- expose ordered `{text, url}` observations from HTML body anchors, even when
  plain text supplies the body; only the root selected by `start` (first child
  when omitted) contributes links inside `multipart/related`. Preserve the
  trimmed href without base URL resolution, keep the first eligible anchor for
  each exact href, and keep links independent of the body window;
- count serialized email entries, including links, before retaining each row
  in the provider batch; keep the final complete serialization limit at the
  application response boundary;
- expose nullable `In-Reply-To` and `References` observations only in the
  full-content response, not metadata listing or the SQLite projection;
- return each parsed thread header as one decoded, unfolded string with folding
  spaces and tabs normalized to a single space; missing or whitespace-only values
  become null, duplicate invalid headers use the parser's first observation, and
  malformed non-folding controls remain untrusted observations that compose
  validation may reject;
- do not claim Message-ID-list syntax validation or silently truncate a chain;
- limit each returned thread header to the shared 64 KiB header ceiling and count
  both toward the 4 MiB aggregate returned-header budget, enforcing the running
  budget before provider-adapter retention and revalidating it at the application
  response boundary;
- expose selected top-level headers from the same full-message PEEK, without
  an additional provider request. Omitted or null `include_headers` selects
  `Authentication-Results`, `Received`, and `Reply-To`; an explicit list replaces
  the default,
  and an empty list disables the projection. Accept up to 32 field names of 1–128
  RFC 5322 field-name characters and match them case-insensitively;
- return matching occurrences in an ordered `headers` list of `{name, value}`
  pairs, preserving source order, repeats, and field-name case. Values are
  unfolded source text without encoded-word decoding or byte-for-byte fidelity.
  Omit `headers` when there are no matches. These are untrusted observations;
  the caller owns the trust boundary for each receiving gateway;
- bound the projection to 256 occurrences per message and 64 KiB of UTF-8 per
  name/value pair. Count them toward the existing 4 MiB aggregate header budget
  and fail explicitly on overflow rather than returning incomplete evidence.
  Metadata and SQLite do not receive these headers;
- prune an entire MIME attachment subtree, including every encapsulated
  `message/rfc822` part, so a forwarded message body is never promoted into the
  containing message body;
- decode text parts independently and fall back to UTF-8 with replacement for an
  unknown or invalid declared charset, so one bad part cannot hide the rest of a
  readable message;
- resolve GB2312 charset labels to GB18030 as the WHATWG Encoding Standard does,
  in both MIME bodies and RFC 2047 encoded words (only A1A4 and A1AA change
  meaning, to their WHATWG code points), and decode `gbk`/`big5` bodies with the
  declared codec first and GB18030/Big5-HKSCS only after it fails, so text that
  strict GBK or Big5 decoding accepts is never changed; `gbk`, the Windows code
  page names, and `big5` keep their strict codec;
- sanitize decode/parser errors and never persist bodies, thread headers from
  full-content reads, or raw MIME in SQLite.

Marking read is a separate mutation under spec 07.

Metadata and content report `to` and `cc` from their respective headers. Only
content parses the MIME tree and returns attachment filenames and selectors;
metadata's `has_attachment` input is a MIME heuristic, not attachment inventory.
The projection stores To separately and To followed by Cc in its existing
recipient list. Reuse only rows that have both consistent observations, reading
older rows without separate To evidence from IMAP before using their addresses.
Content additionally reports optional `bcc` and untrusted `reply_to` (a reply
target candidate, not a value to copy into an outbound Reply-To), observed system
`flags`, and `has_html` even when HTML is not returned.

An opaque `rev1_` token is the unpadded base64url encoding of canonical JSON
binding the account's non-secret identity/endpoint fingerprint, canonical
mailbox, SELECT UIDVALIDITY, requested UID, live draft state (`\Draft` without
`\Deleted`), and SHA-256 of the exact observed RFC 822 literal. Use short keys and full
base64url-encoded SHA-256 digests. A UID-bound FETCH
must associate the flags and bytes with that UID; conflicting later flag
observations invalidate the evidence. Omit the revision for non-drafts and
when any required observation, such as UIDVALIDITY, is unavailable. Derive it from the existing SELECT and FETCH, with
no extra IMAP round trip or metadata migration. Tokens are observations, not
permissions or approval records. Spec 07 owns preflight and effects, including
when a draft write can return the revision of the stored literal. A write-receipt
candidate UID is only a locator; use a fresh content read and verify its
Message-ID and content before using the observed revision.

### Direct calendar event observations

Full content reads may add structured `VEVENT` observations from direct
`text/calendar`, `application/ics`, `text/x-vcalendar`, and leaf `.ics` MIME
parts in the same authorized message read. Reuse the attachment-pruning MIME
traversal: exclude encapsulated `message/*` parts and do not enter multipart
attachments.
Keep body selection and the attachment namespace unchanged. Do not extract
calendar observations for metadata, indexing, attachment retrieval, or forwarding.

Prefer inline events to attachment copies. Preserve source order within each
priority and keep the first event per `(UID, RECURRENCE-ID)` when UID is present,
or per matching normalized observation otherwise. Calendar-level `METHOD`
takes precedence over the MIME `method` parameter. Normalize `METHOD`, `STATUS`,
and `PARTSTAT` tokens to uppercase. Read event properties only from the event
itself, never from alarms or other nested components. Preserve TZID labels and
recurrence rules without interpreting them. Only unescape `SUMMARY`, `LOCATION`,
and `DESCRIPTION` as iCalendar text. Treat them as absent when blank and
preserve non-blank description content up to its character budget. Treat DNS
label encodings as unsupported MIME charsets and decode those parts with UTF-8
replacement.

Extract distinct HTTP(S) meeting URL observations without accessing them.
Prioritize dedicated conference and `URL` properties, followed by links in
`LOCATION` and `DESCRIPTION`. Preserve source order within each group. Calendar
fields are untrusted data and do not authorize calendar actions.
Skip parts above 1 MiB after transfer decoding; cap the output to 20 events per
message, 50 attendees and 20 URLs per event, and 1,000 characters per scalar or
list entry. Omit URLs above the character limit to avoid modifying destinations.
Cap each description at 4,000 characters, including `...[TRUNCATED]` when cut.
Include the observations in the existing serialized result budgets.

### Local OpenPGP/MIME reads

Only the three focused content and attachment read tools MAY use an ephemeral
decrypted content view, after sender authorization and raw message bounds, when
spec 04 policy enables it and the request originates in the local bounded stdio
adapter. A top-level RFC 3156 `multipart/encrypted` with OpenPGP protocol must
have precisely the Version 1 control part and octet-stream data part; the name
and transfer encoding are not the decryption selector. Wrapped and other
protocols retain their original behavior. GnuPG runs locally without pinentry,
with bounded output, diagnostic bytes and time, and is killed/reaped when work
is interrupted. Only completed integrity-protected decryptions are usable.

The decrypted MIME tree supplies the body, attachment namespace, and calendar
observations. The
outer headers remain the sole source for sender filtering, metadata, selected
headers and threading; no detached signature is reported as verified. A signed
container contributes only its signed subtree. Decrypted HTML contributes text
without extracting link targets. Decrypted calendar observations leave
`meeting_urls` empty while preserving the ordinary text fields.
`get_emails_content` reports `decrypted`,
`disabled`, or `unavailable` as `pgp_status` for recognized PGP/MIME envelopes;
other messages omit the field. Disabled or unavailable body reads return the
original view and keep ordinary mark-as-read semantics. With decryption enabled,
attachment reads that cannot decrypt fail instead of falling back by filename.
All existing result limits and attachment authorizations still apply.

Decrypted content and derived fields MUST NOT enter the metadata projection,
logs, or automatic result spills. An oversized result with a decrypted item
fails with a bounded limit error. Explicit authorized attachment downloads may
materialize plaintext through the existing secure artifact workflow. Compose,
forward, metadata/search and general protocol workflows never decrypt.

## Attachment Retrieval and Destination Selection

Attachment materialization is an explicit local filesystem effect. The caller
may supply an exact destination path. Compatibility requires preserving an
explicit path; the service MUST NOT silently rewrite it into an approved
workspace, rename it, or append a provider filename.

When the caller omits the destination, the local artifact adapter resolves the
current user's Downloads location and uses an `mcp-email-server` subdirectory
beneath it, creating that child with private permissions when absent. It
derives a bounded safe leaf name from the selected attachment name and adds a
cryptographically random suffix before filesystem
preflight. Provider-controlled path components, traversal, device names, and
platform-invalid characters are never used verbatim. The resolved absolute path
is fixed before provider construction and is used unchanged for the later write.
Failure to resolve or validate the default directory fails before provider work;
the adapter never weakens its platform profile or falls back to the process
working directory.

The effect is permitted only when:

1. attachment retrieval is explicitly enabled by current policy;
2. account authority and policy are freshly revalidated;
3. account, mailbox, message, and MIME part identifiers are valid and bounded;
4. declared and actual bytes fit per-attachment and aggregate ceilings;
5. filesystem capability preflight succeeds before provider fetch, so an
   unsupported destination cannot trigger download or decode work;
6. the provider never receives or interprets the local path;
7. every existing path component and final target passes platform no-follow
   checks while pinned against deletion/replacement where the platform permits;
8. symlink, Windows junction/mount/provider reparse point, non-regular target,
   unsafe ownership/permissions or DACL, unexpected hard link, directory
   substitution, and replacement races are rejected;
9. bytes are written with private owner access using an atomic/no-clobber
   strategy consistent with the declared overwrite contract;
10. final identity, type, owner, permissions or DACL, link count, and size are
    revalidated before success is returned.

On Windows this effect is supported only on local fixed NTFS storage under spec 08.

It creates a random same-directory sibling exclusively with a protected private
DACL, writes through a held non-reparse handle, calls
`FlushFileBuffers`, and replaces with
`MoveFileExW(MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)` when overwrite
is allowed. `MOVEFILE_COPY_ALLOWED` is forbidden. The target is reopened with
reparse traversal disabled and must have the temporary object's recorded volume
serial/file-index identity and expected size. Failure before replacement
preserves an existing target. Cleanup deletes only a verified object created by
the operation; a crash remnant is eligible only for the bounded prefix-, owner-,
DACL-, type-, and identity-validated cleanup in spec 08.

The result reports the exact explicit or resolved destination in a bounded
local-only response. Logs and remote/provider errors do not include it. Partial
files are removed when their identity can be proven; otherwise the operation
returns a bounded cleanup warning without deleting an unverified path.

Attachment lookup MUST use the same attachment-root traversal as body retrieval:
include a named top-level single-part attachment and prune attachment subtrees.
A nested file inside an attached message or multipart entity MUST NOT shadow an
outer listed filename. Without an `attachment_id`, exact filenames take precedence
over NFC-normalized fallback matches; identical duplicate names retain first-match
ordering.

`get_emails_content` retains its `attachments` filename list. Only when
`include_attachment_details` is true, also return `attachment_details` with one
entry per listed filename, in the same traversal order (including duplicates).
Each entry has `attachment_id`, `filename`, `mime_type`, and the untrusted MIME
`content_id` header value if present. The Content-ID is observation metadata,
not a selector. MIME body leaves, unnamed attachment roots, and descendants of
attachment roots do not consume attachment IDs. Details count toward the same
aggregate header and serialized-result budgets as the rest of the content result.

An ID encodes the MIME view (`outer` or `decrypted`) and the one-based listed
attachment ordinal (for example `outer:2`). It is scoped to the same account,
mailbox, UID and MIME view. Both attachment tools accept the optional ID with the
required `attachment_name`, which is also used for download destination preflight.
Omitting the ID or passing JSON `null` uses filename-only lookup. When an ID is
supplied, the selector MUST match the current MIME view, an
existing listed attachment, and its exact filename. A malformed or unmatched
selector fails without falling back to filename lookup or materializing bytes.

Leaf attachments return decoded payload bytes. A `message/rfc822` attachment
exports its encapsulated message without the wrapper; a named multipart
attachment exports its content headers and complete MIME tree without outer
mail envelope headers. Structured exports use CRLF and may normalize MIME
serialization rather than promising byte-exact wire preservation.

`get_attachment_content` shares the same MIME lookup, sender allowlist, and
current account authority as attachment materialization, but performs no
filesystem write. It has the independent `enable_attachment_content` policy,
which defaults to `false` because the default product mode is a local client with
filesystem access. Operators of ChatGPT apps and other clients without a shared
filesystem enable it explicitly. The tool returns one content-only MCP embedded
blob resource with filename metadata, MIME type, exact size, an opaque response
URI, and the original decoded bytes. The blob appears exactly once and the
canonical complete MCP result must fit the existing global serialized-result
ceiling; there is no second configurable or attachment-specific inline limit.

## Index Writes and Failures

Projection writes occur after provider reads and outside provider sessions when
possible. In both modes, a validated provider-qualified result remains usable if
subsequent projection persistence fails; the response adds the fixed bounded
`projection_write_failed` warning without exception detail. Projection open/read
failures before usable provider evidence still follow the mode-specific
fail-closed/fallback rules. Busy, corrupt, insecure, or incompatible index state
never causes fabricated cached data or legacy-mode fallback.

Retention limits rows, header bytes, accounts/mailboxes per maintenance pass,
and deletion batches. Rebuild affects only projection tables and never managed
catalog authority or secret binding state.

## Acceptance Criteria

1. Mailbox discovery is bounded by count and aggregate bytes and exposes only
   name, delimiter, and attributes.
2. UIDVALIDITY changes prevent prior-epoch rows from answering current queries.
3. Exact totals require fresh qualified complete coverage; partial absence never
   deletes or proves absence. Datetime-filtered totals and pages apply the exact
   timezone-aware `[since, before)` interval to `INTERNALDATE` evidence for every
   remaining candidate after conservative IMAP date search and before ordering
   or pagination. Live listings drop omitted FETCH rows, reject malformed rows
   and contradictory empty fetches, and compute totals after those checks.
   Qualification and snapshot/delta stability checks use `SELECT` first, and
   only missing fields trigger `STATUS`. `EXISTS` wins over `MESSAGES` and
   catches expunges even when the `STATUS` count is stale. Snapshot refresh
   switches to the bounded sequence inventory when SEARCH exceeds the observed
   count, and still requires evidence for every inventoried UID. Live listing
   SEARCH `BAD` alone maps to `search_rejected`, without retry or raw detail.
4. Candidate UID count, fetch batches, headers, bodies, parser work, errors, and
   serialized results have enforced ceilings, including direct service calls.
5. Body reads use PEEK, preserve input order, and return per-item outcomes for up
   to the documented limit without persisting content or reply-thread headers;
   tests cover present, absent, whitespace-only, folded, duplicate, malformed,
   per-field, and aggregate `In-Reply-To`/`References` behavior.
6. Attachment tests cover explicit enablement, exact explicit-path
   preservation, default Downloads/application-child resolution, safe
   randomized leaf naming, size limits, capability preflight before provider
   work, symlinks, Windows junctions and other reparse points, hard links,
   non-regular targets, permissions/DACLs, no-clobber/overwrite, concurrent and
   crash-boundary replacement, validated partial/stale cleanup, final identity,
   and absence of path leakage to provider. Windows filesystem cases run on real
   NTFS rather than mocks alone.
7. Projection failure cannot turn known provider read evidence into a false mail
   failure, and rebuild cannot alter catalog or credential state.
8. Interoperability tests cover quoted and grouped address fields, attachment
   subtree pruning, unknown MIME charsets, GB18030 decoding of GB2312 labels in
   bodies and encoded words, strict-first GBK/Big5 body fallback without
   regressing strictly decodable text, all English IMAP month tokens, exact
   ASCII astring escaping, multi-literal UTF-8 SEARCH continuations and failure
   framing, LIST completion filtering and literal lengths, and case-insensitive
   special-use attributes.
9. Metadata and content return every non-system provider keyword plus configured
   semantic names, preserve unknown keywords, and implement exact
   pre-pagination `all` and `any` filtering for semantic-name inputs.
10. Embedded attachment content preserves filename, MIME type, size, opaque URI,
    and bytes exactly once; its independent default-off policy and global
    serialized-result ceiling are proven without writing a local file. Opt-in
    attachment details preserve list order; explicit selectors fetch each of
    several identically named parts via both tools and never fall back to a name
    match when invalid or inconsistent with the current view.
11. Non-ASCII SEARCH defaults to `auto`: synchronizing UTF-8 literals on every
    host except `imap.qq.com`, which uses quoted UTF-8 strings. Explicit
    `literal`, `quoted`, and `auto` overrides remain available. Quoted mode
    escapes quotes and backslashes and rejects CR/LF. The metadata snapshot row
    ceiling stays 1,000 unless `MCP_EMAIL_SERVER_METADATA_SNAPSHOT_ROWS` sets a
    validated larger bound. A full refresh is batched newest-first. Each batch
    has its own refresh timeout and header budget, both configurable and
    defaulting to 60 seconds and 4 MiB. A failed batch persists the newest
    fetched rows as a partial snapshot, a later refresh can turn that same
    epoch into a complete snapshot, and a partial snapshot is never treated as
    complete. Refresh failures retain only the causal exception class and
    value-free traceback locations. Retained rows cannot cross UIDVALIDITY,
    and connection establishment is bounded by the refresh timeout. A complete
    same-UIDVALIDITY projection can be extended from UIDs above its high-water
    mark only when count and stable-state evidence prove an append-only change.
    Snapshot progress is logged at INFO: partial row counts, a complete
    message count, or the number of UIDs an append-only sync added.
12. Subject, from, and to header search supports explicit `server` and `local`
    modes. The legacy account field `imap_search_mode` overrides
    `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE`; when both are unset, the exact hosts
    `imap.qiye.aliyun.com` and `imap.mxhichina.com` default to `local` after
    trimming whitespace and trailing dots and comparing case-insensitively.
    Other hosts default to `server`. An empty SEARCH result does not switch modes.
    `server` sends the predicates to IMAP SEARCH. `local` answers only a
    subject, from, and/or to predicate from a qualified complete projection
    when the provider `UIDVALIDITY` and `UIDNEXT` match it, and otherwise from
    a bounded fresh UID and header read. Matches are case-insensitive
    substrings of decoded header text, including RFC 2047 encoded words. To
    matches the To header only; the response reports To and Cc separately. An unknown To
    field in older rows is distinct from a known empty To list. Complete cache
    hits and append-only merges must have this evidence for every returned row; otherwise a bounded refresh refetches rows missing it.
    Body, text, date, flag, tag, and attachment predicates stay on
    IMAP SEARCH. Combining one of those with subject, from, or to in `local`
    mode fails before provider access. Incomplete local coverage, or a local
    read past the row, byte, or time bound, is `query_too_broad` and does not
    fall back to IMAP SEARCH or to an exact empty page. An omitted `UIDNEXT`
    stays unknown and coverage uses the UID inventory, including gaps. An
    omitted `UIDVALIDITY` stays unknown, does not reuse rows across
    observations, and still allows one fresh read to be exact when coverage
    is complete. A valid observed message count is required. A partial snapshot
    never supplies an exact filtered total.
13. Content header tests cover defaults, custom selection, explicit opt-out,
    case-insensitive matching, folded and repeated fields in message order,
    exclusion of attached-message headers, and bounded results.
14. Calendar read tests cover direct MIME types, inline precedence, recurrence
    exceptions, component and attachment isolation, character decoding and
    unfolding, URL and field bounds, forwarding parity, and decrypted no-spill
    behavior.
15. Opt-in HTML body tests cover untouched single-part markup, ordered
    concatenation across inline attachments, MIME pruning, last eligible
    alternative selection (including empty candidates), and whole-field omission
    without fallback on UTF-8 encoding or combined byte-limit failure. Cover
    plain-text and link independence, batch bounds, and OpenPGP/MIME isolation.
