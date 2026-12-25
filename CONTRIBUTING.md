# Contributing to `mcp-email-server`

Contributions are welcome, and they are greatly appreciated!
Every little bit helps, and credit will always be given.

You can contribute in many ways:

# Types of Contributions

## Report Bugs

Report bugs at https://github.com/Wh1isper/mcp-email-server/issues

If you are reporting a bug, please include:

- Your operating system name and version.
- Any details about your local setup that might be helpful in troubleshooting.
- Detailed steps to reproduce the bug.

## Fix Bugs

Look through the GitHub issues for bugs.
Anything tagged with "bug" and "help wanted" is open to whoever wants to implement a fix for it.

## Implement Features

Look through the GitHub issues for features.
Anything tagged with "enhancement" and "help wanted" is open to whoever wants to implement it.

## Write Documentation

mcp-email-server could always use more documentation, whether as part of the official docs, in docstrings, or even on the web in blog posts, articles, and such.

## Submit Feedback

The best way to send feedback is to file an issue at https://github.com/Wh1isper/mcp-email-server/issues.

If you are proposing a new feature:

- Explain in detail how it would work.
- Keep the scope as narrow as possible, to make it easier to implement.
- Remember that this is a volunteer-driven project, and that contributions
  are welcome :)

# Get Started!

Ready to contribute? Here's how to set up `mcp-email-server` for local development.
Please note this documentation assumes you already have `uv` and `Git` installed and ready to go.

1. Fork the `mcp-email-server` repo on GitHub.

2. Clone your fork locally:

```bash
cd <directory_in_which_repo_should_be_created>
git clone git@github.com:YOUR_NAME/mcp-email-server.git
```

3. Now we need to install the environment. Navigate into the directory

```bash
cd mcp-email-server
```

Then, install and activate the environment with:

```bash
uv sync
```

4. Install pre-commit to run linters/formatters at commit time:

```bash
uv run pre-commit install
```

5. Create a branch for local development:

```bash
git checkout -b name-of-your-bugfix-or-feature
```

Now you can make your changes locally.

6. Don't forget to add test cases for your added functionality to the `tests` directory.

7. When you're done making changes, run the formatting, linting, type, lockfile, and dependency checks.

```bash
make check
```

8. Validate that all unit tests and documentation checks are passing:

```bash
make test
make docs-test
make test-browser
make container-check
```

Use the Node version in `frontend/.nvmrc` for docs. `make docs` starts the
Starlight dev server. `make docs-test` installs the locked dependencies and
Playwright Chromium headless shell, renders Mermaid during the static build,
and verifies `site/` including Pagefind. On a minimal Linux host, install the
browser dependencies with `npm --prefix docs exec -- playwright install-deps chromium`
after `make docs-install`. Serve `site/` to exercise production search.

Edit `docs/src/content/docs/` (English at the root, translations in their URL
prefix directories). Keep `index.mdx`, `getting-started.md`, `providers.md`,
and `security.md` in all nine languages. Use root-relative directory URLs,
`{#stable-id}` on Markdown headings, and localized UI labels in
`docs/src/content/i18n/`. A missing translation shows the English page with a
notice; only real translations participate in discovery. Update each affected
`docs/public/**/llms.txt`, navigation in `docs/astro.config.mjs`, and the
source contracts in `tests/test_docs.py`. The fixture in
`docs/scripts/published-headings.json` protects previously published fragments.

`make test` combines coverage from the main pytest process and Python
subprocesses, then enforces the 80% aggregate project baseline. Codecov combines
the `unittests` and `e2e` uploads and requires 80% coverage for changed lines.
Use `MCP_EMAIL_SERVER_E2E_COVERAGE=1 make test-e2e` to reproduce the separate
`coverage-e2e.xml` report locally, including coverage from the stdio server
subprocesses. The E2E report does not enforce a standalone threshold. The
complete unit suite must pass its configured threshold before submission.
Add tests for meaningful behavior and failure or security boundaries rather
than percentage-only execution.

Frontend changes require Node 22.12 or later. Rebuild and stage the locked React
assets before the Python checks:

```bash
make frontend
```

`make frontend` runs `npm ci`, lint, type checking, unit tests, and the Vite
production build, then replaces the embedded assets after checking for missing,
stale, remote, source-map, service-worker, and MCP-App files. It also refreshes
`frontend/embedded-assets.json`, which binds the maintainer source tree and build
script to exact staged asset hashes. Normal PEP 517 wheel/sdist builds run only
`make frontend-check`; rebuilding a wheel from the sdist and UI startup never
invoke Node or access npm. Commit frontend source, `package-lock.json`, the asset
manifest, third-party notices, and the corresponding staged
`mcp_email_server/web_ui/static` files together.

To refresh the README screenshots on a POSIX host, run
`MCP_EMAIL_UI_SCREENSHOTS=1 make test-browser` after `make frontend`. The capture
uses a temporary catalog and fictional accounts. Review the 2× PNGs under
`.github/assets/` before including them in a change; they are not packaged.

Changes to IMAP, SMTP, MCP stdio, configuration loading, attachment handling, or
mailbox mutations should also run the Docker-backed black-box baseline:

```bash
make test-e2e
```

