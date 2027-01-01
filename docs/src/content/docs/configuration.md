---
title: "Configure Email MCP Accounts, TLS, and Policy Settings"
description: "Set up managed or legacy email accounts, choose TLS modes, restrict account actions, configure allowlists, and migrate existing TOML settings."
heading: "Configuration"
headingId: configuration
---

mcp-email-server supports two explicitly selectable configuration modes:

- `legacy` keeps account configuration in TOML and composes documented
  environment overlays;
- `managed` keeps account authority in private SQLite. On Linux and Windows,
  credentials default to its dedicated `managed_secret` table. Windows requires
  a local fixed NTFS catalog protected by handle-bound DACL, reparse, identity,
  and locking checks. macOS uses the operating-system keyring. Managed catalogs
  are not
  supported without the complete platform filesystem-security profile.

A missing configuration file or a v1 TOML source without separate bootstrap
authority remains `legacy` for backward compatibility. Historical `db_location`
continues to name the rebuildable legacy metadata index; it is not a managed
catalog selection. For the default source `config.toml`, selection authority is
stored separately in the owner-only sibling `config.bootstrap.toml`. Every new
sidecar write records `bootstrap_version = 1`, a monotonic `bootstrap_revision`,
an explicit mode, a `managed_selection` marker, and any selected catalog as
`managed_db_location`. Selection uses the bootstrap revision as a
compare-and-swap token under the private `config.bootstrap.toml.lock`; it is
separate from the managed catalog revision. Selection and import never reserialize
or rewrite the v1 source, so comments, ordering, whitespace, and rollback bytes
remain unchanged. A pre-release combined file is accepted read-only; a later
selection write, or the authority step preceding an explicit legacy source write,
materializes its selection into the sidecar without that step changing source
bytes.

## Configuration file {#configuration-file}

The default path is:

```text
~/.config/mcp-email-server/config.toml
```

Set `MCP_EMAIL_SERVER_CONFIG_PATH` to use a different legacy TOML source path.
Relative paths are resolved against the server process's working directory. The
bootstrap sidecar is derived in the same directory by adding `.bootstrap` before
the TOML suffix: `/path/work.toml` uses `/path/work.bootstrap.toml`.

On first use, if the current file does not exist and a legacy file exists at
`~/.config/zerolib/mcp_email_server/config.toml`, the legacy file is copied to
the current location automatically. The destination is created owner-only on
POSIX and with the protected private DACL on Windows; concurrent destination
creation is never overwritten. An explicitly managed file at the old path is
not copied as an import-time side effect.

## Local management UI {#local-management-ui}

`mcp-email-server ui [--no-open] [--port PORT]` provides the user-facing managed
management plane through an embedded React application. The low-level CLI is the
complete headless superset, including provider-connectivity diagnostics. The UI
always binds to `127.0.0.1`; the default port `0` asks the operating system for
an ephemeral port. There is no host, share, debug, reload, daemon, or remote-UI
option. The
default opens the one-time URL directly in the browser; `--no-open` requires an
attached terminal and prints the URL only there. A noninteractive invocation
fails before serving rather than exposing its bootstrap token in logs.

The top-bar language selector defaults to **Auto (Browser)**. It uses the first
supported browser preference: English, Simplified or Traditional Chinese,
Japanese, Korean, German, French, Spanish, or Brazilian Portuguese. Auto respects
an explicit Chinese script; otherwise Taiwan, Hong Kong, and Macao select
Traditional Chinese. Portuguese selects Brazilian Portuguese. If nothing matches,
the UI uses English. Provider guides open in the selected UI language for all nine locales.

An explicit choice is stored in that browser profile's local storage
for the exact UI origin, including the port. Returning to Auto clears it. Use the
same browser profile and fixed `--port PORT` to retain an explicit choice across
launches. If browser storage is blocked, the choice works for the current page.
It is independent of the configuration directory and session lifetime.

After authentication and status inspection, a truly empty installation issues
one CSRF-protected POST that prepares `managed.sqlite3` in the same private
directory as the active source and bootstrap sidecar. The POST rechecks the
effective legacy source, then binds
both the zero revision and absent-file proof under the same secure cross-process
platform lock used by legacy settings writes. No GET mutates state.
If effective TOML/environment legacy content exists, the UI does not initialize
automatically; **Import legacy settings** is an explicit preparation and
review action. A fresh installation creates the catalog and selects managed mode
in one step. With existing v1 content, preparation records the migration
destination while legacy remains selected; it does not import or contact a
provider. A complete reviewed import automatically selects managed mode when all
source account types are supported. Failure or unsupported provider types leave
legacy selected, and no path restarts the process automatically.

**Accounts** lists saved accounts and keeps edit, pause/enable, soft removal,
and password rotation in each account's context. The add form offers ten provider
presets, **Custom IMAP/SMTP**, and a link for Outlook / M365 OAuth2 requirements.
Type an email address to match a known domain, or choose a preset to keep that
provider's settings for a custom address. The contextual setup guide points to
[Email Providers](/providers/) for credentials and server details. The form
keeps connection settings editable and never overwrites manually edited fields.

**Settings** contains **Access & safety**, **Import legacy settings**, and
**Diagnostics & setup**. Each disclosure loads only when opened. The CLI's
`account test` command checks provider connectivity. If older password copies
remain after cleanup fails, **Accounts** offers a bounded cleanup action, even
when no active account remains. Cleanup leaves active passwords in place.

A contextual status area distinguishes settings chosen for the next restart
from those currently running and exposes import, explicit recovery selection,
and restart steps when actionable. Banners with no next action are hidden for an
empty workspace and for settled ready state. There is no catalog activation or
second save step. Account completeness is evaluated per account: an incomplete
account appears in diagnostics and is omitted from MCP discovery without
blocking complete accounts. Ordinary status, conflict,
credential, import, and troubleshooting messages map implementation states to
task language. Catalog-
dependent content remains unavailable until the catalog is usable. Mutable
catalog operations carry the exact reviewed catalog path and bootstrap revision
as well as the relevant catalog or account revision. A selection change
therefore conflicts instead of redirecting a write to a different catalog with
a coincidentally equal numeric revision. A conflict displays a current bounded
non-secret summary and requires explicit review rather than automatic replay.
Legacy mode remains inspectable and importable, but the UI is not a legacy TOML
editor.

