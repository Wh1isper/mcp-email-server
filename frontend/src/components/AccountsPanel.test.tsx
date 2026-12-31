import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { ApiError } from '../api'
import { createMockApi } from '../test/fakes'
import { AccountsPanel } from './AccountsPanel'

const target = { expected_bootstrap_revision: 1, expected_catalog: '/private/managed.sqlite3' }

test('waits for catalog revision and global grants before offering account creation', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  let finishPolicy!: (policy: Awaited<ReturnType<typeof api.policy>>) => void
  const policy = await api.policy()
  vi.mocked(api.policy).mockImplementationOnce(() => new Promise((resolve) => { finishPolicy = resolve }))
  render(<AccountsPanel api={api} target={target} />)
  await waitFor(() => expect(finishPolicy).toBeDefined())
  expect(screen.getByRole('status')).toHaveTextContent('Loading accounts')
  expect(screen.queryByRole('button', { name: 'Add account' })).not.toBeInTheDocument()
  act(() => { finishPolicy({ ...policy, allowed_mutations: ['draft'] }) })
  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.click(screen.getByText('Permissions & tags', { exact: true }))
  expect(screen.getByText('Inherits defaults · Read + draft')).toBeVisible()
  await user.type(screen.getByLabelText('Email address'), 'ready@example.test')
  await user.type(screen.getByLabelText('Password or app password'), 'synthetic-secret')
  await user.click(screen.getByRole('button', { name: 'Add account' }))
  await waitFor(() => expect(api.createAccount).toHaveBeenCalledWith(
    expect.objectContaining({ allowed_mutations: null }),
    { incoming: 'synthetic-secret', outgoing: null },
    1,
    target,
  ))
})

test('matches an email-first provider and derives editable connection details', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'alice.smith+work@gmail.com')

  expect(screen.getByLabelText('Password or app password')).toHaveAttribute('placeholder', 'App password')
  expect(screen.getByRole('button', { name: 'Gmail' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByLabelText('Password or app password')).toHaveAccessibleDescription('Use a Google App Password (requires 2-Step Verification).')
  expect(screen.queryByText(/connection details ready|settings filled in/i)).not.toBeInTheDocument()
  expect(screen.getByLabelText('Account nickname')).toHaveValue('alice.smith+work')
  expect(screen.getByLabelText('Name shown on sent mail')).toHaveValue('Alice Smith')
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('imap.gmail.com')

  await user.click(screen.getByText('Incoming server', { exact: true }))
  expect(screen.getByLabelText('Login name')).toHaveValue('alice.smith+work@gmail.com')
  const transport = screen.getByLabelText('Security')
  expect(transport).toHaveValue('tls')
  expect(screen.getByLabelText('Port')).toHaveValue(993)
  await user.selectOptions(transport, 'starttls')
  expect(transport).toHaveValue('starttls')
  const port = screen.getByLabelText('Port')
  expect(port).toHaveValue(143)
  await user.clear(port)
  await user.type(port, '1993')
  await user.selectOptions(transport, 'tls')
  expect(port).toHaveValue(1993)

  await user.click(screen.getByText('Outgoing mail (SMTP)'))
  await user.click(screen.getByRole('checkbox', { name: 'Enable sending' }))
  const host = screen.getByLabelText('Outgoing mail server')
  expect(host).toHaveValue('smtp.gmail.com')
  expect(screen.getByRole('radio', { name: 'Default (Off)' })).toBeChecked()
  expect(screen.getByText(/smtp.gmail.com usually saves/)).toBeVisible()
  expect(screen.queryByLabelText('Sent folder (optional)')).toBeNull()
  await user.click(screen.getByRole('radio', { name: 'Always save' }))
  await user.type(screen.getByLabelText('Sent folder (optional)'), 'Sent Work')
  await user.click(screen.getByRole('radio', { name: 'Default (On)' }))
  expect(screen.getByText(/A custom folder/)).toBeVisible()
  await user.clear(screen.getByLabelText('Sent folder (optional)'))
  expect(screen.getByRole('radio', { name: 'Default (Off)' })).toBeChecked()
  await user.clear(host)
  await user.type(host, '127.0.0.1')
  expect(screen.getByRole('radio', { name: 'Default (On)' })).toBeChecked()
  await user.type(screen.getByLabelText('Outgoing mail password'), 'temporary-smtp-secret')
  await user.click(screen.getByRole('checkbox', { name: 'Enable sending' }))
  await user.click(screen.getByRole('checkbox', { name: 'Enable sending' }))
  expect(screen.getByLabelText('Outgoing mail password')).toHaveValue('')
})

