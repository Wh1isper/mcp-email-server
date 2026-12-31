# 04. Configuration and Managed Catalog

## Authority Selection

Bootstrap authority contains the explicit mode, selected catalog path, and an
independent monotonic bootstrap revision. It is stored in the private sibling
sidecar derived from the legacy source path: `config.toml` uses
`config.bootstrap.toml`. The selected catalog uses `managed_db_location`;
historical `db_location` remains legacy operational metadata and does not imply
a managed selection. A selected managed catalog is management authority even
while legacy mail mode remains active, so the sidecar and parent meet the strict
security contract in either mode. The source TOML remains an independent,
byte-preserved import and rollback source; selection, initialization, and import
cutover never rewrite it. Read-only compatibility may consume a pre-release
combined source/bootstrap file; a later selection write, or the authority step
before a legacy source write, materializes the selection into the sidecar without
that materialization itself changing source bytes. Legacy store, reset, and
credential migration preserve sidecar authority under
one transaction lock covering source load, keyring effects, source commit, and
checked cleanup. The sidecar contains no managed account configuration or secret.
The process reads it once, validates it, and freezes the result. Management
writes compare the expected bootstrap revision while holding the bounded
owner-only no-follow sidecar lock before atomic replacement; the catalog revision
remains a separate concurrency domain.

Selection rules:

1. A machine with no bootstrap selection follows the historical legacy behavior
   for backward compatibility.
2. An explicit `legacy` selection uses legacy TOML plus current environment
   composition.
3. An explicit `managed` selection requires the named catalog to exist and pass
   filesystem/schema checks. Account readiness is evaluated per account rather
   than as a catalog-wide activation gate.
4. A persisted managed selection never falls back to legacy when validation,
   credential, provider, or runtime work fails.
5. Changing selection takes effect only after process restart.

Environment variables may compose the legacy view and may locate bootstrap
configuration, but MUST NOT override managed account, policy, revision, or
secret-binding authority.

## Catalog Authority

A managed catalog has a stable identifier, exact schema version, and monotonic
catalog revision. It has no `STAGING`/`ACTIVE` lifecycle and no catalog activation
operation. On Linux and Windows it also contains the private `managed_secret`
store; on macOS bindings resolve through the operating-system keyring, as
specified in spec 05. Windows catalog and
bootstrap authority is available only on a local fixed NTFS volume after the
handle-bound DACL, owner, reparse-point, identity, and locking checks in spec 08.

- **initialize** creates a secure catalog idempotently or reports a typed conflict
  with an existing incompatible target. Idempotent adoption is limited to the
  exact requested path when it remains owner-only and structurally valid; it
  preserves all catalog data and revisions. The local UI uses a backend-selected
  `managed.sqlite3` in the shared parent of the active legacy source and bootstrap
  sidecar, plus a bootstrap compare-and-swap rather than accepting a
  browser-chosen path. A bootstrap
  persistence failure after catalog commit leaves that catalog available for an
  explicit retry rather than deleting it.
- A fresh installation initializes and selects managed mode in one operation.
- If effective v1 legacy accounts, providers, environment configuration, or
  policy exist, initialization records the managed migration destination but
  keeps legacy runtime selected. A reviewed, fully successful import with no
  unsupported provider types compare-and-swaps selection to managed
  automatically. Import failure or unsupported provider types leave legacy
  selected; the source is never deleted or rewritten.
- **select managed** revalidates the exact catalog revision and structural
  authority, then compare-and-swaps bootstrap authority. Incomplete accounts do
  not block selection; they remain doctor problems and are omitted individually
  from runtime discovery until complete.
- **select legacy** compare-and-swaps bootstrap authority without opening the
  selected managed catalog, so an unavailable catalog does not block explicit
  recovery.
- The running process continues using its frozen prior selection and tells the
  operator that restart is required only when effective runtime authority changes.

## Managed Account Lifecycle

Each account owns an ordered `allowed_from_addresses` list of bounded, case-insensitively unique address patterns and optional display names. Empty lists authorize only the primary address. Legacy TOML accepts strings and pairs; the environment account accepts comma-separated patterns inheriting its name. Import previews and applies this authority with account revision checks.

