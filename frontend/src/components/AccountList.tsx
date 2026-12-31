import { KeyRound, Mail, MoreHorizontal, Pause, Pencil, Play, Plus, Trash2 } from 'lucide-react'

import { useMessages } from '../i18n/messages'

import { resolveProvider } from '../providerPresets'
import { sentCopyLabel } from '../sentCopy'
import type { AccountSummary } from '../types'
import { ProviderIcon } from './ProviderIcons'

function accountStatus(account: AccountSummary): 'cleanupNeeded' | 'paused' | 'passwordNeeded' | null {
  if (account.incoming_binding === 'CLEANUP_REQUIRED' || account.outgoing_binding === 'CLEANUP_REQUIRED') return 'cleanupNeeded'
  if (!account.enabled) return 'paused'
  if (account.incoming_binding !== 'ACTIVE' || (account.has_outgoing && account.outgoing_binding !== 'ACTIVE')) return 'passwordNeeded'
  return null
}

export function AccountList({ accounts, busy, onAdd, onEdit, onPassword, onToggle, onRemove }: {
  accounts: AccountSummary[]
  busy: boolean
  onAdd: () => void
  onEdit: (name: string) => void
  onPassword: (name: string) => void
  onToggle: (account: AccountSummary) => void
  onRemove: (account: AccountSummary) => void
}) {
  const m = useMessages()
  if (!accounts.length) return (
    <div className="account-empty">
      <span className="account-avatar" aria-hidden="true"><Mail size={22} /></span>
      <h2>{m.noAccounts}</h2>
      <button type="button" className="with-icon" disabled={busy} onClick={onAdd}><Plus size={17} aria-hidden="true" />{m.addAccount}</button>
    </div>
  )

  return (
    <ul className="account-list" aria-label={m.savedAccounts}>
      {accounts.map((account) => {
        const status = accountStatus(account)
        const provider = resolveProvider(account.email_address)
        return (
          <li key={account.name}>
            <article className="account-card" aria-label={account.email_address}>
              <div className="account-identity"><span className="account-avatar" aria-hidden="true">{provider ? <ProviderIcon provider={provider.id} size={20} /> : <Mail size={20} />}</span><div><h2>{account.email_address}</h2><p>{account.name}</p>{account.has_outgoing ? <p>{m.sentCopy} {sentCopyLabel(account, m)}</p> : null}</div></div>
              <span className={status ? `status-pill ${status === 'paused' ? 'status-muted' : 'status-attention'}` : 'capability'}>{status ? m[status] : account.has_outgoing ? m.receiveAndSend : m.receiveOnly}</span>
              <div className="account-actions">
                <button type="button" className="secondary with-icon" disabled={busy} onClick={() => onEdit(account.name)}><Pencil size={15} aria-hidden="true" />{m.edit}</button>
                <button type="button" className="secondary with-icon" disabled={busy} onClick={() => onPassword(account.name)}><KeyRound size={15} aria-hidden="true" />{m.password}</button>
                <details className="account-more">
                  <summary aria-label={m.moreActions(account.email_address)}><MoreHorizontal size={17} aria-hidden="true" />{m.more}</summary>
                  <div className="account-more-actions">
                    <button type="button" className="text-button with-icon" disabled={busy} onClick={(event) => { event.currentTarget.closest('details')?.removeAttribute('open'); onToggle(account) }}>{account.enabled ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}{account.enabled ? m.pauseAccount : m.enableAccount}</button>
                    <button type="button" className="text-danger with-icon" disabled={busy} onClick={(event) => { event.currentTarget.closest('details')?.removeAttribute('open'); onRemove(account) }}><Trash2 size={16} aria-hidden="true" />{m.removeAccount}</button>
                  </div>
                </details>
              </div>
            </article>
          </li>
        )
      })}
    </ul>
  )
}
