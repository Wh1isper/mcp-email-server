# 09. Local Management UI

## Product Role

`mcp-email-server ui` launches the graphical management adapter. It replaces the
legacy Gradio implementation behind the existing command with an embedded React
application and a small loopback ASGI adapter.

The UI is not a mail client, remote administration service, generic RPC API,
MCP App, or daemon. The CLI remains the complete headless management superset
and recovery surface, including provider-connectivity diagnostics intentionally
omitted from the Web UI.

## Functional Scope

The UI MUST provide the managed management plane:

- distinguish durable selected mode/catalog from frozen running mode/catalog,
  show bootstrap revision, restart requirement, effective legacy-source summary,
  and bounded catalog status, including an unavailable-catalog recovery state
  that can select legacy without opening that catalog;
- prepare a usable catalog at a backend-selected private default, selecting it
  immediately for a fresh install while preserving legacy selection until a
  reviewed v1 import succeeds;
- list/show/create/edit managed accounts;
- disable, re-enable, and soft-remove accounts with confirmation;
- set/rotate/remove credentials and perform explicit bounded cleanup;
- view/edit catalog policy and account-scoped semantic IMAP tag definitions;
- automatically preview effective TOML/environment legacy import on entry and
  explicitly apply only a changed, conflict-free plan;
- run bounded doctor and index-health checks;
- display revision conflicts and current non-secret summaries for user review.

In legacy mode it may inspect bounded status and guide/initiate migration. It
MUST NOT remain a general legacy TOML editor.

It MUST NOT browse/read email, render HTML email, compose/send, save, move,
archive, delete, or expose arbitrary filesystem browsing. The explicit local
source-directory chooser below is a human desktop interaction, not a browsing API.

## Command and Process Lifecycle

Canonical command:

```text
mcp-email-server ui [--no-open] [--port PORT]
```

- Bind host is exactly `127.0.0.1`; no `--host`, wildcard, IPv6-any, or `--share`
  option exists.
- Default port is `0` (OS-assigned ephemeral). A fixed valid port may be chosen
  explicitly.
- On Windows the listener sets `SO_EXCLUSIVEADDRUSE` and never `SO_REUSEADDR`,
  so no other socket can bind the same address and port; POSIX keeps
  `SO_REUSEADDR` for fixed-port restart.
- The process freezes bootstrap mode and selected catalog before constructing UI
  state or binding its listener. Freezing does not open the catalog, so a missing
  or corrupt selected catalog remains recoverable through explicit legacy
  selection; the resulting durable change reports that restart is required.
- The process runs in the foreground and prints a bounded local launch message.
- Unless `--no-open` is set, it opens one bootstrap URL in the default browser.
- With `--no-open`, or if browser launch reports failure, the one-time URL is
  written only to an attached stdout/stderr TTY. If neither stream is a TTY, the
  process fails before serving rather than leaking the token to a pipe or log.
- SIGINT/SIGTERM, startup failure, or normal exit closes the server, invalidates
  all sessions/tokens, and releases packaged-resource contexts.
- No environment variable or framework default may enable external binding,
  sharing, debug mode, reload, or additional routes.

## One-time Bootstrap

At startup the process generates a high-entropy token and puts it only in the
URL fragment, for example:

```text
http://127.0.0.1:<port>/<process-route>/#bootstrap=<token>
```

Fragments are not sent in HTTP requests. The frontend reads the fragment,
immediately removes it with `history.replaceState`, and exchanges it in an
`Authorization` header against the process-unique bootstrap endpoint.

The server compares tokens in constant time and atomically consumes the token on
first success. It never accepts the token in query parameters, path segments,
cookies, referrers, or logs. Replay, malformed, missing, expired, and excessive
attempts fail with a uniform bounded response. Authentication failures are
rate-limited without revealing token validity by timing or detail.

## Session and CSRF

Successful exchange creates:

- a random process-local session stored only in memory;
- a process-unique cookie name and narrow process route path;
- an `HttpOnly`, `SameSite=Strict` cookie (and `Secure` whenever transport is
  HTTPS; loopback HTTP is the supported default);