Managed account operations are available through the shared application service:

- list/show bounded non-secret summaries;
- create with unique normalized name and validated non-secret endpoints;
- update display/name, endpoints, or account policy;
- disable and re-enable;
- soft-remove;
- set, rotate, remove, and clean up credentials through spec 05;
- test IMAP and SMTP connectivity with explicit role selection.

Every selected-catalog mutation supplies the reviewed catalog identity and
bootstrap revision in addition to the expected account or catalog revision. The
service binds that exact catalog instance and rechecks selection before each
catalog access, so another catalog with coincidentally equal numeric revisions
cannot receive the write. On mismatch, it returns a typed conflict containing
only a bounded current non-secret summary
and requires the caller to review/retry. The UI MUST NOT auto-replay a stale
mutation. Live legacy and managed authority is capped at 1,000 configured
accounts; managed creation checks that aggregate inside the catalog transaction.
Recipient and sender policy collections are each capped at 1,000 entries.

Soft removal preserves the stable identity, audit timestamps, binding cleanup
state, and normalized-name tombstone. It disables provider work immediately.
Hard purge is deferred, and the normalized name remains reserved: a removed
account name cannot be reused in this delivery.

Connectivity tests use the same current authority, late secret resolution,
provider TLS policy, limits, and redaction as mail workflows. They do not save a
credential or enable an account as a side effect. Failures
retain one bounded stable category (`timeout`, `endpoint_unavailable`,
`credential_unavailable`, `authentication_or_provider_rejected`, or
`tls_or_connection_failed`) plus safe remediation, never a raw provider message.
Endpoint presence is checked before role-specific secret resolution, and typed
provider authentication, timeout, and transport failures retain their category.
Endpoint port range and mutually exclusive implicit-TLS/STARTTLS modes are
validated before CLI secret collection and again at the application boundary.

## Explicit Protocol Command Access

Each email account has `allow_protocol_commands: bool`, default false and never
inherited from global mutation grants. Only user-operated configuration, CLI,
or UI can set it; the MCP request cannot enable or override it. Persist and
round-trip it through legacy configuration, managed accounts, import, and
non-secret management DTOs. Existing accounts migrate with access disabled.

Execution additionally requires current compatible effective policy:

- IMAP: an incoming endpoint, organize/delete/append grants, no sender allowlist,
  and attachment-content access enabled.
- SMTP: an outgoing endpoint, send grant, and an explicit universal `*` recipient
  pattern. An empty recipient allowlist denies rather than allows sending.

An incompatible profile is rejected as a whole, even for an individually benign
command. Never broaden settings automatically. Existing focused tools remain
available under their normal fine-grained grants. Account disable/removal,
endpoint/credential identity changes, and policy revocation stop further commands
on an established connection. Resolve only the selected protocol's secret.

Enabling the flag explicitly authorizes wider server-side protocol semantics,
including mailbox deletion/expunge and arbitrary flag/keyword changes without
semantic-tag restrictions. Explain this in CLI/UI and published security docs;
this is not the same promise as using the existing focused tools. It does not
authorize local files, host programs, credential management, or other endpoints.
Spec 10 owns the MCP surface and spec 07 owns provider execution.

## Low-level Agent Management CLI

The `config` and `account` command groups are the low-level agent management API.
They intentionally retain exact operational vocabulary such as catalog,
revision, binding state, and restart state rather than translating it into Web UI
task language. Connectivity service access remains here through
`account test`; it is a diagnostic and does not grant an agent permission to
perform another management command.

Every finite `config` and `account` command, plus legacy `reset` and credential
migration, supports a leaf `--json` result mode. Success emits exactly one UTF-8
JSON document with `schema_version: 1`, `ok: true`, a stable command identifier,
explicit data, and an always-present warning array. Parsed application failures
emit one document with `schema_version: 1`, `ok: false`, the command identifier,
a typed stable `error.code`, and that code's fixed safe message while preserving
the nonzero exit status. Framework usage errors that occur before command
dispatch remain Click errors in this version. Successful mutations report the
relevant resulting account, binding, catalog, bootstrap-revision, or restart-state
fields needed for the next low-level call. Catalog services return these
committed outcomes directly; a CLI adapter MUST NOT perform a fallible second
status read that can turn a committed mutation into an `ok: false` result.

