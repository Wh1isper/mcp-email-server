# 07. Mail Mutations and Provider Effects

## Effect Model

Mail mutations cross authority boundaries. SQLite cannot make an IMAP or SMTP
effect atomic with local persistence. Each workflow therefore identifies its
independent provider effects, revalidates authority before each, records the
available protocol evidence, and returns per-target success, failure, unknown,
or success-with-warning.

Mutation grants default to the fixed five read/write classes, not deny-by-default;
configuration inheritance is owned by spec 04. The management UI exposes no mail
mutation route. The static MCP catalog does not change with effective grants.

| Class      | Effects authorized                                                                                                               |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `draft`    | `save_draft` only: append composed MIME to the resolved draft mailbox with fixed `\Draft` flag                                   |
| `organize` | mark-read/unread, approved flags and semantic tags, move, archive, mailbox creation; also required for the forwarded source mark |
| `delete`   | explicit delete and its UID-scoped deletion/expunge effects                                                                      |
| `send`     | send/forward SMTP submission and narrowly their successful-message Sent copy                                                     |
| `append`   | general `save_to_mailbox`, including caller-selected mailbox and flags                                                           |

Organization may use deletion only as a scoped move fallback; it MUST NOT
perform unrestricted expunge or expose generic delete capability. A compose
request cannot turn `draft` into arbitrary APPEND by naming a mailbox or flags.
Read-only (`[]`) blocks all these effects, including `mark_as_read=true` on body
reads; ordinary reads remain available under the existing sender constraints.

## Explicit Protocol Execution

The separately enabled protocol channel (admission in spec 04, MCP interface in
spec 10) supplements rather than changes the focused workflows below. It owns
one authenticated IMAP or SMTP connection per call and executes commands in
order. No sessions, mailbox selection, or SMTP transactions persist across
calls. Authentication, TLS negotiation, and cleanup remain server-owned.

The executor preserves native protocol semantics, including broader destructive
effects explicitly authorized by the advanced-access flag. It does not create
mailboxes implicitly, compose MIME, save Sent copies, invent per-UID outcomes,
or implement MOVE fallbacks. It uses supported protocol-library commands with
small state/response/literal adapters, not arbitrary Python dispatch or a new
scripting runtime. HELP performs no provider work.

Recheck admission and account connection identity before each command and before
DATA/APPEND payload submission. Stop at the first rejection, policy change,
timeout, cancellation, unexpected continuation, or receive/result limit. Retain
earlier command evidence and mark subsequent commands not attempted. Never
retry automatically or claim rollback. Discard interrupted/unsynchronized
connections. Cleanup never issues CLOSE or EXPUNGE implicitly; an explicit
caller CLOSE retains its destructive protocol semantics.

Invalidate the selected account's metadata coverage before sending user commands
and again after execution/interruption. Initial invalidation failure prevents
execution; final invalidation failure adds a warning without changing acknowledged
provider outcomes. This conservative approach avoids guessing affected mailbox
sets and does not claim isolation from concurrent readers.

## Common Mutation Pipeline

For each target, in caller order:

1. validate all request and aggregate limits;
2. read and validate the current account, mailbox, effective mutation grant, and
   other policy; repeat these checks freshly at each independent effect boundary;
3. qualify current provider state and required capability;
4. check cancellation before the effect begins;
5. resolve only the required selected-account secret and construct the provider;
6. execute one bounded provider effect;
7. classify protocol evidence without guessing;
8. update or invalidate the metadata projection in a separate local phase;
9. preserve provider success if projection work fails, adding a bounded warning.

Independent targets continue or stop according to the documented per-tool
policy, but already completed effects are never rolled back fictionally. Results
preserve input order.

## Public Numeric IDs

Existing public message IDs identify one canonical positive decimal ASCII mailbox
UID for compatibility. Zero, leading zero, non-ASCII digits, signs, UID ranges or
sets, control characters, and values above the IMAP UID limit are rejected before
provider access. The low-level provider entry repeats that validation before
opening IMAP as defense in depth. IDs do not carry the UIDVALIDITY observed during
a prior listing. Before a
mutation the service selects the current account/mailbox, obtains current
UIDVALIDITY where feasible, and avoids using stale projected placement as proof.
It does not claim to detect every listing-epoch race. An epoch-bound public
identifier requires a future versioned contract.

## Flags and Read State

`set_email_flags` changes one bounded list of UIDs with exactly one operation,
`add` or `remove`, and one non-empty unique flag list. The public mutable set is
limited to `\Seen`, `\Flagged`, `\Answered`, and `\Draft`. `\Recent` is
server-controlled, provider-specific keywords are outside the portable
contract, and `\Deleted` remains exclusively owned by the scoped
`delete_emails` workflow.

