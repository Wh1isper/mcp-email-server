import { useCallback, useEffect, useState } from 'react'
import { Download, RefreshCw } from 'lucide-react'

import type { ManagementApi } from '../api'
import type { Endpoint, LegacyAccountSource, LegacyImportPlan, LegacyPolicySource } from '../types'
import { ConflictNotice, errorMessage, isConflict, StatusMessage } from './Feedback'
import { grantSummary } from './MutationGrants'

function endpointSummary(endpoint: Endpoint): string {
  const transport = endpoint.use_ssl ? 'TLS' : endpoint.start_ssl ? 'STARTTLS' : 'plain'
  return `${endpoint.host}:${endpoint.port} · ${endpoint.user_name} · ${transport}`
}

const passwordSourceLabel = (source: LegacyAccountSource['incoming_secret_source'] | null): string => {
  if (source === 'keyring') return 'secure password storage'
  if (source === 'environment') return 'the environment setup'
  return 'the earlier settings file'
}

const actionLabel = (action: LegacyImportPlan['accounts'][number]['action']): string => {
  if (action === 'create') return 'Add account'
  if (action === 'resume_credentials') return 'Add missing password'
  if (action === 'unchanged') return 'Already imported'
  return 'Needs review'
}

function PolicyPreview({ policy, open }: { policy: LegacyPolicySource; open: boolean }) {
  return (
    <details className="inline-details" open={open}>
      <summary>Safety settings to copy</summary>
      <div className="details-body">
        <dl className="compact-dl">
          <div><dt>Default permissions</dt><dd>{grantSummary(policy.allowed_mutations)}</dd></div>
          <div><dt>Allowed recipients</dt><dd className="bounded-text">{policy.allowed_recipients.join(', ') || 'None; sending is off'}</dd></div>
          <div><dt>Allowed senders</dt><dd className="bounded-text">{policy.allowed_senders.join(', ') || 'All senders'}</dd></div>
          <div><dt>Save attachments as files</dt><dd>{policy.enable_attachment_download ? 'On' : 'Off'}</dd></div>
          <div><dt>Return attachments through MCP</dt><dd>{policy.enable_attachment_content ? 'On' : 'Off'}</dd></div>
          <div><dt>Decrypt PGP/MIME locally</dt><dd>{policy.enable_pgp_decryption ? 'On' : 'Off'}</dd></div>
          <div><dt>Report blocked actions</dt><dd>{policy.report_blocked_mutations ? 'On' : 'Off'}</dd></div>
        </dl>
      </div>
    </details>
  )
}