const guideBase = 'https://mcp-email-server.wh1isper.top/providers/#'

async function openAddAccount() {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<AccountsPanel api={api} target={target} />)
  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  return { user, api, email: screen.getByLabelText('Email address') }
}

test('offers ten named presets, manual setup and an OAuth2 guide without a discovery request', async () => {
  const { user, api, email } = await openAddAccount()
  const picker = screen.getByRole('group', { name: 'Mail provider' })
  expect(within(picker).getAllByRole('button').map((tile) => tile.textContent)).toEqual([
    'Gmail', 'iCloud', 'Fastmail', 'Yahoo', 'Zoho', 'Proton Bridge', 'QQ Mail', 'NetEase', 'Alibaba Mail', 'Tencent Exmail', 'Custom IMAP/SMTP',
  ])
  const outlook = within(picker).getByRole('link', { name: 'Outlook / M365 (OAuth2)' })
  expect(outlook).toHaveAttribute('href', `${guideBase}outlook-microsoft-365`)
  expect(outlook).toHaveAttribute('target', '_blank')
  expect(outlook).toHaveAttribute('rel', 'noopener noreferrer')

  await user.type(email, 'fiction@outlook.com')
  await user.tab()
  expect(screen.getByText(/Outlook mailboxes require OAuth2/)).toBeVisible()
  expect(screen.getByRole('link', { name: 'Setup guide' })).toHaveAttribute('href', `${guideBase}outlook-microsoft-365`)
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('')
  expect(within(picker).getAllByRole('button', { pressed: false })).toHaveLength(11)

  await user.clear(email)
  await user.type(email, 'fiction@arbitrary.example.test')
  const custom = screen.getByRole('button', { name: 'Custom IMAP/SMTP' })
  expect(custom).toHaveAttribute('aria-pressed', 'false')
  await user.tab()
  expect(custom).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByLabelText('Incoming mail server')).toBeVisible()
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('imap.arbitrary.example.test')
  const guide = screen.getByRole('link', { name: 'Setup guide' })
  expect(guide).toHaveAttribute('href', `${guideBase}custom-imap-smtp`)
  expect(guide).toHaveAttribute('target', '_blank')
  expect(guide).toHaveAttribute('rel', 'noopener noreferrer')
  expect(api.accounts).toHaveBeenCalledTimes(1)
  expect(api.createAccount).not.toHaveBeenCalled()
})

