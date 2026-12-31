import { useCallback, useEffect, useState } from 'react'
import { Download, RefreshCw } from 'lucide-react'

import { noticeText, useMessages, type Messages, type Notice } from '../i18n/messages'

import { sentCopyLabel } from '../sentCopy'
import type { ManagementApi } from '../api'
import type { Endpoint, LegacyAccountSource, LegacyImportPlan, LegacyPolicySource } from '../types'
import { ConflictNotice, errorMessage, isConflict, StatusMessage } from './Feedback'
import { grantSummary } from './MutationGrants'

function endpointSummary(endpoint: Endpoint, m: Messages): string {
  const transport = endpoint.use_ssl ? 'TLS' : endpoint.start_ssl ? 'STARTTLS' : m.plainTransport
  return `${endpoint.host}:${endpoint.port} · ${endpoint.user_name} · ${transport}`
}

const passwordSourceLabel = (source: LegacyAccountSource['incoming_secret_source'] | null, m: Messages): string => {
  if (source === 'keyring') return m.securePasswordStorage
  if (source === 'environment') return m.environmentSetup
  return m.earlierSettingsFile
}

const actionLabel = (action: LegacyImportPlan['accounts'][number]['action'], m: Messages): string => {
  if (action === 'create') return m.addAccount
  if (action === 'resume_credentials') return m.addMissingPassword
  if (action === 'unchanged') return m.alreadyImported
  return m.needsReview
}