- a separate random CSRF value returned to authenticated frontend memory.

Every state-changing request requires the session cookie, exact CSRF header,
JSON content type, accepted Fetch Metadata where available, exact Host, and
allowed Origin. Missing/`null`/foreign Origin is rejected for mutation routes.
GET routes have no mutation side effects; import preview capability creation is
also a CSRF-protected POST. After authentication and a status read, the frontend
may issue one initialization POST only when the backend proves a truly empty
installation: no bootstrap file/selection, no effective legacy
account/provider/policy content, and the initial bootstrap revision. The POST
rechecks the effective source, then binds the zero revision and absent-file proof
under the shared supported-POSIX bootstrap/legacy writer lock. Legacy content instead requires the user to choose **Import legacy settings**
and review the preview. Preparation does not import, contact a provider, switch
away from legacy runtime, or restart the process. A fully successful reviewed
import automatically selects managed mode when all source account types are
supported; failure or unsupported providers keep legacy selected. Logout destroys the session. Restart
destroys all sessions and makes stale tabs unauthorized.

CORS is disabled: no permissive `Access-Control-Allow-Origin`, credentials, or
preflight policy is emitted. Redirects are not used for authentication failures.

## Host, Origin, and Route Surface

Accepted Host values correspond exactly to the bound `127.0.0.1` address and
actual port. DNS names and alternative loopback spellings are rejected. Allowed
Origin is the exact startup origin.

The backend exposes only:

- static application resources under the process route;
- bootstrap exchange, session status/logout, and CSRF-protected management
  endpoints required by the UI;
- a bounded authenticated health/status endpoint if needed by lifecycle tests.

Provider connectivity is deliberately absent from the Web UI: there is no
connectivity-test route or control. The shared connectivity service and
`mcp-email-server account test` remain available as low-level CLI diagnostics.
There is also no OpenAPI, Swagger, framework debug route, generic
method-dispatch/RPC, filesystem route, mail route, metrics endpoint, or
unauthenticated operational health endpoint.

The policy editor may offer a dedicated `POST /api/policy/choose-attachment-directory`
under the process route. It requires regular session, exact origin, CSRF, and
empty JSON-object checks. An explicit user click opens at most one system
folder dialog on the host with an available local desktop. A fixed isolated helper
receives no paths or commands from the browser. It returns only one validated
absolute directory selected by the user, or a bounded cancelled, busy or unavailable
outcome. There is no directory listing, upload, catalog transaction, automatic
permission grant, or MCP equivalent. The request does not hold a management lock;
disconnection, timeout, and process shutdown reap the helper.

## Response Security Policy

Every HTML, asset, JSON, success, and error response uses `Cache-Control:
no-store` and an appropriate strict policy including:

- `Content-Security-Policy` permitting only packaged same-origin assets and
  disallowing framing, plugins, base changes, and form submission;
- `X-Content-Type-Options: nosniff`;
- `Referrer-Policy: no-referrer`;
- `X-Frame-Options: DENY` or equivalent CSP `frame-ancestors 'none'`;
- restrictive `Permissions-Policy`;
- no server/debug version disclosure.

The application includes no CDN script, remote font, analytics, telemetry,
service worker, runtime asset download, or inline executable code that requires
weakening CSP.

## Management API Design

Routes are explicit use-case adapters, not CRUD exposure of database rows.
Requests and responses have bounded typed schemas. Secret values appear only in
a protected mutation request body, are passed once to the application service,
and are never echoed.

Every mutable request includes the expected aggregate revision. A request that
mutates or contacts a selected catalog also carries the exact reviewed catalog
identity and bootstrap revision bound to the frontend workspace snapshot that
produced the displayed data; a later status response MUST NOT retarget an existing
snapshot. A changed catalog identity remounts and reloads catalog-dependent
workspace state. The application binds and rechecks that target for the full use
case. Catalog selection carries the bootstrap revision
separately from the optional target catalog revision. A stale revision or changed
selection returns HTTP conflict with a bounded,
non-secret current summary. The frontend
shows the conflict and requires review; it does not automatically replay the
mutation. Destructive or externally meaningful actions show precise
confirmation and the account/catalog affected.