Presentation DTOs explicitly select safe fields; they never recursively expose
application dataclasses, local configuration/database paths, preview tokens,
secret values, or secret locators. Credential-migration JSON exposes bounded
cleanup counts, completion state, and warning codes rather than reusable keyring
entry names; exact entries remain a human-facing text diagnostic. Bootstrap
failures are mapped to bounded path-free remediation before entering
agent-readable JSON. Interactive legacy import apply rejects JSON mode because its reviewed
preview and same-process confirmation cannot be represented as one result
document. JSON is only a stable presentation envelope and never grants command
authority. Secret-writing commands accept secrets only from user-controlled
masked input or stdin and require `--password-stdin` in JSON mode so a prompt
cannot corrupt stdout; this supports user-owned automation and does not authorize
an agent to receive credentials.

Default text output remains the human interface. Account list JSON includes an
explicit empty array, account show includes all mutable non-secret fields, and
status includes catalog presence, restart requirement, schema/revision, account
counts, and credential-state counts. Destructive legacy reset requires
exact `RESET` confirmation in both output modes.

## Managed Policy

Catalog defaults and account overrides form effective policy. Policy includes at
least:

- allowed mail mutation classes;
- attachment materialization and MCP content-transfer enablement plus shared
  result ceilings;
- provider TLS requirements;
- relevant request/result limits where configurable;
- sent-copy behavior and safe fallback choices.

`save_to_sent` is a nullable per-account override for the optional IMAP copy
(spec 07). True requests an application copy; false skips it. Null means use
the following default, computed independently of the override:

1. A nonblank `sent_folder_name` enables the copy (`custom_sent_folder`).
2. Otherwise, matching nonblank incoming and outgoing login names plus an exact
   SMTP host in `mcp_email_server/sent_copy_defaults.json` disable it
   (`provider_auto_saves`). A non-null table value also requires that exact IMAP
   host (Gmail). Compare hosts and login names after trimming and lowercasing.
3. All other configurations enable it (`app_default`), including an absent
   outgoing endpoint, a distinct relay login, and loopback hosts.

This is a local recommendation, not evidence of an archive. The backend resolver
owns the decision. Account details, UI summaries and import previews carry the
raw `save_to_sent`, `default_save_to_sent`, `effective_save_to_sent` and
`save_to_sent_default_reason`. Legacy TOML and the environment account preserve
omission as null through preview and apply. `account add` defaults to null;
`account update` preserves omission and accepts `--clear-save-to-sent` to reset,
exclusive with `--save-to-sent` and `--no-save-to-sent`. `account show` exposes
all four values in text and JSON. Connectivity tests never submit a message.

The global `enable_pgp_decryption` boolean MUST default to `false`. Managed
mode owns it in the catalog; the revision-checked CLI and loopback policy API/UI
edit it. Legacy mode composes the stored TOML value with the optional
`MCP_EMAIL_SERVER_ENABLE_PGP_DECRYPTION` environment override. Explicit reviewed
legacy import includes the effective value in its planned policy. Managed
runtime ignores legacy overrides. Spec 06 owns the read behavior and spec 08
owns the catalog migration.

### Server-local attachment sources

The global `local_attachment_access` is `disabled`, `restricted`, or
`unrestricted`. Fresh managed catalogs default to `disabled`; upgraded catalogs
and legacy configuration without an explicit mode retain `unrestricted`.
`attachment_source_directories` is a list of absolute ordinary paths on the
server. `restricted` requires at least one directory; invalid policy MUST fail
closed. There is no per-list directory count limit; request and individual
path limits still apply. Imports preview and preserve the effective legacy policy.
Legacy mode supports `MCP_EMAIL_SERVER_LOCAL_ATTACHMENT_ACCESS` and
`MCP_EMAIL_SERVER_ATTACHMENT_SOURCE_DIRECTORIES` (JSON array). An environment
account can supply a JSON array via
`MCP_EMAIL_SERVER_ACCOUNT_ATTACHMENT_SOURCE_DIRECTORIES`. These do not
modify managed authority. Managed CLI/UI edits use existing revision checks.