function PolicyPreview({ policy, open }: { policy: LegacyPolicySource; open: boolean }) {
  const m = useMessages()
  return (
    <details className="inline-details" open={open}>
      <summary>{m.safetySettingsToCopy}</summary>
      <div className="details-body">
        <dl className="compact-dl">
          <div><dt>{m.defaultPermissions}</dt><dd>{grantSummary(policy.allowed_mutations, m)}</dd></div>
          <div><dt>{m.allowedRecipients}</dt><dd className="bounded-text">{policy.allowed_recipients.join(', ') || m.noRecipientsSendingOff}</dd></div>
          <div><dt>{m.allowedSenders}</dt><dd className="bounded-text">{policy.allowed_senders.join(', ') || m.allSenders}</dd></div>
          <div><dt>{m.saveAttachmentsAsFiles}</dt><dd>{policy.enable_attachment_download ? m.on : m.off}</dd></div>
          <div><dt>{m.returnAttachmentsThroughMcp}</dt><dd>{policy.enable_attachment_content ? m.on : m.off}</dd></div>
          <div><dt>{m.localAttachmentAccess}</dt><dd>{policy.local_attachment_access === 'restricted' ? m.localAttachmentsRestricted : policy.local_attachment_access === 'disabled' ? m.localAttachmentsDisabled : m.localAttachmentsUnrestricted}</dd></div>
          {policy.attachment_source_directories?.length ? <div><dt>{m.attachmentSourceDirectories}</dt><dd className="bounded-text">{policy.attachment_source_directories.join(' · ')}</dd></div> : null}
          <div><dt>{m.pgpDecryptionLocally}</dt><dd>{policy.enable_pgp_decryption ? m.on : m.off}</dd></div>
          <div><dt>{m.reportBlockedActions}</dt><dd>{policy.report_blocked_mutations ? m.on : m.off}</dd></div>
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
  const m = useMessages()
  const [plan, setPlan] = useState<LegacyImportPlan | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [error, setError] = useState<unknown>(null)

  const preview = useCallback(async () => {
    setBusy(true); setNotice(null); setError(null); setConfirmed(false); setPlan(null)
    try {
      const next = await api.previewImport()
      if (!onReloadTarget || await onReloadTarget()) setPlan(next)
    } catch (caught) { setError(caught) } finally { setBusy(false) }
  }, [api, onReloadTarget])

  useEffect(() => { void preview() }, [preview])

  const apply = async () => {
    if (!plan || busy || isConflict(error)) return
    setBusy(true); setNotice(null); setError(null)
    try {
      const report = await api.applyImport(plan, confirmed ? 'IMPORT' : '')
      setNotice({ render: (copy) => {
        const counts = copy.importCounts(report.created.length, report.resumed.length)
        const next = report.attention_required.length
          ? copy.importedNeedsAttention(report.attention_required.length)
          : report.mode === 'managed' ? copy.importComplete : copy.importedSupported
        return `${counts} ${next}`
      } })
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
      <div className="section-heading"><h2 id="import-heading">{m.importPreview}</h2><button type="button" className="secondary with-icon" disabled={busy} onClick={() => void preview()}><RefreshCw size={16} aria-hidden="true" />{m.refreshPreview}</button></div>
      <StatusMessage message={noticeText(notice, m)} />
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error, m)} error /> : null}
      <ConflictNotice error={error} onReload={preview} />
      {busy ? <p role="status">{m.checkingExisting}</p> : null}
      {plan ? (
        <div className="import-preview">
          <div className="import-summary"><strong>{changeCount ? m.importReadyCount(changeCount) : hasLegacySource ? m.noAccountChanges : m.noPreviousAccounts}</strong></div>
          {plan.policy_action === 'update' ? <PolicyPreview policy={plan.source_policy} open={!changeCount} /> : null}
          {plan.policy_action === 'update' && plan.source_policy.enable_pgp_decryption ? <p className="warning" role="status">{m.importPgpWarning}</p> : null}
          {plan.unsupported_provider_names.length ? <div className="warning" role="status"><strong>{m.unsupportedAccountTypes}</strong> {plan.unsupported_provider_names.join(', ')}</div> : null}
          <div className="import-account-list">
            {plan.accounts.map((item) => (
              <article className="import-account" key={item.name}>
                <div><h3>{item.source.email_address}</h3><p>{item.source.full_name}</p></div>
                <span className={`status-pill${item.action === 'conflict' ? ' status-pill-attention' : ''}`}>{actionLabel(item.action, m)}</span>
                {item.source.allow_protocol_commands ? <p className="warning">{m.importProtocolWarning}</p> : null}
                <details className="inline-details">
                  <summary>{m.sourceDetails}</summary>
                  <div className="details-body">
                    <p><strong>{m.incomingSource}</strong> {endpointSummary(item.source.incoming, m)} · {m.passwordFrom(passwordSourceLabel(item.source.incoming_secret_source, m))}</p>
                    <p><strong>{m.outgoingSource}</strong> {item.source.outgoing ? `${endpointSummary(item.source.outgoing, m)} · ${m.passwordFrom(passwordSourceLabel(item.source.outgoing_secret_source, m))}` : m.notConfigured}</p>
                    <p><strong>{m.senderAddressSource}</strong> {item.source.allowed_from_addresses?.length ? item.source.allowed_from_addresses.map((entry) => m.senderIdentity(entry.address, entry.full_name === '' ? m.noSenderDisplayName : entry.full_name ?? m.useAccountName)).join(', ') : m.primaryAddressOnly}</p>
                    <p className="bounded-text"><strong>{m.attachmentSourceDirectories}</strong> {item.source.attachment_source_directories == null ? m.inheritsDefaults : item.source.attachment_source_directories.join(' · ') || m.localAttachmentsDisabled}</p>
                    <p><strong>{m.sentCopy}</strong> {sentCopyLabel(item.source, m)}{item.source.effective_save_to_sent ? ` · ${item.source.sent_folder_name ?? m.defaultSentFolder}` : null}</p>
                  </div>
                </details>
              </article>
            ))}
          </div>
          <details className="technical-details">
            <summary>{m.technicalPreview}</summary>
            <div className="details-body"><p>{m.createdAt} <time dateTime={plan.created_at}>{plan.created_at}</time></p><p className="bounded-text">{m.sourceId} <code>{plan.source_fingerprint}</code></p><p>{m.importVersions(plan.target_revision, plan.target_policy_revision)}</p></div>
          </details>
          {hasConflicts ? <div className="message message-error" role="alert">{m.importConflict}</div> : !hasChanges ? (!hasLegacySource ? null : (
            <div className="confirmation action-stack">
              <div className="message" role="status"><strong>{m.accountsAlreadyCopied}</strong> {m.finishSetupHelp}</div>
              <button type="button" className="with-icon" disabled={busy} onClick={() => void apply()}><Download size={17} aria-hidden="true" />{m.finishSetup}</button>
            </div>
          )) : (
            <div className="confirmation action-stack">
              <label className="confirmation-check"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> {m.reviewedChanges}</label>
              <p className="hint">{m.originalSettingsStay}</p>
              <button type="button" className="with-icon" disabled={busy || !confirmed} onClick={() => void apply()}><Download size={17} aria-hidden="true" />{m.importSettings}</button>
            </div>
          )}
        </div>
      ) : null}
    </section>
  )
}