Web and application failures map only to a bounded set of stable error
categories and fixed safe messages. JSON contains no traceback, SQL, secret,
locator, raw provider response, exception text, message content, or unintended
path.

Management access logging is a safe metadata contract, not general HTTP request
logging. Each completed request records only a fixed operation identifier, a
bounded allowlisted method, status, and duration. Route resolution prefers an
exact path-and-method match over an earlier path-only method mismatch. It never records route or path
parameters, a route template, raw path, URL or query, request/response body,
account/email/filesystem value, session/CSRF/bootstrap token, secret, or exception
text.

## Frontend Design and Accessibility

The account detail editor supports adding and removing sender address/display name pairs. Blank names in new rows inherit the account name. An empty list keeps primary-only sending.

The frontend is React + TypeScript built with Vite. One top bar contains the
product name, language selector, **Accounts**, **Settings**, and **Sign out**.
There are exactly two primary destinations:

- **Accounts** owns account creation, editing, pause/enable, removal, and each
  account's **Password** workflow. Rows show the complete address and one
  capability or actionable state. They do not certify provider connectivity.
- **Settings** discloses **Access & safety**, **Import legacy settings**, and
  **Diagnostics & setup**. Closed sections neither fetch nor mutate data.
  **Setup details** lives in **Diagnostics & setup** and appears inline only
  for a setup problem that needs recovery.

The top-bar language selector is available at desktop and mobile widths,
including on the launch and sign-out screens. **Auto** follows the first supported
browser preference and falls back to English. The closed locale registry pairs
`en`, `zh-Hans`, `zh-Hant`, `ja`, `ko`, `de`, `fr`, `es`, and `pt-BR` with native
labels and complete typed catalogs. Chinese matching uses the explicit script or
likely subtags (`TW`, `HK`, `MO` select Traditional); Portuguese maps to `pt-BR`.
Browser language changes apply immediately in Auto. An explicit choice overrides
browser preferences. Switching translates the
page title and language, controls, validation, and existing feedback without
remounting the active workspace, discarding edits, or making API requests.
User data, brand names without a localized form, and wire values stay unchanged.

The only persisted UI preference is an explicit registry locale in
the `mcp-email-server:ui-language` `localStorage` entry. Auto removes this entry.
Unknown stored values are ignored. If storage is denied, switching still works
for the current page. The preference belongs to a browser profile and exact
loopback origin (including port); `--port 0` remains the default. Storage holds
no account configuration, credentials, bootstrap values, or session/CSRF tokens.

Setup remains persistent context rather than a peer destination. There is no
permanent footer or healthy-state banner. Empty and settled states with no next
action remain quiet; recovery, conflicts, and restart take precedence over
settled-state hiding. **Use these accounts** appears only when an explicit
selection is necessary. Paths and support versions live under **Setup details**.
User-visible text maps settings modes, revisions, and binding/problem codes to
outcomes. Catalog-dependent content remains unmounted until its selected catalog
is usable. A structurally complete saved account needs no activation. A complete
reviewed legacy import selects managed mode only if all account types are
supported; failure or unsupported providers leave legacy selected. **Reload
settings** obtains a new snapshot for review after conflict. It MUST NOT replay
the mutation. A failed sign-out does not claim that the session has ended.

The add-account form offers ten local quick-setup presets: Gmail, iCloud,
Fastmail, Yahoo, Zoho, Proton Bridge, QQ Mail, NetEase, Alibaba Mail, and Tencent
Exmail. Users can select a preset or start by entering their email address. An
explicit selection takes precedence over domain matching, including for custom
company addresses. NetEase selects the matching hosts for `163.com`, `126.com`,
or `yeah.net`. Unknown domains select **Custom IMAP/SMTP** and open editable
incoming settings when the address field loses focus; `imap.<domain>` and
`smtp.<domain>` are suggestions. Explicitly choosing Custom opens the incoming
form for manual entry. Proton Bridge also opens incoming settings so users can
enter the Bridge username. Known personal Outlook, Hotmail, and Live addresses
show the OAuth2 requirement and a manual entry path when no preset was selected.
Outlook / M365 guidance is also available as a standalone documentation link.