This command requires Docker, starts an isolated GreenMail instance bound only
to loopback, and removes it after the test. See the
[validation guide](https://mcp-email-server.wh1isper.top/validation/) for the
covered flows and limitations.

Windows is a first-class runtime target. Keep Win32 filesystem details behind
`mcp_email_server/windows_security.py`; application and domain workflows remain
platform-neutral. Changes to bootstrap/catalog storage, SQLite WAL/SHM,
attachments, large-result spill, locks, replacement, or cleanup must add the
applicable native cases to `tests/test_windows_security.py`. The
`windows-latest` job runs these on real local NTFS. Mocks alone do not satisfy
junction/symlink, DACL/owner, lock, concurrent replacement, crash-cleanup, or
atomic-write coverage. Do not add a weaker path-only fallback for Windows;
UNC/network/device/alternate-stream and non-NTFS storage remain explicit
fail-closed boundaries.

The CI pipeline runs quality and strict documentation checks, the unit test
suite against every supported Python version, a full native Windows suite, the
locked frontend and real-browser management E2E, the GreenMail baseline, and a
restricted runtime-container build plus raw stdio/catalog smoke for pull requests
and pushes to `main`. Run `make container-check` locally when changing the
Dockerfile, dependency lock, package contents, entrypoint, or stdio startup; it
requires Docker. CI also builds one release-format wheel/sdist pair and runs
`make verify-dist` against those exact bytes, including the Node-free from-sdist
rebuild and installed/`uvx` UI smokes. Relevant changes should still run
`make test-browser` and `make test-e2e` locally before they are pushed so
failures can be diagnosed without waiting for CI.

A separate container security workflow scans the runtime image on pushes to
`main`, on a weekly schedule, and when manually dispatched. Push and manual
runs build the selected commit; the weekly run scans the published
`ghcr.io/wh1isper/mcp-email-server:latest` image, not a rebuild. The scheduled
scan covers the runner's native architecture, not every published architecture
or older release tag. Trivy reports fixable HIGH and CRITICAL vulnerabilities
in GitHub Security without failing the workflow merely for findings. Build,
scanner, and SARIF upload errors still fail the job. The workflow does not run
on pull requests or update dependencies automatically.

9. Commit your changes and push your branch to GitHub:

```bash
git add .
git commit -m "Your detailed description of your changes."
git push origin name-of-your-bugfix-or-feature
```

10. Submit a pull request through the GitHub website.

# Pull Request Guidelines

Before you submit a pull request, check that it meets these guidelines:

1. The pull request should include tests.

2. If the pull request adds or changes user-facing functionality, update the relevant page in `docs/`.
   Keep `README.md` focused on the quick-start path.

# Releasing a New Version

This section is for project maintainers.

1. Create an API token on [PyPI](https://pypi.org/).
2. Add it to the repository's GitHub Actions secrets as `PYPI_TOKEN`.
3. Create a [GitHub release](https://github.com/Wh1isper/mcp-email-server/releases/new).
4. Create a canonical `X.Y.Z` version tag, optionally prefixed with `v`, as part of the release.

The release tag is the application version authority. The workflow pins and
verifies the peeled release-tag commit, then deterministically stamps its normalized value
into `pyproject.toml`, the matching editable entry in `uv.lock`, and the
server and package versions in `server.json`. All application version fields
must agree before stamping; plugin metadata is unchanged. The complete Python
3.11-3.15 matrix runs against that stamped release tree. A separate unprivileged
validation job rebuilds the locked frontend, rejects staged-asset drift, runs the
default-Python, documentation, browser, packaging, GreenMail, and native
container gates, builds the final wheel and sdist once, and records their
checksums. The credential-bearing Python publish job can only download,
checksum, and publish those unchanged verified artifacts; it contains no build
step. After the same validation gates pass, a separate job with `packages: write`
checks out and stamps the same exact release commit, then publishes Linux
`amd64` and `arm64` images tagged with the normalized release version and
`latest` to `ghcr.io/wh1isper/mcp-email-server`. New packages must be made public
in GitHub Packages so the documented unauthenticated pull path remains valid.

After PyPI publication succeeds, `publish-mcp-registry` checks out the same
verified commit and stamps `server.json` with the exact published version. It
verifies the pinned Linux `mcp-publisher` archive against its upstream release
SHA-256, authenticates to the [official MCP Registry](https://registry.modelcontextprotocol.io)
with GitHub Actions OIDC, and submits the manifest. The publisher retries a
missing PyPI version for up to 60 seconds and accepts an identical active
Registry entry on rerun. If the PyPI upload succeeded but Registry publication
failed, fix the cause and rerun the failed Registry job, not the PyPI upload.
Keep the case-sensitive name `io.github.Wh1isper/mcp-email-server` in sync with
the `mcp-name` marker in `README.md`; PyPI serves that marker in the package
description. When updating the publisher, update both the pinned tag and its
official archive digest.

The UI favicon and header use `frontend/public/mark.svg`. When changing the
mark, copy it to `docs/public/favicon.svg` and `plugins/mcp-email-server/assets/mark.svg` and remove the
`<style>` block for `assets/mark-light.svg` in the same plugin (the Claude
plugin directory rejects styled SVGs). Render both color schemes as transparent
512 × 512 `brand-mark-{light,dark}.png` files under `.github/assets/` for the
READMEs and Registry. Rebuild the UI and refresh the screenshots as above.

Plugin semver is independent from the Python application. Bump the plugin
manifests and marketplace entry only when the bundled manifests, `.mcp.json`,
skill, or other plugin content changes; application releases selected through
`@latest` do not require a plugin version change.
