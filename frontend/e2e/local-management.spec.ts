import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { spawn } from 'node:child_process'
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = dirname(dirname(fileURLToPath(import.meta.url)))
const repository = resolve(frontend, '..')
const launchPattern = /http:\/\/127\.0\.0\.1:\d+\/manage-[A-Za-z0-9_-]+\/#bootstrap=[A-Za-z0-9_-]+/
const incomingSecret = 'synthetic-browser-incoming-secret'
const rotatedSecret = 'synthetic-browser-rotated-secret'
const legacySecret = 'synthetic-browser-legacy-secret'

const legacyConfig = `
mode = "legacy"
db_location = "db.sqlite3"
credential_storage = "plaintext"

[[emails]]
account_name = "earlier-work"
full_name = "Earlier Browser Test"
email_address = "earlier@example.test"
save_to_sent = true

[[emails.tags]]
name = "follow-up"
keyword = "$label5"
description = "Imported browser tag"
writable = true

[emails.incoming]
host = "imap.earlier.example.test"
port = 993
user_name = "earlier@example.test"
password = "${legacySecret}"
use_ssl = true
start_ssl = false
verify_ssl = true
`

const keyringBackend = `
import json
import os
from pathlib import Path

from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError


class FileKeyring(KeyringBackend):
    priority = 1

    @property
    def path(self):
        return Path(os.environ["MCP_EMAIL_TEST_KEYRING"])

    def _read(self):
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text())

    def _write(self, values):
        self.path.write_text(json.dumps(values))
        self.path.chmod(0o600)

    def get_password(self, service, username):
        return self._read().get(f"{service}:{username}")

    def set_password(self, service, username, password):
        values = self._read()
        values[f"{service}:{username}"] = password
        self._write(values)

    def delete_password(self, service, username):
        values = self._read()
        key = f"{service}:{username}"
        if key not in values:
            raise PasswordDeleteError("missing synthetic credential")
        del values[key]
        self._write(values)
`

function startUi(initialConfig?: string, pickerDisplay = '') {
  const root = mkdtempSync(join(tmpdir(), 'mcp-email-browser-'))
  chmodSync(root, 0o700)
  writeFileSync(join(root, 'browser_keyring.py'), keyringBackend)
  if (initialConfig) {
    writeFileSync(join(root, 'config.toml'), initialConfig)
    chmodSync(join(root, 'config.toml'), 0o600)
  }
  return launchUi(root, pickerDisplay)
}