test('locks a company provider and preserves edited fields for both services', async () => {
  const { user, email } = await openAddAccount()
  const alibaba = screen.getByRole('button', { name: 'Alibaba Mail' })
  await user.click(alibaba)
  await user.type(email, 'alice.smith@company.example.test')
  await user.click(screen.getByText('Incoming server', { exact: true }))
  await user.click(screen.getByText('Outgoing mail (SMTP)', { exact: true }))
  await user.click(screen.getByRole('checkbox', { name: 'Enable sending' }))
  expect(alibaba).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('imap.qiye.aliyun.com')
  expect(screen.getByLabelText('Outgoing mail server')).toHaveValue('smtp.qiye.aliyun.com')
  expect(screen.getByRole('link', { name: 'Setup guide' })).toHaveAttribute('href', `${guideBase}aliyun-mail`)
  expect(screen.getByLabelText('Password or app password')).toHaveAttribute('placeholder', 'Client password')
  expect(screen.getByLabelText('Account nickname')).toHaveValue('alice.smith')
  expect(screen.getByLabelText('Name shown on sent mail')).toHaveValue('Alice Smith')

  const incoming = within(screen.getByText('Incoming server', { exact: true }).closest('details')!)
  const outgoing = within(screen.getByText('Outgoing mail (SMTP)', { exact: true }).closest('details')!)
  await user.clear(incoming.getByLabelText('Incoming mail server'))
  await user.clear(incoming.getByLabelText('Login name'))
  await user.type(incoming.getByLabelText('Login name'), 'custom-imap-login')
  await user.click(incoming.getByLabelText('Verify the server certificate'))
  await user.selectOptions(outgoing.getByLabelText('Security'), 'plain')
  await user.clear(outgoing.getByLabelText('Port'))
  await user.type(outgoing.getByLabelText('Port'), '2525')
  await user.click(screen.getByRole('button', { name: 'iCloud' }))
  await user.clear(email)
  await user.type(email, 'bob@gmail.com')
  expect(screen.getByRole('button', { name: 'iCloud' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByRole('button', { name: 'Gmail' })).toHaveAttribute('aria-pressed', 'false')
  expect(incoming.getByLabelText('Incoming mail server')).toHaveValue('')
  expect(incoming.getByLabelText('Login name')).toHaveValue('custom-imap-login')
  expect(incoming.getByLabelText('Verify the server certificate')).not.toBeChecked()
  expect(outgoing.getByLabelText('Outgoing mail server')).toHaveValue('smtp.mail.me.com')
  expect(outgoing.getByLabelText('Security')).toHaveValue('plain')
  expect(outgoing.getByLabelText('Port')).toHaveValue(2525)
  expect(outgoing.getByLabelText('Login name')).toHaveValue('bob@gmail.com')
})

test('adapts an explicit NetEase selection while retaining an overridden host', async () => {
  const { user, email } = await openAddAccount()
  await user.click(screen.getByRole('button', { name: 'NetEase' }))
  await user.click(screen.getByText('Incoming server', { exact: true }))
  await user.click(screen.getByText('Outgoing mail (SMTP)', { exact: true }))
  await user.click(screen.getByRole('checkbox', { name: 'Enable sending' }))
  await user.type(email, 'fiction@126.com')
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('imap.126.com')
  const smtp = screen.getByLabelText('Outgoing mail server')
  expect(smtp).toHaveValue('smtp.126.com')
  await user.clear(smtp)
  await user.type(smtp, 'relay.example.test')
  await user.clear(email)
  await user.type(email, 'fiction@yeah.net')
  expect(screen.getByRole('button', { name: 'NetEase' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('imap.yeah.net')
  expect(smtp).toHaveValue('relay.example.test')
})

test('uses a provider icon for recognized account domains and a neutral avatar otherwise', async () => {
  const api = createMockApi()
  const account = {
    save_to_sent: null, name: 'work', email_address: 'fiction@pm.me', enabled: true, revision: 3,
    default_save_to_sent: true, effective_save_to_sent: true, save_to_sent_default_reason: 'app_default' as const,
    has_outgoing: false, incoming_binding: 'ACTIVE' as const, outgoing_binding: null,
  }
  vi.mocked(api.accounts).mockResolvedValue([account, { ...account, name: 'other', email_address: 'fiction@example.test' }])
  render(<AccountsPanel api={api} target={target} />)
  const known = await screen.findByRole('article', { name: 'fiction@pm.me' })
  const other = screen.getByRole('article', { name: 'fiction@example.test' })
  expect(known.querySelector('.account-avatar .provider-icon-proton')).toHaveAttribute('aria-hidden', 'true')
  expect(other.querySelector('.account-avatar .lucide-mail')).toBeInTheDocument()
})

test('opens Proton Bridge and Custom for manual details', async () => {
  const { user, email } = await openAddAccount()
  await user.click(screen.getByRole('button', { name: 'Proton Bridge' }))
  await user.type(email, 'fiction@company.example.test')
  expect(screen.getByLabelText('Password or app password')).toHaveAttribute('placeholder', 'Bridge password')
  expect(screen.getByRole('link', { name: 'Setup guide' })).toHaveAttribute('href', `${guideBase}proton-mail-bridge`)
  expect(screen.getByLabelText('Incoming mail server')).toBeVisible()
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('127.0.0.1')
  expect(screen.getByLabelText('Port')).toHaveValue(1143)
  expect(screen.getByLabelText('Security')).toHaveValue('starttls')
  expect(screen.getByLabelText('Verify the server certificate')).toBeChecked()
  expect(screen.getByLabelText('Login name')).toHaveValue('')
  const summary = screen.getByText('Incoming server', { exact: true })
  await user.click(summary)
  expect(summary.closest('details')).not.toHaveAttribute('open')
  await user.click(screen.getByRole('button', { name: 'Custom IMAP/SMTP' }))
  expect(summary.closest('details')).toHaveAttribute('open')
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('')
  expect(screen.getByLabelText('Login name')).toHaveValue('fiction@company.example.test')
})

test('updates each untouched suggestion without overwriting edited fields', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'alice@gmial.com')
  await user.click(screen.getByText('Account details'))
  await user.clear(screen.getByLabelText('Name shown on sent mail'))
  await user.type(screen.getByLabelText('Name shown on sent mail'), 'alice')
  expect(screen.getByLabelText('Login name')).toBeVisible()
  const port = screen.getByLabelText('Port')
  const transport = screen.getByLabelText('Security')
  await user.selectOptions(transport, 'starttls')
  expect(port).toHaveValue(143)

  await user.clear(screen.getByLabelText('Email address'))
  await user.type(screen.getByLabelText('Email address'), 'bob@gmail.com')

  expect(screen.getByLabelText('Account nickname')).toHaveValue('bob')
  expect(screen.getByLabelText('Name shown on sent mail')).toHaveValue('alice')
  expect(screen.getByLabelText('Incoming mail server')).toHaveValue('imap.gmail.com')
  expect(screen.getByLabelText('Login name')).toHaveValue('bob@gmail.com')
  expect(transport).toHaveValue('starttls')
  expect(port).toHaveValue(143)

  await user.clear(port)
  await user.type(port, '993')
  await user.selectOptions(transport, 'tls')
  expect(port).toHaveValue(993)
})

test('reveals closed connection sections when they contain an invalid field', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'alice@example.test')
  await user.type(screen.getByLabelText('Password or app password'), 'one-use-secret')
  const incomingSummary = screen.getByText('Incoming server', { exact: true })
  const incomingDetails = incomingSummary.closest('details')
  expect(incomingDetails).toHaveAttribute('open')
  await user.clear(screen.getByLabelText('Login name'))
  await user.click(incomingSummary)
  expect(incomingDetails).not.toHaveAttribute('open')

  await user.click(screen.getByRole('button', { name: 'Add account' }))

  expect(incomingDetails).toHaveAttribute('open')
  expect(document.querySelector('.account-editor details details')).toBeNull()
  expect(api.createAccount).not.toHaveBeenCalled()
})

test('clears creation passwords before the non-secret account refresh finishes', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  let finishRefresh: ((accounts: never[]) => void) | undefined
  const refresh = new Promise<never[]>((resolve) => { finishRefresh = resolve })
  vi.mocked(api.accounts).mockResolvedValueOnce([]).mockReturnValueOnce(refresh)
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'alice@example.test')
  const secret = screen.getByLabelText('Password or app password')
  await user.type(secret, 'clear-before-refresh')
  await user.click(screen.getByRole('button', { name: 'Add account' }))

  await waitFor(() => expect(api.createAccount).toHaveBeenCalledOnce())
  expect(secret).toHaveValue('')
  await act(async () => {
    finishRefresh?.([])
    await refresh
  })
})

