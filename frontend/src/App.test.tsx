import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { RevisionConflictError } from './api'
import { App } from './App'
import { createMockApi } from './test/fakes'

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

test('shows bounded recovery guidance when bootstrap is stale', async () => {
  const api = createMockApi()
  vi.mocked(api.exchangeBootstrap).mockRejectedValue(new Error('The launch link is invalid or expired.'))
  render(<App api={api} bootstrapToken="stale" />)

  expect(await screen.findByRole('heading', { name: 'Open a new settings link' })).toBeInTheDocument()
  expect(screen.queryByRole('navigation', { name: 'Settings sections' })).not.toBeInTheDocument()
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
