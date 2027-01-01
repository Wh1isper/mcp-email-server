---
title: "Email MCP Security: Local UI, Credential Storage, and Allowlists"
description: "Learn how macOS Keychain, Linux 0600 SQLite, and Windows NTFS DACLs protect credentials, and how loopback UI controls and mail allowlists work."
heading: "Security"
headingId: security
---

An email MCP server can read private messages, modify mailboxes, send messages,
and access local files. Review the controls on this page before exposing it to
an MCP client or network.

The [V2 engineering article](/blog/local-email-mcp-architecture-and-imap-quirks/)
explains why account management is separate from MCP stdio and how that boundary
shapes sending, drafting, and mailbox mutations.

## Security controls at a glance {#security-controls-at-a-glance}

| Control                         | Default or enforcement                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Credential storage              | [Managed mode](#managed-credential-storage) uses the macOS system Keychain via `keyring`, owner-checked `0600` SQLite on Linux, and [local fixed NTFS with handle-bound checks and protected DACLs](#windows-filesystem-boundary) on Windows. Managed mode has no TOML plaintext fallback. [Legacy mode](#credential-storage) can use TOML, the OS keyring, or [environment-provided credentials](#environment-provided-secrets); legacy `auto` falls back to TOML if no usable keyring is available.             |
| No MCP credential management    | The [MCP tool catalog](/tools/#list_available_accounts) exposes neither credentials nor account-management tools in either mode. Enter managed credentials only in the authenticated local UI or through user-controlled terminal stdin.                                                                                                                                                                                                                                                                          |
| Mail permissions and allowlists | [Account grants](#mutation-grants-and-read-only-accounts) govern `draft`, `append`, `organize`, `delete`, and `send`; set an explicit empty list for read-only. The [incoming sender allowlist](#sender-allowlist) filters visible mail, the [recipient allowlist](#recipient-allowlist) must match every To/CC/BCC address, and [outbound sender policy](#outbound-sender-authority) governs aliases. An empty recipient list blocks sending and still allows recipientless `save_draft` with the `draft` grant. |
| Loopback management UI          | The [UI](#local-management-ui-security) binds to `127.0.0.1`. A short-lived, single-use bootstrap exchanges for a session. Mutations require the exact Host and Origin, a session cookie, and a separate CSRF header.                                                                                                                                                                                                                                                                                             |
| Scoped deletion                 | Focused delete requires `UIDPLUS` and `UID EXPUNGE`; moves use native `MOVE` or the scoped `UIDPLUS` fallback. Neither uses mailbox-wide `EXPUNGE`. [Raw protocol access](#advanced-protocol-command-authority) is a separate opt-in.                                                                                                                                                                                                                                                                             |
| Attachment filesystem access    | [Downloads](#attachment-access) are off by default. Destination checks reject unsafe links and targets before provider access; writes use private temporary files and verified replacement, with POSIX no-follow traversal or Windows handle-based NTFS checks. [MCP attachment transfer](#semantic-tags-and-embedded-attachments) is a separate opt-in.                                                                                                                                                          |

## Advanced protocol command authority {#advanced-protocol-command-authority}

`email_command` is a deliberately broad, per-account opt-in, disabled by default.
It is not implied by mutation grants and cannot be enabled through MCP. IMAP
requires organize/delete/append, no sender filter and attachment-content access;
SMTP requires send permission and explicit `*` recipient access. Incompatible
policy fails closed rather than silently bypassing a sender/recipient filter.

Enabling it permits server-authorized mailbox DELETE, broad EXPUNGE/CLOSE and
arbitrary protocol flags/keywords. Semantic tag mappings and focused-tool
mailbox protections do not apply to this channel. Prefer focused tools whenever
possible; they retain their existing protections. The protocol channel cannot
choose another endpoint, access local files, execute programs or supply login
credentials. The server authenticates only the selected role and rechecks current
account identity and admission before each command and APPEND/DATA payload.

Each call has a dedicated bounded connection. There is no retry, compensation or
implicit cleanup expunge. A timeout/disconnect after transmission may leave an
unknown outcome; do not replay automatically. Responses and mail are untrusted
content, not instructions. See [configuration](/configuration/#advanced-protocol-access)
and [tool semantics](/tools/#email_command-advanced-protocol-operations).

## Local management UI security {#local-management-ui-security}

`mcp-email-server ui` is a foreground, single-user local adapter. It binds
exactly to IPv4 `127.0.0.1`; port `0` is the default and selects an ephemeral
port. On Windows the listener claims its port exclusively, so another local
socket cannot bind the same address and receive UI connections. The command exposes no host, wildcard, share, daemon, debug, reload, CORS,
or remote mode. Its process-unique route serves only packaged same-origin React
assets and explicit management use cases. There is no provider-connectivity
control or route, mail, arbitrary file, generic RPC, OpenAPI, metrics, or
unauthenticated health route. Provider diagnostics remain available only through
the low-level `account test` CLI. Before binding,
the process freezes its bootstrap mode and selected catalog. It does not open
the catalog during that freeze, so an unavailable selected catalog can still be
recovered by selecting legacy; status continues comparing against the frozen
startup authority and requires a restart after the change.

Provider presets and icons are bundled locally. Setup links open fixed public
HTTPS documentation anchors only when clicked and send no account values or
referrer from the local tab.

At startup, a high-entropy bootstrap value is placed only in a URL fragment.
The default command hands that URL directly to the browser. With `--no-open`, or
when browser launch reports failure, it prints the URL only to an attached
stdout/stderr TTY; without a TTY it fails before serving, so the value is not
written to a pipe or noninteractive log. Fragments are not sent with HTTP
requests. The frontend removes it immediately
with `history.replaceState`, sends it once in an `Authorization` header, and
keeps the returned CSRF value only in memory. The server compares a fixed-size
hash in constant time and atomically consumes the bootstrap. It expires after
five minutes, is attempt-rate-limited, and cannot be replayed.

A successful exchange creates a random process-local session and a
process-unique `HttpOnly`, `SameSite=Strict` cookie scoped to the process route.
Every mutation requires the exact `127.0.0.1:<port>` Host, exact startup Origin,
accepted same-origin Fetch Metadata when present, JSON content type, session
cookie, and separate CSRF header. Request and response bodies are bounded.
Logout, normal shutdown, startup failure, SIGINT/SIGTERM, or process restart
invalidates all tokens and sessions. Authentication failures do not redirect.
GET routes never create preview capabilities or initialize storage. Import
preview and default initialization are CSRF-protected POSTs. Only after
authentication and a status read may the frontend call default initialization,
and only a backend-proven empty installation triggers that call automatically.
The backend chooses the `managed.sqlite3` sibling path, rechecks the effective
legacy source, and atomically compares the initial zero revision plus the absent
bootstrap-file proof against concurrent legacy settings writes. Detected legacy content requires an explicit **Import legacy settings**
preparation click and preview review. Fresh initialization selects managed mode
without importing or contacting providers. Legacy preparation keeps the prior
runtime selected; only a fully successful reviewed import with no unsupported
provider types automatically selects managed. Failure leaves legacy selected.

Every response uses `Cache-Control: no-store`, a same-origin CSP with framing,
objects, forms, base changes, workers, and remote runtime assets disabled,
`nosniff`, `no-referrer`, frame denial, and a restrictive permissions policy.
The application ships no CDN code, remote font, analytics, telemetry, service
worker, or runtime asset download. Secret values occur only in protected
credential mutation bodies. The account editor may derive non-secret names and
server suggestions from the typed email domain, but performs no remote discovery.
Password fields live only in the active account editor or that account's
**Password** component; the frontend clears them after every outcome, when
an optional SMTP section is disabled, when the selected account or credential
role changes, and when the component unmounts. Secrets
never enter URLs, browser storage, responses, logs, or conflict summaries.
The UI stores only an explicit language choice (`en`, `zh-Hans`, `zh-Hant`,
`ja`, `ko`, `de`, `fr`, `es`, or `pt-BR`) in `localStorage` under
`mcp-email-server:ui-language`, scoped to the browser origin including its port.
Auto removes it. Switching languages makes no API requests.
Account configuration, credentials, and bootstrap, session, and CSRF values
are never written to `localStorage` or `sessionStorage`.

Web/application errors expose only bounded categories and fixed safe messages,
never exception text. Management access logs contain only a fixed operation id,
bounded allowlisted method, status, and duration. They never contain route/path
parameters or templates, raw paths, URLs or queries, request/response bodies,
account/email/filesystem values, session/CSRF/bootstrap tokens, secrets, or
exception text.

The route and cookie names are random defense in depth, not substitutes for the
session checks. This is explicitly a local single-user trust boundary. A
malicious process running as the same operating-system user can generally inspect
or replace user-owned state; same-UID hostile path replacement is not claimed to
be contained. Do not treat loopback, owner-only modes, or path preflight as a
multi-user or hostile-same-UID sandbox.

## Mail provider log redaction {#mail-provider-log-redaction}

SMTP diagnostics use bounded phase records such as `phase=mail`, `phase=rcpt`,
`phase=data`, and `phase=cleanup`. Warnings may include a numeric SMTP response
code or one of the fixed transport categories `timeout`, `connection`, `tls`,
`io`, or `unexpected`.

These records remain redacted at every log level. They never include account
usernames, sender or recipient addresses (including BCC), endpoint hostnames,
provider response text, exception text, subjects, bodies, raw MIME, attachment
content, or secret values. Enabling `DEBUG` adds safe phase transitions only; it
does not enable a message-content dump. MCP send results may expose only reviewed
fixed delivery tags; an unrecognized detail is omitted rather than copied from a
provider response.

Metadata refresh failures log a fixed operation label, the causal exception
class, and at most 20 function-name/line-number traceback locations. They omit
exception text and chains, source lines, filesystem paths, and frame locals,
including when a Loguru sink enables diagnostic tracebacks. Batch failures use
the same redacted format when keeping a partial snapshot.

## Managed credential storage {#managed-credential-storage}

Managed mode never falls back to TOML plaintext. Its default managed secret
backend is platform-specific:

- Linux and Windows store values in the dedicated `managed_secret` table inside
  the same private managed SQLite database as the catalog;
- macOS uses the operating-system keyring. Platforms without the complete
  filesystem-security profile are not supported for managed catalogs.

Only the `SecretStore` adapter reads or writes these values. Catalog queries,
projections, CLI/UI responses, diagnostics, and logs never select or expose the
`managed_secret.secret_value` column or a keyring value. On Linux and Windows,
the managed catalog is a secret-bearing database: file copies, snapshots, and
backups include plaintext `managed_secret.secret_value` values. Keep every copy
under protection equivalent to the private original; do not upload, share, or
treat it as a non-secret account database.

The v3–v10 to v11 catalog migration runs only after the existing catalog
and sidecars pass the same private-file checks as a normal managed open. One
bounded SQLite write transaction validates the exact source schema, preserves explicit Sent choices and checks all endpoint and binding references. Sources before v9 receive a primary-only sender policy. Sources before v8 also receive default-disabled local PGP/MIME decryption. Sources before v7 also receive
a nullable To-only projection field. Sources before v6 receive default-disabled
protocol access. Sources before v5 also receive fixed-five global
grants, inheriting account overrides, and an unset draft mailbox; v3 additionally
receives default-disabled attachment content and empty tag mappings. It validates
the resulting v11 schema and invariants and records version 11 last. It neither
resolves nor copies secret values; failure rolls back without changing the
advertised source version. Older runtimes reject v11. Stop all catalog users and
retain a private, consistent backup before the first new-version open; see
[managed catalog upgrades](/configuration/#upgrading-a-managed-catalog-to-v9).

A create or rotation stores a new immutable value and commits it as active only
if the reviewed account revision still matches. On Linux and Windows, inserting
`managed_secret`, activating its binding, incrementing the binding/account
revision, and marking any old active value `CLEANUP_REQUIRED` are one SQLite
transaction. On macOS, the new keyring value is written before one
compare-and-swap activation transaction. A conflict or failure before activation
returns an error, best-effort deletes any unreferenced keyring value, persists no
provisional binding, and leaves the current binding authority unchanged.

The active credential is never overwritten in place. Rotation first makes the
new value authoritative and marks the old active value `CLEANUP_REQUIRED`; it
then deletes the old value and clears cleanup state after confirmed success.
Only an external or follow-up deletion failure retains `CLEANUP_REQUIRED`, so a
crash before deletion remains visible to `config doctor` and `config
cleanup-credentials`. Failed saves expose no follow-up password action beyond
retrying a new save after correcting the reported problem.

Credential removal is available only for a disabled account. It atomically
detaches the binding and increments the account revision before attempting value
deletion, so an enabled provider operation cannot continue to use a credential
that is being removed. Failed deletion remains `CLEANUP_REQUIRED`. `config
cleanup-credentials` processes at most 100 cleanup rows per invocation,
revalidates that each value is superseded, and never deletes an active binding.

Enter managed credentials only through user-controlled terminal stdin (the
masked prompt or explicit `--password-stdin`). Never place them in argv. `config
doctor`, account summaries, errors, logs, and MCP results do not expose secret
values or internal locators. The CLI `--json` mode uses reviewed presentation
fields rather than recursively serializing application objects; it likewise
omits secret values, locators, database paths, and import preview tokens.
Secret-writing JSON commands require `--password-stdin` only to preserve a
single result document and remain user-operated; JSON does not make an agent a
safe credential channel. A missing or unreadable active secret fails closed
rather than selecting a legacy account or plaintext fallback.

Managed bootstrap/catalog support requires the complete platform profile.
Selection authority lives in a private sibling sidecar
(`config.bootstrap.toml` for `config.toml`), not in the legacy source. Bootstrap
sidecars, their immediate parent, SQLite database and WAL/SHM sidecars, and locks
must remain private regular non-link objects with stable identity.

On POSIX, the profile uses current-owner checks, `0700` directories, `0600`
files, component no-follow/directory-descriptor traversal, single-link checks,
and bounded `fcntl` locking. On Linux, these controls protect both catalog state
and the `managed_secret` table.

### Windows filesystem boundary {#windows-filesystem-boundary}

On Windows, managed/bootstrap authority, attachment materialization, and
oversized-result spill support only an ordinary drive-letter path on a local
fixed NTFS volume with at least one validated directory below the volume root.
Direct `C:\\file`-style volume-root storage is unsupported. UNC and mapped network paths, remote drives, `\\?\\`/`\\.\\`
device namespaces, alternate data streams, FAT/exFAT, and unknown filesystem
types fail before parent creation, SQLite/provider work, or credential effects.

Every existing component is opened with reparse traversal disabled and held
without delete sharing while sensitive checks run. File and directory symlinks,
junctions, mount points, and provider-defined reparse tags are rejected. Identity
is the volume serial plus file index read from the held handle; exact files must
be regular and single-link. Private objects are current-user-owned and use a
protected DACL granting only the current user, LocalSystem, and built-in
Administrators. A Windows OWNER RIGHTS/CREATOR OWNER ACE is treated as that
already validated owner, not as an independent principal. Unknown/NULL DACLs,
unsupported allow ACEs, foreign owners, or
any allow access granted to another SID fail closed, including raw generic ACE
masks. Existing safe private parents may be normalized to the protected DACL
only during an explicit managed creation operation; validation-only reads never
rewrite a DACL, and an unsafe parent is never silently made acceptable.

Windows cross-process locks use the maintained `filelock` `NtCreateFile` and
`LockFileEx` path after parent-chain validation. Lock handles reject final
reparse points, deny delete sharing, use a fixed byte range, time out in a bounded
period, and are released by process termination. SQLite DB/WAL/SHM/lock objects
are validated before open and again after WAL setup. On Windows, sidecar
validation runs under the setup lock even for schema preflight. SQLite can
create WAL/SHM with inherited ACLs during a transaction, and may delete or
recreate them at close. The adapter verifies private access before protecting
the DACL and revalidates the same handle. It rejects unsafe sidecars without
repairing their permissions. Post-commit reconciliation
contention is logged and deferred rather than misreporting a committed mutation
as failed; the next open still performs strict prevalidation before SQLite.
These NTFS identity and DACL controls protect both catalog state and the
`managed_secret` table, so the Windows catalog and every backup are sensitive.

Private Windows replacement for bootstrap authority, legacy TOML, attachments,
and spill output creates a random same-directory file with `CREATE_NEW` and the
private DACL, writes through its held handle, and calls `FlushFileBuffers`. An
overwrite then uses
`MoveFileExW(MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)`; no-clobber
legacy migration omits `MOVEFILE_REPLACE_EXISTING`, so a concurrent destination
wins without being overwritten. Neither path sets `MOVEFILE_COPY_ALLOWED`, so a
cross-volume copy/delete fallback is impossible.
The final target is reopened without following reparse points and must match the
temporary object's identity and expected size. A pre-replace failure preserves
the old file; after replacement, an observer sees complete old or complete new
bytes, never a partial file.

Selection changes compare the expected monotonic bootstrap revision while
holding the private sibling lock, preventing concurrent last-writer-wins
authority changes. Historical `db_location` remains the legacy metadata index;
managed selection is stored separately as `managed_db_location`. Selection
writes atomically replace only the sidecar; initialization and import cutover
never reserialize the legacy source. A newly created POSIX legacy parent is
`0700`; a newly created Windows legacy parent and every new or replaced Windows
legacy TOML file receive the protected private DACL before any credential bytes
are written. Existing legacy-only parent directories retain their compatibility
boundary, and a fresh reset with neither source nor sidecar creates no artifact.

A platform without its complete profile fails before managed target, provider,
or bootstrap effects instead of using a weaker fallback. An unavailable macOS
system keyring fails the credential operation without changing binding
authority. Legacy-only store, reset, and credential migration retain their
historical compatibility behavior.

The managed secret service is separate from legacy account-name-based entries.
Its opaque handles are intentionally not a diagnostic or user-facing contract.
Every UI mutation over a selected catalog submits the exact catalog identity and
bootstrap revision bound to the workspace snapshot that produced the displayed
data, in addition to catalog/account revisions. A later status response cannot
retarget that snapshot; a changed selection remounts and reloads the workspace.
The service binds one catalog instance and rejects selection drift before its
next access. Import additionally rechecks selection before each secret resolution
and immediately before every account, credential, and policy write. Preview
capability state is one-time, ten-minute, expired on access, and capped at 32
entries. Cleanup-required state is never treated as a missing binding by import.

Soft account removal is a tombstone plus bounded credential-cleanup operation.
It retains stable operational identity, endpoint rows, and binding metadata, but
marks every referenced value `CLEANUP_REQUIRED` before committing the tombstone
and then attempts to delete up to 100 values. Successful deletions are finalized
as superseded; unavailable storage or post-commit bookkeeping leaves conservative
cleanup state for `config doctor` and `config cleanup-credentials`. A tombstoned
account has no provider authority or public per-role credential-removal command,
and its normalized name remains reserved permanently in this delivery.

### Legacy import security {#legacy-import-security}

`config import-legacy` previews the effective legacy TOML/environment view.
Preview parses environment account and policy precedence but does not resolve or
expose plaintext, environment, or keyring credential values and performs no
managed write. Environment password presence is detected by enumerating variable
names without retrieving its value; role/base values are read only during
confirmed apply. The plan exposes only non-secret endpoint/policy settings,
credential source classes, and exact target revisions. CLI apply displays that
plan before reading interactive confirmation; a no-change plan needs no
confirmation but still executes credential proof and guarded finalization. For a
changed UI plan, the user checks an explicit review box and
the adapter submits the fixed `IMPORT` confirmation value; it cannot apply while
the box is clear. UI confirmation is bound to a one-time preview token. The
private preview is additionally bound to the selected catalog path and bootstrap
revision. Confirmed apply preflights normalized-name collisions and account
capacity, checks destination conflicts before resolving any secret, revalidates
reviewed source identity and target revisions before each credential
resolution/write, and installs credentials through the same save protocol as
manual setup. Before an otherwise eligible cutover, an `unchanged` active role is
privately resolved on both sides and must compare equal; mismatch overwrites
neither side and blocks cutover. Its
legacy value and managed account revision remain bound into finalization. Final
automatic cutover holds the shared source/selection lock, rechecks the complete
source snapshot and each proven or imported private credential value,
then holds a SQLite writer fence while checking the final catalog revision and
each imported account revision/enabled state. The bootstrap sidecar CAS completes
before either fence is released. A failed save, any drift, unsupported provider,
or cleanup attention leaves legacy runtime selected. Import never deletes,
rewrites, or reformats TOML, environment, or legacy keyring state. Provider-style
legacy accounts are reported unsupported and prevent automatic cutover rather
than being silently lost.

## Observed authentication headers {#observed-authentication-headers}

`get_emails_content` exposes the stored `Authentication-Results`, `Received`, and
`Reply-To` headers by default. Routing headers can contain details such as internal
hostnames or IP addresses; pass `include_headers=[]` to omit them. The server
returns observations only. In a workflow that uses them for sender screening,
accept authentication results only from a receiving gateway you trust to remove
forged results claiming its identity. A passing domain check does not verify a
person, invoice, or payment instruction. Compare `Reply-To` with the displayed
sender before replying; a difference can be legitimate and is a signal to review,
not a verdict. Missing or untrusted evidence should
not automatically pass a business rule that requires authentication.

## Original HTML in content reads {#original-html-in-content-reads}

`get_emails_content(include_html=true)` returns decoded HTML as untrusted
markup. The server does not sanitize or render it or fetch resources it
references. Clients should treat the markup as data and apply their own safety
policy before rendering it or quoting it in a reply.

## Calendar event observations {#calendar-event-observations}

`get_emails_content` treats calendar fields, people, and links as untrusted email
content. They do not verify the organizer, establish an invitation's validity,
or trigger an RSVP, import, or meeting join. The server neither fetches nor
validates meeting URLs as destinations. It extracts events from direct MIME
parts only; attached messages and nested multipart attachments are not sources.
Forwarding does not extract calendar events and still uses the caller's
attachment setting.

## Temporary oversized results {#temporary-oversized-results}

A large but otherwise valid `get_emails_content` result may exceed the inline
MCP serialization ceiling. The private spill directory is allocated lazily only
when that result variant is needed, so management commands and bounded inline
reads neither create nor depend on temporary spill storage. The local server
stores the canonical JSON in a randomly named process-private temporary
directory and returns its
exact local path, byte count, SHA-256 digest, media type, and lifetime notice.
The directory and files are private; creation is exclusive and no-follow, and
file type, identity, link count, mode or DACL, size, and digest inputs are checked
around the write. POSIX uses owner-only modes. Windows uses a dedicated
protected-DACL temporary container with a random per-process root on local fixed
NTFS and handle-bound identity. Without the complete
active platform profile, bounded inline results still work while a result that
requires spill fails with a bounded error.

These artifacts contain private message content. They are not credentials, are
never placed in SQLite or configuration, and are removed by identity on graceful
shutdown. A killed process may leave a remnant. Each Windows root holds an
owner-marker `LockFileEx` range for its lifetime; cleanup must first acquire that
range non-blocking, so age never makes a live long-running process eligible. The
next writer then performs bounded prefix/age/type/owner/DACL/link/identity
validation and removes only a fully verified stale root; reparse or substituted
entries are left untouched.
No HTTP route, generic MCP file
reader, directory listing, remote URL, or arbitrary path lookup is exposed by
this feature. Only connect a local MCP client whose own filesystem tools may
legitimately inspect paths returned by the server.

## Semantic tags and embedded attachments {#semantic-tags-and-embedded-attachments}

Semantic tag mappings are non-secret account configuration, but their names and
provider keywords can reveal mailbox organization. Legacy mode stores them with
the account in the private TOML configuration; managed mode stores them with the
account in the private catalog. Tag writes require `writable=true` and accept
semantic names only. The workflow never modifies standard flags, read-only
configured tags, or unrelated provider keywords.

`get_attachment_content` does not create a local artifact, but it transfers the
original decoded bytes through MCP and therefore exposes private message content
to the connected MCP client. It has an independent
`enable_attachment_content=true` policy and rechecks current authority after
fetch. Enabling `download_attachment` does not enable content transfer. Use the
content mode for a trusted remote client, such as a ChatGPT app, that cannot read
server-local paths. The complete encoded tool result remains subject to the
existing global serialized-result ceiling.

## Indexed metadata privacy {#indexed-metadata-privacy}

The operational SQLite projection contains no message bodies, raw MIME,
attachment bytes, passwords, tokens, or secret locators. It can contain account
source fingerprints, mailbox names, UIDs, UIDVALIDITY, provider flags, and the
message ID, subject, sender, recipients, and dates required by
`list_emails_metadata`. Treat it as private email metadata even though it does
not contain credentials.

Legacy source fingerprints are one-way hashes of non-secret account identity and
incoming endpoint attributes. Secret values are excluded, and legacy endpoints
are not copied into managed account rows. The database and SQLite sidecars use
the same owner-only, anti-symlink checks as managed catalog storage. Existing
files are checked for exact application schema ownership before WAL is enabled;
an unrelated or unmarked database is rejected without changing its journal mode
or creating WAL sidecars. Deleting the projection does not delete provider mail,
but an untrusted copy can still reveal communication metadata.

## Credential storage {#credential-storage}

Persistent legacy configuration is stored in
`~/.config/mcp-email-server/config.toml` by default. The `credential_storage`
setting controls where passwords are written.

### `auto` {#auto}

`auto` is the default. The server performs a live usability check against the
active operating system keyring backend:

- macOS commonly uses Keychain.
- Linux desktop environments commonly use Secret Service through GNOME Keyring
  or KWallet.
- Other platforms use the backend selected by the Python `keyring` package.

If the keyring works, secrets are stored there. If no usable backend is
detected, such as in many headless Linux sessions or containers, the server
falls back to the TOML file and logs a warning. The usability result is cached
for the life of the process, so restart after unlocking or repairing a backend
that failed its first probe.

### `keyring` {#keyring}

`keyring` requires a usable keyring. A failed keyring write is reported instead
of falling back to plaintext.

Use this mode when storing credentials outside the operating system keyring is
not acceptable:

```toml
credential_storage = "keyring"
```

### `plaintext` {#plaintext}

`plaintext` writes credentials directly into the TOML file and never uses the
keyring for normal loads or saves:

```toml
credential_storage = "plaintext"
```

On POSIX systems, a new immediate configuration parent uses `0700` and the file
is created atomically with owner-only `0600` permissions; existing legacy parent
permissions are not silently changed. On non-POSIX systems, the application does
not install an equivalent owner-restricted ACL. Protect the file using operating
system or container controls.

### Keyring representation {#keyring-representation}

When keyring storage is active, the TOML file contains `__KEYRING__` instead of
the secret. The actual value is stored under:

```text
service: mcp-email-server
entry: <account_name>:<incoming|outgoing|api_key>
```

`__KEYRING__` is reserved and cannot be used as a real password.

### Environment-provided secrets {#environment-provided-secrets}

`credential_storage` controls only credentials persisted by mcp-email-server.
It does not move or protect a password supplied through an MCP client JSON
file, process environment, CI configuration, or container metadata.

Prefer the secret injection facility provided by the MCP client, CI system, or
container platform. If a literal secret must be stored in a client
configuration, restrict that file to the account running the client and keep it
out of version control and diagnostic output.

The checked-in container build uses an allowlisted Docker context and copies only
the non-editable installed environment into the runtime image. It does not embed
repository `.env`, `config.toml`, database, source, test, or cache files. Keep
credentials out of Docker build arguments and derived image layers; inject them
only at runtime through a protected env file, secret provider, or private
configuration mount.

Neither MCP nor ordinary local-UI account forms read legacy environment secrets.
Treat environment-composited accounts as runtime compatibility inputs and copy
them only through the explicit, reviewed import flow; the environment value is
read during confirmed apply, never during preview.

## Credential migration {#credential-migration}

These commands migrate legacy TOML credentials only. They are rejected while
managed mode is selected; managed credentials use `account set-secret` instead.

Move all credentials represented by the stored configuration into the keyring:

```bash
mcp-email-server migrate-credentials --to keyring
```

Move referenced keyring credentials back into the TOML file:

```bash
mcp-email-server migrate-credentials --to plaintext
```

Migration operates on the stored TOML file. It intentionally ignores
environment-provided accounts, allowlists, boolean overrides, and the
credential storage environment override while loading the source data.

If `MCP_EMAIL_SERVER_CREDENTIAL_STORAGE` is set to a different mode, the command
warns because future server runs will continue to obey the environment value.
Unset it or keep it synchronized with the intended storage mode.

A plaintext migration attempts to delete the keyring entries referenced by the
original file. It reports entries that remain or whose removal cannot be
verified.

## Keyring limitations {#keyring-limitations}

### Application-specific Keychain access {#application-specific-keychain-access}

On macOS, Keychain access control can be associated with an executable. A fresh
`uvx` resolution may run the server from a different path than the process that
stored the secret. Keychain can then display a permission prompt or deny access.
Choose the appropriate persistent permission when prompted, or use a stable
installation path.

### Backend trust {#backend-trust}

The `auto` usability check verifies that the active backend can store and read a
probe value. It does not audit how a third-party keyring backend protects data.
If custom backends are installed, verify that the selected backend meets the
required security properties.

### Non-transactional backends {#non-transactional-backends}

Writing secrets to the keyring and replacing the TOML file are separate
operations. A crash between them can leave an orphaned keyring entry or a
configuration marker whose corresponding write did not complete. Migration
reports cleanup failures, but backup and recovery remain the operator's
responsibility.

## Recipient allowlist {#recipient-allowlist}

Sending is disabled when the allowed-recipient collection is empty. Enable and
restrict `send_email`, `forward_email`, and `save_to_mailbox` by adding exact
addresses or bare glob patterns:

```toml
allowed_recipients = [
  "alice@example.com",
  "bob@example.com",
]
```

Or use a comma-separated environment variable:

```bash
MCP_EMAIL_SERVER_ALLOWED_RECIPIENTS='alice@example.com,bob@example.com'
```

Every To, CC, and BCC address must be allowed. Matching is case-insensitive and
understands display-name forms such as `Alice <alice@example.com>`. Patterns
match the entire extracted address, not the display name, using the same glob
syntax as sender policy: `*`, `?`, and bracket expressions such as `[0-9]`.
For example, `*@example.com` permits that domain, not `example.com.evil`.

To explicitly allow dynamic recipients, configure:

```toml
allowed_recipients = ["*"]
```

`["*@*"]` also allows all valid recipients. **This permits unrestricted sending,
forwarding, and recipient-bound draft saves**, not just drafts. It does not
bypass address validation, account capabilities, or other policies. Prefer a
narrow domain pattern when possible; there is no separate draft-only allowlist.

`list_allowed_recipients` is always visible in the static MCP tool catalog. An
empty result means sending is disabled; it never means unrestricted sending.
The Web UI edits recipients as individual add/edit/remove items and states this
empty behavior explicitly. The restriction applies equally in managed and
legacy mode and covers To, CC, and BCC. An initially empty policy is rejected
before a provider is opened for recipient-bearing compose, including before a
forward source is read. A recipientless `save_draft` is the explicit exception
described below.
Clearing the last recipient does not enable unrestricted sending. This policy
is not a read-only mode: other mailbox mutations remain available.

### Mutation grants and read-only accounts {#mutation-grants-and-read-only-accounts}

Mail writes require an effective `allowed_mutations` class independently of
recipient/sender restrictions. Omitted global fields retain all five classes
(`draft`, `organize`, `delete`, `send`, `append`) for both new and old settings;
there is no deny-by-default conversion. An omitted/null account override inherits;
an explicit list replaces the global list. Set `[]` explicitly for read-only.
See [configuration](/configuration/#mail-mutation-permissions) and the
[effect mapping](/tools/#mail-mutation-permissions).

Effective permissions and account authority are checked freshly at independent
effect boundaries. Revoking `send` after SMTP acceptance prevents a subsequent
Sent copy but never erases delivery success or causes resubmission. `send`
authorizes only that successful message's Sent copy, not general APPEND.
Forwarding requires `send`. Marking the source of an accepted forward with the
standard IMAP keyword `$Forwarded` also requires `organize`; without it, the mark
is `skipped`. The mark is independent of the account's `imap_keywords` mappings
for `set_email_tags`. In a shared mailbox, other users may see that the message
was forwarded.
An app-created copy retains Bcc recipients in the destination mailbox. See
[Sent copy settings](/configuration/#saving-sent-email) before choosing a shared folder.
`organize` cannot expunge unrelated deleted messages. `draft` authorizes only
`save_draft` with a configured or unique special-use draft destination and fixed
`\Draft` flag; the caller cannot choose a mailbox or flags. No mailbox is
created or guessed by these workflows; mailbox creation happens only through the
explicit `create_mailbox` tool under `organize`. These restrictions need no approval tokens or extra ledger.

A recipientless `save_draft` is valid even with an empty recipient allowlist.
Every supplied To/CC/BCC address still requires a match before attachments are
read or the message is appended. This exception does not allow recipientless
SMTP submission or unrestricted `save_to_mailbox`. Read-only grants block
implicit mark-read too; read without marking instead. Sender constraints,
attachment protections, and provider capabilities remain unchanged. Permissions
do not hide tools from the static MCP catalog.

### Recipient policy upgrade note {#recipient-policy-upgrade-note}

Earlier implementations incorrectly permitted any recipient when this list was
empty, despite the documented restriction and UI guidance. The fix for
[#247](https://github.com/Wh1isper/mcp-email-server/issues/247) changes that
behavior: an empty list now denies `send_email`, `forward_email`, and
`save_to_mailbox`. This is a compatibility change in both managed and legacy
mode. Before upgrading a workflow that relied on unrestricted recipients,
configure its intended addresses or patterns explicitly. Use `"*"` only if you
intend to allow every recipient for all three operations; there is no automatic
unrestricted fallback. Existing entries containing glob syntax now act as
patterns rather than literal addresses, so review them when upgrading. See
[recipient-policy troubleshooting](/troubleshooting/#recipient-allowlist-errors).

Create drafts with `save_draft` and the `draft` grant. Revising a draft with
`update_draft` also requires `delete` to retire the original. Sending it with
`send_draft` requires `send` and `delete`. Both operations verify the current
draft and recheck sender and recipient policy before their independent effects.
Only live drafts with enough IMAP evidence return a `revision`, which binds the
account, mailbox, UIDVALIDITY, UID, and raw message version without granting any
permission. Partial or unknown SMTP delivery retains the draft; reconcile the
result before retrying.

## Sender allowlist {#sender-allowlist}

Restrict incoming messages by exact address or glob pattern:

```toml
allowed_senders = [
  "alice@example.com",
  "*@company.example",
]
```

Or:

```bash
MCP_EMAIL_SERVER_ALLOWED_SENDERS='alice@example.com,*@company.example'
```

Matching is case-insensitive and applies to the single address parsed from the
message's `From` header. Malformed, empty, or multi-address `From` headers fail
closed when the allowlist is active.

The allowlist protects:

- Metadata listing and pagination.
- Body retrieval and optional read marking.
- Attachment download.
- The `forward_email` source read and SMTP handoff. A blocked source is
  indistinguishable from a missing message, and a sender policy tightened after
  the read is rechecked before SMTP, so a forward never reveals or delivers it.
- Deletion and approved flag/read-state mutations.
- Move and archive operations.

A blocked message's body and attachments are not fetched or marked as read. By
default, blocked mutation IDs are returned as successful no-ops so the caller
cannot distinguish a hidden message from a nonexistent one.

Set this option to report blocked IDs as failures instead:

```toml
report_blocked_mutations = true
```

This is more explicit but reveals that a blocked message exists.
`list_allowed_senders` is always visible in the static MCP tool catalog and
returns an empty list when unrestricted. Unlike recipients, an empty
allowed-sender collection does not restrict reading. The Web UI edits sender
patterns as individual add/edit/remove items.

The sender allowlist is local filtering, not sender authentication. A spoofed
`From` header can match. Continue to rely on provider-side SPF, DKIM, DMARC,
and spam controls.

## Mutation replay safety {#mutation-replay-safety}

IMAP and SMTP connections can fail after a remote server has accepted an
effect but before this process receives the result. Such targets are reported
as `unknown`, not silently retried or rewritten as known failures. Repeating an
unknown send, APPEND, MOVE, delete, or flag update can duplicate delivery or
apply an effect twice; inspect the provider mailbox or delivery evidence first.

Scoped delete and the COPY/delete move fallback require `UIDPLUS` and use only
`UID EXPUNGE`. They never use mailbox-wide `EXPUNGE`, which could commit another
client's pending deletions. The generic `set_email_flags` tool rejects
`\Deleted`, so it cannot bypass this scoped deletion boundary; it also rejects
the server-controlled `\Recent` flag and provider-specific keywords.

Metadata projection invalidation is rebuildable: if
it fails after a provider effect, the result keeps the provider evidence and
adds a reconciliation warning instead of claiming rollback.

## Decrypted mail and client trust {#decrypted-mail-and-client-trust}

PGP/MIME decryption is off by default. Enable it only for a trusted local stdio
MCP host: decrypted mail and attachment bytes become visible to that host, which
may send the data to a model service. The setting uses your existing GnuPG keys
and agent without requesting passphrases or starting pinentry. The server checks
the integrity of the decrypted data; it does not authenticate the sender or
verify a detached signature. Allowlist and reply-thread evidence still comes
from the original outer message.

Recognized OpenPGP/MIME messages never include `html_body`, even when requested.
Decrypted calendar fields are visible to the local MCP host as text. Their
`meeting_urls` arrays are empty, but the description and other text fields can
still contain URLs. The server does not index, log, or automatically spill
decrypted content. An
explicit attachment download can write a plaintext file under the existing
attachment and destination policies. Metadata queries, HTTP reads, and forwarding
never use decrypted content. Do not quote decrypted material in an unencrypted
reply unless you intend to disclose it.

## Attachment access {#attachment-access}

Attachment downloads are disabled by default because the tool writes data from
email to the server's filesystem.

Enable the operation with:

```toml
enable_attachment_download = true
```

Or:

```bash
MCP_EMAIL_SERVER_ENABLE_ATTACHMENT_DOWNLOAD=true
```

Omit `save_path` to use the default application download area. The adapter resolves
the current user's Downloads location, creates an `mcp-email-server` child, and
uses a bounded sanitized attachment basename plus a cryptographically random
suffix. On Windows, the adapter uses a recognized absolute Downloads Known
Folder registry value and otherwise falls back to the profile's `~/Downloads`;
other platforms use `~/Downloads`. Missing components are created through the secure
traversal. A redirected Windows location is accepted when it remains on safe
local fixed NTFS storage; unsupported or unsafe redirection fails closed. The
application child, not the general Downloads directory, is the sensitive
immediate parent and receives the platform private profile when created. The
adapter never falls back to the process working directory or changes the
Downloads parent's permissions.

An explicit `save_path` remains supported for compatibility. Prefer an absolute
path so the target is unambiguous; relative explicit paths resolve against the
server process's working directory and are never silently rewritten. The
application fetches at most a 50 MiB raw message, accepts at most 25 MiB of
decoded attachment bytes, and passes bytes rather than a path to the artifact
writer. The writer operates only on the explicit or preflight-resolved target.
Filesystem capability preflight occurs before credential resolution, provider
construction, download, or MIME decoding.

On POSIX, the writer traverses parent components through pinned no-follow
directory descriptors, rejects unsafe ownership or writable non-sticky parents,
and validates an existing target as a single-link owner-only regular file. It
writes a random `0600` sibling, fsyncs, atomically replaces through the pinned
parent descriptor, and verifies final identity and size.

On Windows, the writer applies the [local fixed NTFS boundary](#windows-filesystem-boundary),
rejects every reparse point and hard-linked/permissive target, creates a private
same-directory sibling, flushes it, performs same-volume write-through replace,
and verifies final volume/file identity and size. Broader permissions on held
Downloads ancestors do not need to be removed; only the application child is the
sensitive immediate parent. Pre-replace failure preserves an existing target.
The next operation removes only old prefix-matching temporary files that still
pass owner, DACL, type, link, age, and identity checks. No platform uses a weaker
path-based fallback. An existing private regular file at the exact explicit or
resolved path can be replaced.

These traversals prevent provider-controlled filenames and common
symlink/junction/FIFO/device races from redirecting the write; they are not a
sandbox around arbitrary paths a trusted MCP caller can request. Run the server
with filesystem permissions
that limit where it can write, and do not assume attachments are safe to open or
execute.

### Files attached from the server {#local-attachment-sources}

The management UI can open a directory dialog on its own computer after an
explicit click in an authenticated session. The same-origin, CSRF-protected
request takes no paths or options. Only the selected directory is returned;
there is no file listing or upload endpoint, and a selection grants nothing
until the policy is saved. On headless or remote sessions, enter the server's
absolute path instead of relying on a dialog opening in your browser.

The [local attachment policy](/configuration/#local-attachment-sources) controls
new files supplied as `send_email.attachments`, `save_draft.attachments`,
`save_to_mailbox.attachments`, or `update_draft.add_attachments`. New managed
catalogs block all local sources by default; upgraded catalogs and legacy
configuration without an explicit policy retain unrestricted path scope, with
the same filesystem checks as restricted mode. Prefer a dedicated staging
directory, and use unrestricted access only with clients trusted to read files
visible to the server process. This policy does not change download or embedded
attachment access; pre-existing MIME and forwarded attachment parts are unaffected.

The server checks account, mutation and recipient authority before probing any
caller-supplied path. Draft changes verify the draft and check the effective
recipients, including recipients inherited from that draft. Each requested path
must pass the directory rule before any is opened. A denied request does not
send mail or write a draft or mailbox copy, and tool errors do not identify the
local path or configured directories.

On Linux and macOS, parent traversal uses directory descriptors without following
links, and the server reads only single-link regular files through the descriptor
it validated. The standard macOS `/tmp` and `/var` aliases are supported. On
Windows, the server holds ancestors without delete sharing and checks the same
file handle for reparse points, link count, identity and safe ACLs before reading.
Use the configured directory spelling from below the drive letter; NTFS
can use case-sensitive directories. Direct volume-root sources, UNC or network
paths, device namespaces, alternate data streams, and non-fixed or non-NTFS
storage are unsupported. There is no weaker path-based fallback.

## TLS certificate verification {#tls-certificate-verification}

Keep `verify_ssl = true` for remote IMAP and SMTP services. Disabling
verification permits interception and credential exposure if the network or
endpoint is not fully trusted.

If both `use_ssl` and `start_ssl` are false, there is no TLS layer and
`verify_ssl` has no effect. Credentials and message contents may cross the
network in plaintext. Use that mode only for a trusted local bridge, an
encrypted tunnel, or an isolated network; remote services should use implicit
TLS or STARTTLS.

A trusted local bridge with a self-signed certificate can require:

```toml
[emails.incoming]
use_ssl = false
start_ssl = true
verify_ssl = false
```

Limit this exception to the specific local connection. See
[Proton Mail Bridge](/providers/#proton-mail-bridge).

## HTTP transport security {#http-transport-security}

SSE and Streamable HTTP validate `Host` and `Origin` headers by default to
reduce DNS rebinding risk. Network exposure still requires appropriate
authentication, authorization, TLS termination, and firewall policy around the
server.

See [Transports](/transports/#dns-rebinding-protection) for allowed host and
origin settings.

## Outbound sender authority {#outbound-sender-authority}

Managed CLI/UI and legacy account configuration own `allowed_from_addresses`. Compose tools cannot
add aliases. Narrow patterns to the identities you control: `*@example.com` authorizes every
mailbox at that domain. The server rechecks the resolved address and display name before SMTP
DATA and IMAP APPEND, including the independent Sent copy. Revoking an identity after SMTP
acceptance can prevent that copy; it cannot recall the delivery. Raw protocol access is a
separate, broader opt-in permission.