function launchUi(root: string, pickerDisplay = '') {
  const catalog = join(root, 'managed.sqlite3')
  const command = process.env.MCP_EMAIL_UI_COMMAND ?? 'uv run mcp-email-server ui --no-open --port 0'
  const child = spawn('script', ['-q', '-e', '-c', command, '/dev/null'], {
    cwd: repository,
    detached: true,
    env: {
      ...process.env,
      // Default to headless; only the attachment screenshot test can supply an isolated display.
      DISPLAY: pickerDisplay,
      MCP_EMAIL_SERVER_CONFIG_PATH: join(root, 'config.toml'),
      MCP_EMAIL_TEST_KEYRING: join(root, 'keyring.json'),
      PYTHON_KEYRING_BACKEND: 'browser_keyring.FileKeyring',
      PYTHONPATH: [root, process.env.PYTHONPATH].filter(Boolean).join(':'),
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  })

  let output = ''
  const launchUrl = new Promise<string>((resolveLaunch, rejectLaunch) => {
    const timeout = setTimeout(() => rejectLaunch(new Error('Local UI did not produce an interactive launch URL.')), 20_000)
    const inspect = (chunk: Buffer) => {
      output = `${output}${chunk.toString()}`.slice(-16_384)
      const match = output.match(launchPattern)
      if (match?.[0]) {
        clearTimeout(timeout)
        resolveLaunch(match[0])
      }
    }
    child.stdout.on('data', inspect)
    child.stderr.on('data', inspect)
    child.once('exit', (code) => {
      clearTimeout(timeout)
      rejectLaunch(new Error(`Local UI exited before browser launch (code ${String(code)}).`))
    })
  })

  const stop = async (removeData = true) => {
    if (child.exitCode === null && child.pid) {
      process.kill(-child.pid, 'SIGTERM')
      await Promise.race([
        new Promise<void>((resolveExit) => child.once('exit', () => resolveExit())),
        new Promise<void>((resolveTimeout) => setTimeout(resolveTimeout, 5_000)),
      ])
    }
    if (child.exitCode === null && child.pid) process.kill(-child.pid, 'SIGKILL')
    if (removeData) rmSync(root, { recursive: true, force: true })
  }

  return { catalog, child, launchUrl, stop, restart: async () => {
    await stop(false)
    return launchUi(root)
  } }
}

async function openWithRetry(page: Page, url: string): Promise<void> {
  let lastError: unknown
  for (let attempt = 0; attempt < 20; attempt += 1) {
    try {
      await page.goto(url, { waitUntil: 'domcontentloaded' })
      return
    } catch (error) {
      lastError = error
      await page.waitForTimeout(100)
    }
  }
  throw lastError
}

test('real browser completes secure local management workflows', async ({ browser, page }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi()
  const pageErrors: string[] = []
  const requestUrls: string[] = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  page.on('request', (request) => requestUrls.push(request.url()))

  try {
    const launchUrl = await ui.launchUrl
    await openWithRetry(page, launchUrl)
    await expect(page.getByRole('heading', { name: 'Accounts', exact: true })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'No accounts yet' })).toBeVisible()
    await expect(page.getByText('Restart your MCP client to use these settings.')).toBeVisible()
    await expect(page.getByText('Setup details', { exact: true })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Add account' })).toHaveCount(1)
    expect(page.url()).not.toContain('#bootstrap=')

    await page.reload()
    await expect(page.getByRole('heading', { name: 'Accounts', exact: true })).toBeVisible()

    const staleContext = await browser.newContext()
    const stalePage = await staleContext.newPage()
    await stalePage.goto(launchUrl)
    await expect(stalePage.getByRole('heading', { name: 'Open a new settings link' })).toBeVisible()
    expect(stalePage.url()).not.toContain('#bootstrap=')
    await staleContext.close()

    expect(ui.catalog).toContain('managed.sqlite3')
    const navigation = page.getByRole('navigation', { name: 'Settings sections' })
    await expect(navigation.getByRole('button')).toHaveText(['Accounts', 'Settings'])
    for (const button of [...await navigation.getByRole('button').all(), page.getByRole('button', { name: 'Sign out' })]) {
      expect((await button.boundingBox())?.height).toBeGreaterThanOrEqual(44)
    }
    await navigation.getByRole('button', { name: 'Accounts' }).focus()
    await page.keyboard.press('Tab')
    await expect(navigation.getByRole('button', { name: 'Settings' })).toBeFocused()

    await page.getByRole('button', { name: 'Add account' }).click()
    const backAction = page.getByRole('main').getByRole('button', { name: 'Accounts' })
    expect((await backAction.boundingBox())?.height).toBeGreaterThanOrEqual(44)
    const disclosures = page.locator('form .editor-sections > details')
    await expect(disclosures.locator('summary')).toHaveText(['Incoming server', 'Outgoing mail (SMTP)', 'Account details', 'Permissions & tags'])
    await expect(disclosures.locator('details')).toHaveCount(0)
    const permissions = disclosures.filter({ hasText: 'Permissions & tags' })
    await expect(permissions).toHaveJSProperty('open', false)

    const email = page.getByLabel('Email address')
    await email.fill('browser@qq.com')
    const setupLink = page.getByRole('link', { name: 'Setup guide' })
    await expect(setupLink).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#qq-mail')
    await expect(setupLink).toHaveAttribute('target', '_blank')
    await expect(setupLink).toHaveAttribute('rel', 'noopener noreferrer')
    await expect(page.getByRole('button', { name: 'QQ Mail' })).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByLabel('Password or app password')).toHaveAttribute('placeholder', 'Authorization code')

    await email.fill('browser@example.test')
    await page.getByLabel('Password or app password').fill(incomingSecret)
    const incomingOptions = disclosures.filter({ hasText: 'Incoming server' })
    await expect(incomingOptions).toHaveJSProperty('open', true)
    await expect(page.getByLabel('Incoming mail server')).toHaveValue('imap.example.test')
    const incomingLogin = incomingOptions.getByLabel('Login name')
    await incomingLogin.fill('')
    await incomingOptions.locator('summary').click()
    await page.getByRole('button', { name: 'Add account' }).click()
    await expect(incomingOptions).toHaveJSProperty('open', true)
    await expect(incomingLogin).toBeFocused()
    await incomingLogin.fill('browser@example.test')
    await page.getByText('Account details', { exact: true }).click()
    await page.getByLabel('Name shown on sent mail').fill('Browser Test')
    const senders = page.getByRole('region', { name: 'Sender addresses' })
    await senders.getByText('Add sender address').click()
    await senders.getByLabel('Address or pattern').fill('support@acme.example')
    await senders.getByLabel('Display name (optional)').fill('Acme Support')
    await senders.getByText('Add sender address').click()
    await senders.getByLabel('Address or pattern').nth(1).fill('*@mydomain.example')
    await senders.screenshot({ path: test.info().outputPath('sender-addresses.png') })
    await permissions.locator('summary').click()
    await expect(page.getByRole('checkbox', { name: 'Allow protocol commands' })).not.toBeChecked()
    await page.getByRole('checkbox', { name: 'Allow protocol commands' }).check()
    await page.getByRole('button', { name: 'Add tag' }).click()
    await page.getByLabel('Tag 1 name').fill('todo')
    await page.getByLabel('Tag 1 IMAP keyword').fill('$label4')
    await page.getByLabel('Tag 1 description').fill('Needs action')
    await page.getByRole('checkbox', { name: 'Writable through MCP' }).check()
    await page.getByRole('button', { name: 'Add account' }).click()
    await expect(page.getByRole('heading', { name: 'browser@example.test' })).toBeVisible()
    await expect(page.getByText('Email account added.')).toBeVisible()
    expect(await page.locator('body').innerText()).not.toContain(incomingSecret)

    await navigation.getByRole('button', { name: 'Settings' }).click()
    const safetySummary = page.locator('details.settings-disclosure > summary').filter({ hasText: 'Access & safety' })
    await expect(page.getByText('Setup details', { exact: true })).toHaveCount(0)
    await page.getByText('Diagnostics & setup', { exact: true }).click()
    await expect(page.getByText('Setup details', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Check accounts' })).toBeVisible()
    await page.getByText('Diagnostics & setup', { exact: true }).click()
    await page.keyboard.press('Shift+Tab')
    await page.keyboard.press('Shift+Tab')
    await expect(safetySummary).toBeFocused()
    expect(await safetySummary.evaluate((element) => getComputedStyle(element).outlineStyle)).toBe('solid')
    await page.keyboard.press('Enter')
    await page.getByRole('button', { name: 'Add recipient' }).click()
    await page.getByLabel('Recipient 1').fill('browser-recipient@example.test')
    await page.getByRole('button', { name: 'Add sender pattern' }).click()
    await page.getByLabel('Sender pattern 1').fill('*@example.test')
    await page.getByRole('checkbox', { name: 'Allow attachments to be returned through MCP' }).check()
    const pgpCheckbox = page.getByRole('checkbox', { name: 'Decrypt PGP/MIME emails locally using GnuPG' })
    await expect(pgpCheckbox).not.toBeChecked()
    await pgpCheckbox.check()
    await page.getByRole('button', { name: 'Save safety settings' }).click()
    await expect(page.getByText('Safety settings saved.')).toBeVisible()
    await navigation.getByRole('button', { name: 'Accounts' }).click()

    await expect(page.getByText(/Restart your MCP client to use these settings/i)).toBeVisible()
    await expect(page.getByRole('button', { name: 'Use these accounts' })).toHaveCount(0)

    await page.getByText('More', { exact: true }).click()
    await page.getByRole('button', { name: 'Pause account' }).click()
    await expect(page.getByText('Paused', { exact: true })).toBeVisible()
    await page.getByText('More', { exact: true }).click()
    await page.getByRole('button', { name: 'Enable account' }).click()
    await expect(page.getByText('Receive only', { exact: true })).toBeVisible()

    await page.getByRole('button', { name: 'Edit' }).click()
    await expect(page.getByLabel('Tag 1 name')).toBeHidden()
    await page.getByText('Permissions & tags', { exact: true }).click()
    await expect(page.getByLabel('Tag 1 name')).toHaveValue('todo')
    await expect(page.getByLabel('Tag 1 IMAP keyword')).toHaveValue('$label4')
    await expect(page.getByLabel('Tag 1 description')).toHaveValue('Needs action')
    await expect(page.getByRole('checkbox', { name: 'Writable through MCP' })).toBeChecked()
    await expect(page.getByRole('checkbox', { name: 'Allow protocol commands' })).toBeChecked()
    await page.getByRole('checkbox', { name: 'Allow protocol commands' }).uncheck()
    await page.getByText('Account details', { exact: true }).click()
    await expect(senders.getByLabel('Display name (optional)').first()).toHaveValue('Acme Support')
    await expect(senders.getByLabel('Address or pattern').nth(1)).toHaveValue('*@mydomain.example')
    await page.getByLabel('Name shown on sent mail').fill('Browser Test Updated')
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Account settings saved.')).toBeVisible()
    await page.getByRole('button', { name: 'Edit' }).click()
    await page.getByText('Permissions & tags', { exact: true }).click()
    await expect(page.getByRole('checkbox', { name: 'Allow protocol commands' })).not.toBeChecked()
    await backAction.click()

    await page.getByRole('button', { name: 'Password' }).click()
    await expect(page.getByRole('heading', { name: 'browser@example.test' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Test connection' })).toHaveCount(0)
    await page.getByLabel('New password or app password').fill(rotatedSecret)
    await page.getByRole('button', { name: 'Save password' }).click()
    await expect(page.getByText('IMAP password saved.')).toBeVisible()
    await expect(page.getByLabel('New password or app password')).toHaveValue('')

    await page.route('**/api/accounts/browser/credentials/incoming/set', async (route) => {
      await route.fulfill({
        status: 409,
        contentType: 'application/json',
        body: JSON.stringify({
          category: 'conflict',
          message: 'The managed configuration changed.',
          current: { account: 'work', revision: 99 },
        }),
      })
    }, { times: 1 })
    await page.getByLabel('New password or app password').fill('synthetic-conflict-secret')
    await page.getByRole('button', { name: 'Save password' }).click()
    await expect(page.getByRole('heading', { name: 'Settings changed elsewhere' })).toBeVisible()
    await expect(page.getByLabel('New password or app password')).toHaveValue('')

    let releaseRefresh = () => {}
    const holdRefresh = new Promise<void>((release) => { releaseRefresh = release })
    await page.route('**/api/accounts', async (route) => { await holdRefresh; await route.continue() }, { times: 1 })
    const accountsRefresh = page.waitForResponse((response) => response.request().method() === 'GET' && new URL(response.url()).pathname.endsWith('/api/accounts'))
    await page.getByRole('button', { name: 'Reload settings' }).click()
    let afterHeldReload = 0
    try {
      await expect(page.getByRole('button', { name: 'Reloading…' })).toBeDisabled()
      await expect(page.getByRole('button', { name: 'Password', exact: true })).toHaveCount(0)
      afterHeldReload = requestUrls.length
    } finally { releaseRefresh() }
    expect((await accountsRefresh).ok()).toBe(true)
    await expect(page.getByRole('button', { name: 'Password' })).toBeVisible()
    // Let the account reload check its target and start the workspace status refresh
    // before the import preview starts its own target check.
    await expect.poll(() => requestUrls.slice(afterHeldReload).filter((url) => url.endsWith('/api/status')).length).toBeGreaterThanOrEqual(2)
    expect(requestUrls.filter((url) => url.endsWith('/api/accounts/browser/credentials/incoming/set'))).toHaveLength(2)
    await navigation.getByRole('button', { name: 'Settings' }).click()
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
    await page.getByText('Import legacy settings', { exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Import preview' })).toBeVisible()
    await expect(page.getByText('No previous accounts', { exact: true })).toBeVisible()

    await navigation.getByRole('button', { name: 'Accounts' }).click()
    await page.getByText('More', { exact: true }).click()
    await page.getByRole('button', { name: 'Remove account' }).click()
    await page.getByRole('textbox', { name: 'Account nickname' }).fill('browser')
    await page.getByRole('button', { name: 'Remove account' }).last().click()
    await expect(page.getByRole('heading', { name: 'No accounts yet' })).toBeVisible()

    const storage = await page.evaluate(() => ({
      local: Object.keys(localStorage),
      session: Object.keys(sessionStorage),
      body: document.body.innerText,
    }))
    expect(storage.local).toEqual([])
    expect(storage.session).toEqual([])
    expect(storage.body).not.toContain(incomingSecret)
    expect(storage.body).not.toContain(rotatedSecret)
    expect(requestUrls.every((url) => new URL(url).origin === new URL(launchUrl).origin && !url.includes('bootstrap='))).toBe(true)

    await page.setViewportSize({ width: 360, height: 780 })
    const lightBackground = await page.locator('html').evaluate((element) => getComputedStyle(element).backgroundColor)
    await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
    await expect(page.locator('html')).not.toHaveCSS('background-color', lightBackground)
    await navigation.getByRole('button', { name: 'Settings' }).click()
    await page.getByText('Access & safety', { exact: true }).click()
    await expect(pgpCheckbox).toBeChecked()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360)

    const signOut = page.getByRole('button', { name: 'Sign out' })
    await page.route('**/api/session/logout', (route) => route.fulfill({ status: 503 }), { times: 1 })
    await signOut.click()
    await expect(page.getByText('Could not sign out. Try again.')).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible()
    await signOut.click()
    await expect(page.getByRole('heading', { name: 'Signed out' })).toBeVisible()
    await page.reload()
    await expect(page.getByRole('heading', { name: 'Open a new settings link' })).toBeVisible()
    expect(pageErrors).toEqual([])
  } finally {
    await ui.stop()
  }

  expect(ui.child.exitCode).not.toBeNull()
})


test('real browser keeps selected enterprise settings and matches email-first Gmail', async ({ page }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi()
  const requests: string[] = []
  page.on('request', (request) => requests.push(request.url()))

  try {
    const launchUrl = await ui.launchUrl
    await openWithRetry(page, launchUrl)
    await page.getByRole('button', { name: 'Add account' }).click()
    const picker = page.getByRole('group', { name: 'Mail provider' })
    const tiles = picker.locator('.provider-grid')
    const gridColumns = () => tiles.evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(' ').length)
    await expect(tiles.getByRole('button')).toHaveCount(10)
    expect(await gridColumns()).toBe(5)
    for (const tile of await picker.getByRole('button').all()) {
      expect((await tile.boundingBox())?.height).toBeGreaterThanOrEqual(44)
    }
    const email = page.getByLabel('Email address')
    const password = page.getByLabel('Password or app password', { exact: true })
    const gmail = picker.getByRole('button', { name: 'Gmail' })
    const alibaba = picker.getByRole('button', { name: 'Alibaba Mail' })
    const guide = page.getByRole('link', { name: 'Setup guide' })
    const desktopIcon = await gmail.locator('svg').evaluate((element) => getComputedStyle(element).color)
    const startingRequestCount = requests.length
    await email.fill('fiction_ui_demo@gmail.com')
    await expect(gmail).toHaveAttribute('aria-pressed', 'true')
    await expect(password).toHaveAttribute('placeholder', 'App password')
    await expect(guide).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#gmail')

    await page.setViewportSize({ width: 640, height: 780 })
    expect(await gridColumns()).toBe(2)
    await page.setViewportSize({ width: 360, height: 780 })
    await page.emulateMedia({ colorScheme: 'dark' })
    expect(await gridColumns()).toBe(2)
    await expect(gmail.locator('svg')).not.toHaveCSS('color', desktopIcon)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360)
    await alibaba.focus()
    await page.keyboard.press('Space')
    await email.fill('alice@company.example.test')
    await email.blur()
    await expect(alibaba).toHaveAttribute('aria-pressed', 'true')
    await expect(gmail).toHaveAttribute('aria-pressed', 'false')
    await expect(password).toHaveAttribute('placeholder', 'Client password')
    await expect(guide).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#aliyun-mail')
    await page.getByText('Incoming server', { exact: true }).click()
    await expect(page.getByLabel('Incoming mail server')).toHaveValue('imap.qiye.aliyun.com')
    await expect(page.getByLabel('Login name')).toHaveValue('alice@company.example.test')
    await page.getByText('Outgoing mail (SMTP)', { exact: true }).click()
    await page.getByRole('checkbox', { name: 'Enable sending' }).check()
    await expect(page.getByLabel('Outgoing mail server')).toHaveValue('smtp.qiye.aliyun.com')
    await expect(page.getByRole('radio', { name: 'Default (Off)' })).toBeChecked()
    await page.getByRole('radio', { name: 'Always save' }).check()
    await expect(page.getByLabel('Sent folder (optional)')).toBeVisible()
    expect(requests.slice(startingRequestCount)).toEqual([])

    await password.fill(incomingSecret)
    await page.getByLabel('Outgoing mail password').fill(incomingSecret)
    await page.getByRole('button', { name: 'Add account' }).click()
    await page.getByRole('button', { name: 'Edit', exact: true }).click()
    await expect(picker).toHaveCount(0)
    await expect(page.getByText(/You may get two copies/)).toBeVisible()
    await page.getByRole('button', { name: 'Use default' }).click()
    await expect(page.getByRole('radio', { name: 'Default (Off)' })).toBeChecked()
    await expect(page.getByLabel('Sent folder (optional)')).toHaveCount(0)
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Sent copy: Default (Off)')).toBeVisible()
    await page.getByRole('button', { name: 'Edit', exact: true }).click()
    await expect(page.getByRole('link', { name: 'Alibaba Mail setup guide' })).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#aliyun-mail')
    expect(requests.every((url) => new URL(url).origin === new URL(launchUrl).origin)).toBe(true)
  } finally {
    await ui.stop()
  }
})

test('real browser explicitly prepares and imports detected earlier settings', async ({ page }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi(legacyConfig)
  const pageErrors: string[] = []
  page.on('pageerror', (error) => pageErrors.push(error.message))

  try {
    await openWithRetry(page, await ui.launchUrl)
    await expect(page.getByText('Previous settings found')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Import legacy settings' })).toBeVisible()
    await expect(page.getByText('Account settings ready')).toHaveCount(0)

    await page.getByRole('button', { name: 'Import legacy settings' }).click()
    await expect(page.getByRole('heading', { name: 'Settings' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Import preview' })).toBeVisible()
    await page.getByText('Source details', { exact: true }).click()
    await expect(page.getByText(/password from the earlier settings file/i)).toBeVisible()
    expect(await page.locator('body').innerText()).not.toContain(legacySecret)

    await page.getByRole('checkbox', { name: 'I reviewed these changes.' }).check()
    await page.getByRole('button', { name: 'Import settings' }).click()
    await expect(page.getByText('Restart your MCP client to use these settings.')).toBeVisible()
    await expect(page.getByText(/previous settings remain in use until the import succeeds/i)).toHaveCount(0)

    await page.getByRole('navigation', { name: 'Settings sections' }).getByRole('button', { name: 'Accounts' }).click()
    await expect(page.getByRole('heading', { name: 'earlier@example.test' })).toBeVisible()
    expect(await page.locator('body').innerText()).not.toContain(legacySecret)
    await page.getByRole('button', { name: 'Edit' }).click()
    await expect(page.getByLabel('Tag 1 name')).toBeHidden()
    await page.getByText('Permissions & tags', { exact: true }).click()
    await expect(page.getByLabel('Tag 1 name')).toHaveValue('follow-up')
    await expect(page.getByLabel('Tag 1 IMAP keyword')).toHaveValue('$label5')
    await expect(page.getByLabel('Tag 1 description')).toHaveValue('Imported browser tag')
    await expect(page.getByRole('checkbox', { name: 'Writable through MCP' })).toBeChecked()
    expect(pageErrors).toEqual([])
  } finally {
    await ui.stop()
  }

  expect(ui.child.exitCode).not.toBeNull()
})

test('real browser persists mutation presets, inheritance, readonly and drafts mailbox', async ({ page }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi()
  const navigation = page.getByRole('navigation', { name: 'Settings sections' })
  const permissions = page.locator('details.setup-details').filter({ has: page.getByText('Permissions & tags', { exact: true }) })
  const preset = page.getByLabel('Permission preset')
  const drafts = page.getByLabel('Drafts mailbox (optional)')
  const edit = async () => {
    await page.getByRole('button', { name: 'Edit', exact: true }).click()
    await expect(permissions).toHaveJSProperty('open', false)
    await permissions.locator('summary').click()
  }
  const save = async () => {
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Account settings saved.')).toBeVisible()
  }
  const openSafety = async () => {
    await navigation.getByRole('button', { name: 'Settings' }).click()
    await page.getByText('Access & safety', { exact: true }).click()
  }
  const saveSafety = async (value: string) => {
    await preset.selectOption(value)
    await page.getByRole('button', { name: 'Save safety settings' }).click()
    await expect(page.getByText('Safety settings saved.')).toBeVisible()
  }
  try {
    await openWithRetry(page, await ui.launchUrl)
    await page.getByRole('button', { name: 'Add account' }).click()
    await page.getByLabel('Email address').fill('permissions@example.test')
    await page.getByLabel('Password or app password').fill('synthetic-permission-secret')
    await permissions.locator('summary').click()
    await expect(permissions.getByText('Inherits defaults · Read + draft, organize, delete, send, append', { exact: true })).toBeVisible()
    await expect(preset).toHaveCount(0)
    await page.getByRole('button', { name: 'Add account' }).click()
    await expect(page.getByRole('heading', { name: 'permissions@example.test' })).toBeVisible()

    await openSafety()
    await saveSafety('draft-assistant')
    await page.reload()
    await openSafety()
    await expect(preset).toHaveValue('draft-assistant')

    await navigation.getByRole('button', { name: 'Accounts' }).click()
    await edit()
    await expect(permissions.getByText('Inherits defaults · Read + draft', { exact: true })).toBeVisible()
    await permissions.getByRole('button', { name: 'Customize' }).click()
    await preset.selectOption('organizer')
    await page.getByRole('checkbox', { name: /Append —/ }).check()
    await expect(preset).toHaveValue('custom')
    await drafts.fill('Drafts/Assistant')
    await save()
    await page.reload()
    await edit()
    await expect(permissions.getByText('Account override · Read + draft, organize, append', { exact: true })).toBeVisible()
    await expect(drafts).toHaveValue('Drafts/Assistant')

    for (const value of ['read-write', 'readonly']) {
      await preset.selectOption(value)
      await save()
      await edit()
      await expect(preset).toHaveValue(value)
    }
    await openSafety()
    await saveSafety('read-write')
    await navigation.getByRole('button', { name: 'Accounts' }).click()
    await edit()
    await expect(preset).toHaveValue('readonly')
    await expect(permissions.getByText('Account override · Read only', { exact: true })).toBeVisible()
    await permissions.getByRole('button', { name: 'Use defaults' }).click()
    await drafts.fill('')
    await save()
    await page.reload()
    await edit()
    await expect(preset).toHaveCount(0)
    await expect(permissions.getByText('Inherits defaults · Read + draft, organize, delete, send, append', { exact: true })).toBeVisible()
    await expect(drafts).toBeEmpty()
  } finally {
    await ui.stop()
    expect(ui.child.exitCode !== null || ui.child.signalCode !== null).toBeTruthy()
  }
})

test('the packaged brand mark follows the color scheme without violating CSP', async ({ page }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi()
  const violations: string[] = []
  page.on('console', (message) => {
    if (/content security policy/i.test(message.text())) violations.push(message.type())
  })
  try {
    await openWithRetry(page, await ui.launchUrl)
    await expect(page.locator('link[rel="icon"]')).toHaveAttribute('href', './mark.svg')
    const mark = page.locator('img.brand-mark')
    await expect(mark).toHaveAttribute('src', './mark.svg')
    for (const [colorScheme, ink, fold] of [
      ['light', [24, 25, 27], [201, 93, 54]],
      ['dark', [236, 238, 240], [232, 132, 95]],
    ] as const) {
      await page.emulateMedia({ colorScheme })
      await expect.poll(() => mark.evaluate(async (image: HTMLImageElement) => {
        await image.decode()
        const canvas = document.createElement('canvas')
        const ctx = canvas.getContext('2d')!
        ctx.drawImage(image, 0, 0, 64, 64)
        return [[10, 40], [32, 12]].map(([x, y]) => Array.from(ctx.getImageData(x, y, 1, 1).data.slice(0, 3)))
      })).toEqual([ink, fold])
    }
    expect(violations).toEqual([])
  } finally {
    await ui.stop()
  }
})

test('capture README screenshots from the packaged UI', async ({ browser }) => {
  test.skip(process.platform === 'win32' || process.env.MCP_EMAIL_UI_SCREENSHOTS !== '1', 'Opt-in capture on a POSIX host.')
  const assets = join(repository, '.github', 'assets')
  mkdirSync(assets, { recursive: true })
  let ui = startUi()
  const context = await browser.newContext({ viewport: { width: 1120, height: 620 }, deviceScaleFactor: 2, colorScheme: 'light' })
  const page = await context.newPage()
  const navigation = page.getByRole('navigation', { name: 'Settings sections' })
  try {
    await openWithRetry(page, await ui.launchUrl)
    // Consumer Gmail usernames cannot contain underscores; the preset is only used locally.
    for (const [address, canSend] of [['morgan_ui_demo@gmail.com', true], ['ops@example.test', false]] as const) {
      await page.getByRole('button', { name: 'Add account' }).click()
      await page.getByLabel('Email address').fill(address)
      await page.getByLabel('Password or app password', { exact: true }).fill(incomingSecret)
      if (canSend) {
        await page.getByText('Outgoing mail (SMTP)', { exact: true }).click()
        await page.getByRole('checkbox', { name: 'Enable sending' }).check()
        await page.getByLabel('Outgoing mail password').fill(incomingSecret)
      }
      await page.getByRole('button', { name: 'Add account' }).click()
      await expect(page.getByRole('heading', { name: address })).toBeVisible()
    }
    ui = await ui.restart()
    await openWithRetry(page, await ui.launchUrl)
    await expect(page.getByText('Receive & send', { exact: true })).toBeVisible()
    await expect(page.getByText('Receive only', { exact: true })).toBeVisible()
    await expect(page.getByRole('region', { name: 'Account setup status' })).toHaveCount(0)
    await page.setViewportSize({ width: 1120, height: 416 })
    await page.screenshot({ path: join(assets, 'ui-accounts.png'), animations: 'disabled' })
    await page.emulateMedia({ colorScheme: 'dark' })
    await expect(page.locator('html')).toHaveClass(/dark/)
    await page.screenshot({ path: test.info().outputPath('ui-accounts-dark.png'), animations: 'disabled' })
    await page.emulateMedia({ colorScheme: 'light' })

    await page.setViewportSize({ width: 1120, height: 890 })
    await page.getByRole('button', { name: 'Add account' }).click()
    await page.getByLabel('Email address').fill('riley_ui_demo@gmail.com')
    await page.getByLabel('Email address').blur()
    await expect(page.getByRole('button', { name: 'Gmail' })).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByLabel('Password or app password')).toBeEmpty()
    await page.evaluate(() => window.scrollTo(0, 0))
    expect(await page.evaluate(() => window.scrollY)).toBe(0)
    const editor = await page.locator('form.account-editor').boundingBox()
    expect(editor && editor.y + editor.height).toBeLessThan(890)
    await page.mouse.move(0, 0)
    await page.screenshot({ path: join(assets, 'ui-add-account.png'), animations: 'disabled' })

    await navigation.getByRole('button', { name: 'Settings' }).click()
    await page.getByText('Access & safety', { exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Attachments & decryption' })).toBeVisible()
    await page.setViewportSize({ width: 1120, height: 680 })
    await page.mouse.move(0, 0)
    await page.screenshot({ path: join(assets, 'ui-settings.png'), fullPage: true, animations: 'disabled' })
    await page.emulateMedia({ colorScheme: 'dark' })
    await expect(page.locator('html')).toHaveClass(/dark/)
    await page.screenshot({ path: test.info().outputPath('ui-settings-dark.png'), fullPage: true, animations: 'disabled' })
  } finally {
    await context.close()
    await ui.stop()
  }
})

test('reviews and imports a policy-only legacy configuration', async ({ page }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi('allowed_mutations = []\nenable_attachment_content = true\n')
  try {
    await openWithRetry(page, await ui.launchUrl)
    await expect(page.getByText('Previous settings found')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Add account' })).toHaveCount(0)
    await page.getByRole('button', { name: 'Import legacy settings' }).click()
    const policy = page.locator('details.inline-details').filter({ hasText: 'Safety settings to copy' })
    await expect(policy.getByText('Read only', { exact: true })).toBeVisible()
    const attachmentPolicy = policy.getByText('Return attachments through MCP', { exact: true }).locator('..')
    await expect(attachmentPolicy.getByText('On', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Import settings' })).toBeDisabled()
    await page.getByRole('checkbox', { name: 'I reviewed these changes.' }).check()
    await page.getByRole('button', { name: 'Import settings' }).click()
    await expect(page.getByText('Restart your MCP client to use these settings.')).toBeVisible()
    await page.getByText('Access & safety', { exact: true }).click()
    await expect(page.getByLabel('Permission preset')).toHaveValue('readonly')
    await expect(page.getByRole('checkbox', { name: 'Allow attachments to be returned through MCP' })).toBeChecked()
  } finally {
    await ui.stop()
  }
})

const languageStorageKey = 'mcp-email-server:ui-language'
const uiLocales = ['en', 'zh-Hans', 'zh-Hant', 'ja', 'ko', 'de', 'fr', 'es', 'pt-BR'] as const

async function captureLocalizedEditor(page: Page, locale: string) {
  const captureDir = process.env.MCP_EMAIL_UI_LANGUAGE_SCREENSHOTS
  if (captureDir) mkdirSync(captureDir, { recursive: true })
  for (const [layout, width, height] of [['desktop', 1120, 870], ['mobile', 390, 800]] as const) {
    await page.setViewportSize({ width, height })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
    if (captureDir) {
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.mouse.move(0, 0)
      await page.screenshot({ path: join(captureDir, `ui-${locale}-${layout}.png`), fullPage: true, animations: 'disabled' })
    }
  }
  for (const width of [320, 680]) {
    await page.setViewportSize({ width, height: 720 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth), `${locale} at ${width}px`).toBe(width)
    await expect(page.locator('.language-picker select')).toBeInViewport()
  }
  await page.setViewportSize({ width: 1120, height: 870 })
}

test('Auto matches Simplified Chinese and switching preserves the editor and cookie session', async ({ browser }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi()
  const context = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1120, height: 870 }, deviceScaleFactor: 2, colorScheme: 'light' })
  const page = await context.newPage()
  const html = page.locator('html')
  const language = page.locator('.language-picker select')
  const requests: string[] = []
  page.on('request', (request) => requests.push(request.url()))

  try {
    await openWithRetry(page, await ui.launchUrl)
    await expect(page.getByRole('heading', { name: '暂无账号' })).toBeVisible()
    await expect(page.getByRole('combobox', { name: '界面语言' })).toHaveValue('auto')
    await expect(html).toHaveAttribute('lang', 'zh-Hans')
    await expect(page).toHaveTitle('本地邮件管理')
    expect(await page.evaluate(() => Object.entries(localStorage))).toEqual([])

    await page.getByRole('button', { name: '添加账号' }).click()
    await page.getByLabel('邮箱地址').fill('locale-demo@example.test')
    const provider = page.getByRole('button', { name: 'QQ 邮箱' })
    await provider.click()
    await expect(provider).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByLabel('密码或应用专用密码')).toHaveAttribute('placeholder', '授权码')
    const guide = page.locator('.provider-context').getByRole('link')
    const outlook = page.getByRole('link', { name: 'Outlook / M365 (OAuth2)' })
    await expect(guide).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/zh/providers/#qq-mail')
    await expect(outlook).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/zh/providers/#outlook-microsoft-365')
    await expect(guide).toHaveAttribute('target', '_blank')
    await expect(guide).toHaveAttribute('rel', 'noopener noreferrer')
    const editor = await page.locator('form.account-editor').elementHandle()
    const beforeSwitching = requests.length
    for (const tag of uiLocales) {
      await language.selectOption(tag)
      await expect(html).toHaveAttribute('lang', tag)
      const prefix = { en: '', 'zh-Hans': 'zh/', 'zh-Hant': 'zh-tw/', ja: 'ja/', ko: 'ko/', de: 'de/', fr: 'fr/', es: 'es/', 'pt-BR': 'pt-br/' }[tag]
      await expect(guide).toHaveAttribute('href', `https://mcp-email-server.wh1isper.top/${prefix}providers/#qq-mail`)
      await captureLocalizedEditor(page, tag)
      expect(await editor?.evaluate((node) => node.isConnected)).toBe(true)
    }
    expect(requests.slice(beforeSwitching)).toEqual([])
    await language.selectOption('en')
    await expect(page.getByRole('combobox', { name: 'Language' })).toHaveValue('en')
    await expect(page.getByRole('button', { name: 'QQ Mail' })).toHaveAttribute('aria-pressed', 'true')
    await expect(guide).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#qq-mail')
    await expect(outlook).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#outlook-microsoft-365')
    await language.selectOption('auto')

    const before = requests.length
    const secret = page.locator('#incoming-secret')
    const login = page.locator('#incoming-username')
    const submit = page.locator('form.account-editor .form-actions button').first()
    await page.setViewportSize({ width: 390, height: 800 })
    await submit.click()
    await expect(secret).toBeFocused()
    await expect(secret).toHaveAttribute('aria-invalid', 'true')
    await expect(secret).toHaveAttribute('aria-describedby', 'provider-credential-hint incoming-secret-error')
    await expect(secret.locator('..').getByRole('alert')).toHaveText('此项为必填项。')
    await secret.fill(incomingSecret)
    await expect(secret).not.toHaveAttribute('aria-invalid')
    await expect(secret).toHaveAttribute('aria-describedby', 'provider-credential-hint')
    const incoming = page.locator('details').filter({ has: page.locator('summary').filter({ hasText: /^收信服务器$/ }) })
    if (!(await incoming.evaluate((details) => (details as HTMLDetailsElement).open))) await incoming.locator('summary').click()
    await expect(page.getByLabel('收信服务器', { exact: true })).toHaveValue('imap.qq.com')
    await login.fill('')
    await incoming.locator('summary').click()
    await submit.click()
    await expect(login).toBeFocused()
    await expect(login).toHaveAttribute('aria-invalid', 'true')
    await expect(login.locator('..').getByRole('alert')).toHaveText('此项为必填项。')

    const url = page.url()
    await language.focus()
    for (const tag of uiLocales) {
      await language.selectOption(tag)
      await expect(secret).toHaveValue(incomingSecret)
      await expect(login).toHaveAttribute('aria-invalid', 'true')
    }
    await language.selectOption('en')
    await expect(html).toHaveAttribute('lang', 'en')
    await expect(page).toHaveTitle('Local Email Management')
    await expect(login).not.toBeFocused()
    await expect(login).toHaveAttribute('aria-invalid', 'true')
    await expect(login).toHaveAccessibleDescription('This field is required.')
    await expect(login.locator('..').getByRole('alert')).toHaveText('This field is required.')
    await expect(page.getByLabel('Email address')).toHaveValue('locale-demo@example.test')
    await expect(page.getByLabel('Login name')).toBeVisible()
    await expect(secret).toHaveValue(incomingSecret)
    expect(requests.slice(before)).toEqual([])
    expect(page.url()).toBe(url)
    expect(await page.evaluate(() => ({ local: Object.entries(localStorage), session: Object.entries(sessionStorage) })))
      .toEqual({ local: [[languageStorageKey, 'en']], session: [] })

    await language.selectOption('auto')
    await expect(html).toHaveAttribute('lang', 'zh-Hans')
    expect(await page.evaluate(() => Object.entries(localStorage))).toEqual([])
    await login.fill('locale-demo@example.test')
    await expect(login).not.toHaveAttribute('aria-invalid')
    await expect(login.locator('..').getByRole('alert')).toHaveCount(0)
    await submit.click()
    await expect(page.getByRole('heading', { name: 'locale-demo@example.test' })).toBeVisible()
    await expect(page.getByText('邮箱账号已添加。')).toBeVisible()
    await language.selectOption('en')
    await expect(page.getByText('Email account added.')).toBeVisible()

    await page.reload()
    await expect(page.getByRole('heading', { name: 'locale-demo@example.test' })).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'Language' })).toHaveValue('en')
    await expect(html).toHaveAttribute('lang', 'en')
    await language.selectOption('zh-Hans')
    await page.getByRole('button', { name: '密码', exact: true }).click()
    await expect(page.getByText('已保存密码', { exact: true })).toBeVisible()
    await page.getByLabel('新密码或应用专用密码').fill(rotatedSecret)
    await page.getByRole('button', { name: '保存密码' }).click()
    await expect(page.getByText('已保存 IMAP 密码。')).toBeVisible()
    await expect(page.getByLabel('新密码或应用专用密码')).toBeEmpty()
    await page.getByRole('button', { name: '退出登录' }).click()
    await expect(page.getByRole('heading', { name: '已退出登录' })).toBeVisible()
    expect(await page.evaluate(() => ({ local: Object.entries(localStorage), session: Object.entries(sessionStorage) })))
      .toEqual({ local: [[languageStorageKey, 'zh-Hans']], session: [] })
  } finally {
    await context.close()
    await ui.stop()
  }
})

test('language switches keep the import review and unsaved policy without reloading either', async ({ browser }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi(legacyConfig)
  const context = await browser.newContext({ locale: 'zh-SG' })
  const page = await context.newPage()
  const language = page.locator('.language-picker select')
  const requests: string[] = []
  page.on('request', (request) => requests.push(request.url()))

  try {
    await openWithRetry(page, await ui.launchUrl)
    await page.getByRole('button', { name: '导入旧版设置' }).click()
    await expect(page.getByText('1 个账号可导入')).toBeVisible()
    await page.getByText('来源详情', { exact: true }).click()
    await expect(page.getByText(/密码来源：旧版设置文件/)).toBeVisible()
    await page.getByRole('checkbox', { name: '我已核对这些更改。' }).check()
    const before = requests.length
    for (const tag of uiLocales) {
      await language.selectOption(tag)
      await expect(page.locator('.confirmation-check input')).toBeChecked()
    }
    await language.selectOption('en')
    await expect(page.getByRole('checkbox', { name: 'I reviewed these changes.' })).toBeChecked()
    await language.selectOption('zh-Hans')
    await expect(page.getByRole('heading', { name: '导入预览' })).toBeVisible()
    await expect(page.getByRole('checkbox', { name: '我已核对这些更改。' })).toBeChecked()
    expect(requests.slice(before)).toEqual([])
    await page.getByRole('button', { name: '导入设置' }).click()
    await expect(page.getByText('重启 MCP 客户端以使用这些设置。')).toBeVisible()

    await page.getByText('访问与安全', { exact: true }).click()
    await page.getByLabel('权限预设').selectOption('readonly')
    await page.getByRole('button', { name: '添加收件人' }).click()
    const recipient = page.getByLabel('收件人 1', { exact: true })
    await page.getByRole('button', { name: '保存安全设置' }).click()
    await expect(recipient).toBeFocused()
    await expect(recipient).toHaveAccessibleDescription('此项为必填项。')
    await recipient.fill('allowed@example.test')
    await expect(recipient).not.toHaveAttribute('aria-invalid')
    const beforePolicySwitch = requests.length
    await language.selectOption('en')
    await expect(page.getByLabel('Permission preset')).toHaveValue('readonly')
    await expect(page.getByLabel('Recipient 1', { exact: true })).toHaveValue('allowed@example.test')
    await language.selectOption('auto')
    await expect(page.getByLabel('收件人 1', { exact: true })).toHaveValue('allowed@example.test')
    expect(requests.slice(beforePolicySwitch)).toEqual([])
    await page.getByRole('button', { name: '保存安全设置' }).click()
    await expect(page.getByText('安全设置已保存。')).toBeVisible()
    expect(await page.evaluate(() => Object.entries(localStorage))).toEqual([])
  } finally {
    await context.close()
    await ui.stop()
  }
})

test('an unsupported browser locale falls back to English even if storage is blocked', async ({ browser }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const ui = startUi()
  const context = await browser.newContext({ locale: 'it-IT' })
  const page = await context.newPage()
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', {
      get: () => { throw new DOMException('Storage is disabled for this test', 'SecurityError') },
    })
  })

  try {
    await openWithRetry(page, await ui.launchUrl)
    await expect(page.getByRole('heading', { name: 'Accounts', exact: true })).toBeVisible()
    const language = page.getByRole('combobox', { name: 'Language' })
    await expect(language).toHaveValue('auto')
    await language.selectOption('zh-Hans')
    await expect(page.getByRole('heading', { name: '账号', exact: true })).toBeVisible()
    await expect(page.getByRole('combobox', { name: '界面语言' })).toHaveValue('zh-Hans')
    await page.reload()
    await expect(page.getByRole('heading', { name: 'Accounts', exact: true })).toBeVisible()
    await expect(language).toHaveValue('auto')
    expect(errors).toEqual([])
  } finally {
    await context.close()
    await ui.stop()
  }
})