export function ImportPanel({ api, hasLegacySource = true, onChanged, onReloadTarget }: {
  api: ManagementApi
  hasLegacySource?: boolean
  onChanged?: () => void
  onReloadTarget?: () => Promise<boolean>
}) {
  const [plan, setPlan] = useState<LegacyImportPlan | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState<unknown>(null)

  const preview = useCallback(async () => {
    setBusy(true); setNotice(''); setError(null); setConfirmed(false); setPlan(null)
    try {
      const next = await api.previewImport()
      if (!onReloadTarget || await onReloadTarget()) setPlan(next)
    } catch (caught) { setError(caught) } finally { setBusy(false) }
  }, [api, onReloadTarget])

  useEffect(() => { void preview() }, [preview])

  const apply = async () => {
    if (!plan || busy || isConflict(error)) return
    setBusy(true); setNotice(''); setError(null)
    try {
      const report = await api.applyImport(plan, confirmed ? 'IMPORT' : '')
      setNotice(report.attention_required.length
        ? `Imported ${report.created.length} account(s); ${report.attention_required.length} password(s) still need attention.`
        : report.mode === 'managed'
          ? `Import complete. ${report.created.length} account(s) added. Restart the mail server to use the new settings.`
          : `Imported ${report.created.length} supported account(s). Previous settings remain in use because some account types need review.`)
      setPlan(null)
      setConfirmed(false)
      onChanged?.()
    } catch (caught) {
      setError(caught)
      setPlan(null)
      setConfirmed(false)
    } finally { setBusy(false) }
  }

  const hasConflicts = plan?.accounts.some((item) => item.action === 'conflict') ?? false
  const hasChanges = Boolean(plan && (
    plan.policy_action === 'update'
    || plan.accounts.some((item) => item.action === 'create' || item.action === 'resume_credentials')
  ))
  const changeCount = plan?.accounts.filter((item) => item.action === 'create' || item.action === 'resume_credentials').length ?? 0

  return (
    <section aria-labelledby="import-heading">
      <div className="section-heading"><h2 id="import-heading">Import preview</h2><button type="button" className="secondary with-icon" disabled={busy} onClick={() => void preview()}><RefreshCw size={16} aria-hidden="true" />Refresh preview</button></div>
      <StatusMessage message={notice} />
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error)} error /> : null}
      <ConflictNotice error={error} onReload={preview} />
      {busy ? <p role="status">Checking existing settings…</p> : null}
      {plan ? (
        <div className="import-preview">
          <div className="import-summary"><strong>{changeCount ? `${changeCount} account${changeCount === 1 ? '' : 's'} ready to import` : hasLegacySource ? 'No account changes' : 'No previous accounts'}</strong></div>
          {plan.policy_action === 'update' ? <PolicyPreview policy={plan.source_policy} open={!changeCount} /> : null}
          {plan.policy_action === 'update' && plan.source_policy.enable_pgp_decryption ? <p className="warning" role="status">Imported settings allow local PGP/MIME decryption for MCP stdio clients.</p> : null}
          {plan.unsupported_provider_names.length ? <div className="warning" role="status"><strong>These account types cannot be copied automatically:</strong> {plan.unsupported_provider_names.join(', ')}</div> : null}
          <div className="import-account-list">
            {plan.accounts.map((item) => (
              <article className="import-account" key={item.name}>
                <div><h3>{item.source.email_address}</h3><p>{item.source.full_name}</p></div>
                <span className={`status-pill${item.action === 'conflict' ? ' status-pill-attention' : ''}`}>{actionLabel(item.action)}</span>
                {item.source.allow_protocol_commands ? <p className="warning">This account allows advanced protocol commands, including mailbox deletion and expunge.</p> : null}
                <details className="inline-details">
                  <summary>Source details</summary>
                  <div className="details-body">
                    <p><strong>Incoming:</strong> {endpointSummary(item.source.incoming)} · password from {passwordSourceLabel(item.source.incoming_secret_source)}</p>
                    <p><strong>Outgoing:</strong> {item.source.outgoing ? `${endpointSummary(item.source.outgoing)} · password from ${passwordSourceLabel(item.source.outgoing_secret_source)}` : 'Not configured'}</p>
                    <p><strong>Sender addresses:</strong> {item.source.allowed_from_addresses?.length ? item.source.allowed_from_addresses.map((entry) => `${entry.address} (${entry.full_name === '' ? 'no display name' : entry.full_name ?? 'account name'})`).join(', ') : 'Primary address only'}</p>
                    <p><strong>Sent copy:</strong> {item.source.save_to_sent ? item.source.sent_folder_name ?? 'Default Sent folder' : 'Off'}</p>
                  </div>
                </details>
              </article>
            ))}
          </div>
          <details className="technical-details">
            <summary>Technical preview details</summary>
            <div className="details-body"><p>Created <time dateTime={plan.created_at}>{plan.created_at}</time></p><p className="bounded-text">Source ID: <code>{plan.source_fingerprint}</code></p><p>Account settings version: {plan.target_revision}; safety settings version: {plan.target_policy_revision}</p></div>
          </details>
          {hasConflicts ? <div className="message message-error" role="alert">One or more accounts conflict with saved settings. Resolve them before importing.</div> : !hasChanges ? (!hasLegacySource ? null : (
            <div className="confirmation action-stack">
              <div className="message" role="status"><strong>Accounts are already copied.</strong> Finish setup to verify the saved passwords and use these settings.</div>
              <button type="button" className="with-icon" disabled={busy} onClick={() => void apply()}><Download size={17} aria-hidden="true" />Finish setup</button>
            </div>
          )) : (
            <div className="confirmation action-stack">
              <label className="confirmation-check"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed these changes.</label>
              <p className="hint">Your original settings stay in place.</p>
              <button type="button" className="with-icon" disabled={busy || !confirmed} onClick={() => void apply()}><Download size={17} aria-hidden="true" />Import settings</button>
            </div>
          )}
        </div>
      ) : null}
    </section>
  )
}