The SMTP editor offers **Default**, **Always save**, and **Off**. Account cards
and import previews display the server-resolved Sent copy. The editor uses the
same JSON host table to preview unsaved changes to actual endpoints, login names
and the folder (spec 04), independent of the selected preset. Show the folder
only when effective saving is on. Explain duplicate copies and Bcc retention;
offer a reset to Default for an existing explicit true when the default is off.
Creating with no choice stores null. An omitted update preserves the override;
an explicit null clears it. No probe, self-mail or provider request is involved.

The local preset table supplies credential hints and placeholders. Edit mode
omits the picker and links to a guide inferred from the incoming endpoint or
address. The **Password** workflow links to the matching provider guide when the
address is recognized. Provider links use identical fixed anchors on the guide for the
selected UI locale (respectively `/`, `/zh/`, `/zh-tw/`, `/ja/`, `/ko/`, `/de/`,
`/fr/`, `/es/`, or `/pt-br/` followed by `providers/`), with
`target="_blank" rel="noopener noreferrer"`; they contain no user input, account
information, or session values. There is no network discovery, external asset
load, or read-only connection preview.

Suggestions change only while their fields remain untouched. Editing existing
identity MUST NOT silently rename its nickname or sender name. Incoming, optional
outgoing, account details, and permissions/tags are separate, flat form
disclosures. Selecting a transport changes the standard port only if the port
is untouched. The first invalid field opens its containing disclosure and
receives focus, an invalid indicator, and an associated inline message in the
selected language. The message remains after focus moves and clears when the
field is corrected. After creation, credential rotation and removal stay in that account's
**Password** context rather than a separate global credential workspace. Because
bounded cleanup is catalog-wide and cleanup rows can outlive a removed account,
**Accounts** shows its cleanup action only when the doctor summary reports
inactive password data; the action remains reachable when no active account
remains and never relies on the selected account's projected binding state.
Account creation displays typed credential outcomes and directs cleanup instead
of showing ordinary success when superseded data remains. A failed save displays
an error, preserves the prior password authority, and offers only a fresh save
after the reported problem is corrected. No-op import plans require no
confirmation. Changed plans show account and policy values for review, with
technical source and version details folded. The user checks an explicit review
box before the adapter submits the fixed `IMPORT` confirmation value.

Visual styling uses a native UI sans-serif stack, compact but readable type
scale, at least 44-pixel primary form controls, one-pixel Slate dividers, and
Ink on neutral surfaces. The local Open Fold SVG is both the header mark and
favicon. It follows the OS color scheme. Terracotta identifies the current view,
links, and keyboard focus; Jade, Amber, and Red retain their status meanings.
The UI uses colors from a pinned maintained color-token library,
locally packaged text-accompanied icons from a pinned maintained icon library,
and bundled inline SVG marks for provider identity. Picker tiles expose pressed
state and use five columns on desktop and two on narrow screens.
Desktop and mobile layouts preserve clear label/input rhythm, visible focus,
and touch-sized actions. Critical
actions MUST NOT rely on icon-only or color-only meaning. No runtime CDN or
remote asset is permitted.

Allowed-recipient and allowed-sender policy values are presented as individual
items with add, edit, and remove actions. The empty states are explicit and must
not be conflated: no allowed recipients disables sending, while no allowed
senders means reading is unrestricted by sender.

The global policy editor exposes the five mutation classes defined by spec 04.
The account editor exposes an inheritance choice versus an explicit class list
(including read-only), plus optional `drafts_mailbox`. The permissions and tags
disclosure starts closed for create and edit. Inherited permissions show a
single summary and a **Customize** action; checkboxes appear only for an
explicit override. Summaries distinguish
inherited from overridden grants and make effective read/write access clear.
The fixed-five default applies to old and new configurations; no automatic
read-only conversion or approval workflow is added. Mail operation semantics
remain owned by spec 07; this is configuration, not a draft composer.