The provider issues one UID-scoped `+FLAGS.SILENT` or `-FLAGS.SILENT` command per
target, preserving caller order and per-UID evidence without claiming
multi-target atomicity. Mark-read remains a focused MCP workflow and delegates
to the same implementation as adding `\Seen`; removing `\Seen` provides the
explicit mark-unread operation. Body reads do not mutate flags unless their
separate `mark_as_read` option requests the focused workflow. Tagged protocol
completion produces individual success, failure, or unknown outcomes, and an
ambiguous effect is not retried automatically.

`set_email_tags` is the separate provider-keyword workflow. Inputs use
configured semantic names only; every requested tag must exist in the current
account configuration and have `writable=true`. Name matching is
ASCII-case-insensitive and non-writable is the safe per-tag default. The request
selects exactly one idempotent operation, `add` or `remove`, and a non-empty
unique semantic-tag list. The provider issues one UID-scoped `+FLAGS.SILENT` or
`-FLAGS.SILENT` command per target with only the resolved provider keywords.
Unknown provider keywords, read-only configured tags, and all standard system
flags are untouched. The workflow retains input-aligned per-UID outcomes,
sender-policy behavior, timeout/ambiguity evidence, current-authority checks,
and projection invalidation. It makes no mailbox-wide or multi-target atomicity
claim.

## Save Draft

`save_draft` is an independent MCP tool sharing the common MIME composition and
APPEND implementation with `save_to_mailbox` and Sent-copy saving. It requires
`draft`, not `append` or SMTP capability. Its compose fields allow an explicit
empty recipient list and optional CC/BCC, subject, body, attachments, and threading
headers. All supplied recipients require the existing recipient policy; no
recipients is a valid draft even with an empty allowlist. Attachment preflight
and reads occur only after account and policy authorization.

It exposes no target mailbox or flags. Resolve the account's optional
`drafts_mailbox` or exactly one special-use `\Drafts` mailbox (spec 04); apply
only the fixed `\Draft` flag. Do not guess `Drafts`, create a mailbox, or use
general APPEND grants as a fallback. Revalidate the effective `draft` grant and
current account/destination authority before APPEND. Return the same APPEND
success, assigned-UID/unknown-placement, and ambiguity semantics as the shared
append implementation. No operation journal or approval token is required.

After acknowledged APPEND, `save_draft` keeps the assigned UID if the response
supplies one valid unambiguous `APPENDUID` and it does not contradict a known
SELECT UIDVALIDITY. With a matching observed epoch it tries a size-bounded
`BODY.PEEK[]` read in the same session, respecting incoming sender restrictions.
Return a usable revision only from actual stored bytes after identity and
integrity verification below. A failed, blocked, or timed-out post-write
observation does not undo an acknowledged write. If no revision is available,
read the assigned UID before editing; without a UID, match the `message_id` in
the resolved mailbox and confirm it by reading. Never repeat the acknowledged
write to obtain this evidence. General APPEND and automatic Sent-copy saves do
not perform this draft verification.

## Revise and Submit Drafts

`update_draft` requires `draft` and `delete`; `send_draft` requires `send` and
`delete`. Neither accepts a mailbox or flags. Resolve Drafts as for `save_draft`.
Check incoming sender authority, the account and mailbox, SELECT UIDVALIDITY,
UID, live draft flag and exact raw digest (spec 06). Mismatch is a conflict.
Never replay an uncertain effect. Reject overlapping lifecycle operations for
the same account and UID within a server process. External clients and other
server processes do not share this lock; IMAP does not provide a conditional
compare-and-swap across the verification and mutation commands.

`update_draft` patches an identified plain, HTML, alternative, or related body,
including those wrapped in mixed attachments. Keep unchanged inline CID parts,
attachments, threading, and custom headers. Reject signed/encrypted or
malformed MIME, ambiguous editable leaves, and oversize documents before writing.
Require both body variants when editing an existing alternative; use
`clear_html` for explicit plain-text conversion. HTML-only drafts also require
explicit conversion for a plain-text-only edit; adding HTML to a plain-text
draft requires an explicit plain-text alternative. Do not silently remove
related inline parts. Do not suggest `clear_html` as a remedy when inline media
prevents conversion; direct the caller to edit both body variants. Match removal
IDs to the original outer attachment list.
Require an effective edit, refresh Date, and rotate Message-ID in the original
sender's domain. Apply outbound sender and recipient policy to the entire
result, including preserved headers.

Refresh both grants, destination, identity and compose policy before writing.
Prefer synchronizing `UID REPLACE` when advertised (including the RFC 6855
literal form when necessary). An uncertain REPLACE never falls back to APPEND.
Without REPLACE require UIDPLUS before writing. APPEND once with `\Draft`.
An acknowledged APPEND may provide one positive, unambiguous UID in its tagged
`APPENDUID` response, different from the original and belonging to the selected
UIDVALIDITY.
If the response contains no mapping, a unique UID SEARCH by Message-ID may
locate an exact-byte replacement; malformed, conflicting or out-of-epoch
mappings do not fall back to SEARCH. Verify incoming sender access and fetch the
same UID, a live `\Draft` without `\Deleted`, and exactly one Message-ID
matching the generated one. Bound the read and distinguish identity from
integrity. Exact submitted wire bytes establish integrity. A direct mapping
may additionally establish integrity with precisely one of these changes:

- A valid top-level multipart wire message gains exactly `CRLFCRLF` at the end,
  retaining every submitted byte including any existing epilogue.
- On `imap.qq.com`, one valid single-line `X-QQ-mid` is prepended and the
  original first header line, the only `X-QQ-mid`, is renamed to `X-BQ-mid`.
  Both lines must fit the 998-octet limit. The old value and all other bytes,
  including any previous `X-BQ-mid` fields, stay unchanged. For
  `save_draft` only, the new header may be present without a previous
  `X-QQ-mid` to rename.

Return the revision of the actual stored literal (spec 06). A known UID with
verified identity but unverified integrity on the direct APPEND update path is
only a `candidate_email_id`; no cleanup follows. REPLACE success is independent
of read-back verification, and missing revision requires a fresh read.
Reopen fresh deletion/destination authority only for an integrity-verified
APPEND update, reselect and repeat the original exact revision check. Use only
UID STORE `\Deleted` and UID EXPUNGE for the original UID, then confirm absence.
A candidate UID is never a deletion target or evidence that authorizes cleanup.
Leave the original untouched if a new copy or original revision cannot be
verified. Invalidate the draft
projection for known or uncertain writes/cleanup. Pre-effect permission denials
state the required grants and that no changes were made (or nothing was sent).
A stale revision identifies the original UID and directs the caller to list,
re-read, and merge the current draft rather than blindly retry.

`send_draft` submits the verified MIME unchanged except that Bcc is removed from
SMTP DATA and retained in the envelope and independent Sent copy. Check all
addresses and SMTPUTF8/8BITMIME before MAIL FROM. Use the normal SMTP/Sent-copy
evidence model; an ambiguous delivery does not report a message identifier and
never triggers cleanup. Retain a partially delivered draft and signal
reconciliation to prevent blindly resending to accepted recipients. Only after
SMTP has accepted the message for all recipients, recheck deletion authority and the
original revision, then perform the same UID-scoped draft cleanup. Failure of a
Sent copy or cleanup never rewrites the confirmed SMTP result. SMTP acceptance
does not prove remote inbox delivery. The independent Sent-copy receipt returns
its assigned UID only if observed in `APPENDUID`.

## Local Attachment Input

Spec 04 governs local-source authorization. Apply it only to new local files in
`send_email`, `save_to_mailbox`, `save_draft`, and `update_draft`, for every
transport. No-file operations, copied MIME, forward, and send-from-draft remain
independent. Verify current grants, capability, and effective sender/recipient
policy before inspecting local files. A draft update may first read the
verified original to derive addresses. Recheck relevant policy before the
independent remote write; rejection has no compose write effect and does not
reveal path existence, file contents, or absolute paths.

Resolve a path against the applicable server root before opening it. Walk the
complete path without following symlinks or reparse points; never fall back to
unchecked path operations. POSIX pins each directory and verifies the opened
single-link regular file. macOS standard `/tmp` and `/var` aliases are mapped
to their system locations without following arbitrary symlinks. Windows keeps
validated local fixed NTFS ancestor handles pinned and rejects remote, device,
alternate stream, volume-root, and reparse paths. Verify type, identity and
size at the opened file; read bounded bytes from that same handle. Compose
from the already loaded bytes, not a reopened pathname. The application keeps
its attachment count, path length, per-file, aggregate, and message limits.

## Save or Append

`save_to_mailbox` requires `append`, even when its destination happens to be a
draft mailbox. Saving a message to a mailbox is an IMAP APPEND effect. The request bounds
headers, recipients, subject, body, encoded message bytes, attachments, and
destination. File attachments preserve their inferred MIME main type and subtype
rather than being coerced into `application/*`. Local attachment input follows the authorization and filesystem boundary above.
APPEND flags accept system flags
and provider keywords only when each is one complete IMAP atom; legal keyword
forms such as `$Forwarded`, dotted names, and leading digits are not narrowed by
a local identifier grammar, while controls and protocol specials are rejected.
General APPEND with a case-insensitive `\Deleted` flag additionally requires
`delete`, checked before provider access and freshly before APPEND. Full-grant
accounts retain their historical ability to append messages with this flag;
`append` alone does not authorize it. The flag applies only to the new message:
modifying or expunging existing UIDs remains owned by the scoped delete workflow.
Every APPEND path serializes the complete MIME message with CRLF line endings and
does not emit bare LF or CR line breaks, including draft and sent-copy placement.
When composing `In-Reply-To` or `References`, a simple whitespace-separated list
of bare or bracketed Message-IDs is normalized to the bracketed RFC 5322 `msg-id`
form without double-wrapping. Non-simple historical syntax is preserved intact
rather than partially rewritten.