The browser process is only an adapter over shared management application
services. It has no provider-connectivity route, mail, generic RPC, filesystem
browser, OpenAPI, or MCP App surface. Managed catalog and attachment effects,
plus oversized-result spill, require the documented POSIX or Windows
filesystem-security profile and fail closed when that complete profile is
unavailable. See [Security](/security/#local-management-ui-security)
for its one-time bootstrap, platform, and session boundaries.

## Managed CLI setup {#managed-cli-setup}

A fresh managed setup creates and selects its catalog in one step:

```bash
mcp-email-server config init --database ~/.config/mcp-email-server/catalog.sqlite3

mcp-email-server account add work \
  --email john@example.com \
  --full-name "John Doe" \
  --imap-host imap.example.com \
  --imap-user john@example.com

mcp-email-server account test work incoming
```

Restart MCP clients when `config status` reports `restart_required=true`.

`account add` prompts for the IMAP password with masked input. Add SMTP with
`--smtp-host`, `--smtp-port`, and `--smtp-user`; the command then prompts for a
separate SMTP password. For non-interactive setup, pass `--password-stdin` and
provide one line for IMAP, followed by one SMTP line when SMTP is configured.
Passwords are never accepted as ordinary command-line values.

`config init` creates a usable SQLite catalog with no staging lifecycle. On a
fresh installation it selects managed mode immediately. If it detects effective
v1 TOML accounts, environment configuration, providers, or customized policy,
it records the migration destination but leaves legacy mode in use until the
reviewed import succeeds. Retrying the same owner-only, structurally valid path
adopts it without resetting data or revisions; a corrupt, foreign, insecure, or
incompatible target is rejected. This makes a retry possible if catalog creation
committed but the bootstrap compare-and-swap did not. Initialization cannot
replace a different catalog while managed mode is selected.

Accounts may be added or updated at any time. A complete account becomes
available without catalog activation or another save. An incomplete enabled
account remains visible to `config doctor` but is omitted from runtime discovery;
it does not block complete accounts. `config select managed` validates catalog
schema/security and the reviewed revision, not global account completeness.
Restart every MCP server process after a selection change.

Useful inspection and management commands are:

```bash
mcp-email-server config status
mcp-email-server config doctor
mcp-email-server config index-health
mcp-email-server config policy
mcp-email-server config update-policy --expected-revision 1 \
  --allowed-recipients 'alice@example.test,bob@example.test'
mcp-email-server account list
mcp-email-server account show work
mcp-email-server account set-secret work incoming
mcp-email-server account test work incoming
mcp-email-server account disable work --expected-revision 3
mcp-email-server account enable work --expected-revision 4
mcp-email-server config cleanup-credentials
mcp-email-server config select legacy
```

### Machine-readable CLI output {#machine-readable-cli-output}

The managed CLI is the low-level agent management API. Its exact catalog,
revision, binding-state, and restart-state terms are intentional and are more
technical than Web UI task language. Every finite `config` and `account` command
supports a leaf `--json` option, as do `reset` and `migrate-credentials`. Put it
after the command:

```bash
mcp-email-server config status --json
mcp-email-server config doctor --json
mcp-email-server account list --json
mcp-email-server account show work --json
```

A dispatched success writes one JSON document to stdout with
`schema_version: 1`, `ok: true`, a stable `command` identifier, command-specific
`data`, and an always-present `warnings` array. Mutations include the relevant
resulting account, binding, catalog, bootstrap-revision, or restart-state fields.
A dispatched application failure
keeps its nonzero exit status and writes one schema-version-1 document with
`ok: false`, a typed stable `error.code`, that code's fixed safe `message`, and
reviewed non-secret `details`. Click usage errors such as a
missing required option happen before command dispatch and remain normal Click
errors in this release.

Schema-version-1 management failures use the following public codes. Callers must
still treat an unknown code as unsupported rather than guessing from its message.

| `error.code`                   | Meaning and recovery                                                     |
| ------------------------------ | ------------------------------------------------------------------------ |
| `revision_conflict`            | Reviewed state changed; inspect the safe `details` revisions and reread. |
| `account_limit_reached`        | The managed account cap was reached; remove an unused account.           |
| `account_name_exists`          | The normalized nickname is reserved, including by a removed account.     |
| `bootstrap_unavailable`        | Bootstrap authority is invalid, unavailable, or busy; inspect status.    |
| `catalog_not_configured`       | Initialize or select a managed catalog before the catalog command.       |
| `catalog_unavailable`          | The selected catalog cannot be opened or validated; run status/doctor.   |
| `credential_store_unavailable` | Restore access to the selected managed secret store and retry.           |
| `import_credential_conflict`   | Legacy and active managed passwords differ; reconcile before cutover.    |
| `import_preview_stale`         | Source or destination changed, or preview expired; preview again.        |
| `import_target_changed`        | The selected import destination changed; preview the new target.         |
| `invalid_input`                | Correct the command values; framework usage errors remain non-JSON.      |
| `storage_unavailable`          | Required local management storage is inaccessible; repair access.        |
| `management_error`             | A bounded management failure has no narrower recovery category.          |
| `runtime_error`                | An unexpected bounded command failure occurred; inspect status.          |

JSON presentation fields are explicit rather than generic dataclass dumps. They
do not include local configuration or database paths, import preview tokens,
secret values, or secret locators. Credential migration JSON reports cleanup
counts, completion state, and warning codes; exact keyring entry names remain
available only in the human-facing text result. Bootstrap parse/write failures
use bounded remediation rather than embedding the private path. `config status
--json` reports `catalog_status` as `not_configured`, `available`, or
`unavailable`, includes `restart_required`, and nests the bounded
doctor report when available. Empty `account list --json` results use
`{"accounts": []}` rather than silent output. `account show --json` includes all
mutable non-secret identity, endpoint/TLS, Sent-copy, revision, and binding
fields so automation can review before a revisioned write.

JSON output is a presentation contract and grants no command authority.
`account add --json` and `account set-secret --json` require
`--password-stdin`; secrets enter the low-level API only through user-controlled
stdin. This prevents an interactive prompt from corrupting the single document
and is intended for user-owned automation, not for sending a credential through
an agent. Interactive `config import-legacy --apply`
rejects `--json` because review and same-process confirmation cannot be reduced
to one result document; JSON preview without `--apply` is supported.

Managed account and binding summaries never print secret locators or values.
Account-create commands carry non-secret endpoint summaries separately from
`SecretStr` credential fields; command representation and equality exclude those
fields. `config doctor` also verifies active secret availability without printing
the secret or locator. Disabled accounts are revalidated and excluded before
every provider access, including calls in an already-running stdio session.
Selecting managed mode never deletes preserved legacy TOML rows, and selecting
legacy mode never deletes the managed catalog.

Managed policy updates use the same canonicalization as legacy configuration:
recipient entries accept exact addresses (including display names) or bare glob
patterns; sender entries also accept glob patterns. Entries are trimmed and
lowercased without losing glob syntax, and empty or duplicate entries are removed while
preserving first occurrence order. `config update-policy` preserves omitted
fields; pass an empty value to `--allowed-recipients` or `--allowed-senders` to
clear that list. These empty values differ deliberately: empty allowed recipients
disables sending, while empty allowed senders does not restrict reading. The Web
UI represents each recipient or sender pattern as an individual add/edit/remove
item rather than a comma-separated field. Every update requires the revision
shown by `config policy`.

For dynamic recipients, use `--allowed-recipients '*@example.com'` to allow a
domain, or `--allowed-recipients '*'` to explicitly allow every valid recipient.
`'*@*'` also allows all. Quote patterns to prevent shell expansion. Matching uses
case-insensitive, whole-address globs (`*`, `?`, `[0-9]`), just like sender policy.
In legacy mode use `allowed_recipients = ["*"]` in TOML or
`MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS='*'` in the environment. These patterns
apply equally to sending, forwarding, general saves, and any recipients supplied
to `save_draft`, not just drafts.

An empty recipient policy also denies `save_to_mailbox`; it is not just an SMTP
switch. This applies in managed and legacy mode, including an omitted legacy
setting or an explicit empty environment override. Older implementations
incorrectly treated an empty list as unrestricted; see the
[recipient policy upgrade note](/security/#recipient-policy-upgrade-note).

## Mail mutation permissions {#mail-mutation-permissions}

`allowed_mutations` controls mail writes independently of recipient/sender
allowlists and SMTP availability. The five classes are `draft`, `organize`,
`delete`, `send`, and `append`. Omitted global settings enable **all five** for
both new and existing configurations: upgrading does not silently make an
account read-only. To restrict writes, choose a subset or explicitly set `[]`.

An omitted/null account override inherits the global defaults. An explicit
account list **replaces**, rather than extends, the global list; an account
`allowed_mutations = []` is read-only. Unknown class names are invalid. Managed
mode edits these values through catalog policy and account configuration; legacy
mode uses the corresponding global and `[[emails]]` fields:

```toml
allowed_mutations = ["draft", "organize", "delete", "send", "append"]

[[emails]]
account_name = "work"
# Omit allowed_mutations to inherit; [] explicitly blocks all mail writes.
allowed_mutations = ["draft", "organize"]
drafts_mailbox = "Drafts"
```

The account editor distinguishes inherited permissions from an explicit list
and exposes the optional `drafts_mailbox`. The global policy editor selects the
same five classes. These are permissions, not a mail composer or approval flow.
See [tool permissions](/tools/#mail-mutation-permissions) for the effect mapping.

For legacy runtime composition, `MCP_EMAIL_SERVER_ALLOWED_MUTATIONS` is a
comma-separated global override, for example `draft,organize`; an explicitly
empty value means no mutation grants. It does not override managed catalog
policy. Account overrides still replace the global list.

`drafts_mailbox` names an existing mailbox exactly. If omitted, `save_draft`
requires exactly one mailbox with the special-use `\Drafts` attribute; it does
not guess a name or create a mailbox. `save_draft` permits a recipientless draft,
including with an empty recipient allowlist. Every supplied To/CC/BCC address
still requires a match. General `save_to_mailbox` continues to enforce its
recipient policy and requires `append`, even when saving to a Drafts folder.

Endpoint ports must be between 1 and 65535, and implicit TLS cannot be combined
with STARTTLS. `account add` checks the selected catalog and these non-secret
endpoint rules before prompting or reading a credential; application services
revalidate them for every caller.

A failed `account set-secret` returns a typed error and does not persist an
intermediate binding or change the current binding authority. `config
index-health` prints bounded rebuildable-projection status and problems. `account
test ACCOUNT [incoming|outgoing]` is the retained low-level, agent-facing
connectivity diagnostic (not a Web UI capability) and exits nonzero for a typed
connection failure and never prints a success sentence in that case. JSON
failures use one of `timeout`, `endpoint_unavailable`, `credential_unavailable`,
`authentication_or_provider_rejected`, or `tls_or_connection_failed`; messages
contain bounded remediation rather than provider exception text. An outgoing test
checks for a configured SMTP endpoint before resolving its credential, authenticates,
submits `MAIL FROM` with the configured account email address, and resets the
transaction without issuing `RCPT TO` or `DATA`. Success therefore proves that
the server accepted the envelope sender, but not that it would accept a recipient
or message body. Typed IMAP/SMTP authentication, sender rejection, and timeout
failures retain the correct category.

### Advanced protocol access {#advanced-protocol-access}

`allow_protocol_commands` is a per-account boolean, **false by default**. In the
UI, find **Allow protocol commands** under **Permissions & tags**.
It is separate from mutation grants and is never inherited from global policy.
The same account field is available in legacy TOML and as
`MCP_EMAIL_SERVER_ALLOW_PROTOCOL_COMMANDS` (default `false`) for the
environment-composited account. Legacy import preserves the explicit value;
the CLI preview displays it and the UI warns before copying enabled protocol access.

Enable it only if you want the broader raw protocol semantics: mailbox deletion,
expunge, arbitrary flags and keywords, and raw MIME access without focused-tool
filtering, semantic tags or destination safeguards. Existing tools retain their
current restrictions. The executor rejects incompatible profiles:

| Protocol | Required in addition to the opt-in                                                                                            |
| -------- | ----------------------------------------------------------------------------------------------------------------------------- |
| IMAP     | Enabled incoming account; effective `organize`, `delete`, `append`; empty `allowed_senders`; `enable_attachment_content=true` |
| SMTP     | Enabled outgoing account; effective `send`; explicit `*` in `allowed_recipients` (empty denies all)                           |

The server never changes grants or filters to satisfy this gate. An organize-only
account must use focused tools even for a raw read or COPY. MCP cannot enable
this access. A user can enable or revoke it through the revision-checked CLI:

```bash
mcp-email-server account show personal --json
mcp-email-server account update personal --expected-revision 3 --allow-protocol-commands
# Use the revision returned by the update when revoking:
mcp-email-server account update personal --expected-revision 4 --no-allow-protocol-commands
```

Use your actual current revision, not the illustrative numbers above. Omission
on an update preserves the flag; new accounts and migrated accounts remain off.
See [`email_command`](/tools/#email_command-advanced-protocol-operations) for
local HELP, syntax, limits and completion semantics.

### Managed account lifecycle {#managed-account-lifecycle}

On Linux and Windows, `account add` and `account set-secret` insert the new value
into the private `managed_secret` table and activate its binding/revision in one
SQLite transaction. On macOS, the system keyring write precedes one
compare-and-swap activation transaction. Any failure before
activation returns an error without persisting an intermediate binding or
changing current binding authority. During rotation, activation first marks the
old active value `CLEANUP_REQUIRED`; confirmed deletion clears that state, while
an external or follow-up deletion failure retains it.

`account show` prints the current account revision. Pass that value with
`--expected-revision` to `account update`, `account disable`, `account enable`,
`account remove-secret`, and `account remove`. A stale value is rejected without
applying the write; inspect the account again and decide whether to retry against
the new state.

`account update` can rename an account, change identity fields and endpoint
settings, add or remove SMTP, and change Sent-copy behavior. A new SMTP endpoint
requires all host, port, username, and TLS fields. An enabled account cannot be
left with an incomplete endpoint/binding pair. Remove its SMTP credential before
using `--remove-outgoing`.

Disable an account before removing one of its credentials. Credential removal
first detaches the active binding in SQLite, then attempts deletion from the
selected managed secret store. If deletion cannot be confirmed, `config doctor`
reports `CLEANUP_REQUIRED`; run the bounded `config cleanup-credentials --limit
100` command after storage access is restored. Re-enabling validates all required
active credentials outside a SQLite transaction and rejects concurrent revision
changes. A failed new save returns an error, leaves no intermediate binding, and
preserves the prior binding authority.

`account remove NAME --expected-revision REV --confirm NAME` is an intentional
soft removal. The exact name confirmation is required. The row no longer appears
as an available account, while its stable operational identity, endpoints, and
binding metadata remain for bounded cleanup; hard purge is not part of this
release. Before committing the tombstone, the service marks every referenced
credential value `CLEANUP_REQUIRED`, then attempts bounded deletion from the
selected store.
Successfully deleted values are finalized as superseded; failures remain visible
to `config doctor` and `config cleanup-credentials`. The normalized-name
tombstone is permanent in this delivery, so the removed account name cannot be
reused.

Legacy and managed authority each allow at most 1,000 configured live accounts,
1,000 recipient allowlist entries, and 1,000 sender allowlist entries. Managed
writes reject larger snapshots before commit. Discovery also applies the shared
8 MiB canonical serialized-result ceiling and fails with `limit_exceeded` rather
than truncating authority data.

### Import stored legacy configuration {#import-stored-legacy-configuration}

Import is explicit and preview-first. Initialize a migration destination, then run:

```bash
mcp-email-server config import-legacy
mcp-email-server config import-legacy --apply
# Review the displayed plan, then type IMPORT at the prompt.
```

The preview reads the effective legacy view without resolving secrets: stored
TOML email accounts, unsupported provider names, exact-name environment account
replacement or environment-account insertion, and environment boolean/allowlist
overrides. Credential source is reported as `plaintext`, `keyring`, or
`environment`; preview uses redacted endpoint models, does not read environment
password values or the keyring, and does not place TOML password material in the
snapshot or plan. Password-variable presence is detected by enumerating names,
not retrieving values. Apply resolves required plaintext, keyring, or current
environment credentials through the normal managed save workflow and leaves the
source TOML, environment, and legacy keyring entries unchanged. Preparation keeps
legacy selected. A complete successful import automatically selects managed mode only when every
source account type is supported and no cleanup attention remains. Final cutover
holds the shared source/selection lock and a managed-catalog writer fence while
rechecking the exact source snapshot, imported private credential values, final
catalog/account revisions, and bootstrap compare-and-swap. Any failure or drift
keeps legacy selected; unsupported provider-style accounts are reported and
prevent automatic cutover until the user explicitly decides whether to select
the supported managed subset.

Each preview has a random one-time token, a SHA-256 fingerprint of the bounded
non-secret source snapshot, creation time, a ten-minute lifetime, and exact
catalog, policy, and per-account target revisions. Account rows show their full
non-secret endpoint/TLS/user/save-to-sent settings and whether each credential
comes from plaintext TOML, the legacy keyring, or environment; no secret value
or reusable locator is shown. CLI `--apply` prints this plan before it prompts
for the exact word `IMPORT`, so confirmation cannot be supplied before review.
A no-change plan needs no prompt, but when all source account types are supported,
**Finish setup**/`--apply` still verifies that each legacy password equals its
active managed counterpart and attempts the guarded final cutover; it never
returns early merely because no rows need writing.
Apply consumes the token, verifies that the selected catalog path and bootstrap revision still
match the private preview, and rejects expiry or source/target drift before the
next credential resolution or write. Selection is checked again immediately
before every account, credential, and policy write; apply advances only revisions
caused by its own completed steps. Preview capability state is expired on access and capped at
32 entries per process. In the UI, preview creation is a CSRF-protected POST,
not a state-changing GET.

A repeated import is deterministic: exact matching accounts and policy are
reported unchanged only after their active managed passwords are privately proven
equal to the current legacy values, genuinely `MISSING` bindings can be filled,
and a changed, renamed, normalized-name-colliding, or previously soft-removed
destination is reported as a conflict before any destination write. A password
mismatch is a credential conflict: neither side is overwritten and legacy remains
selected until the user updates or removes the managed credential and retries.
Planning also rejects normalized collisions within the source and account-limit
overflow. If the effective source account changes between planning and
credential resolution, apply fails and requires a new preview rather than
mixing an old endpoint with a new secret. A committed credential outcome that needs cleanup is reported explicitly rather
than claimed as clean success. A cleanup-required binding becomes an explicit
conflict until cleanup completes. Failed credential saves preserve prior binding
authority. Resolve conflicts or cleanup attention, preview again, and test
imported endpoints. A complete supported import has already selected managed
mode; otherwise make any later selection explicit.

## Operational metadata database {#operational-metadata-database}

`list_emails_metadata` uses `db_location` for a bounded, rebuildable metadata
projection. Managed mode stores that projection beside the authoritative catalog
in the selected managed database. Legacy and environment-composited accounts use
the configured `db_location`, whose default is `db.sqlite3` next to the active
configuration file. The server creates this operational database only when the
metadata workflow first needs it.

Legacy source mapping stores a stable non-secret fingerprint and never copies an
account password, keyring entry, endpoint row, or secret locator into managed
configuration tables. The projection may contain mailbox names and message
headers needed by the public metadata result. Removing the operational database
only discards rebuildable observations; it does not remove accounts or mail.

Managed storage uses one exact current schema for account authority, the
platform-selected secret binding, and the operational projection. On Linux and
Windows, any copy, snapshot, or backup of this database includes plaintext values
from `managed_secret`; protect every copy with private access equivalent to the
original and never treat the catalog as a non-secret database. Catalogs from v3 through v10 migrate automatically to v11 on the first catalog access. The
transaction preserves accounts, policy, bindings, secrets, and revisions; it preserves existing Sent copy choices and adds empty per-account sender identity lists for versions before v9. Sources before v8 receive default-disabled local PGP/MIME decryption. Sources before v7 also receive
a nullable To-only address field in the metadata cache. Sources before v6
receive default-disabled protocol access. Sources before v5 also receive all five global
mutation grants, inheriting account overrides, and an unset draft mailbox. A v3
source additionally receives empty account tag mappings and the disabled
attachment-content policy. Exact schema and invariant checks finish before v11
is recorded; failure leaves the original version intact. Other unsupported
versions, corrupt storage, and insecure storage fail closed. Legacy TOML,
environment, and keyring sources remain supported through explicit import. In
legacy mode, an unavailable or unsafe operational database produces a bounded
warning and the metadata query uses its bounded IMAP fallback instead.

### Upgrading a managed catalog to v11 {#upgrading-a-managed-catalog-to-v9}

Managed catalogs from v3 through v10 migrate transactionally to v11. Existing
`save_to_sent` values stay explicit, even when they match the former default.
To follow the new recommendation, choose **Default** in the SMTP editor.
Catalogs older than v10 retain unrestricted local attachment access; new catalogs
start with it disabled. In upgrades from before v7, the To-only cache field
starts as unknown and local To queries refetch missing headers. Legacy operational databases at v1 or v6 receive the same
cache-field migration. Account grants and other configuration remain intact.
Migration never reads credential values.

1. Stop every MCP, UI, and CLI process using the selected catalog before opening
   it with the new application. Even an inspection command can trigger migration.
2. Keep a private, consistent pre-upgrade backup of the catalog and its matching
   bootstrap selection. Use a SQLite-aware backup that includes committed WAL
   data; copying only a live main database file is not a reliable backup. On
   macOS, preserve the corresponding keyring entries as well.
3. Upgrade UI, CLI, and MCP together to the same release, then restart each MCP
   client. Do not leave an older process sharing the newly migrated catalog.

Older versions cannot open v11. Downgrading only the package
is therefore insufficient: stop the new processes and restore the matching
pre-upgrade catalog and bootstrap with the older application. This restores
local configuration to the backup point, not provider-side email effects or
later keyring changes. Keep both database copies private. No automatic downgrade
or destructive catalog recreation is performed.

## Legacy configuration precedence {#legacy-configuration-precedence}

The following composition applies only in `legacy` mode. The TOML file provides
the base settings, then environment variables are applied as follows:

- Global boolean and allowlist environment variables override the matching TOML
  values.
- `MCP_EMAIL_SERVER_CREDENTIAL_STORAGE` overrides the TOML storage mode.
- A complete environment-provided email account replaces a TOML account with
  the same `account_name`.
- If no TOML account has that name, the environment-provided account is added
  before the TOML accounts.

An environment account is created only when `MCP_EMAIL_SERVER_EMAIL_ADDRESS`,
a non-empty `MCP_EMAIL_SERVER_PASSWORD`, and `MCP_EMAIL_SERVER_IMAP_HOST` are all
present. The generic password remains required even when separate IMAP or SMTP
password variables are provided. An absent or explicitly empty role-specific
password falls back to that generic password in both legacy runtime and managed
import.

`migrate-credentials` is intentionally different: it migrates only the stored
TOML configuration and ignores environment-provided accounts and overrides. Its
stored load, keyring/TOML commit, and checked plaintext cleanup run under the same
legacy write transaction as store/reset, so concurrent operations cannot leave a
sentinel referring to a deleted credential.

Legacy runtime continues to compose this view without persisting it. Managed
import explicitly copies the reviewed effective account/policy view and required
credentials into managed SQLite/SecretStore state; it never rewrites the legacy
TOML or environment. Legacy TOML/environment/keyring behavior remains a
compatibility input and explicit import source; account management is available
only through the managed CLI and authenticated local UI.

`credential_storage` controls only how persistent settings are written. It does
not protect passwords stored in an MCP client configuration, process
environment, CI definition, or container metadata. Prefer the platform's secret
injection mechanism and restrict access to any file containing literal values.

## TOML example {#toml-example}

The following example contains all commonly used account fields:

```toml
credential_storage = "auto"
enable_attachment_download = false
enable_attachment_content = false
enable_pgp_decryption = false
allowed_recipients = []
allowed_senders = []
report_blocked_mutations = false

[[emails]]
account_name = "work"
description = "Work mailbox"
full_name = "John Doe"
email_address = "john@example.com"
save_to_sent = true
sent_folder_name = "Sent"

[[emails.tags]]
name = "todo"
keyword = "$label4"
description = "Messages requiring an action"
writable = true

[emails.incoming]
user_name = "john@example.com"
password = "your-password"
host = "imap.example.com"
port = 993
use_ssl = true
start_ssl = false
verify_ssl = true

[emails.outgoing]
user_name = "john@example.com"
password = "your-password"
host = "smtp.example.com"
port = 465
use_ssl = true
start_ssl = false
verify_ssl = true
```

`description`, `save_to_sent`, and `sent_folder_name` are optional. Remove the
entire `[emails.outgoing]` table for an IMAP-only account.

When credentials are stored in the operating system keyring, password values in
this file are replaced by the reserved `__KEYRING__` marker. Do not enter that
value as a real password. See [Credential storage](/security/#credential-storage).

## Multiple accounts {#multiple-accounts}

Add one `[[emails]]` entry per account:

```toml
[[emails]]
account_name = "personal"
full_name = "John Doe"
email_address = "john@example.com"

[emails.incoming]
user_name = "john@example.com"
password = "personal-password"
host = "imap.example.com"
port = 993
use_ssl = true
start_ssl = false
verify_ssl = true

[[emails]]
account_name = "work"
full_name = "John Doe"
email_address = "john@company.example"

[emails.incoming]
user_name = "john@company.example"
password = "work-password"
host = "imap.company.example"
port = 993
use_ssl = true
start_ssl = false
verify_ssl = true
```

Every `account_name` must be unique across the configuration. MCP tools use this
name to select an account.

The environment variable interface describes one account. Use TOML or the UI
when persistent configuration requires multiple accounts.

## TLS modes {#tls-modes}

Each IMAP or SMTP server has three related fields:

| Mode                       | `use_ssl` | `start_ssl` | Typical port                            |
| -------------------------- | --------- | ----------- | --------------------------------------- |
| Implicit TLS               | `true`    | `false`     | IMAP 993, SMTP 465                      |
| STARTTLS                   | `false`   | `true`      | IMAP 143, SMTP 587                      |
| Plain connection, insecure | `false`   | `false`     | Trusted local or isolated networks only |

Do not enable both implicit TLS and STARTTLS for the same server. Keep
`verify_ssl = true` unless connecting to a trusted local service with a
self-signed certificate.

Without implicit TLS or STARTTLS, credentials and message content can travel in
plaintext, and `verify_ssl` has no effect. Do not use a plain connection to a
remote mail service. Limit it to a trusted local bridge, an encrypted tunnel,
or an otherwise isolated network.

## IMAP-only accounts {#imap-only-accounts}

SMTP configuration is optional. The MCP tool catalog is static, so `send_email`
and `forward_email` are still advertised when every account omits SMTP; a call
for an IMAP-only account fails its capability check before SMTP access.

`forward_email` is a send even though it begins by reading a message over IMAP,
so it also requires SMTP and cannot be used with an IMAP-only account. Its
source read is attempted only after that capability check.

IMAP-only does not mean read-only. These tools can still change mailbox state:

- `save_to_mailbox`
- `set_email_flags`
- `mark_emails_as_read`
- `move_emails`
- `archive_emails`
- `delete_emails`

See [IMAP-only accounts](/guides/#imap-only-accounts) for examples.

## Saving sent email {#saving-sent-email}

In **Outgoing mail (SMTP)**, choose whether the app appends an IMAP copy after
SMTP accepts a message. This applies to new mail, forwards, and sent drafts.

- **Default** (`null` in JSON; omit the TOML key or unset the environment variable): a custom `sent_folder_name` turns the copy on. Otherwise, the app skips it for the matching accounts below and saves one for other accounts.
- **Always save** (`true`) requests the app copy even if your provider also archives the message. Use this to keep Bcc recipients or choose a custom folder. Provider copies may omit Bcc.
- **Off** (`false`) skips the app copy even with a custom folder. It does not change webmail settings.

With matching IMAP and SMTP logins, the app expects automatic archiving at
`smtp.163.com`, `smtp.126.com`, `smtp.yeah.net`, `smtp.qiye.163.com`, `smtp.qq.com`,
`smtp.zoho.com`, `smtp.qiye.aliyun.com`, `smtp.office365.com`, and `smtp.gmail.com`
(the last requires `imap.gmail.com`). Hosts and logins are trimmed and compared
case-insensitively. Host matching is exact. A different relay login or a local
bridge keeps the app copy on. Provider policies vary; check webmail if a copy is
missing or appears twice. `account test work outgoing` checks SMTP with `MAIL FROM`
and `RSET` but sends no `DATA`, so it cannot verify archiving.

`account show work --json` and import preview show the raw `save_to_sent`,
`effective_save_to_sent`, `default_save_to_sent`, and `save_to_sent_default_reason`
(`custom_sent_folder`, `provider_auto_saves`, or `app_default`). Use the current
revision from `account show` in place of `3`:

```bash
mcp-email-server account update work --expected-revision 3 --clear-save-to-sent
```

`account add` and `account update` also accept `--save-to-sent` and
`--no-save-to-sent`. Omit both when adding to follow the default. Omission on
update preserves the current choice. Use `--clear-sent-folder` to clear an old
custom destination as well.

The server attempts to detect common folders, including:

- `Sent`
- `INBOX.Sent`
- `Sent Items`
- `Sent Mail`
- `[Gmail]/Sent Mail`

Set a custom folder when auto-detection is not suitable:

```toml
[[emails]]
account_name = "work"
save_to_sent = true
sent_folder_name = "INBOX.Sent"
```

Set `save_to_sent = false` to disable the IMAP append after sending. The
environment equivalents are `MCP_EMAIL_SERVER_SAVE_TO_SENT` and
`MCP_EMAIL_SERVER_SENT_FOLDER_NAME`.

## Sender addresses {#sender-addresses}

Each account sends from its primary `email_address` by default. To allow aliases, open
**Account details → Sender addresses** in the local UI, or pass one or more
`--allowed-from-address` options to `account add` or `account update`:

```sh
mcp-email-server account update work --expected-revision 3 \
  --allowed-from-address 'Acme Support <support@acme.example>' \
  --allowed-from-address '*@mydomain.example'
```

An update replaces the list; `--clear-allowed-from-addresses` restores primary-only sending.
`account show` and legacy import previews show the identities. In a legacy `[[emails]]` table:

```toml
allowed_from_addresses = [
  "*@mydomain.example",
  { address = "support@acme.example", full_name = "Acme Support" },
  { address = "notifications@acme.example", full_name = "" },
]
```

Omitting `full_name` inherits the account name; an explicitly empty string sends a bare address.
Matching is case-insensitive over the entire address. Exact entries win, then the primary address,
then the first matching glob. Omitting `from_address` always selects the primary name and address.
This per-account list is independent of the global inbound `allowed_senders` filter.

## Outgoing message headers {#outgoing-message-headers}

Every outgoing MIME message carries a single top-level `MIME-Version: 1.0`
header. The configured full name is an RFC 5322 display name: punctuation such as
`@`, commas, and quotes is safely quoted, while non-ASCII display text paired with
an ASCII addr-spec is encoded without forcing SMTPUTF8. SMTP `MAIL FROM` always
uses the resolved sender address as its RFC 5321 reverse-path.
An internationalized addr-spec or thread-header identifier requires SMTPUTF8 for
delivery and RFC 6855 UTF8 support for Draft or Sent-copy APPEND. RFC 6531 also
requires the SMTP server to advertise 8BITMIME and the client to request
`BODY=8BITMIME` whenever SMTPUTF8 is used. Drafts and Sent copies use the same
correctly formatted `From` header and fail before APPEND when the provider cannot
negotiate the required UTF8 mode.

The server also adds `User-Agent: mcp-email-server` and
`X-Mailer: mcp-email-server` as de-facto application identifiers for
compatibility with providers that inspect sender-software identification. These
identifiers are fixed and contain no account-specific information.

## Global settings {#global-settings}

| Setting                      | Default  | Description                                                                                          |
| ---------------------------- | -------- | ---------------------------------------------------------------------------------------------------- |
| `credential_storage`         | `"auto"` | Select `auto`, `keyring`, or `plaintext` credential storage.                                         |
| `enable_attachment_download` | `false`  | Allow `download_attachment` to write files.                                                          |
| `enable_attachment_content`  | `false`  | Allow `get_attachment_content` to return attachment bytes through MCP.                               |
| `enable_pgp_decryption`      | `false`  | Allow local stdio reads to decrypt top-level OpenPGP/MIME using GnuPG.                               |
| `allowed_recipients`         | `[]`     | Exact addresses or globs; `*` explicitly allows all; empty denies sending and recipient-bound saves. |
| `allowed_senders`            | `[]`     | Incoming `From` patterns; empty does not restrict reading.                                           |
| `report_blocked_mutations`   | `false`  | Report blocked message IDs instead of returning privacy-preserving no-ops.                           |

In managed mode, enable attachment content transfer with
`mcp-email-server config update-policy --enable-attachment-content` and inspect
it with `mcp-email-server config policy`. The current managed policy is applied
when each account is resolved, independently of `enable_attachment_download`;
legacy TOML and environment flags do not override it.

### Files attached from the server {#local-attachment-sources}

In **Settings → Access & safety**, use **Attach files from this server** to choose:

| Mode           | Effect                                                                                                                                                                                                                                     |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `disabled`     | Block new server-file attachments for every account. Default for newly initialized managed catalogs.                                                                                                                                       |
| `restricted`   | Allow files within one or more absolute directories on the server host, including their descendants. This is the recommended mode when attachments are needed.                                                                             |
| `unrestricted` | Allow any server path that passes filesystem checks and is readable by the process. Upgraded catalogs and legacy TOML/environment configurations without a policy retain this path scope for compatibility. Use only with trusted clients. |

Use absolute file paths when more than one effective directory applies. With one
allowed directory, a relative file path starts there. With unrestricted access
and no account restriction, it starts in the server process's working directory.

Under an account's **Permissions & tags**, choose **Inherits defaults**,
**Disabled**, or **Allowed directories only**. An account list narrows the global
policy: only entries equal to or beneath a global allowed directory apply in
restricted mode. If none apply, the account cannot attach files. A global
**Disabled** setting always wins. For MCP clients on another host or in Docker,
the paths are on the server or inside its container, not on the client.

**Choose directory…** opens a folder dialog on the computer running the
management UI server when its local desktop and Python's optional Tk support
are available. Use **Enter path manually** on another computer or without a
working picker. In the account editor, **Use a global directory…** copies an
existing allowed directory into the list; enter a path manually to narrow it to
a subdirectory. Picking a directory only fills the form. Save to apply the policy.

To change the managed global policy from the terminal, use the revision from
`mcp-email-server config policy` (replace `N` below):

```bash
mcp-email-server config update-policy --expected-revision N \
  --local-attachment-access restricted \
  --attachment-source-directories '["/srv/mail-staging", "/srv/reports"]'
```

When switching to `unrestricted` from `restricted`, pass
`--attachment-source-directories '[]'` to clear the global list. On `account add`
and `account update`, the same option accepts a JSON array, `'[]'` to block all
local files for the account, or `inherit` to clear the override. On update,
omitting the option leaves the account setting unchanged.

For legacy mode, set `local_attachment_access` and
`attachment_source_directories` at the top level of the TOML file:

```toml
local_attachment_access = "restricted"
attachment_source_directories = ["/srv/mail-staging", "/srv/reports"]
```

Inside a `[[emails]]` entry before its nested tables, omit
`attachment_source_directories` to inherit, use `[]` to deny, or specify a narrower
list such as `["/srv/reports/finance"]`. Use local drive-letter paths on Windows
and quote backslashes for the chosen TOML string or JSON syntax. A reviewed legacy
import shows both the global setting and any account-specific lists that it will
copy. See [attachment source security](/security/#local-attachment-sources) for
filesystem requirements.

### Local PGP/MIME decryption {#local-pgpmime-decryption}

Install GnuPG so `gpg` (on Windows, `gpg.exe`) is on the absolute PATH of the
MCP server process. Use the same local user and GnuPG home that can decrypt your
mail. No key material or passphrase goes in the server configuration.

- **Managed:** Under **Settings → Access & safety**, select **Decrypt PGP/MIME emails
  locally using GnuPG**, or use `mcp-email-server config update-policy --expected-revision N --enable-pgp-decryption`
  with the revision from `mcp-email-server config policy`. Use `--disable-pgp-decryption` to turn it off.
- **Legacy:** Set `enable_pgp_decryption = true` at the top level of the TOML file
  or set `MCP_EMAIL_SERVER_ENABLE_PGP_DECRYPTION=true` in the server environment
  and restart. A reviewed legacy import may bring this policy into managed mode.

This global setting applies to all configured accounts on local MCP stdio.
SSE and Streamable HTTP continue returning the original encrypted view.
See [decrypted mail and client trust](/security/#decrypted-mail-and-client-trust).

See [Security](/security/) before enabling attachment downloads or applying
allowlists.

## Semantic IMAP tags {#semantic-imap-tags}

Semantic tags belong to an email account. In managed mode, add or edit them in
the account form in `mcp-email-server ui`. In legacy mode, define
`[[emails.tags]]` entries inside the corresponding `[[emails]]` account, as
shown in the TOML example above.

`name` is the stable semantic value used by MCP tools; `keyword` is the provider
IMAP keyword. Both are required and are unique within an account, ignoring case.
`description` defaults to `""`, and `writable` defaults to `false`. Consequently,
omitting `writable` never grants permission to change that tag. Keywords must be
non-system IMAP keyword atoms; standard flags such as `\\Seen` are rejected.
Managed changes are read from current account authority. Restart the MCP server
after changing legacy TOML.

## Environment variable reference {#environment-variable-reference}

### Account variables {#account-variables}

| Variable                                     | Default                   | Required | Description                                                                                                                                 |
| -------------------------------------------- | ------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `MCP_EMAIL_SERVER_ACCOUNT_NAME`              | `default`                 | No       | Account identifier used by MCP tools.                                                                                                       |
| `MCP_EMAIL_SERVER_ALLOWED_FROM_ADDRESSES`    | Empty                     | No       | Comma-separated sender addresses or patterns for the environment account; each inherits its display name.                                   |
| `MCP_EMAIL_SERVER_FULL_NAME`                 | Email local part          | No       | Display name used in outgoing messages.                                                                                                     |
| `MCP_EMAIL_SERVER_EMAIL_ADDRESS`             | None                      | Yes      | Account email address.                                                                                                                      |
| `MCP_EMAIL_SERVER_USER_NAME`                 | Email address             | No       | Shared IMAP and SMTP username.                                                                                                              |
| `MCP_EMAIL_SERVER_PASSWORD`                  | None                      | Yes      | Shared password and required environment-account trigger.                                                                                   |
| `MCP_EMAIL_SERVER_IMAP_HOST`                 | None                      | Yes      | IMAP server host.                                                                                                                           |
| `MCP_EMAIL_SERVER_IMAP_PORT`                 | `993`                     | No       | IMAP server port.                                                                                                                           |
| `MCP_EMAIL_SERVER_IMAP_SSL`                  | `true`                    | No       | Use implicit TLS for IMAP.                                                                                                                  |
| `MCP_EMAIL_SERVER_IMAP_START_SSL`            | `false`                   | No       | Upgrade the IMAP connection with STARTTLS.                                                                                                  |
| `MCP_EMAIL_SERVER_IMAP_VERIFY_SSL`           | `true`                    | No       | Verify the IMAP TLS certificate.                                                                                                            |
| `MCP_EMAIL_SERVER_IMAP_USER_NAME`            | Shared username           | No       | IMAP-specific username.                                                                                                                     |
| `MCP_EMAIL_SERVER_IMAP_PASSWORD`             | Shared password           | No       | Non-empty IMAP-specific password; empty uses shared.                                                                                        |
| `MCP_EMAIL_SERVER_SMTP_HOST`                 | None                      | No       | SMTP server host; enables sending when present.                                                                                             |
| `MCP_EMAIL_SERVER_SMTP_PORT`                 | `465`                     | No       | SMTP server port.                                                                                                                           |
| `MCP_EMAIL_SERVER_SMTP_SSL`                  | `true`                    | No       | Use implicit TLS for SMTP.                                                                                                                  |
| `MCP_EMAIL_SERVER_SMTP_START_SSL`            | `false`                   | No       | Upgrade the SMTP connection with STARTTLS.                                                                                                  |
| `MCP_EMAIL_SERVER_SMTP_VERIFY_SSL`           | `true`                    | No       | Verify the SMTP TLS certificate.                                                                                                            |
| `MCP_EMAIL_SERVER_SMTP_USER_NAME`            | Shared username           | No       | SMTP-specific username.                                                                                                                     |
| `MCP_EMAIL_SERVER_SMTP_PASSWORD`             | Shared password           | No       | Non-empty SMTP-specific password; empty uses shared.                                                                                        |
| `MCP_EMAIL_SERVER_SAVE_TO_SENT`              | Provider-aware            | No       | Override the provider-aware IMAP Sent copy (`true` or `false`).                                                                             |
| `MCP_EMAIL_SERVER_SENT_FOLDER_NAME`          | Auto-detected             | No       | Override the Sent folder name.                                                                                                              |
| `MCP_EMAIL_SERVER_ACCOUNT_ALLOWED_MUTATIONS` | Inherit global            | No       | CSV grants for the environment-created account; empty means read-only. Omit to inherit; `inherit` is a CLI value, not an environment value. |
| `MCP_EMAIL_SERVER_DRAFTS_MAILBOX`            | Unique special-use Drafts | No       | Exact existing draft mailbox for the environment-created account; omit for discovery.                                                       |

`MCP_EMAIL_SERVER_ACCOUNT_ATTACHMENT_SOURCE_DIRECTORIES` sets a JSON array of
absolute server directories for the environment-created account. Omit it to
inherit the global mode and list; use `[]` to block that account's local files.

Boolean values accept `true`, `1`, `yes`, or `on` as true, ignoring case. Other
values are treated as false. Do not add surrounding whitespace to these values.

### Global variables {#global-variables}

For legacy local file sources, `MCP_EMAIL_SERVER_LOCAL_ATTACHMENT_ACCESS`
overrides the mode and `MCP_EMAIL_SERVER_ATTACHMENT_SOURCE_DIRECTORIES`
overrides the root list with a JSON array of absolute server directories.
Restricted mode requires a nonempty list; invalid settings do not grant access.
These variables do not override a managed catalog.

| Variable                                            | Default                                                         | Description                                                                                                                                                                      |
| --------------------------------------------------- | --------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `MCP_EMAIL_SERVER_CONFIG_PATH`                      | `~/.config/mcp-email-server/config.toml`                        | Use a custom TOML path.                                                                                                                                                          |
| `MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_DOWNLOAD`       | `false`                                                         | Override attachment file-download access.                                                                                                                                        |
| `MCP_EMAIL_SERVER_ENABLE_PGP_DECRYPTION`            | `false`                                                         | Override local PGP/MIME decryption for legacy stdio.                                                                                                                             |
| `MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_CONTENT`        | `false`                                                         | Override attachment MCP-content transfer access.                                                                                                                                 |
| `MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS`               | Empty                                                           | Comma-separated recipients; empty disables sending.                                                                                                                              |
| `MCP_EMAIL_SERVER_ALLOWED_SENDERS`                  | Empty                                                           | Comma-separated sender globs; empty does not restrict reading.                                                                                                                   |
| `MCP_EMAIL_SERVER_ALLOWED_MUTATIONS`                | All five classes                                                | CSV global grants (`draft,organize,delete,send,append`); empty blocks writes for inheriting accounts.                                                                            |
| `MCP_EMAIL_SERVER_REPORT_BLOCKED_MUTATIONS`         | `false`                                                         | Override blocked mutation reporting.                                                                                                                                             |
| `MCP_EMAIL_SERVER_CREDENTIAL_STORAGE`               | TOML value or `auto`                                            | Override credential storage with `auto`, `keyring`, or `plaintext`.                                                                                                              |
| `MCP_EMAIL_SERVER_LOG_LEVEL`                        | `INFO`                                                          | Set the Loguru logging level, such as `DEBUG` or `WARNING`.                                                                                                                      |
| `MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH`            | `auto`                                                          | `literal`, `quoted`, or `auto`. `auto` quotes non-ASCII IMAP SEARCH text for `imap.qq.com` and uses synchronizing UTF-8 literals elsewhere. A legacy account field overrides it. |
| `MCP_EMAIL_SERVER_IMAP_SEARCH_MODE`                 | `local` on the two Alibaba Mail hosts below; `server` elsewhere | `server` sends subject, from, and to to IMAP SEARCH. `local` filters those headers from the metadata observation. A legacy account field overrides the environment variable.     |
| `MCP_EMAIL_SERVER_METADATA_SNAPSHOT_ROWS`           | `1000`                                                          | Maximum rows in one metadata projection. An integer from 1 through 100000. Mailboxes above this stay partial and are listed from IMAP.                                           |
| `MCP_EMAIL_SERVER_METADATA_REFRESH_TIMEOUT_SECONDS` | `60`                                                            | Per-batch timeout for a metadata projection refresh, from 1 to 3600 seconds. It does not change other IMAP or SMTP deadlines.                                                    |
| `MCP_EMAIL_SERVER_METADATA_HEADER_BUDGET_BYTES`     | `4194304`                                                       | Aggregate raw-header budget. 65536 through 67108864 bytes. A refresh applies it to each UID batch; a filtered metadata query applies it once.                                    |
| `MCP_EMAIL_SERVER_METADATA_REFRESH_BATCH_SIZE`      | `100`                                                           | Newest-first UID count for one refresh batch, from 1 to 1000. The batch is also capped so maximum-size headers cannot exceed the header budget.                                  |

`MCP_EMAIL_SERVER_IMAP_NON_ASCII_SEARCH` is read when a search runs. It is not
copied onto an environment-created account. A legacy `[[emails]]` entry can set
`imap_non_ascii_search = "literal"`, `"quoted"`, or `"auto"` to override it for
that account only. Managed accounts do not store the field; they follow the
environment variable, and the default `auto` still uses quoted text for
`imap.qq.com`.

`MCP_EMAIL_SERVER_IMAP_SEARCH_MODE` is read the same way. `server` sends subject,
from, and to filters to IMAP SEARCH. `local` answers only those filters from
mailbox headers: a qualified complete projection when the server supplied both
`UIDVALIDITY` and `UIDNEXT`, and otherwise a bounded fresh UID and header read.
When unset, the default is `local` for the exact Alibaba Mail hosts
`imap.qiye.aliyun.com` and `imap.mxhichina.com` (case-insensitive, ignoring
surrounding whitespace and trailing dots), and `server` elsewhere. Set the
variable explicitly to `server` or `local` to override the host default; an
empty SEARCH result never switches modes. A legacy `[[emails]]` entry can set
`imap_search_mode = "server"` or `"local"`, which takes precedence over the
environment for that account. Managed accounts use the environment or the host
default. Body,
text, date, flag, tag, and attachment filters stay on IMAP SEARCH. In `local`
mode, combining one of those filters with subject, from, or to is rejected.
A local read that cannot prove complete coverage, including a mailbox above the
snapshot row ceiling, fails with `query_too_broad` instead of using IMAP SEARCH.

`MCP_EMAIL_SERVER_METADATA_SNAPSHOT_ROWS` is also read when a projection
refreshes. It does not belong in the account TOML. Values outside 1 through
100000 are rejected before IMAP work.

`MCP_EMAIL_SERVER_METADATA_REFRESH_TIMEOUT_SECONDS`,
`MCP_EMAIL_SERVER_METADATA_HEADER_BUDGET_BYTES`, and
`MCP_EMAIL_SERVER_METADATA_REFRESH_BATCH_SIZE` are read the same way. A refresh
fetches newest UIDs first, and each batch gets its own timeout and header
budget. Connection establishment has its own refresh timeout too. Those three
variables do not change the deadline used for sending,
reading one message, or an ordinary metadata page.

HTTP transport variables are documented separately in
[Transports](/transports/#streamable-http).

In managed mode, `MCP_EMAIL_SERVER_CONFIG_PATH` still selects the legacy source
path from which the bootstrap sidecar path is derived, but legacy account,
allowlist, attachment, mutation-reporting, and credential-storage overlays do
not replace managed catalog values.

## Reset configuration {#reset-configuration}

Delete the configuration file and perform best-effort cleanup of referenced
keyring entries with:

```bash
mcp-email-server reset --confirm RESET
```

In legacy mode this operation removes all persistently configured accounts from
the legacy source. The independent bootstrap sidecar is retained, including any
managed catalog selected for a future restart; reset never needs to rewrite the
source to preserve that authority. Environment-based configuration remains
effective as long as its variables are present. In managed mode reset is rejected
before any TOML, database, or keyring mutation; select legacy and restart before
intentionally resetting the legacy source. An unparseable bootstrap sidecar also
fails closed because its selected mode cannot be established safely. Resetting a
truly absent source with no sidecar creates no directory or lock artifact. A
newly created legacy configuration parent uses `0700` on POSIX, while an existing
legacy parent is not silently changed.