The catalog and account editors share a per-directory list for the restricted
local attachment mode from spec 04. Long paths wrap while not being edited; the
narrow layout uses named icon controls. A local desktop chooser is the primary add
action when available, with manual path entry alongside it; an absent or failed
helper falls back to a focused manual entry. Accounts can reuse the global roots
already in the policy view or enter a narrower path. A choice fills an existing
blank row first, never adds a duplicate and remains unsaved editor state. Cancel
and late responses after closing or changing mode do not change the list.

Secret input state exists only in the active account editor or selected account
**Password** component. It is cleared after every success, failure, or conflict;
when optional SMTP is disabled; when account or credential role changes; and on
component unmount. It does not enter application-wide stores, URL state,
persisted browser storage, clipboard, or dev-oriented logging.

Forms have associated labels, keyboard operation, visible focus, semantic status
and error regions, non-color-only state, and usable responsive layouts. Async
work exposes pending/disabled state without hiding typed outcomes. Provider and
account strings render as text, never unsanitized HTML.

## Packaging

Prebuilt static assets are loaded using `importlib.resources`, not repository
relative paths. Wheel and sdist contain `index.html`, all referenced hashed
assets, and third-party notices. The sdist also contains frontend source and a
committed lockfile for reproducibility, but building a wheel from the published
sdist merely packages prebuilt assets.

Installing the wheel, building a wheel from the sdist, and running the UI or
`uvx` require no Node executable, npm, registry access, CDN, or runtime asset
download. Node is a maintainer/release build dependency only. Build staging
cleans old hashed assets and verifies no missing, stale/unreferenced, unexpected
MCP-App, or unintended source-map files enter artifacts.

## Acceptance Criteria

1. CLI tests prove only `--no-open` and `--port` are exposed, bind is exact
   `127.0.0.1`, default port is ephemeral, no share/debug/daemon path exists,
   and manual token handoff requires an attached TTY.
2. Backend security tests cover bootstrap success, replay, expiry, concurrency,
   rate limiting, timing-safe comparison, process-unique routes/cookies,
   logout/restart, exact Host/Origin, CSRF, Fetch Metadata, JSON-only mutations,
   no CORS, headers, and bounded errors.
3. Sentinel secrets are absent from URLs after exchange, history, HTML, JSON
   responses, logs, browser storage, screenshots/traces, exceptions, and assets.
4. CLI and UI exercise the same management services for catalog, account,
   credential, cleanup, policy, import, doctor, health, and revision conflict
   flows;
   route inventory proves provider connectivity is not exposed by the Web UI.
5. Browser E2E covers empty-install automatic account-storage preparation,
   safe provider links and static presets, flat form validation, recovery before
   settled-state hiding, healthy diagnostics placement,
   explicit earlier-settings import preparation and automatic successful cutover,
   two-destination keyboard navigation,
   reload with session, stale/replayed bootstrap, provider-first and email-first
   setup with editable suggestions and no connection preview, folded advanced
   and optional outgoing settings, edit/enable/disable and soft removal, per-account
   **Password** rotation and failed-save unchanged-authority behavior,
   individual policy-item editing with both empty
   semantics, hidden settled-ready status, checkbox-confirmed import
   preview/apply, explicit conflict reload without replay, secret clearing, logout,
   and process shutdown. Localization E2E covers browser matching and fallback,
   live switching without extra requests or discarded edits, same-origin reload,
   localized validation and workflows, mobile width, and unavailable storage.
   Backend tests prove that policy-only legacy TOML and environment configuration
   always requires reviewed import.
6. Route inventory proves no mail workflow, generic RPC, debug/OpenAPI, remote
   binding, MCP App, or filesystem-browser surface.
7. Frontend lint/typecheck/unit/build pass from the lockfile and generated assets
   are reproducible/stale-free.
8. Wheel, sdist, wheel rebuilt from sdist without Node, isolated install, and
   local `uvx --no-open --port 0` under a PTY all serve a functioning
   authenticated UI with identical required asset hashes.
9. The native chooser route rejects unauthenticated, cross-origin, nonempty and
   non-CSRF requests without launching a dialog. Tests cover selection, cancellation,
   unavailable and busy responses, child cleanup, manual focus, configured root
   reuse, and no policy changes before Save.
