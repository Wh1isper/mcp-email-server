import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { ApiError } from '../api'
import { LocaleContext } from '../i18n/messages'
import { createMockApi } from '../test/fakes'
import { CredentialsPanel } from './CredentialsPanel'

const target = { expected_bootstrap_revision: 1, expected_catalog: '/private/managed.sqlite3' }

const account = {
  name: 'work',
  email_address: 'user@example.test',
  enabled: true,
  revision: 4,
  save_to_sent: null, default_save_to_sent: true, effective_save_to_sent: true, save_to_sent_default_reason: 'app_default' as const,
  has_outgoing: true,
  incoming_binding: 'ACTIVE' as const,
  outgoing_binding: 'ACTIVE' as const,
}

test('localizes the password guide while keeping its fixed secure destination', () => {
  const panel = <CredentialsPanel api={createMockApi()} target={target}
    account={{ ...account, email_address: 'synthetic_ui_fixture@gmail.com' }} onChanged={vi.fn()} onReload={async () => {}} />
  const { rerender } = render(<LocaleContext.Provider value="en">{panel}</LocaleContext.Provider>)
  expect(screen.getByRole('link', { name: 'Get Gmail password' }))
    .toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#gmail')

  rerender(<LocaleContext.Provider value="zh-Hans">{panel}</LocaleContext.Provider>)
  const link = screen.getByRole('link', { name: '获取 Gmail 密码' })
  expect(link).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/zh/providers/#gmail')
  expect(link).toHaveAttribute('target', '_blank')
  expect(link).toHaveAttribute('rel', 'noopener noreferrer')
})

test('clears a password after a failed submission and never writes browser storage', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  vi.mocked(api.setCredential).mockRejectedValue(new ApiError(400, 'credential_store_unavailable', 'Bounded backend message'))
  const localSpy = vi.spyOn(Storage.prototype, 'setItem')
  render(<CredentialsPanel api={api} target={target} account={account} onReload={async () => {}} onChanged={vi.fn()} />)

  const secret = screen.getByLabelText('New password or app password')
  await user.type(secret, 'sentinel-super-secret')
  await user.click(screen.getByRole('button', { name: 'Save password' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Local password storage is unavailable.')
  expect(secret).toHaveValue('')
  expect(api.setCredential).toHaveBeenCalledWith('work', 'incoming', 'sentinel-super-secret', 4, target)
  expect(localSpy).not.toHaveBeenCalled()
})

test('clears a saved password before the non-secret refresh finishes', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  let finishRefresh: (() => void) | undefined
  const refresh = new Promise<void>((resolve) => { finishRefresh = resolve })
  const onChanged = vi.fn(() => refresh)
  render(<CredentialsPanel api={api} target={target} account={account} onReload={async () => {}} onChanged={onChanged} />)

  const secret = screen.getByLabelText('New password or app password')
  await user.type(secret, 'clear-before-refresh')
  await user.click(screen.getByRole('button', { name: 'Save password' }))

  await waitFor(() => expect(api.setCredential).toHaveBeenCalledOnce())
  expect(secret).toHaveValue('')
  expect(onChanged).toHaveBeenCalledOnce()
  await act(async () => {
    finishRefresh?.()
    await refresh
  })
})

test('reports cleanup required after a successful password save', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  vi.mocked(api.setCredential).mockResolvedValue({
    state: 'active_cleanup_required',
    revision: 4,
    cleanup_required: 1,
  })
  render(<CredentialsPanel api={api} target={target} account={account} onReload={async () => {}} onChanged={vi.fn()} />)

  await user.type(screen.getByLabelText('New password or app password'), 'temporary-value')
  await user.click(screen.getByRole('button', { name: 'Save password' }))

  expect(await screen.findByText(/old password copy still needs cleanup/i)).toBeVisible()
  expect(screen.queryByRole('button', { name: /resume|roll back/i })).not.toBeInTheDocument()
})

test('clears password input when mail service changes', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<CredentialsPanel api={api} target={target} account={account} onReload={async () => {}} onChanged={vi.fn()} />)

  const secret = screen.getByLabelText('New password or app password')
  await user.type(secret, 'temporary-value')
  await user.click(screen.getByRole('radio', { name: 'Outgoing (SMTP)' }))

  expect(secret).toHaveValue('')
})

test('explains that an account must be paused before password removal', async () => {
  const user = userEvent.setup()
  const api = createMockApi()
  render(<CredentialsPanel api={api} target={target} account={account} onReload={async () => {}} onChanged={vi.fn()} />)

  await user.click(screen.getByText('Remove password'))

  expect(screen.getByText('Pause the account to remove its password.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Remove saved password' })).toBeDisabled()
})

test('links to the recognized provider guide without requesting it', () => {
  const api = createMockApi()
  const fetch = vi.spyOn(globalThis, 'fetch')
  const { rerender } = render(<CredentialsPanel api={api} target={target} account={{ ...account, email_address: 'fiction+alias@googlemail.com' }} onReload={async () => {}} onChanged={vi.fn()} />)

  const guide = screen.getByRole('link', { name: 'Get Gmail password' })
  expect(guide).toHaveAttribute('href', 'https://mcp-email-server.wh1isper.top/providers/#gmail')
  expect(guide).toHaveAttribute('target', '_blank')
  expect(guide).toHaveAttribute('rel', 'noopener noreferrer')
  expect(guide).not.toHaveAttribute('ping')
  expect(fetch).not.toHaveBeenCalled()
  fetch.mockRestore()

  rerender(<CredentialsPanel api={api} target={target} account={account} onReload={async () => {}} onChanged={vi.fn()} />)
  expect(screen.queryByRole('link')).not.toBeInTheDocument()
})

test('keeps provider connectivity diagnostics out of the password workflow', () => {
  const api = createMockApi()
  render(<CredentialsPanel api={api} target={target} account={account} onReload={async () => {}} onChanged={vi.fn()} />)

  expect(screen.getByRole('button', { name: 'Save password' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /test connection/i })).not.toBeInTheDocument()
})
