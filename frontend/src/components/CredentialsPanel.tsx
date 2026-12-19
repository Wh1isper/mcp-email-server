import { useEffect, useState } from 'react'
import { KeyRound, Trash2 } from 'lucide-react'

import { noticeText, useMessages, type Messages, type Notice } from '../i18n/messages'

import type { ManagementApi } from '../api'
import { providerName, resolveProvider } from '../providerPresets'
import type { AccountSummary, BindingRole, BindingState, CatalogTarget } from '../types'
import { ConflictNotice, errorMessage, isConflict, StatusMessage } from './Feedback'
import { ProviderGuideLink } from './ProviderGuideLink'

interface CredentialsPanelProps {
  api: ManagementApi
  account: AccountSummary
  target: CatalogTarget
  onChanged: () => Promise<void> | void
  onReload: () => Promise<void>
}

const bindingLabel = (state: BindingState | null, m: Messages): string => {
  if (state === 'ACTIVE') return m.passwordSaved
  if (state === 'CLEANUP_REQUIRED') return m.passwordRemovedNeedsCleanup
  return m.noPasswordSaved
}

export function CredentialsPanel({ api, account, target, onChanged, onReload }: CredentialsPanelProps) {
  const m = useMessages()
  const [role, setRole] = useState<BindingRole>('incoming')
  const [secret, setSecret] = useState('')
  const [confirmRemove, setConfirmRemove] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    setSecret('')
    setConfirmRemove(false)
    setNotice(null)
    setError(null)
  }, [account.name, role])
  useEffect(() => () => setSecret(''), [])

  const provider = resolveProvider(account.email_address)
  const service = role === 'incoming' ? 'IMAP' : 'SMTP'
  const supportsRole = role === 'incoming' || account.has_outgoing
  const binding = role === 'incoming' ? account.incoming_binding : account.outgoing_binding

  const setCredential = async () => {
    if (!secret || !supportsRole || busy || isConflict(error)) return
    setBusy(true); setNotice(null); setError(null)
    try {
      const result = await api.setCredential(account.name, role, secret, account.revision, target)
      setSecret('')
      setNotice({ render: (copy) => result.state === 'active' ? copy.servicePasswordSaved(service) : copy.servicePasswordSavedWithCleanup(service) })
      await onChanged()
    } catch (caught) { setError(caught) } finally {
      setSecret('')
      setBusy(false)
    }
  }

  const removeCredential = async () => {
    if (busy || isConflict(error) || account.enabled || !supportsRole) return
    setBusy(true); setNotice(null); setError(null)
    try {
      const result = await api.removeCredential(account.name, role, account.revision, target)
      setNotice(result.cleanup_required
        ? 'passwordDetachedNeedsCleanup'
        : { render: (copy) => copy.servicePasswordRemoved(service) })
      setConfirmRemove(false)
      await onChanged()
    } catch (caught) { setError(caught) } finally { setSecret(''); setBusy(false) }
  }

  return (
    <section className="panel account-access" aria-labelledby="access-heading">
      <div className="section-heading">
        <div><h1 id="access-heading">{account.email_address}</h1><p className="hint">{m.savedPasswords}</p></div>
        <span className={`status-pill${binding !== 'ACTIVE' ? ' status-pill-attention' : ''}`}>{bindingLabel(binding, m)}</span>
      </div>
      {account.has_outgoing ? (
        <fieldset className="role-choice">
          <legend>{m.mailService}</legend>
          <label><input type="radio" name="credential-role" checked={role === 'incoming'} onChange={() => setRole('incoming')} /> {m.incomingImap}</label>
          <label><input type="radio" name="credential-role" checked={role === 'outgoing'} onChange={() => setRole('outgoing')} /> {m.outgoingSmtp}</label>
        </fieldset>
      ) : null}
      <StatusMessage message={noticeText(notice, m)} />
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error, m)} error /> : null}
      <ConflictNotice error={error} onReload={onReload} />
      <div className="access-grid">
        <div>
          <label htmlFor="credential-value">{m.newPassword}</label>
          <input id="credential-value" type="password" autoComplete="new-password" value={secret} onChange={(event) => setSecret(event.target.value)} disabled={!supportsRole || busy} />
          {provider ? <ProviderGuideLink provider={provider}>{m.getProviderPassword(providerName(provider, m))}</ProviderGuideLink> : null}
          <div className="button-row form-actions">
            <button type="button" className="with-icon" disabled={!secret || !supportsRole || busy || isConflict(error)} onClick={() => void setCredential()}><KeyRound size={17} aria-hidden="true" />{busy ? m.working : m.savePassword}</button>
          </div>
        </div>
        <details className="inline-details">
          <summary>{m.removePassword}</summary>
          <div className="details-body action-stack">
            {account.enabled ? <p className="hint">{m.pauseToRemovePassword}</p> : null}
            <button type="button" className="text-danger with-icon" disabled={account.enabled || !supportsRole || busy || isConflict(error)} onClick={() => { setSecret(''); setConfirmRemove(true) }}><Trash2 size={16} aria-hidden="true" />{m.removeSavedPassword}</button>
            {confirmRemove ? (
              <div className="confirmation" role="alert">
                <p>{m.confirmRemovePassword(service, account.name)}</p>
                <div className="button-row"><button type="button" className="danger" disabled={busy || isConflict(error)} onClick={() => void removeCredential()}>{m.removePassword}</button><button type="button" className="secondary" onClick={() => setConfirmRemove(false)}>{m.cancel}</button></div>
              </div>
            ) : null}
          </div>
        </details>
      </div>
    </section>
  )
}