The optional account `attachment_source_directories` intersects with global
policy: absent/null inherits, an empty array denies, and a nonempty array
narrows access. With globally restricted access only account directories equal
to or below a global root are eligible; no surviving roots means denial, not
inheritance. Global `disabled` remains disabled regardless of account settings.
A single effective root resolves relative inputs; multiple roots require
absolute inputs. Unrestricted access without account constraints preserves
server working-directory resolution. Policy is transport-independent and is
not uploaded content, a client-to-server path mapping, or an exposed file API.
Spec 07 owns the authorized read and filesystem behavior.

### Mutation grants and draft destination

`allowed_mutations` is a list drawn from exactly `draft`, `organize`, `delete`,
`send`, and `append`. Catalog/global defaults and legacy global settings default
to all five classes, for both new and existing configurations that omit the
field. This preserves read/write behavior; omission is not a deny default.
An account override of `None`/omitted inherits the global list. An explicit
account list replaces it, never unions with it; `[]` means read-only. An empty
global list likewise denies mutations for inheriting accounts. Unknown classes
are invalid. This policy is independent of endpoint capability and recipient,
sender, attachment, and lifecycle constraints: a grant does not waive them.
The effect-to-class mapping and Sent-copy exception are owned by spec 07.
Legacy environment composition accepts global `MCP_EMAIL_SERVER_ALLOWED_MUTATIONS`
and environment-account `MCP_EMAIL_SERVER_ACCOUNT_ALLOWED_MUTATIONS` as CSV
lists, including empty for no grants. The latter applies only to the account
created/replaced by the environment; omission inherits. `inherit` is a CLI
sentinel, not an environment grant. `MCP_EMAIL_SERVER_DRAFTS_MAILBOX` sets that
environment account's exact draft destination; omission selects discovery.
These overlays do not override managed catalog authority.

`drafts_mailbox` is an optional non-secret account field in managed and legacy
configuration. When present it names the existing draft mailbox exactly; when
absent, `save_draft` resolves the unique mailbox advertising the special-use
`\Drafts` attribute. There is no name guessing, mailbox creation, or arbitrary
MCP destination parameter for this tool. Missing or ambiguous discovery fails
with guidance to configure `drafts_mailbox`. The management UI and CLI expose
these fields without adding a mail composer or mutation route.

Legacy accounts may set `imap_non_ascii_search` to `literal`, `quoted`, or
`auto`. Omission inherits `MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH`, whose
default is `auto`. Managed accounts do not persist the field; they use that
same process default, and `auto` still selects quoted SEARCH text for
`imap.qq.com`. The SEARCH encoding contract and the
`MCP_EMAIL_SERVER_METADATA_SNAPSHOT_ROWS` ceiling are owned by spec 06.

Legacy accounts may set `imap_search_mode` to `server` or `local`. Omission
inherits `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE`, whose default is `server`.
Managed accounts do not persist the field; they use that same process default.
The value chooses the header-search strategy owned by spec 06 and does not
depend on the IMAP hostname.