Message encoding and IMAP session mode are separate decisions. After
authentication and before selecting a mailbox, every APPEND workflow refreshes
capabilities. A message whose address-bearing or thread headers require RFC 6532
syntax requires an enabled UTF-8 session; a `UTF8=ONLY` server requires that
session even for an ASCII-header message. Negotiation requires `ENABLE` plus
`UTF8=ACCEPT` or `UTF8=ONLY` and is accepted only after positive `ENABLED
UTF8=ACCEPT` evidence.

Once enabled, LIST mailbox names are interpreted as their literal UTF-8 spelling
and SELECT/APPEND use escaped UTF-8 quoted syntax rather than Modified UTF-7. The
message itself uses RFC 6855 `UTF8 (~{N}` literal8 framing only when its headers
actually require RFC 6532; an ASCII-header message on `UTF8=ONLY` still uses the
base message literal. Missing or incomplete required capability evidence returns
the fixed `utf8-append-unsupported` failure before SELECT or APPEND. A
cancellation, timeout, or transport failure after the synchronizing APPEND starts
aborts the connection and is never replayed automatically.

Success requires positive APPEND evidence. If APPEND succeeds but UID mapping or
projection update is unavailable, the result remains success with an unknown
placement/projection warning rather than resubmitting.

## Move and Archive

A move uses native UID MOVE when the provider advertises and supports it. A
fallback may use UID COPY followed by a deletion/expunge sequence only when the
provider offers a scoped primitive that cannot expunge unrelated messages. In the
UIDPLUS fallback, finish COPY, STORE and UID EXPUNGE for each target before
starting the next. Preserve confirmed results, report an interrupted target as
unknown and the untouched tail as not attempted. Stop issuing commands on an
interrupted connection. The additional per-target expunge round trip trades
throughput for a smaller unfinished-copy window; it does not make a move atomic.

`move_emails` accepts exactly one of an explicit `destination_mailbox` or
`destination_role="junk"`. Existing explicit-destination calls retain their
success and partial-result literals. Role-based moves return the resolved
mailbox even in partial/unknown results. Only the destination is discovered;
the source remains caller-selected and the supplied UIDs must have been listed
in that source mailbox. Restoring from Junk uses newly listed Junk UIDs and an
explicit move to INBOX, never the original pre-move UID.

Junk discovery prefers exactly one selectable special-use `\Junk` mailbox,
then exactly one selectable common-name match (`Junk`, `Spam`, `[Gmail]/Spam`,
`Junk E-mail`, `Junk Email`). Exclude `\Noselect`, preserve the server's actual
name, reject missing/ambiguous discovery or a source-equal destination, and
never create a mailbox. Explicit destinations remain available when discovery
cannot decide. Require `organize` before discovery and reopen current
selected-mode authority before moving; reuse the same scoped MOVE pipeline,
per-target evidence, timeout handling, and projection invalidation. A discovery
timeout fails before mutation; a move-effect timeout remains unknown and is
not replayed. This requests a mailbox move, not guaranteed provider-side spam
training or reporting. No separate spam/ham tool or rule engine is introduced.

Archive resolves an explicit destination policy and then follows the same move
contract. Destination creation, if supported, is a separate effect with its own
policy and evidence; it is not silently attempted after an unsafe fallback.

## Mailbox Creation

`create_mailbox` is the only workflow that creates a mailbox. It is an explicit,
caller-requested effect under `organize`; move, archive, Junk discovery, draft
resolution, and append never create a mailbox implicitly.

The caller supplies the exact server mailbox name, including any hierarchy
delimiter and namespace prefix as reported by `list_mailboxes`. The service does
not split, join, or guess hierarchy; intermediate levels are created only as the
server's own CREATE semantics allow. Names are bounded like other mailbox names
and reject empty values and the LIST wildcards `*` and `%`. Names are sent in
RFC 3501 modified UTF-7.

The workflow validates the request, requires `organize`, opens the provider, and
requires `organize` again. In the same session, `LIST <name> ""` discovers the
requested namespace's hierarchy delimiter, including for a nonexistent mailbox.
A name ending in that delimiter is rejected before CREATE, not silently trimmed;
a NIL delimiter denotes a flat namespace and imposes no suffix restriction.
Failure to discover a unique delimiter fails before CREATE. The workflow then
checks existence with an exact `LIST "" <name>`; a returned entry with the same name (case-insensitive only for
`INBOX`) yields `already_exists` without any write. Entries flagged `\Noselect`
or `\NonExistent` are hierarchy placeholders, not mailboxes, and do not count. Otherwise the grant is
revalidated immediately before a single `CREATE`. Evidence maps as follows:

| Provider evidence                    | Result                                    |
| ------------------------------------ | ----------------------------------------- |
| `OK`                                 | `created`                                 |
| `NO` with RFC 5530 `[ALREADYEXISTS]` | `already_exists`                          |
| other `NO` or `BAD`                  | bounded provider failure, no raw response |
| timeout or interrupted connection    | `unknown`, `reconciliation_needed=true`   |

The tool is idempotent by contract: repeating it for an existing mailbox reports
`already_exists`. An `unknown` CREATE is not replayed automatically; the caller
reconciles with `list_mailboxes`. Creation does not SUBSCRIBE the mailbox. The
mailbox list is not projected, so creation requires no metadata invalidation.

## Delete and Scoped Expunge

Delete marks only selected UIDs and removes only those targets with a scoped
provider primitive. Allowed strategies are:

- native UID MOVE to trash under explicit policy;
- UID STORE plus UID EXPUNGE when UIDPLUS/scoped expunge is available;
- another provider primitive proven to affect only requested targets.

Bare mailbox-wide `EXPUNGE` is forbidden. If a provider lacks a safe scoped
primitive, the operation rejects before marking any message deleted. It MUST NOT
attempt an unsafe best effort.

## SMTP Delivery and Sent Copy

Compose accepts only a single bare `from_address`. Omission uses the primary identity. Resolve an explicit address by exact match, then primary address, then first matching whole-address glob. A missing display name inherits; an empty one omits it. Recheck the resolved identity before provider I/O, MAIL FROM, DATA and each APPEND, including Sent-copy APPEND after delivery.

The configured sender identity remains structured across protocol boundaries.
The resolved sender address is the RFC 5321 reverse-path used by `MAIL FROM`; the
optional display name is formatted and quoted only in the RFC 5322 `From` header.
A provider adapter MUST NOT recover an envelope sender by parsing a formatted
header, and a parse failure MUST NOT fall back to sending that complete header as
the reverse-path. The same correctly formatted `From` header is used for SMTP
message data, drafts, and Sent copies.

SMTPUTF8 is required when any envelope sender or recipient addr-spec is
non-ASCII, or when any From, Sender, To, Cc, Bcc, Reply-To, Message-ID,
In-Reply-To, or References header requires RFC 6532 syntax. The complete message
is serialized under the matching policy and `SMTPUTF8` is requested on `MAIL`;
a provider without the extension returns the fixed `smtp-utf8-unsupported`
failure before `MAIL`, `RCPT`, or `DATA`. A non-ASCII display name paired with an
ASCII addr-spec remains an encoded RFC 5322 display name and does not alone
require SMTPUTF8. RFC 6531 additionally requires an SMTPUTF8-aware server to
advertise `8BITMIME` and an SMTPUTF8-aware client to request `BODY=8BITMIME`;
missing 8BITMIME therefore returns `smtp-8bitmime-required` before `MAIL` even
when the MIME body itself is otherwise 7-bit clean.

The final serialized SMTP message is classified before `MAIL` according to the
transport required by its body. Outside the RFC 6531 case above, a 7-bit-clean
body uses ordinary `DATA` without requesting `BODY=8BITMIME`. Raw high-bit body
octets require an advertised
`8BITMIME` capability and `BODY=8BITMIME`; otherwise every target returns the
fixed `smtp-8bitmime-required` failure before `MAIL`, `RCPT`, or `DATA`. A leaf
that emits raw high-bit payload bytes without declaring the `8bit` MIME transfer
encoding is malformed rather than eligible for capability-based transport; it
returns `smtp-mime-transport-invalid` at the same pre-effect boundary. Composite
`multipart` and `message` entities also reject transfer encodings other than
`7bit`, `8bit`, or `binary`, and a composite entity carrying actual 8-bit child
data must itself declare the `8bit` domain.

`8BITMIME` does not make arbitrary binary content safe for the line-oriented
`DATA` command. A MIME tree declaring `Content-Transfer-Encoding: binary`, or a
serialized message containing NUL, bare line endings, or a line longer than the
RFC 5321 limit, requires a binary submission path. This client does not implement
`BINARYMIME` with `CHUNKING`/`BDAT`, so it returns the fixed
`smtp-binarymime-unsupported` failure before `MAIL` even when the provider
advertises those capabilities. The preflight does not silently rewrite MIME
parts or attempt a recursive base64/quoted-printable downgrade.

SMTP delivery requires `send`. Its IMAP Sent-copy APPEND is a narrow part of
that same grant, not a use of generic `append`: only the successfully submitted
message may be copied to the configured/resolved Sent destination, under the
existing Sent-copy flags and behavior. It cannot authorize caller-selected
APPEND, save a failed/unknown submission, or bypass freshly checked effective
`send`, lifecycle, endpoint, recipient, or other policy at the copy boundary.
Revocation after SMTP success skips the copy with a warning while preserving
SMTP success; it never triggers resubmission.

`send_email`, `forward_email` and `send_draft` use spec 04's effective decision,
never the truthiness of a nullable override. A disabled copy reports `skipped`;
it says nothing about provider-side archiving. The application copy can retain
Bcc even though SMTP DATA omits it. A provider copy may lack those recipients.

