import { useCallback, useEffect, useRef, useState } from 'react'
import { Plus, Save, Trash2 } from 'lucide-react'

import { useMessages } from '../i18n/messages'

import type { ManagementApi } from '../api'
import type { CatalogTarget, ManagedPolicy } from '../types'
import { grantSummary, MutationGrants } from './MutationGrants'
import { ConflictNotice, errorMessage, isConflict, StatusMessage } from './Feedback'
import { ValidatedForm, ValidatedInput } from './FormValidation'

function ItemEditor({
  id,
  title,
  itemLabel,
  removeLabel,
  addLabel,
  help,
  values,
  onChange,
}: {
  id: string
  title: string
  itemLabel: (index: number) => string
  removeLabel: (index: number, value: string) => string
  addLabel: string
  help: string
  values: string[]
  onChange: (values: string[]) => void
}) {
  const m = useMessages()
  const inputs = useRef<Array<HTMLInputElement | null>>([])
  const pendingFocus = useRef<number | null>(null)

  useEffect(() => {
    if (pendingFocus.current === null) return
    inputs.current[pendingFocus.current]?.focus()
    pendingFocus.current = null
  }, [values])

  const add = () => {
    pendingFocus.current = values.length
    onChange([...values, ''])
  }

  return (
    <fieldset className="item-editor" aria-describedby={`${id}-help`}>
      <legend>{title}</legend>
      <small id={`${id}-help`}>{help}</small>
      {values.length ? (
        <div className="item-list">
          {values.map((value, index) => (
            <div className="item-row" key={`${id}-${index}`}>
              <ValidatedInput
                ref={(element) => { inputs.current[index] = element }}
                id={`${id}-${index}`}
                value={value}
                onChange={(event) => onChange(values.map((item, itemIndex) => itemIndex === index ? event.target.value : item))}
                aria-label={itemLabel(index + 1)}
                inputMode="email"
                autoCapitalize="none"
                spellCheck={false}
                required
              />
              <button
                type="button"
                className="secondary with-icon item-remove"
                aria-label={removeLabel(index + 1, value)}
                onClick={() => onChange(values.filter((_item, itemIndex) => itemIndex !== index))}
              ><Trash2 size={16} aria-hidden="true" />{m.remove}</button>
            </div>
          ))}
        </div>
      ) : null}
      <button type="button" className="secondary with-icon item-add" onClick={add}><Plus size={16} aria-hidden="true" />{addLabel}</button>
    </fieldset>
  )
}

const cleaned = (values: string[]): string[] => values.map((value) => value.trim()).filter(Boolean)

export function PolicyPanel({ api, target, onRevision, onReloadTarget }: {
  api: ManagementApi
  target: CatalogTarget
  onRevision?: (revision: number) => void
  onReloadTarget?: () => Promise<boolean>
}) {
  const m = useMessages()
  const [policy, setPolicy] = useState<ManagedPolicy | null>(null)
  const [recipients, setRecipients] = useState<string[]>([])
  const [senders, setSenders] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const load = useCallback(async () => {
    try {
      const result = await api.policy()
      setPolicy(result)
      setRecipients(result.allowed_recipients)
      setSenders(result.allowed_senders)
      setError(null)
    } catch (caught) { setPolicy(null); setError(caught) }
  }, [api])
  useEffect(() => { void load() }, [load])

  const reloadSettings = async () => {
    if (!onReloadTarget || await onReloadTarget()) await load()
  }

  if (!policy) return <section aria-label={m.accessAndSafety}><StatusMessage message={error ? errorMessage(error, m) : m.loadingSettings} error={Boolean(error)} />{error ? <button type="button" className="secondary" onClick={() => void reloadSettings()}>{m.reloadSettings}</button> : null}</section>

  return (
    <section aria-label={m.accessAndSafety}>
      <StatusMessage message={saved ? m.safetySaved : ''} />
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error, m)} error /> : null}
      <ConflictNotice error={error} onReload={reloadSettings} />
      <ValidatedForm className="policy-form" onSubmit={(event) => {
        event.preventDefault()
        if (busy || isConflict(error)) return
        setBusy(true); setSaved(false); setError(null)
        void (async () => {
          try {
            const result = await api.updatePolicy({
              ...policy,
              allowed_recipients: cleaned(recipients),
              allowed_senders: cleaned(senders),
            }, target)
            setPolicy(result)
            setRecipients(result.allowed_recipients)
            setSenders(result.allowed_senders)
            onRevision?.(result.revision)
            setSaved(true)
          } catch (caught) { setError(caught) } finally { setBusy(false) }
        })()
      }}>
        <div className="policy-grid">
          <section className="policy-group" aria-labelledby="default-permissions"><h2 id="default-permissions">{m.defaultPermissions}</h2><p className="hint">{grantSummary(policy.allowed_mutations, m)} · {m.usedByInheritingAccounts}</p>
            <MutationGrants id="global-grants" value={policy.allowed_mutations} onChange={(grants) => setPolicy({ ...policy, allowed_mutations: grants })} />
          </section>
          <section className="policy-group" aria-labelledby="senders-recipients"><h2 id="senders-recipients">{m.sendersAndRecipients}</h2>
            <ItemEditor id="allowed-recipients" title={m.allowedRecipients} itemLabel={m.recipientItem} removeLabel={m.removeRecipientItem} addLabel={m.addRecipient}
              help={recipients.length ? m.recipientPatternsHelp : m.sendingOffDraftsAllowed} values={recipients} onChange={setRecipients} />
            <ItemEditor id="allowed-senders" title={m.allowedSenders} itemLabel={m.senderPatternItem} removeLabel={m.removeSenderPatternItem} addLabel={m.addSenderPattern}
              help={senders.length ? m.senderPatternsHelp : m.canReadAllSenders} values={senders} onChange={setSenders} />
          </section>
          <section className="policy-group checkbox-column" aria-labelledby="attachments-decryption"><h2 id="attachments-decryption">{m.attachmentsAndDecryption}</h2>
            <label><input type="checkbox" checked={policy.enable_attachment_download} onChange={(event) => setPolicy({ ...policy, enable_attachment_download: event.target.checked })} /> {m.allowAttachmentFiles}</label>
            <label><input type="checkbox" checked={policy.enable_attachment_content} onChange={(event) => setPolicy({ ...policy, enable_attachment_content: event.target.checked })} /> {m.allowAttachmentContent}</label>
            <label><input type="checkbox" checked={policy.enable_pgp_decryption} onChange={(event) => setPolicy({ ...policy, enable_pgp_decryption: event.target.checked })} aria-describedby="pgp-scope" /> {m.allowPgpDecryption}</label>
            <p id="pgp-scope" className="hint">{m.trustedStdioOnly}</p>
          </section>
          <section className="policy-group checkbox-column" aria-labelledby="policy-reporting"><h2 id="policy-reporting">{m.reporting}</h2>
            <label><input type="checkbox" checked={policy.report_blocked_mutations} onChange={(event) => setPolicy({ ...policy, report_blocked_mutations: event.target.checked })} /> {m.reportBlockedEmailActions}</label>
          </section>
        </div>
        <div className="button-row form-actions"><button className="with-icon" disabled={busy || isConflict(error)}><Save size={17} aria-hidden="true" />{busy ? m.saving : m.saveSafetySettings}</button></div>
      </ValidatedForm>
    </section>
  )
}