Policy updates are revisioned. Recipient entries accept exact addresses (with
legacy display-name extraction) or bare glob patterns, preserving glob syntax.
Both are trimmed, lowercased, empty-filtered, and stably deduplicated; sender glob patterns are
trimmed, lowercased, empty-filtered, and stably deduplicated. Managed updates and
legacy composition use the same canonicalizers. The UI presents each allowed
recipient and sender as an individual add/edit/remove item rather than a
comma-separated field. Empty collections have deliberately different semantics:
an empty allowed-recipient collection denies `send_email`, `forward_email`, and
`save_to_mailbox` in both managed and legacy mode, while an empty allowed-sender
collection does not restrict reading. Every To, CC, and BCC address requires an
case-insensitive whole-address glob match (`*`, `?`, and bracket expressions,
as for sender policy). A literal `*` or `*@*` explicitly permits all valid
recipients for all three operations, not just drafts; no implicit unrestricted
mode exists. Patterns apply to the extracted address, never the display name.
An initially empty recipient policy is rejected for recipient-bearing compose
requests before opening a provider,
including before a forward source is read. `save_draft` also permits an explicit
recipientless draft: no To, CC, or BCC addresses means no recipient match is
required, even with an empty allowlist. Any supplied recipient must match the
same policy; recipientless permission is not permission to send. Permissive changes do not bypass
capability or input validation. Restrictive changes take effect on the next
independent effect because authority is revalidated at operation boundaries.

## Semantic IMAP Keyword Configuration

Semantic IMAP tags are account-scoped, non-secret account configuration. Managed
mode stores them with the account in the revisioned catalog, exposes them through
the account service and UI editor, and includes them in CLI account/import
presentation. Legacy mode stores the same model in the account's existing TOML
section and follows normal legacy persistence and environment-composition rules;
there is no independent keyword sidecar or second authority. A legacy example is:

```toml
[[emails]]
account_name = "sales"

[[emails.tags]]
name = "todo"
keyword = "$label4"
description = "Messages requiring an action"
writable = true
```

Each tag requires non-empty `name` and `keyword`. `description` defaults to the
empty string and `writable` defaults to `false`; write authority therefore
requires an explicit `writable = true`. Semantic names and provider keywords are
case-insensitively unique within an account. A keyword is one bounded
non-system IMAP atom: system flags such as `\Seen`, protocol controls,
whitespace, and atom-special characters are rejected. Configuration collections
use centralized bounds.

Mail workflows resolve the selected account and its current tag definitions at
invocation time. Mutations re-resolve current account authority before each
independent provider effect, so managed revisions and legacy configuration remain
the only authority. The registry is a small immutable projection of that resolved
account, not a process-global configuration source. Unknown semantic names fail
before provider access; provider keywords are observable data but are never
accepted as semantic mutation input.

## Legacy Mode

Legacy mode preserves established TOML and environment composition. New managed
catalog semantics MUST NOT reinterpret legacy precedence. An absent or empty
role-specific environment password falls back to the required non-empty shared
password. Managed bootstrap authority remains unavailable without the required
platform security primitives. POSIX requires owner/no-follow/directory-descriptor
and advisory-lock guarantees; Windows requires the local fixed NTFS,
handle-bound DACL/owner/reparse/identity, and hardened cross-process lock
contract in spec 08. No path-based weaker fallback is used. Legacy-only store,
reset, and credential migration retain their historical compatibility writer
under process-local serialization where managed/bootstrap authority is not
involved. A fresh reset has no filesystem effect; newly created private
configuration storage uses `0700`/`0600` on POSIX and a protected private DACL
on Windows, while an existing parent is not silently re-permissioned.

MCP exposes no legacy or managed account writer. The historical
`add_email_account` tool is removed because its credential-bearing arguments
cannot be made into a portable secret channel by host approval or elicitation.
Release notes direct existing users to interactive CLI or authenticated local
Web UI setup.

CLI and Web UI do not become general-purpose legacy TOML editors. They may offer
an explicit, securely prompted legacy compatibility command where required,
show bounded legacy status, and guide an explicit managed migration. Agent
integrations hand the user to those interfaces under spec 11; they do not write
configuration or collect credentials themselves.

## Explicit Legacy Import

Import is preview-first and never implicit.

### Preview

Preview reads a bounded, frozen legacy source snapshot, canonicalizes accounts,
and returns a deterministic non-secret plan. It uses redacted models, detects
environment password presence by enumerating variable names without retrieving
values, does not read keyring entries, and applies count, file,
and controlled-string limits before fingerprinting or caching:

- source fingerprint and expiry/creation time;
- planned creates, safe matches, conflicts, skips, and warnings;
- endpoint and policy summaries without secret values or reusable locators;
- each required credential role and its source class (`plaintext`, `keyring`, or
  `environment`), without probing source availability;