test('opens and focuses the nickname item after a duplicate-name response', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  vi.mocked(api.createAccount).mockRejectedValue(new ApiError(
    400,
    'account_name_exists',
    'The management operation could not be completed.',
  ))
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'alice@example.test')
  const secret = screen.getByLabelText('Password or app password')
  await user.type(secret, 'one-use-secret')
  const advanced = screen.getByText('Account details').closest('details')
  expect(advanced).not.toHaveAttribute('open')

  await user.click(screen.getByRole('button', { name: 'Add account' }))

  expect(await screen.findByText(/nickname is already in use/i)).toBeVisible()
  expect(advanced).toHaveAttribute('open')
  expect(screen.getByLabelText('Account nickname')).toHaveFocus()
  expect(secret).toHaveValue('')
})

test('creates an account with addable and removable tag rows', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'alice@example.test')
  await user.type(screen.getByLabelText('Password or app password'), 'one-use-secret')
  await user.click(screen.getByText('Permissions & tags'))
  await user.click(screen.getByRole('button', { name: 'Add tag' }))
  await user.type(screen.getByLabelText('Tag 1 name'), 'todo')
  await user.type(screen.getByLabelText('Tag 1 IMAP keyword'), '$label4')
  await user.type(screen.getByLabelText('Tag 1 description'), 'Needs action')
  await user.click(screen.getByRole('checkbox', { name: 'Writable through MCP' }))
  await user.click(screen.getByRole('button', { name: 'Add tag' }))
  await user.type(screen.getByLabelText('Tag 2 name'), 'remove-me')
  await user.click(screen.getByRole('button', { name: 'Remove tag 2: remove-me' }))
  await user.click(screen.getByRole('button', { name: 'Add account' }))

  await waitFor(() => expect(api.createAccount).toHaveBeenCalledWith(expect.objectContaining({
    tags: [{ name: 'todo', keyword: '$label4', description: 'Needs action', writable: true }],
  }), { incoming: 'one-use-secret', outgoing: null }, 1, target))
})