SMTP delivery and IMAP sent-copy APPEND are independent effects:

```mermaid
sequenceDiagram
    participant A as Application service
    participant S as SMTP
    participant I as IMAP
    A->>A: validate and revalidate send policy
    A->>S: submit bounded message
    alt SMTP known success
      S-->>A: accepted evidence
      A->>A: revalidate sent-copy policy and authority
      alt application copy enabled and authorized
        A->>I: append identical logical message to Sent
        alt APPEND success
          I-->>A: placement evidence
          A-->>A: delivered + sent_copy_saved
        else APPEND failure or unknown
          I-->>A: failure or ambiguity
          A-->>A: delivered + sent_copy_failed_or_unknown
        end
      else copy disabled or authority changed
        A-->>A: delivered + sent_copy_skipped
      end
    else SMTP failure or unknown
      S-->>A: failure or ambiguity
      A-->>A: do not attempt success-dependent replay
    end
```

A sent-copy failure MUST NOT trigger SMTP resubmission. The result separately
reports delivery and sent-copy outcomes. If SMTP is unknown, automated replay is
forbidden; operator reconciliation is required.

Message-ID or other local identifiers can aid reconciliation but do not create
exactly-once guarantees. The delivery result carries the composed `Message-ID`
only once the provider has accepted the message data; a rejected or ambiguous
submission MUST report no identifier. A caller keeping its own record of what was
sent can therefore cite an identifier exactly when the server can vouch for it,
rather than choosing between an empty record and an invented one. The sent-copy
APPEND reports its own identifier independently and never substitutes for
delivery evidence.

### Forward

Forwarding an existing message is a send workflow with one additional provider
effect before it and one after it. It performs four independent effects, each
preceded by a fresh resolution of current account authority. Send capability and
recipient policy are revalidated before the source read and again before SMTP
delivery; the sent copy follows the pre-existing authority-change rules below,
which skip it on lifecycle loss while never erasing reported SMTP success:

1. a bounded IMAP read of the source message in the requested source mailbox;
2. SMTP delivery of the newly composed message;
3. the IMAP sent-copy APPEND described above;
4. a UID STORE adding only `$Forwarded` to the source message.

A forward is a submission: the workflow MUST reject an account without send
capability before the source read performs any provider I/O. That precondition
uses non-secret authority evidence (outgoing endpoint presence) so the outgoing
secret is still resolved only by the SMTP delivery effect itself; opening the
outgoing provider remains the enforcing boundary.

The source read MUST complete successfully before an SMTP session is opened. A
failed, denied, cancelled, or ambiguous source read aborts the workflow with no
delivery attempt, because a forward delivered without the parts it was supposed
to carry is silent content loss rather than partial success. The service MUST
NOT substitute an empty or partial body for an unreadable source.

The composed subject derives from the source subject with one `Fwd:` prefix and
is not prefixed again when the source subject already carries that prefix in any
letter case. Forwarded content is re-composed as a bounded plain-text block
carrying the original's originator, recipient, date, and subject headers; it does
not reproduce the source's HTML rendering, and it is bounded by the same compose
body limits as other send input. The source body MUST be parsed with a window
wider than the compose byte limit so that display-oriented parser truncation can
never yield a sendable value: an over-limit source body is rejected by compose
validation, never silently shortened. Re-attached parts preserve their source
MIME main type, subtype, and parameters rather than being coerced into
`application/*`. Their per-part and aggregate size evidence MUST conservatively
cover serialization under both possible SMTP wire policies, including CRLF
expansion, because the final SMTP/SMTPUTF8 choice is not known until the full
message and envelope are composed. A re-attached part carrying correctly labeled
raw 8-bit content widens the composed container's declared transfer-encoding
domain to `8bit`, and transport acceptability is then decided by the shared SMTP
DATA transport classification owned by the send boundary above.

The source read is a mail read and is subject to the sender allowlist under the
same privacy rule as every other read path: a blocked source is not
distinguishable from a missing one. The source sender is retained as internal
policy evidence and MUST be checked against the freshly resolved sender policy
again before SMTP; a policy tightened after the read aborts delivery with the
same not-found-shaped denial. A source whose top-level entity is itself the
attachment is re-attached stripped to its MIME content headers, so the
source's envelope header block (Received chain, Message-ID, and any Bcc a Sent
copy carries) never rides into the outgoing message. The quoting block carries
only provenance the source itself asserts; an absent Date header is omitted,
never fabricated. The forward's own recipients are subject to
the recipient allowlist before any provider effect. Delivery and sent-copy
outcomes are represented independently under the rules above; an ambiguous SMTP
outcome is `unknown`, sets `reconciliation_needed`, and is never automatically
replayed.