test('local attachment directory policy works with keyboard, persistence, and localized layouts', async ({ page }) => {
  test.skip(process.platform === 'win32', 'This fixture uses a POSIX PTY.')
  const pickerDisplay = process.env.MCP_EMAIL_UI_ATTACHMENT_TEST_DISPLAY
  const ui = startUi(undefined, pickerDisplay)
  const navigation = page.getByRole('navigation', { name: 'Settings sections' })
  const globalMode = page.locator('#local-attachment-access')
  const accountMode = page.locator('#account-attachment-access')
  const root = '/srv/mail staging/customer-ready/quarterly-reports'
  const secondRoot = '/srv/mail staging/customer-ready/invoices'
  const first = page.locator('#global-source-directories-0')
  const second = page.locator('#global-source-directories-1')
  const screenshots = process.env.MCP_EMAIL_UI_ATTACHMENT_SCREENSHOTS
  if (screenshots) mkdirSync(screenshots, { recursive: true })
  const capture = async (section: string) => {
    const language = page.locator('.language-picker select')
    for (const locale of uiLocales) {
      await language.selectOption(locale)
      await expect(page.locator('html')).toHaveAttribute('lang', locale)
      for (const [layout, width, height] of [['desktop', 1120, 870], ['mobile', 390, 800], ['narrow', 320, 720]] as const) {
        await page.setViewportSize({ width, height })
        expect(await page.evaluate(() => document.documentElement.scrollWidth), `${section}, ${locale} at ${width}px`).toBe(width)
        const select = section === 'policy' ? globalMode : accountMode
        const bounds = await select.boundingBox()
        expect(bounds?.x).toBeGreaterThanOrEqual(0)
        if (screenshots && layout !== 'narrow' && ['en', 'zh-Hans', 'de'].includes(locale)) {
          await page.evaluate(() => window.scrollTo(0, 0))
          await page.mouse.move(0, 0)
          await page.screenshot({ path: join(screenshots, `${section}-${locale}-${layout}.png`), fullPage: true, animations: 'disabled' })
        }
      }
    }
    await language.selectOption('en')
    await page.setViewportSize({ width: 1120, height: 870 })
  }
  const safety = async () => {
    await navigation.getByRole('button', { name: 'Settings', exact: true }).click()
    await page.getByText('Access & safety', { exact: true }).click()
  }
  const saveSafety = page.getByRole('button', { name: 'Save safety settings' })
  const editAccount = async () => {
    await page.getByRole('button', { name: 'Edit', exact: true }).click()
    await page.getByText('Permissions & tags', { exact: true }).click()
  }
  try {
    await openWithRetry(page, await ui.launchUrl)
    await safety()
    await expect(globalMode).toHaveValue('disabled')
    await globalMode.selectOption('restricted')
    await saveSafety.click()
    await expect(first).toBeFocused()
    await expect(page.getByText('This field is required.')).toBeVisible()
    await first.fill(root)
    const add = page.getByRole('button', { name: pickerDisplay ? 'Enter path manually' : 'Add directory' })
    if (pickerDisplay) await expect(page.getByRole('button', { name: 'Choose directory…' })).toBeVisible()
    await add.focus()
    await page.keyboard.press('Enter')
    await expect(second).toBeFocused()
    await second.fill(secondRoot)
    await globalMode.selectOption('unrestricted')
    await expect(page.getByText(/Use it only with trusted clients/)).toBeVisible()
    await globalMode.selectOption('restricted')
    await expect(second).toHaveValue(secondRoot)
    await page.getByRole('button', { name: /Remove Source directory 2/ }).click()
    await expect(first).toBeFocused()
    await page.getByRole('button', { name: /Remove Source directory 1/ }).click()
    await expect(first).toHaveValue('')
    await expect(globalMode).toHaveValue('restricted')
    await first.fill(root)
    await add.click()
    await second.fill(secondRoot)
    await saveSafety.click()
    await expect(page.getByText('Safety settings saved.')).toBeVisible()
    await navigation.getByRole('button', { name: 'Accounts', exact: true }).click()
    await safety()
    await expect(second).toHaveValue(secondRoot)
    await capture('policy')

    const commonPath = `${root}/${'review-and-signoff-'.repeat(6)}2026/`
    await page.setViewportSize({ width: 320, height: 720 })
    await first.fill(`${commonPath}approved`)
    await second.fill(`${commonPath}pending`)
    await globalMode.focus()
    for (const [field, suffix] of [[first, 'approved'], [second, 'pending']] as const) {
      const path = field.locator('..').locator('.path-value')
      await expect(path).toHaveText(`${commonPath}${suffix}`)
      await expect(path).toBeVisible()
      expect(await path.evaluate((element) => element.scrollWidth)).toBeLessThanOrEqual(await path.evaluate((element) => element.clientWidth))
      expect((await path.boundingBox())?.height).toBeGreaterThan(70)
    }
    const remove = page.getByRole('button', { name: 'Remove Source directory 2' })
    await expect(remove).toBeVisible()
    await expect(remove.locator('span')).toBeHidden()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320)
    if (screenshots) await page.locator('.policy-attachment-sources').screenshot({ path: join(screenshots, 'policy-path-wrapping-narrow.png'), animations: 'disabled' })
    await page.setViewportSize({ width: 1120, height: 870 })

    await navigation.getByRole('button', { name: 'Accounts', exact: true }).click()
    await page.getByRole('button', { name: 'Add account' }).click()
    await page.getByLabel('Email address').fill('ops@example.test')
    await page.getByLabel('Password or app password').fill(incomingSecret)
    await page.getByRole('button', { name: 'Add account' }).click()
    await expect(page.getByRole('heading', { name: 'ops@example.test' })).toBeVisible()
    await editAccount()
    await expect(accountMode).toHaveValue('inherit')
    await expect(page.getByText('Global setting: Allowed directories only')).toBeVisible()
    await accountMode.selectOption('restricted')
    const accountDirectory = page.locator('#account-source-directories-0')
    await page.getByRole('combobox', { name: 'Use a global directory…' }).selectOption(root)
    await expect(accountDirectory).toHaveValue(root)
    await expect(page.getByRole('option', { name: root, exact: true })).toHaveCount(0)
    await accountDirectory.fill(`${root}/ops`)
    await accountMode.selectOption('disabled')
    await expect(accountDirectory).toHaveCount(0)
    await accountMode.selectOption('restricted')
    await expect(accountDirectory).toHaveValue(`${root}/ops`)
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Account settings saved.')).toBeVisible()
    await editAccount()
    await expect(accountDirectory).toHaveValue(`${root}/ops`)
    await capture('account')
    for (const choice of ['disabled', 'inherit']) {
      await accountMode.selectOption(choice)
      await page.getByRole('button', { name: 'Save changes' }).click()
      await expect(page.getByText('Account settings saved.')).toBeVisible()
      await editAccount()
      await expect(accountMode).toHaveValue(choice)
    }
  } finally {
    await ui.stop()
  }
})