test('edits existing account tags and includes them in the update payload', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  const account = {
    name: 'work', email_address: 'alice@example.test', enabled: true, revision: 3,
    default_save_to_sent: true, effective_save_to_sent: true, save_to_sent_default_reason: 'app_default' as const,
    has_outgoing: false, incoming_binding: 'ACTIVE' as const, outgoing_binding: null,
    full_name: 'Alice Example', save_to_sent: true, sent_folder_name: null,
    tags: [{ name: 'todo', keyword: '$label4', description: '', writable: false }],
    incoming: {
      host: 'imap.example.test', port: 993, user_name: 'alice@example.test',
      use_ssl: true, start_ssl: false, verify_ssl: true,
    },
    outgoing: null,
  }
  vi.mocked(api.accounts).mockResolvedValue([account])
  vi.mocked(api.account).mockResolvedValue(account)
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Edit' }))
  await user.click(screen.getByText('Permissions & tags', { exact: true }))
  await user.type(screen.getByLabelText('Tag 1 description'), 'Needs action')
  await user.click(screen.getByRole('checkbox', { name: 'Writable through MCP' }))
  await user.click(screen.getByRole('button', { name: 'Add tag' }))
  await user.type(screen.getByLabelText('Tag 2 name'), 'waiting')
  await user.type(screen.getByLabelText('Tag 2 IMAP keyword'), '$label5')
  await user.click(screen.getByRole('button', { name: 'Save changes' }))

  await waitFor(() => expect(api.updateAccount).toHaveBeenCalledWith('work', expect.objectContaining({
    expected_revision: 3,
    tags: [
      { name: 'todo', keyword: '$label4', description: 'Needs action', writable: true },
      { name: 'waiting', keyword: '$label5', description: '', writable: false },
    ],
  }), target))
})

test('editing an email address does not silently rename hidden account identity', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  const account = {
    name: 'work',
    email_address: 'alice@example.test',
    enabled: true,
    revision: 3,
    default_save_to_sent: true, effective_save_to_sent: true, save_to_sent_default_reason: 'app_default' as const,
    has_outgoing: false,
    incoming_binding: 'ACTIVE' as const,
    outgoing_binding: null,
    full_name: 'Alice Example',
    save_to_sent: true,
    sent_folder_name: null,
    tags: [],
    incoming: {
      host: 'imap.example.test', port: 993, user_name: 'alice@example.test',
      use_ssl: true, start_ssl: false, verify_ssl: true,
    },
    outgoing: null,
  }
  vi.mocked(api.accounts).mockResolvedValue([account])
  vi.mocked(api.account).mockResolvedValue(account)
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Edit' }))
  await user.clear(screen.getByLabelText('Email address'))
  await user.type(screen.getByLabelText('Email address'), 'bob@example.test')

  expect(screen.getByLabelText('Account nickname')).toHaveValue('work')
  expect(screen.getByLabelText('Name shown on sent mail')).toHaveValue('Alice Example')
  expect(screen.getByLabelText('Login name')).toHaveValue('bob@example.test')
  await user.click(screen.getByText('Outgoing mail (SMTP)'))
  expect(screen.getByRole('checkbox', { name: 'Enable sending' })).toBeDisabled()
  expect(screen.getByText('Pause the account to add outgoing mail.')).toBeVisible()
})

