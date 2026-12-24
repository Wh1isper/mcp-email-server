import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { ApiError, RevisionConflictError } from './api'
import { App } from './App'
import { LANGUAGE_STORAGE_KEY } from './i18n/language'
import { locales } from './i18n/messages'
import { createMockApi } from './test/fakes'

afterEach(() => { localStorage.removeItem(LANGUAGE_STORAGE_KEY) })

test('exchanges bootstrap and presents account-first navigation', async () => {
  const api = createMockApi()
  render(<App api={api} bootstrapToken="one-time" />)

  expect(await screen.findByRole('heading', { name: 'Accounts' })).toBeInTheDocument()
  expect(api.exchangeBootstrap).toHaveBeenCalledWith('one-time')
  expect(api.session).not.toHaveBeenCalled()
  const navigation = screen.getByRole('navigation', { name: 'Settings sections' })
  expect(within(navigation).getAllByRole('button').map((button) => button.textContent)).toEqual([
    'Accounts', 'Settings',
  ])
  expect(screen.queryByRole('button', { name: 'Credentials' })).not.toBeInTheDocument()
})

test('reload resumes a cookie session and opens progressively disclosed settings', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<App api={api} bootstrapToken={null} />)

  await screen.findByRole('heading', { name: 'Accounts' })
  expect(api.session).toHaveBeenCalledOnce()
  await user.click(screen.getByRole('button', { name: 'Settings' }))

  expect(await screen.findByRole('heading', { name: 'Settings' })).toBeInTheDocument()
  expect(screen.getByText('Import legacy settings')).toBeInTheDocument()
  expect(screen.getByText('Access & safety')).toBeInTheDocument()
  expect(screen.getByText('Diagnostics & setup')).toBeInTheDocument()
  expect(api.previewImport).not.toHaveBeenCalled()
  expect(api.policy).toHaveBeenCalledOnce() // Permissions & tags load global defaults; the settings editor stays closed.
})

test('logout invalidates the UI session and removes settings controls', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<App api={api} bootstrapToken={null} />)

  await user.click(await screen.findByRole('button', { name: 'Sign out' }))

  await waitFor(() => expect(api.logout).toHaveBeenCalledOnce())
  expect(await screen.findByRole('heading', { name: 'Signed out' })).toBeInTheDocument()
  expect(screen.queryByRole('navigation', { name: 'Settings sections' })).not.toBeInTheDocument()
})

test('retranslates recovery guidance without retrying an expired bootstrap', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  vi.mocked(api.exchangeBootstrap).mockRejectedValue(new ApiError(401, 'bootstrap_rejected', 'The launch link is invalid or expired.'))
  render(<App api={api} bootstrapToken="stale" />)

  expect(await screen.findByRole('heading', { name: 'Open a new settings link' })).toBeInTheDocument()
  expect(document.documentElement.lang).toBe('en')
  const picker = screen.getByRole('combobox', { name: 'Language' })
  expect(within(picker).getAllByRole('option')).toHaveLength(10)
  for (const [tag, { label, messages }] of Object.entries(locales)) {
    expect(within(picker).getByRole('option', { name: label })).toHaveAttribute('lang', tag)
    await user.selectOptions(picker, tag)
    expect(document.documentElement.lang).toBe(tag)
    expect(document.title).toBe(messages.appTitle)
    expect(screen.getByRole('alert')).toHaveTextContent(messages.bootstrapRejectedError)
    expect(screen.getByRole('combobox', { name: messages.language })).toBe(picker)
  }
  await user.selectOptions(picker, 'zh-Hans')
  expect(screen.getByRole('heading', { name: '请打开新的设置链接' })).toBeInTheDocument()
  expect(screen.getByRole('alert')).toHaveTextContent('请运行 mcp-email-server ui 打开新的设置链接。')
  expect(screen.queryByRole('navigation')).not.toBeInTheDocument()
  expect(document.documentElement.lang).toBe('zh-Hans')
  expect(document.title).toBe('本地邮件管理')
  expect(api.exchangeBootstrap).toHaveBeenCalledOnce()
  expect(api.session).not.toHaveBeenCalled()
})

test('keeps settings available after an unsuccessful sign-out', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  vi.mocked(api.logout).mockRejectedValueOnce(new Error('Network failure'))
  render(<App api={api} bootstrapToken={null} />)

  await user.click(await screen.findByRole('button', { name: 'Sign out' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not sign out')
  expect(screen.getByRole('heading', { name: 'Accounts' })).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Sign out' }))
  expect(await screen.findByRole('heading', { name: 'Signed out' })).toBeVisible()
})

test('shows setup details only in an opened diagnostic section when healthy', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<App api={api} bootstrapToken={null} />)

  expect(await screen.findByRole('heading', { name: 'Accounts' })).toBeVisible()
  expect(screen.queryByText('Setup details')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Settings' }))
  expect(screen.queryByText('Setup details')).not.toBeInTheDocument()
  await user.click(screen.getByText('Diagnostics & setup'))
  expect(await screen.findByText('Setup details')).toBeVisible()
  expect(api.doctor).not.toHaveBeenCalled()
})

test('reloads the selected workspace after a stale policy save without replaying it', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  const status = await api.status()
  const policy = await api.policy()
  vi.mocked(api.updatePolicy)
    .mockRejectedValueOnce(new RevisionConflictError({ category: 'conflict', message: 'Selection changed.', current: { bootstrap_revision: 2 } }))
    .mockResolvedValueOnce(policy)
  render(<App api={api} bootstrapToken={null} />)

  await screen.findByRole('heading', { name: 'Accounts' })
  await user.click(screen.getByRole('button', { name: 'Settings' }))
  await user.click(screen.getByText('Access & safety', { exact: true }))
  const save = await screen.findByRole('button', { name: 'Save safety settings' })
  vi.mocked(api.status).mockResolvedValue({ ...status, bootstrap_revision: 2 })
  await user.click(save)
  await user.click(await screen.findByRole('button', { name: 'Reload settings' }))

  await waitFor(() => expect(screen.queryByRole('heading', { name: 'Settings changed elsewhere' })).not.toBeInTheDocument())
  expect(api.updatePolicy).toHaveBeenCalledOnce()
  expect(screen.queryByRole('button', { name: 'Save safety settings' })).not.toBeInTheDocument()
  await user.click(screen.getByText('Access & safety', { exact: true }))
  await user.click(await screen.findByRole('button', { name: 'Save safety settings' }))
  expect(api.updatePolicy).toHaveBeenLastCalledWith(policy, { expected_bootstrap_revision: 2, expected_catalog: status.selected_catalog })
})