RFC 5788 section 3.4.2 assigns `$Forwarded` to the client that successfully
forwards a message. The mark runs once, after the sent copy and regardless of its
outcome, when SMTP accepted at least one recipient. It never runs for a failed or
wholly unknown delivery, or when cancellation is already pending before it starts.
Forwarding requires `send`; marking the existing source additionally requires
`organize`. Without `organize`, the mark is `skipped` and no IMAP connection is
opened for it. Only the fixed `$Forwarded` keyword is added to the message just
forwarded. The mark is independent of the account's `imap_keywords` mappings
used by `set_email_tags`. In a shared mailbox, other users may see this mark.

Reopen current authority on the same incoming endpoint as the source read.
Recheck endpoint identity, lifecycle, `send`, `organize`, and recipient and sender
policy immediately before STORE. SELECT must report the UIDVALIDITY of that read;
a missing value never matches. Skip the mark on READ-ONLY, on malformed or
conflicting PERMANENTFLAGS, or when PERMANENTFLAGS does not indicate `$Forwarded`
or `\*`. If PERMANENTFLAGS is absent, RFC 3501 section 6.3.1 permits the STORE.
The IMAP client library can strip the `* ` inside `\* <flag>`. An unexpected
backslash-prefixed token is treated as a collapsed wildcard, but can also be an
extension flag; a wildcard collapsed into an ordinary system flag may be missed.
A server can acknowledge STORE without retaining an unsupported keyword.

`source_mark_status` reports `succeeded`, `skipped`, `failed`, or `unknown`
without changing delivery or sent-copy evidence, and is absent when no recipient
was accepted. `succeeded` means STORE was accepted, not that keyword persistence
was verified. `failed` and `unknown` add a warning not to forward again; `unknown`
also sets `reconciliation_needed`. An error, timeout, or cancellation during
IMAP setup is `failed` because STORE has not started; an interruption once
STORE may have started is `unknown`. Discard interrupted connections without
waiting for LOGOUT. The STORE is not retried. A succeeded or unknown mark
invalidates the source mailbox projection.

## Authority Changes Between Effects

Before sent-copy, destination creation, or another independent effect, the
service re-reads current account lifecycle, endpoint/binding revision, and policy.
If authority was disabled or tightened after SMTP success, the secondary effect
is skipped with an explicit policy/authority outcome while SMTP success remains
reported.

## Timeouts, Cancellation, and Ambiguity

Deadlines bound connection and protocol commands where the provider adapter can
enforce them. Cancellation before an effect yields cancelled/no-effect. Once
bytes or a mutation command may have reached a provider, interrupted evidence is
classified unknown unless the protocol proves success or failure.

Retries are allowed only for operations proven idempotent under the same current
authority and request identity. Non-idempotent APPEND, SMTP delivery, move, or
delete is not automatically replayed after unknown. Every public aggregate that
contains an `unknown` target, APPEND, delivery, or sent-copy outcome sets
`reconciliation_needed=true` as a model invariant; successful projection
invalidation cannot clear provider ambiguity.

## Result Bounds and Error Safety

Mutation requests bound target count, address count/bytes, headers, body, total
encoded bytes, mailbox names, and batch size. Results bound per-target details,
warnings, provider-code normalization, and aggregate serialization. Public send
results may include only reviewed fixed delivery-detail tags such as
`smtp-mail-rejected`, `smtp-recipient-rejected`, `smtp-8bitmime-required`,
`smtp-binarymime-unsupported`, `smtp-mime-transport-invalid`, or
`provider-timeout` alongside the affected
target. Unrecognized detail is omitted. Raw provider responses,
message content, credentials, stack traces, and uncontrolled local paths do not
enter public errors.

Composition accepts `body`, `html_body`, or both for an explicitly synchronized
`multipart/alternative`. The three compose tools accept `reply_to`. The MCP
response schemas and removed `html` switch are owned by spec 10.

## Acceptance Criteria

- **07-P1:** Protocol calls use isolated authenticated sessions and native primitives;
  SELECT/EXAMINE, FETCH literals, APPEND and SMTP DATA preserve protocol state
  and evidence. First failure stops later commands without replay or implicit
  expunge. Receive limits precede buffering; revocation before payload blocks it.
  Account coverage invalidation precedes commands and follows effects; final
  invalidation failure cannot replace remote evidence.

- Each effect maps to the class above, including explicit/implicit mark-read,
  scoped organize fallback, delete, general append, recipientless draft, forward,
  and the successful-message-only Sent-copy exception. Missing grants fail
  before effects and freshly revoked grants stop subsequent independent effects.
- Draft-only authority exposes no caller mailbox/flags, chooses only configured
  or unique special-use Drafts, never creates/guesses a mailbox, and shares MIME
  serialization/UTF-8/attachment/APPEND evidence with the existing append path.