test('hides stale account actions when a post-write refresh fails', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  const account = {
    name: 'work', email_address: 'alice@example.test', enabled: true, revision: 3,
    default_save_to_sent: true, effective_save_to_sent: true, save_to_sent_default_reason: 'app_default' as const,
    has_outgoing: false, incoming_binding: 'ACTIVE' as const, outgoing_binding: null,
    full_name: 'Alice Example', save_to_sent: true, sent_folder_name: null, tags: [],
    incoming: {
      host: 'imap.example.test', port: 993, user_name: 'alice@example.test',
      use_ssl: true, start_ssl: false, verify_ssl: true,
    },
    outgoing: null,
  }
  vi.mocked(api.accounts)
    .mockResolvedValueOnce([account])
    .mockRejectedValueOnce(new Error('Account refresh failed.'))
  vi.mocked(api.account).mockResolvedValue(account)
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Edit' }))
  await user.click(screen.getByText('Account details', { exact: true }))
  await user.clear(screen.getByLabelText('Name shown on sent mail'))
  await user.type(screen.getByLabelText('Name shown on sent mail'), 'Updated')
  await user.click(screen.getByRole('button', { name: 'Save changes' }))

  expect(await screen.findByText(/change was saved, but the latest account state could not be refreshed/i)).toBeVisible()
  expect(screen.getByText('Something went wrong. Try again.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Refresh accounts' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Password' })).not.toBeInTheDocument()
})

test('keeps bounded credential cleanup reachable when no active account exposes the leftover binding', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  const baseStatus = await api.status()
  const cleanupStatus = {
    ...baseStatus,
    report: { ...baseStatus.report!, cleanup_required_bindings: 1 },
  }
  const cleanStatus = {
    ...baseStatus,
    report: { ...baseStatus.report!, cleanup_required_bindings: 0, catalog_revision: 2 },
  }
  vi.mocked(api.status)
    .mockResolvedValueOnce(cleanupStatus)
    .mockResolvedValueOnce(cleanupStatus)
    .mockResolvedValueOnce(cleanupStatus)
    .mockResolvedValue(cleanStatus)
  vi.mocked(api.cleanupCredentials).mockResolvedValue({ examined: 1, cleaned: 1, remaining: 0 })

  render(<AccountsPanel api={api} target={target} />)

  const cleanup = await screen.findByRole('button', { name: 'Clean up' })
  expect(screen.getByText(/1 unused password copy/i)).toBeVisible()
  await user.click(cleanup)

  await waitFor(() => expect(api.cleanupCredentials).toHaveBeenCalledWith(100, 1, target))
  expect(await screen.findByText('Unused passwords removed.')).toBeVisible()
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Clean up' })).not.toBeInTheDocument())
})

test('reports typed password cleanup without exposing backend state jargon', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  vi.mocked(api.createAccount).mockResolvedValue({
    incoming: { state: 'active_cleanup_required', revision: 2, cleanup_required: 1 },
    outgoing: null,
  })
  render(<AccountsPanel api={api} target={target} />)

  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'alice@example.test')
  await user.type(screen.getByLabelText('Password or app password'), 'one-use-secret')
  await user.click(screen.getByRole('button', { name: 'Add account' }))

  expect(await screen.findByText('Account added. Use Clean up to remove unused password copies.')).toBeInTheDocument()
  expect(screen.queryByText(/active_cleanup_required/i)).not.toBeInTheDocument()
})