- target catalog identifier and exact expected catalog, policy, and account
  revisions.

The source is the effective legacy runtime view: stored TOML accounts and
provider warnings, exact-name environment account replacement/addition, and
boolean/allowlist environment precedence. This composition is shared with
legacy runtime semantics. The fingerprint covers all non-secret source fields
that affect apply, including effective endpoint configuration and secret source
identity without revealing its value. The separate `migrate-credentials`
compatibility command remains stored-TOML-only. Preview capability state has a
ten-minute lifetime, is expired on access, and is capped at 32 entries per
process.

### Apply

Apply requires explicit confirmation plus the exact preview token/fingerprint and
expected target revisions. A plan with no account, credential, or policy changes
requires no confirmation, but its apply/finalize operation still executes the
credential proofs and guarded cutover; adapters MUST NOT return early. CLI apply
prints the complete non-secret plan before reading confirmation in the same
process; UI apply binds confirmation to its one-time preview token. The private
preview is also bound to the selected catalog
path and bootstrap revision, so another catalog cannot consume it even when
numeric catalog revisions coincide. Apply re-reads both source and target before
each required credential resolution and rechecks selection immediately before
every account, credential, and policy write. It advances only revisions caused
by its own successful steps; unrelated fresh reads never replace reviewed
expected revisions. Any material drift returns `preview_stale` before the next
secret or catalog write.

Automatic cutover is one guarded backend operation. It holds the shared
source/selection lock, rechecks the exact sidecar mode, revision, and catalog path,
then rechecks the complete non-secret source snapshot and privately re-resolves
all imported secret values. While that lock remains held, it acquires a SQLite
`BEGIN IMMEDIATE` writer fence and verifies the exact final catalog revision plus
every expected account revision and enabled state. The sidecar compare-and-swap
occurs before either fence is released. Source drift, private credential drift,
catalog or account drift, unsupported providers, or any `attention_required`
outcome prevents cutover and leaves legacy selected.

Before secret access, planning rejects source names that collide after managed
NFKC/casefold normalization, marks normalized destination collisions as
conflicts, and checks aggregate account capacity. For each bounded item apply
uses the spec 05 save protocol and minimal revisioned catalog transactions. On
Linux, secret insertion and active binding/revision commit together in managed
SQLite; on a keyring-backed platform, failure before binding activation leaves
binding authority unchanged and no provisional binding is persisted. When apply
is otherwise eligible for automatic cutover, an `unchanged` account with active
bindings resolves each current legacy role and the corresponding managed active secret privately;
every role must compare equal. The legacy values then join the final source-lock
recheck while managed account revisions join the catalog writer fence. A mismatch
is an explicit credential conflict and cannot cut over or overwrite either side.
A cleanup-required result is surfaced as explicit attention and is never reported
as clean completion. Only a truly `MISSING` binding may be filled by import; a
cleanup-required binding is a conflict until bounded cleanup completes. Safe
continuation requires the same source snapshot and current durable import state.
Import never deletes or rewrites legacy TOML, environment, or keyring sources.
A source without effective accounts, unsupported providers, or customized
policy proposes no policy changes. Legacy defaults are compatibility settings
for a real source, not an importable policy for an empty installation.
Initialization keeps legacy selected while such a source awaits review. After a
complete confirmed apply, import automatically compare-and-swaps managed
selection only when every source account type is supported, no attention remains,
and the guarded final source, private-secret, and target checks all pass. Any
failure, drift, unsupported provider, or cleanup attention leaves legacy selected
for uninterrupted recovery.

## Writer Fences

All legacy CLI/UI writers fail before mutation in managed mode. No legacy writer
is registered through MCP. All managed writers require a selected or explicitly
targeted secure managed catalog and never mutate legacy state. Fences live in
application services, not only CLI/UI command checks.

## Management Status and Doctor