- Junk moves preserve explicit-destination compatibility, reject conflicting
  selectors and non-selectable/ambiguous discovery, reopen authority before
  moving, report resolved placement, and restore with newly listed source UIDs.
  Tests cover missing/stale UIDs, discovery versus effect timeouts, revoked
  organize permission, and projection failure without replay or bare EXPUNGE.

1. Every mutation revalidates current authority before each independent provider
   effect and resolves only the needed account/role secret. Tests prove that a
   send-incapable or recipient-denied submission or save never accesses
   caller-supplied attachment paths.
2. Per-target results preserve caller order and distinguish success, failure,
   unknown, cancelled-before-effect, and local projection warning.
3. Body retrieval does not mark read by default; explicit mark-read and bounded
   approved flag additions/removals use one shared effect-aware implementation.
4. Move/archive/delete use native or proven scoped primitives, and tests prove no
   code path issues bare `EXPUNGE` or marks deleted before rejecting unsafe
   capability.
5. Provider success remains success when projection persistence fails.
6. SMTP and sent-copy outcomes are independently represented, and sent-copy
   failure/unknown never causes SMTP replay. Tests prove display names are safely
   formatted while the SMTP reverse-path uses only the configured account
   address, including when the display name itself contains `@` and when the
   account address requires SMTPUTF8/RFC 6532 serialization. Submission results
   report the delivered `Message-ID` when, and only when, the provider accepted
   the message data. Tests prove a send and a forward name the identifier the
   recipient actually received, that it survives an independent sent-copy
   failure, and that a rejected, timed-out, or ambiguous delivery reports none.
7. Cancellation and timeout tests cover before-effect, known-after-effect, and
   ambiguous boundaries for IMAP and SMTP.
8. Public numeric IDs are documented and tested as current-mailbox compatibility
   IDs, not durable listing-epoch tokens.
9. No management UI route can invoke mail mutations in this delivery.
10. Byte-level tests prove every focused-tool IMAP APPEND path serializes MIME messages with
    CRLF line endings and emits no bare LF or CR line breaks. Composition tests
    also prove that bare simple Message-IDs gain RFC angle brackets, already
    bracketed IDs are not double-wrapped, mixed `References` lists normalize as
    one chain, and non-simple historical syntax remains intact.
11. Interoperability tests prove complete IMAP atom validation, full-message
    SMTPUTF8 detection and pre-effect rejection, display-name downgrade without
    a false SMTPUTF8 requirement, pre-SELECT RFC 6855 negotiation, exact literal8
    APPEND framing, and abort/no-replay behavior at ambiguous framing boundaries.
12. Byte-level SMTP tests prove that ordinary 7-bit-clean messages do not
    request `BODY=8BITMIME`, SMTPUTF8 messages require both advertised SMTPUTF8
    and 8BITMIME plus both `MAIL` parameters, correctly labeled raw high-bit body
    octets require an advertised `8BITMIME` capability, and mislabeled high-bit payloads, binary
    transfer encoding, NUL, bare line endings, and overlong DATA lines fail
    before `MAIL`, `RCPT`, or `DATA` without MIME
    rewriting or automatic replay.
13. Forward executes source read, SMTP delivery, sent copy, and source mark as four
    independent effects with authority revalidated before each. Tests prove that a
    send-incapable account performs no provider I/O, that a failed, denied, or
    allowlist-blocked source read aborts before any SMTP session opens, that a
    sender policy tightened after the read still aborts before SMTP, that a
    source body beyond the display parse window is forwarded in full or rejected
    as over-limit rather than silently truncated, that a root-as-attachment
    source is re-attached without its envelope headers, that re-attached parts
    preserve source MIME type and parameters, that forwarded-part size evidence
    includes SMTP CRLF expansion, and that an existing `Fwd:` subject prefix is
    not duplicated. Tests also prove that an accepted forward adds only
    `$Forwarded` with both `send` and `organize`, independent of semantic tags;
    that no STORE follows an unaccepted delivery, a changed endpoint, a changed
    or missing UIDVALIDITY, an unsupported keyword, or missing or withdrawn
    authority; and that a failed or unknown mark preserves delivery without replay.
14. Tag mutation tests prove add, per-message replacement, empty replacement,
    multiple UIDs, non-writable rejection, and preservation of system,
    read-only, and unknown keywords with the same effect evidence and metadata
    invalidation rules as other mailbox mutations.
15. Mailbox creation tests prove exact-name CREATE with modified UTF-7 encoding,
    `already_exists` from both the pre-effect LIST and `[ALREADYEXISTS]`
    without a second write, bounded failure for other `NO`/`BAD`, `unknown`
    with `reconciliation_needed` and no replay on timeout, wildcard/empty name
    rejection before provider access, namespace-specific trailing-delimiter
    rejection without CREATE or normalization, preservation of non-delimiter
    suffixes and flat namespaces, `organize` denial before provider access,
    revocation between existence check and CREATE, and that no other workflow
    issues CREATE. The explicitly opted-in protocol executor is a separate native
    primitive surface, not a focused workflow.