test('new accounts inherit read/write and draft overrides replace global grants', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<AccountsPanel api={api} target={target} />)
  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.click(screen.getByText('Permissions & tags', { exact: true }))
  expect(screen.getByText(/Inherits defaults · Read \+ draft, organize, delete, send, append/)).toBeVisible()
  expect(screen.queryByLabelText('Permission preset')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Customize' }))
  await user.selectOptions(screen.getByLabelText('Permission preset'), 'draft-assistant')
  expect(screen.getByText('Account override · Read + draft')).toBeVisible()
  expect(screen.getByRole('checkbox', { name: /Draft —/ })).toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Allow protocol commands' })).not.toBeChecked()
  await user.click(screen.getByRole('checkbox', { name: 'Allow protocol commands' }))
  await user.type(screen.getByLabelText('Drafts mailbox (optional)'), 'Drafts/Assistant')
  await user.type(screen.getByLabelText('Email address'), 'draft@example.test')
  await user.type(screen.getByLabelText('Password or app password'), 'synthetic-secret')
  await user.click(screen.getByRole('button', { name: 'Add account' }))
  await waitFor(() => expect(api.createAccount).toHaveBeenCalledWith(expect.objectContaining({
    allowed_mutations: ['draft'], drafts_mailbox: 'Drafts/Assistant', allow_protocol_commands: true,
  }), expect.anything(), expect.any(Number), target))
})

test('editing preserves explicit read-only grants despite global read/write, and switching to inherit sends null', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  const account = {
    name: 'readonly', email_address: 'read@example.test', enabled: true, revision: 3,
    default_save_to_sent: true, effective_save_to_sent: true, save_to_sent_default_reason: 'app_default' as const,
    has_outgoing: false, incoming_binding: 'ACTIVE' as const, outgoing_binding: null,
    full_name: 'Read Example', save_to_sent: true, sent_folder_name: null,
    allowed_mutations: [], drafts_mailbox: null, tags: [], allow_protocol_commands: true,
    incoming: { host: 'imap.example.test', port: 993, user_name: 'read@example.test', use_ssl: true, start_ssl: false, verify_ssl: true },
    outgoing: null,
  }
  vi.mocked(api.accounts).mockResolvedValue([account])
  vi.mocked(api.account).mockResolvedValue(account)
  render(<AccountsPanel api={api} target={target} />)
  await user.click(await screen.findByRole('button', { name: 'Edit' }))
  expect(screen.getByText('Permissions & tags', { exact: true }).closest('details')).not.toHaveAttribute('open')
  await user.click(screen.getByText('Permissions & tags', { exact: true }))
  expect(screen.getByRole('checkbox', { name: 'Allow protocol commands' })).toBeChecked()
  await user.click(screen.getByRole('checkbox', { name: 'Allow protocol commands' }))
  expect(screen.getByLabelText('Permission preset')).toHaveValue('readonly')
  expect(screen.getByRole('button', { name: 'Use defaults' })).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Save changes' }))
  await waitFor(() => expect(api.updateAccount).toHaveBeenCalledWith('readonly', expect.objectContaining({ allowed_mutations: [], allow_protocol_commands: false }), target))
  await user.click(await screen.findByRole('button', { name: 'Edit' }))
  await user.click(screen.getByText('Permissions & tags', { exact: true }))
  await user.click(screen.getByRole('button', { name: 'Use defaults' }))
  await user.click(screen.getByRole('button', { name: 'Save changes' }))
  await waitFor(() => expect(api.updateAccount).toHaveBeenLastCalledWith('readonly', expect.objectContaining({ allowed_mutations: null }), target))
})


test('removes sender identities and inherits the name when left blank', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<AccountsPanel api={api} target={target} />)
  await user.click(await screen.findByRole('button', { name: 'Add account' }))
  await user.type(screen.getByLabelText('Email address'), 'owner@example.test')
  await user.type(screen.getByLabelText('Password or app password'), 'synthetic-secret')
  await user.click(screen.getByText('Account details', { exact: true }))
  const editor = within(screen.getByRole('region', { name: 'Sender addresses' }))
  await user.click(editor.getByText('Add sender address'))
  await user.click(editor.getByText('Add sender address'))
  await user.type(editor.getAllByLabelText('Address or pattern')[1]!, '*@example.test')
  await user.click(editor.getByRole('button', { name: 'Remove sender address 1' }))
  await user.click(screen.getByRole('button', { name: 'Add account' }))
  await waitFor(() => expect(api.createAccount).toHaveBeenCalledWith(expect.objectContaining({
    allowed_from_addresses: [{ address: '*@example.test', full_name: null }],
  }), { incoming: 'synthetic-secret', outgoing: null }, 1, target))
})
