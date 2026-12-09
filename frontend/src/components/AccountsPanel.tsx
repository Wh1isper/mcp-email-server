import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, Plus, RefreshCw, Wrench } from 'lucide-react'

import type { ManagementApi } from '../api'
import type { AccountDetails, AccountSummary, CatalogTarget, ManagementStatus, MutationClass } from '../types'
import { AccountEditor } from './AccountEditor'
import { AccountList } from './AccountList'
import { ConflictNotice, errorMessage, isConflict, StatusMessage } from './Feedback'
import { CredentialsPanel } from './CredentialsPanel'
import { ALL_MUTATIONS } from './MutationGrants'

const matchesTarget = (status: ManagementStatus, target: CatalogTarget): boolean =>
  status.selected_catalog === target.expected_catalog
  && status.bootstrap_revision === target.expected_bootstrap_revision
  && status.report !== null

export function AccountsPanel({ api, target, onChanged }: { api: ManagementApi; target: CatalogTarget; onChanged?: () => void }) {
  const [globalGrants, setGlobalGrants] = useState<MutationClass[]>(ALL_MUTATIONS)
  const [accounts, setAccounts] = useState<AccountSummary[]>([])
  const [catalogRevision, setCatalogRevision] = useState(0)
  const [loaded, setLoaded] = useState(false)
  const [cleanupRequired, setCleanupRequired] = useState(0)
  const [cleanupBusy, setCleanupBusy] = useState(false)
  const [editor, setEditor] = useState<'new' | AccountDetails | null>(null)
  const [accessName, setAccessName] = useState('')
  const [busyName, setBusyName] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [removeName, setRemoveName] = useState('')
  const [notice, setNotice] = useState('')
  const [refreshFailed, setRefreshFailed] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const load = useCallback(async () => {
    try {
      const statusBefore = await api.status()
      if (!matchesTarget(statusBefore, target)) throw new Error('The selected account storage changed. Refresh status before continuing.')
      const accountResult = await api.accounts()
      const policy = await api.policy()
      const statusAfter = await api.status()
      if (!matchesTarget(statusAfter, target)) throw new Error('The selected account storage changed while accounts were loading.')
      setAccounts(accountResult)
      setGlobalGrants(policy.allowed_mutations)
      setCatalogRevision(statusAfter.report?.catalog_revision ?? 0)
      setCleanupRequired(statusAfter.report?.cleanup_required_bindings ?? 0)
      setRefreshFailed(false)
      setLoaded(true)
      setError(null)
      return true
    } catch (caught) {
      setRefreshFailed(true)
      setError(caught)
      return false
    }
  }, [api, target])

  useEffect(() => { void load() }, [load])

  const reloadAll = async (): Promise<boolean> => {
    const refreshed = await load()
    onChanged?.()
    if (!refreshed) setNotice('The change was saved, but the latest account state could not be refreshed. Refresh accounts before making another change.')
    return refreshed
  }

  const cleanupCredentials = async () => {
    setCleanupBusy(true)
    setError(null)
    try {
      const status = await api.status()
      if (!matchesTarget(status, target) || !status.report) {
        throw new Error('The selected account storage changed. Refresh accounts before cleanup.')
      }
      const report = await api.cleanupCredentials(100, status.report.catalog_revision, target)
      setNotice(report.remaining ? `${report.remaining} unused password copies remain.` : 'Unused passwords removed.')
      await reloadAll()
    } catch (caught) {
      setError(caught)
    } finally {
      setCleanupBusy(false)
    }
  }

  const selectEdit = async (name: string) => {
    setBusyName(name)
    setError(null)
    try { setEditor(await api.account(name)) } catch (caught) { setError(caught) } finally { setBusyName('') }
  }

  const toggleEnabled = async (account: AccountSummary, enabled: boolean) => {
    setBusyName(account.name)
    setError(null)
    try {
      await api.setAccountEnabled(account.name, enabled, account.revision, target)
      setNotice(`${account.email_address} ${enabled ? 'enabled' : 'paused'}.`)
      await reloadAll()
    } catch (caught) { setError(caught) } finally { setBusyName('') }
  }

  const remove = async (account: AccountSummary) => {
    setBusyName(account.name)
    setError(null)
    try {
      const result = await api.removeAccount(account.name, account.revision, confirmation, target)
      setNotice(result.cleanup_required
        ? `${account.email_address} was removed; old password data still requires cleanup.`
        : `${account.email_address} was removed.`)
      setRemoveName('')
      setConfirmation('')
      await reloadAll()
    } catch (caught) { setError(caught) } finally { setBusyName('') }
  }

  const reloadSettings = async () => {
    await load()
    setEditor(null)
    setAccessName('')
    setRemoveName('')
    setConfirmation('')
    setNotice('')
    onChanged?.()
  }

  if (refreshFailed) return (
    <section aria-labelledby="accounts-heading">
      <h1 id="accounts-heading">Accounts</h1>
      <StatusMessage message={notice} />
      <StatusMessage message={errorMessage(error)} error />
      <button type="button" className="secondary with-icon" onClick={() => void reloadSettings()}><RefreshCw size={16} aria-hidden="true" />Refresh accounts</button>
    </section>
  )

  const accessAccount = accounts.find((account) => account.name === accessName)
  if (accessAccount) return (
    <section aria-label="Account password">
      <button type="button" className="text-button with-icon" onClick={() => setAccessName('')}><ArrowLeft size={17} aria-hidden="true" />Accounts</button>
      <CredentialsPanel key={accessAccount.name} api={api} target={target} account={accessAccount} onChanged={async () => { await reloadAll() }} onReload={reloadSettings} />
    </section>
  )

  if (!loaded) return <p role="status">Loading accounts…</p>
  if (editor) return <AccountEditor api={api} current={editor === 'new' ? null : editor} catalogRevision={catalogRevision} globalGrants={globalGrants} target={target} onCancel={() => setEditor(null)} onReload={reloadSettings} onSaved={async (message) => { const refreshed = await reloadAll(); setEditor(null); if (refreshed) setNotice(message) }} />

  const removing = accounts.find((account) => account.name === removeName)
  return (
    <section aria-labelledby="accounts-heading">
      <div className="page-heading"><h1 id="accounts-heading">Accounts</h1>{accounts.length ? <button type="button" className="with-icon" disabled={isConflict(error)} onClick={() => setEditor('new')}><Plus size={17} aria-hidden="true" />Add account</button> : null}</div>
      <StatusMessage message={notice} />
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error)} error /> : null}
      <ConflictNotice error={error} onReload={reloadSettings} />
      {cleanupRequired > 0 ? (
        <div className="cleanup-bar"><div className="with-icon"><Wrench size={17} aria-hidden="true" /><span>{cleanupRequired} unused password {cleanupRequired === 1 ? 'copy' : 'copies'}</span></div><button type="button" className="secondary" disabled={cleanupBusy || isConflict(error)} onClick={() => void cleanupCredentials()}>{cleanupBusy ? 'Cleaning up…' : 'Clean up'}</button></div>
      ) : null}
      {removing ? (
        <form className="confirmation" aria-label={`Remove ${removing.email_address}`} onSubmit={(event) => { event.preventDefault(); if (!busyName && !isConflict(error) && confirmation === removing.name) void remove(removing) }}>
          <h2>Remove {removing.email_address}?</h2>
          <label htmlFor="confirm-remove">Type <strong>{removing.name}</strong> to confirm</label>
          <input id="confirm-remove" aria-label="Account nickname" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} autoComplete="off" autoCapitalize="none" spellCheck={false} autoFocus />
          <div className="button-row"><button className="danger" disabled={confirmation !== removing.name || Boolean(busyName) || isConflict(error)}>Remove account</button><button type="button" className="secondary" disabled={Boolean(busyName)} onClick={() => setRemoveName('')}>Cancel</button></div>
        </form>
      ) : null}
      <AccountList accounts={accounts} busy={Boolean(busyName) || isConflict(error)} onAdd={() => setEditor('new')} onEdit={(name) => void selectEdit(name)} onPassword={setAccessName} onToggle={(account) => void toggleEnabled(account, !account.enabled)} onRemove={(account) => { setRemoveName(account.name); setConfirmation('') }} />
    </section>
  )
}