Bounded status distinguishes durable selected mode/catalog from frozen running
mode/catalog, reports bootstrap existence and revision, summarizes effective
legacy source presence without resolving secrets, and includes catalog schema/revision, account counts, incomplete credential
states, and restart requirement. Agent-readable CLI output omits the
local catalog path; richer user-operated interfaces may show a safely displayable
path. A missing, corrupt, incompatible, or insecure selected catalog produces a bounded unavailable
category while preserving the bootstrap state needed to select legacy; status
does not silently fall back. Doctor performs opt-in bounded checks for
bootstrap, file security, schema, binding consistency, secret resolution, and
provider connectivity. Results expose categories and remediation, never values,
SQL, raw provider responses, or reusable locators.

## Acceptance Criteria

- **04-P1:** Protocol access defaults off and survives TOML/environment composition, legacy
  import, managed migration, CLI and UI create/update/readback. Omitted partial
  updates preserve it; explicit false revokes it. Admission rejects incompatible
  filters/grants before secret lookup, with no automatic policy broadening.

- Omitted mutation settings preserve all five grants for new and old managed and
  legacy configurations; account null/omission inherits, explicit lists replace,
  and explicit empty lists are read-only. Persistence/import and CLI/UI preserve
  this distinction and reject unknown classes.
- Account draft destinations round-trip in managed and legacy mode; recipientless
  `save_draft` and recipient-bearing allowlist enforcement remain distinct.

1. Missing bootstrap retains only the historical implicit-legacy rule; explicit
   managed selection fails closed with no fallback.
2. Fresh initialization, v1-preserving migration preparation, successful-import
   cutover, bootstrap-CAS selection, unavailable-catalog recovery, and restart
   semantics are covered through CLI and UI; no catalog activation exists.
3. Every account, policy, catalog, import, binding, and bootstrap mutation
   rejects stale revisions with a bounded current summary; account and policy
   cardinality limits are enforced on both read and write boundaries, including
   the full 1,000-entry recipient and sender policy limit. Empty recipient policy
   denies send, forward, and mailbox saves in both runtime modes, including
   after policy is cleared between independent provider effects. Explicit glob
   authority works for all three operations without bypassing address validation;
   glob syntax survives managed updates, legacy TOML/environment, and import.
4. Soft removal disables provider work and permanently reserves the normalized
   name in this delivery.
5. Every finite management command has a tested single-document JSON success
   contract; dispatched failures have stable codes, no secret/locator fields, and
   preserve exit semantics.
6. CLI endpoint/state preflight occurs before secret input, and connectivity
   failures expose only the approved stable categories and remediation.
7. The MCP catalog contains no account writer in either mode; legacy setup is
   available only through securely interactive CLI/UI with migration guidance.
8. Import preview is deterministic and secret-free across TOML, keyring
   references, environment accounts, and environment policy precedence; apply is
   target-bound, leaves source bytes unchanged, and rejects source, private-secret,
   catalog, or account drift through the final fenced cutover before creating a
   mixed endpoint/credential result or selecting managed mode.
9. Partial import and external cleanup failures return recoverable durable state;
   failed credential saves preserve prior binding authority, and only
   Linux/Windows managed-SQLite insertion claims atomicity with activation.
10. CLI and UI share management application semantics, but adapter scope is
    intentional: provider connectivity tests remain CLI diagnostics and have no
    Web UI route or control; neither interface edits legacy TOML as its normal
    management model.
11. On native Windows NTFS, fresh initialization, selection, selected-catalog
    reopen, CLI startup, and UI startup use the private SQLite secret store and
    satisfy spec 08's reparse, ACL, identity, lock, WAL/SHM, replacement, and
    crash-recovery contract; unsupported Windows path/filesystem classes fail
    before authority or secret effects.
12. Semantic keyword configuration is independently loaded and bounded, is
    never rewritten by the UI or catalog, rejects invalid, duplicate, or system
    keyword mappings, and proves that omitted `description` and `writable`
    values become `""` and `false`.
13. Local attachment source policy and the distinction between omitted and empty
    account lists survive managed updates, migration and reviewed legacy import.
    Invalid directory settings never become unrestricted and filtered account roots
    never become inheritance.
