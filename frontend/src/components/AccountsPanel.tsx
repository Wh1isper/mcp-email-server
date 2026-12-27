import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, Plus, RefreshCw, Wrench } from 'lucide-react'

import { noticeText, useMessages, type Notice } from '../i18n/messages'

import type { ManagementApi } from '../api'
import type { LocalAttachmentAccess, AccountDetails, AccountSummary, CatalogTarget, ManagementStatus, MutationClass } from '../types'
import { AccountEditor } from './AccountEditor'
import { AccountList } from './AccountList'
import { ConflictNotice, errorMessage, isConflict, StatusMessage, UiError } from './Feedback'
import { CredentialsPanel } from './CredentialsPanel'
import { ALL_MUTATIONS } from './MutationGrants'

const matchesTarget = (status: ManagementStatus, target: CatalogTarget): boolean =>
  status.selected_catalog === target.expected_catalog
  && status.bootstrap_revision === target.expected_bootstrap_revision
  && status.report !== null

export function AccountsPanel({ api, target, canChooseDirectory, onChanged }: { api: ManagementApi; target: CatalogTarget; canChooseDirectory?: boolean; onChanged?: () => void }) {
  const m = useMessages()
  const [globalAttachmentAccess, setGlobalAttachmentAccess] = useState<LocalAttachmentAccess>('disabled')
  const [globalAttachmentDirectories, setGlobalAttachmentDirectories] = useState<string[]>([])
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
  const [notice, setNotice] = useState<Notice | null>(null)
  const [refreshFailed, setRefreshFailed] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const load = useCallback(async () => {
    try {
      const statusBefore = await api.status()
      if (!matchesTarget(statusBefore, target)) throw new UiError('accountStorageChangedBeforeLoad')
      const accountResult = await api.accounts()
      const policy = await api.policy()
      const statusAfter = await api.status()
      if (!matchesTarget(statusAfter, target)) throw new UiError('accountStorageChangedDuringLoad')
      setAccounts(accountResult)
      setGlobalGrants(policy.allowed_mutations)
      setGlobalAttachmentAccess(policy.local_attachment_access)
      setGlobalAttachmentDirectories(policy.local_attachment_access === 'restricted' ? policy.attachment_source_directories : [])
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
    if (!refreshed) setNotice('refreshAfterSaveFailed')
    return refreshed
  }

  const cleanupCredentials = async () => {
    setCleanupBusy(true)
    setError(null)
    try {
      const status = await api.status()
      if (!matchesTarget(status, target) || !status.report) {
        throw new UiError('accountStorageChangedBeforeCleanup')
      }
      const report = await api.cleanupCredentials(100, status.report.catalog_revision, target)
      setNotice(report.remaining ? { render: (copy) => copy.unusedPasswordsRemain(report.remaining) } : 'unusedPasswordsRemoved')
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
      setNotice({ render: (copy) => enabled ? copy.accountEnabled(account.email_address) : copy.accountPaused(account.email_address) })
      await reloadAll()
    } catch (caught) { setError(caught) } finally { setBusyName('') }
  }

  const remove = async (account: AccountSummary) => {
    setBusyName(account.name)
    setError(null)
    try {
      const result = await api.removeAccount(account.name, account.revision, confirmation, target)
      setNotice({ render: (copy) => result.cleanup_required
        ? copy.accountRemovedWithCleanup(account.email_address)
        : copy.accountRemoved(account.email_address) })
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
    setNotice(null)
    onChanged?.()
  }

  if (refreshFailed) return (
    <section aria-labelledby="accounts-heading">
      <h1 id="accounts-heading">{m.accounts}</h1>
      <StatusMessage message={noticeText(notice, m)} />
      <StatusMessage message={errorMessage(error, m)} error />
      <button type="button" className="secondary with-icon" onClick={() => void reloadSettings()}><RefreshCw size={16} aria-hidden="true" />{m.refreshAccounts}</button>
    </section>
  )

  const accessAccount = accounts.find((account) => account.name === accessName)
  if (accessAccount) return (
    <section aria-label={m.accountPassword}>
      <button type="button" className="text-button with-icon" onClick={() => setAccessName('')}><ArrowLeft size={17} aria-hidden="true" />{m.accounts}</button>
      <CredentialsPanel key={accessAccount.name} api={api} target={target} account={accessAccount} onChanged={async () => { await reloadAll() }} onReload={reloadSettings} />
    </section>
  )

  if (!loaded) return <p role="status">{m.loadingAccounts}</p>
  if (editor) return <AccountEditor api={api} current={editor === 'new' ? null : editor} catalogRevision={catalogRevision} globalGrants={globalGrants} globalAttachmentAccess={globalAttachmentAccess} globalAttachmentDirectories={globalAttachmentDirectories} canChooseDirectory={canChooseDirectory} target={target} onCancel={() => setEditor(null)} onReload={reloadSettings} onSaved={async (message) => { const refreshed = await reloadAll(); setEditor(null); if (refreshed) setNotice(message) }} />

  const removing = accounts.find((account) => account.name === removeName)
  return (
    <section aria-labelledby="accounts-heading">
      <div className="page-heading"><h1 id="accounts-heading">{m.accounts}</h1>{accounts.length ? <button type="button" className="with-icon" disabled={isConflict(error)} onClick={() => setEditor('new')}><Plus size={17} aria-hidden="true" />{m.addAccount}</button> : null}</div>
      <StatusMessage message={noticeText(notice, m)} />
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error, m)} error /> : null}
      <ConflictNotice error={error} onReload={reloadSettings} />
      {cleanupRequired > 0 ? (
        <div className="cleanup-bar"><div className="with-icon"><Wrench size={17} aria-hidden="true" /><span>{m.unusedPasswordCopies(cleanupRequired)}</span></div><button type="button" className="secondary" disabled={cleanupBusy || isConflict(error)} onClick={() => void cleanupCredentials()}>{cleanupBusy ? m.cleaningUp : m.cleanUp}</button></div>
      ) : null}
      {removing ? (
        <form className="confirmation" aria-label={m.removeAccountLabel(removing.email_address)} onSubmit={(event) => { event.preventDefault(); if (!busyName && !isConflict(error) && confirmation === removing.name) void remove(removing) }}>
          <h2>{m.removeAccountTitle(removing.email_address)}</h2>
          <label htmlFor="confirm-remove">{m.confirmRemoveAccount(removing.name)}</label>
          <input id="confirm-remove" aria-label={m.accountNickname} value={confirmation} onChange={(event) => setConfirmation(event.target.value)} autoComplete="off" autoCapitalize="none" spellCheck={false} autoFocus />
          <div className="button-row"><button className="danger" disabled={confirmation !== removing.name || Boolean(busyName) || isConflict(error)}>{m.removeAccount}</button><button type="button" className="secondary" disabled={Boolean(busyName)} onClick={() => setRemoveName('')}>{m.cancel}</button></div>
        </form>
      ) : null}
      <AccountList accounts={accounts} busy={Boolean(busyName) || isConflict(error)} onAdd={() => setEditor('new')} onEdit={(name) => void selectEdit(name)} onPassword={setAccessName} onToggle={(account) => void toggleEnabled(account, !account.enabled)} onRemove={(account) => { setRemoveName(account.name); setConfirmation('') }} />
    </section>
  )
}
