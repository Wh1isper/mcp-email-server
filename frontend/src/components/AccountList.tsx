import { KeyRound, Mail, MoreHorizontal, Pause, Pencil, Play, Plus, Trash2 } from 'lucide-react'

import { resolveProvider } from '../providerPresets'
import type { AccountSummary } from '../types'
import { ProviderIcon } from './ProviderIcons'

function accountStatus(account: AccountSummary): string | null {
  if (account.incoming_binding === 'CLEANUP_REQUIRED' || account.outgoing_binding === 'CLEANUP_REQUIRED') return 'Cleanup needed'
  if (!account.enabled) return 'Paused'
  if (account.incoming_binding !== 'ACTIVE' || (account.has_outgoing && account.outgoing_binding !== 'ACTIVE')) return 'Password needed'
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
  if (!accounts.length) return (
    <div className="account-empty">
      <span className="account-avatar" aria-hidden="true"><Mail size={22} /></span>
      <h2>No accounts yet</h2>
      <button type="button" className="with-icon" disabled={busy} onClick={onAdd}><Plus size={17} aria-hidden="true" />Add account</button>
    </div>
  )

  return (
    <ul className="account-list" aria-label="Saved accounts">
      {accounts.map((account) => {
        const status = accountStatus(account)
        const provider = resolveProvider(account.email_address)
        return (
          <li key={account.name}>
            <article className="account-card" aria-label={account.email_address}>
              <div className="account-identity"><span className="account-avatar" aria-hidden="true">{provider ? <ProviderIcon provider={provider.id} size={20} /> : <Mail size={20} />}</span><div><h2>{account.email_address}</h2><p>{account.name}</p></div></div>
              <span className={status ? `status-pill ${status === 'Paused' ? 'status-muted' : 'status-attention'}` : 'capability'}>{status ?? (account.has_outgoing ? 'Receive & send' : 'Receive only')}</span>
              <div className="account-actions">
                <button type="button" className="secondary with-icon" disabled={busy} onClick={() => onEdit(account.name)}><Pencil size={15} aria-hidden="true" />Edit</button>
                <button type="button" className="secondary with-icon" disabled={busy} onClick={() => onPassword(account.name)}><KeyRound size={15} aria-hidden="true" />Password</button>
                <details className="account-more">
                  <summary aria-label={`More actions for ${account.email_address}`}><MoreHorizontal size={17} aria-hidden="true" />More</summary>
                  <div className="account-more-actions">
                    <button type="button" className="text-button with-icon" disabled={busy} onClick={(event) => { event.currentTarget.closest('details')?.removeAttribute('open'); onToggle(account) }}>{account.enabled ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}{account.enabled ? 'Pause account' : 'Enable account'}</button>
                    <button type="button" className="text-danger with-icon" disabled={busy} onClick={(event) => { event.currentTarget.closest('details')?.removeAttribute('open'); onRemove(account) }}><Trash2 size={16} aria-hidden="true" />Remove account</button>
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
