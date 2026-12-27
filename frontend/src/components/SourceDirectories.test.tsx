import { useState } from 'react'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import type { ManagementApi, DirectorySelection } from '../api'
import { SourceDirectories } from './SourceDirectories'

function Editor({ choose, initial = [] }: { choose?: ManagementApi['chooseAttachmentDirectory']; initial?: string[] }) {
  const [values, setValues] = useState(initial)
  const [restricted, setRestricted] = useState(true)
  return <>
    <button onClick={() => setRestricted(!restricted)}>Toggle mode</button>
    <details open>
      <summary>Permissions</summary>
      {restricted ? <SourceDirectories id="test-sources" value={values} onChange={setValues} choose={choose}
        allowedDirectories={['/srv/outbox', '/srv/invoices']} /> : null}
    </details>
  </>
}

test('can add a directory after the sixteenth row', async () => {
  const user = userEvent.setup()
  render(<Editor initial={Array.from({ length: 16 }, (_, index) => `/srv/source-${index}`)} />)
  await user.click(screen.getByRole('button', { name: 'Add directory' }))
  const row = screen.getByRole('textbox', { name: 'Source directory 17' })
  expect(row).toHaveFocus()
  await user.type(row, '/srv/late-source')
  expect(row).toHaveValue('/srv/late-source')
  expect(screen.getAllByRole('textbox')).toHaveLength(17)
})

test('a picker selection fills the blank row, avoids duplicate entries and does not change a cancelled choice', async () => {
  const user = userEvent.setup()
  const selected = { status: 'selected', path: '/srv/outbox' } as const
  const choose = vi.fn<ManagementApi['chooseAttachmentDirectory']>()
    .mockResolvedValueOnce({ status: 'cancelled', path: null })
    .mockResolvedValue(selected)
  render(<Editor choose={choose} />)
  const button = screen.getByRole('button', { name: 'Choose directory…' })
  const row = screen.getByRole('textbox', { name: 'Source directory 1' })
  await user.click(button)
  expect(row).toHaveValue('')
  await user.click(button)
  expect(row).toHaveValue(selected.path)
  await user.click(button)
  expect(screen.getAllByRole('textbox')).toHaveLength(1)
  expect(screen.queryByRole('option', { name: selected.path })).not.toBeInTheDocument()
  const suggestions = screen.getByRole('combobox', { name: 'Use a global directory…' })
  await user.selectOptions(suggestions, '/srv/invoices')
  expect(screen.getByRole('textbox', { name: 'Source directory 2' })).toHaveValue('/srv/invoices')
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
})

test('a failed chooser opens manual entry without losing typed paths', async () => {
  const user = userEvent.setup()
  const choose = vi.fn<ManagementApi['chooseAttachmentDirectory']>().mockResolvedValue({ status: 'unavailable', path: null })
  render(<Editor choose={choose} />)
  await user.click(screen.getByRole('button', { name: 'Enter path manually' }))
  expect(screen.getByRole('textbox', { name: 'Source directory 1' })).toHaveFocus()
  await user.type(screen.getByRole('textbox', { name: 'Source directory 1' }), '/srv/local reports')
  await user.click(screen.getByRole('button', { name: 'Choose directory…' }))
  expect(screen.getByRole('status')).toHaveTextContent('Enter an absolute path')
  expect(screen.getByRole('textbox', { name: 'Source directory 1' })).toHaveValue('/srv/local reports')
  expect(screen.getByRole('textbox', { name: 'Source directory 2' })).toHaveFocus()
  expect(screen.getByRole('button', { name: 'Add directory' })).toBeVisible()
})

test.each(['mode', 'disclosure'] as const)('ignores a late chooser answer after closing the %s', async (close) => {
  const user = userEvent.setup()
  let resolve!: (selection: DirectorySelection) => void
  const choose = vi.fn<ManagementApi['chooseAttachmentDirectory']>().mockImplementation(() => new Promise((done) => { resolve = done }))
  render(<Editor choose={choose} />)
  await user.click(screen.getByRole('button', { name: 'Choose directory…' }))
  expect(screen.getByRole('status')).toHaveTextContent('on the computer running these settings')
  const toggle = close === 'mode' ? screen.getByRole('button', { name: 'Toggle mode' }) : screen.getByText('Permissions')
  await user.click(toggle)
  expect(choose.mock.calls[0]?.[0].aborted).toBe(true)
  await user.click(toggle)
  await act(() => { resolve({ status: 'selected', path: '/srv/ignored' }); return Promise.resolve() })
  expect(screen.getByRole('textbox', { name: 'Source directory 1' })).toHaveValue('')
  expect(screen.getByRole('button', { name: 'Choose directory…' })).toBeEnabled()
})
