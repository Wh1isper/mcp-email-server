import { useCallback, useEffect, useRef, useState } from 'react'
import { Plus, Save, Trash2 } from 'lucide-react'

import type { ManagementApi } from '../api'
import type { CatalogTarget, ManagedPolicy } from '../types'
import { grantSummary, MutationGrants } from './MutationGrants'
import { ConflictNotice, errorMessage, isConflict, StatusMessage } from './Feedback'

function ItemEditor({
  id,
  title,
  itemLabel,
  addLabel,
  help,
  values,
  onChange,
}: {
  id: string
  title: string
  itemLabel: string
  addLabel: string
  help: string
  values: string[]
  onChange: (values: string[]) => void
}) {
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
              <input
                ref={(element) => { inputs.current[index] = element }}
                id={`${id}-${index}`}
                value={value}
                onChange={(event) => onChange(values.map((item, itemIndex) => itemIndex === index ? event.target.value : item))}
                aria-label={`${itemLabel} ${index + 1}`}
                inputMode="email"
                autoCapitalize="none"
                spellCheck={false}
                required
              />
              <button
                type="button"
                className="secondary with-icon item-remove"
                aria-label={`Remove ${itemLabel.toLowerCase()} item ${index + 1}${value ? `: ${value}` : ''}`}
                onClick={() => onChange(values.filter((_item, itemIndex) => itemIndex !== index))}
              ><Trash2 size={16} aria-hidden="true" />Remove</button>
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
  const [policy, setPolicy] = useState<ManagedPolicy | null>(null)
  const [recipients, setRecipients] = useState<string[]>([])
  const [senders, setSenders] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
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

  if (!policy) return <section aria-label="Access &amp; safety"><StatusMessage message={error ? errorMessage(error) : 'Loading settings…'} error={Boolean(error)} />{error ? <button type="button" className="secondary" onClick={() => void reloadSettings()}>Reload settings</button> : null}</section>

  return (
    <section aria-label="Access &amp; safety">
      <StatusMessage message={notice} />
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error)} error /> : null}
      <ConflictNotice error={error} onReload={reloadSettings} />
      <form className="policy-form" onSubmit={(event) => {
        event.preventDefault()
        if (busy || isConflict(error)) return
        setBusy(true); setNotice(''); setError(null)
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
            setNotice('Safety settings saved.')
          } catch (caught) { setError(caught) } finally { setBusy(false) }
        })()
      }}>
        <div className="policy-grid">
          <section className="policy-group" aria-labelledby="default-permissions"><h2 id="default-permissions">Default permissions</h2><p className="hint">{grantSummary(policy.allowed_mutations)} · Used by accounts that inherit defaults.</p>
            <MutationGrants id="global-grants" value={policy.allowed_mutations} onChange={(grants) => setPolicy({ ...policy, allowed_mutations: grants })} />
          </section>
          <section className="policy-group" aria-labelledby="senders-recipients"><h2 id="senders-recipients">Senders &amp; recipients</h2>
            <ItemEditor id="allowed-recipients" title="Allowed recipients" itemLabel="Recipient" addLabel="Add recipient"
              help={recipients.length ? 'Use addresses or patterns such as *@example.com. * allows all recipients.' : 'Sending is off. Drafts without recipients are still allowed by their permission.'} values={recipients} onChange={setRecipients} />
            <ItemEditor id="allowed-senders" title="Allowed senders" itemLabel="Sender pattern" addLabel="Add sender pattern"
              help={senders.length ? 'Use addresses or patterns such as *@example.com.' : 'All senders can be read.'} values={senders} onChange={setSenders} />
          </section>
          <section className="policy-group checkbox-column" aria-labelledby="attachments-decryption"><h2 id="attachments-decryption">Attachments &amp; decryption</h2>
            <label><input type="checkbox" checked={policy.enable_attachment_download} onChange={(event) => setPolicy({ ...policy, enable_attachment_download: event.target.checked })} /> Allow attachments to be saved as files</label>
            <label><input type="checkbox" checked={policy.enable_attachment_content} onChange={(event) => setPolicy({ ...policy, enable_attachment_content: event.target.checked })} /> Allow attachments to be returned through MCP</label>
            <label><input type="checkbox" checked={policy.enable_pgp_decryption} onChange={(event) => setPolicy({ ...policy, enable_pgp_decryption: event.target.checked })} aria-describedby="pgp-scope" /> Decrypt PGP/MIME emails locally using GnuPG</label>
            <p id="pgp-scope" className="hint">For trusted local stdio clients.</p>
          </section>
          <section className="policy-group checkbox-column" aria-labelledby="policy-reporting"><h2 id="policy-reporting">Reporting</h2>
            <label><input type="checkbox" checked={policy.report_blocked_mutations} onChange={(event) => setPolicy({ ...policy, report_blocked_mutations: event.target.checked })} /> Report blocked email actions</label>
          </section>
        </div>
        <div className="button-row form-actions"><button className="with-icon" disabled={busy || isConflict(error)}><Save size={17} aria-hidden="true" />{busy ? 'Saving…' : 'Save safety settings'}</button></div>
      </form>
    </section>
  )
}
