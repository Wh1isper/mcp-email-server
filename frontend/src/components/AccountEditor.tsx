import { useRef, useState } from 'react'
import { ArrowLeft, Plus, Trash2 } from 'lucide-react'

import { useMessages, type Notice } from '../i18n/messages'

import { ApiError, type ManagementApi } from '../api'
import { blankEndpoint, customProvider, mailSuggestion, outlookProvider, providerName, providerPresets, resolveProvider, type ProviderPreset } from '../providerPresets'
import { previewSentCopy } from '../sentCopy'
import type { SenderIdentity, AccountDetails, AccountInput, AccountTag, CatalogTarget, LocalAttachmentAccess, MutationClass } from '../types'
import { AttachmentSourceMode, SourceDirectories } from './SourceDirectories'
import { ConflictNotice, errorMessage, isConflict, StatusMessage } from './Feedback'
import { applyEndpointSuggestion, EndpointFields, endpointTouches, type EndpointSuggestionField, type EndpointTouches } from './EndpointFields'
import { grantSummary, MutationGrants } from './MutationGrants'
import { ProviderGuideLink } from './ProviderGuideLink'
import { ProviderIcon } from './ProviderIcons'
import { ValidatedForm, ValidatedInput } from './FormValidation'

interface SuggestionTouches {
  name: boolean
  full_name: boolean
  incoming: EndpointTouches
  outgoing: EndpointTouches
}

const displayNameFromEmail = (emailAddress: string): string => {
  const localPart = emailAddress.split('@', 1)[0]?.split('+', 1)[0] ?? ''
  return localPart
    .split(/[._-]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

const blankAccount = (): AccountInput => ({
  allowed_mutations: null,
  drafts_mailbox: null,
  allow_protocol_commands: false,
  name: '',
  full_name: '',
  email_address: '',
  save_to_sent: null,
  sent_folder_name: null,
  incoming: blankEndpoint(993),
  outgoing: null,
  tags: [],
  allowed_from_addresses: [],
})

const editableAccount = (current: AccountDetails): AccountInput => ({
  allowed_mutations: current.allowed_mutations ?? null,
  drafts_mailbox: current.drafts_mailbox ?? null,
  allow_protocol_commands: current.allow_protocol_commands ?? false,
  name: current.name,
  full_name: current.full_name,
  email_address: current.email_address,
  save_to_sent: current.save_to_sent,
  sent_folder_name: current.sent_folder_name,
  incoming: current.incoming,
  outgoing: current.outgoing,
  allowed_from_addresses: current.allowed_from_addresses ?? [],
  tags: current.tags.map((tag) => ({ ...tag })),
})

const blankTag = (): AccountTag => ({ name: '', keyword: '', description: '', writable: false })

function SenderEditor({ entries, onChange }: { entries: SenderIdentity[]; onChange: (entries: SenderIdentity[]) => void }) {
  const m = useMessages()
  const update = (index: number, patch: Partial<SenderIdentity>) => onChange(entries.map((entry, i) => i === index ? { ...entry, ...patch } : entry))
  return (
    <section className="details-body sender-editor" aria-label={m.senderAddresses}>
      <h2>{m.senderAddresses}</h2>
      <p>{m.senderAddressesHelp}</p>
      {entries.map((entry, index) => (
        <div className="sender-row" key={index}>
          <div className="field"><label htmlFor={`sender-address-${index}`}>{m.addressOrPattern}</label><ValidatedInput id={`sender-address-${index}`} value={entry.address} required autoCapitalize="none" spellCheck={false} placeholder="support@example.com" onChange={(event) => update(index, { address: event.target.value })} /></div>
          <div className="field"><label htmlFor={`sender-name-${index}`}>{m.optionalDisplayName}</label><ValidatedInput id={`sender-name-${index}`} disabled={entry.full_name === ''} value={entry.full_name ?? ''} onChange={(event) => update(index, { full_name: event.target.value || null })} /></div>
          <button type="button" className="secondary" aria-label={m.removeSenderAddress(index + 1)} onClick={() => onChange(entries.filter((_, i) => i !== index))}><Trash2 size={16} aria-hidden="true" /></button>
          <label className="field-checkbox sender-bare"><input type="checkbox" checked={entry.full_name === ''} onChange={(event) => update(index, { full_name: event.target.checked ? '' : null })} />{m.omitDisplayName}</label>
        </div>
      ))}
      <button type="button" className="secondary with-icon" onClick={() => onChange([...entries, { address: '', full_name: null }])}><Plus size={16} aria-hidden="true" />{m.addSenderAddress}</button>
    </section>
  )
}

function TagEditor({ tags, onChange }: { tags: AccountTag[]; onChange: (tags: AccountTag[]) => void }) {
  const m = useMessages()
  const update = <K extends keyof AccountTag>(index: number, key: K, value: AccountTag[K]) => {
    onChange(tags.map((tag, tagIndex) => tagIndex === index ? { ...tag, [key]: value } : tag))
  }

  return (
    <div className="details-body tag-editor">
      {tags.length ? (
        <div className="tag-list">
          {tags.map((tag, index) => (
            <fieldset className="tag-row" key={`tag-${index}`}>
              <legend>{m.tag(index + 1)}</legend>
              <div className="field"><label htmlFor={`tag-name-${index}`}>{m.name}</label><ValidatedInput id={`tag-name-${index}`} aria-label={m.tagName(index + 1)} value={tag.name} onChange={(event) => update(index, 'name', event.target.value)} required /></div>
              <div className="field"><label htmlFor={`tag-keyword-${index}`}>{m.imapKeyword}</label><ValidatedInput id={`tag-keyword-${index}`} aria-label={m.tagKeyword(index + 1)} value={tag.keyword} onChange={(event) => update(index, 'keyword', event.target.value)} required autoCapitalize="none" spellCheck={false} /></div>
              <div className="field tag-description"><label htmlFor={`tag-description-${index}`}>{m.optionalDescription}</label><ValidatedInput id={`tag-description-${index}`} aria-label={m.tagDescription(index + 1)} value={tag.description} onChange={(event) => update(index, 'description', event.target.value)} /></div>
              <div className="tag-row-actions">
                <label className="field-checkbox"><input type="checkbox" checked={tag.writable} onChange={(event) => update(index, 'writable', event.target.checked)} /> {m.writableThroughMcp}</label>
                <button type="button" className="secondary with-icon" aria-label={m.removeTag(index + 1, tag.name)} onClick={() => onChange(tags.filter((_tag, tagIndex) => tagIndex !== index))}><Trash2 size={16} aria-hidden="true" />{m.remove}</button>
              </div>
            </fieldset>
          ))}
        </div>
      ) : null}
      <button type="button" className="secondary with-icon tag-add" onClick={() => onChange([...tags, blankTag()])}><Plus size={16} aria-hidden="true" />{m.addTag}</button>
    </div>
  )
}

export function AccountEditor({
  api,
  current,
  catalogRevision,
  globalGrants,
  globalAttachmentAccess,
  globalAttachmentDirectories,
  canChooseDirectory,
  target,
  onSaved,
  onCancel,
  onReload,
}: {
  api: ManagementApi
  current: AccountDetails | null
  catalogRevision: number
  globalGrants: MutationClass[]
  globalAttachmentAccess: LocalAttachmentAccess
  globalAttachmentDirectories?: string[]
  canChooseDirectory?: boolean
  target: CatalogTarget
  onSaved: (message: Notice) => Promise<void>
  onCancel: () => void
  onReload: () => Promise<void>
}) {
  const m = useMessages()
  const [input, setInput] = useState<AccountInput>(() => current ? editableAccount(current) : blankAccount())
  const [attachmentDirectories, setAttachmentDirectories] = useState(current?.attachment_source_directories ?? [])
  const [attachmentAccess, setAttachmentAccess] = useState<'inherit' | 'disabled' | 'restricted'>(() => (
    current?.attachment_source_directories == null ? 'inherit' : current.attachment_source_directories.length ? 'restricted' : 'disabled'
  ))
  const [incomingSecret, setIncomingSecret] = useState('')
  const [outgoingSecret, setOutgoingSecret] = useState('')
  const [touches, setTouches] = useState<SuggestionTouches>(() => ({
    name: current !== null,
    full_name: current !== null,
    incoming: {
      ...endpointTouches(current !== null),
      user_name: current !== null && current.incoming.user_name !== current.email_address,
    },
    outgoing: {
      ...endpointTouches(current !== null),
      user_name: current !== null && current.outgoing !== null && current.outgoing.user_name !== current.email_address,
    },
  }))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [explicitProvider, setExplicitProvider] = useState<ProviderPreset | null>(null)
  const [confirmedCustom, setConfirmedCustom] = useState(false)
  const [permissionsOpen, setPermissionsOpen] = useState(false)
  const incomingDetailsRef = useRef<HTMLDetailsElement>(null)
  const setupDetailsRef = useRef<HTMLDetailsElement>(null)
  const accountNameRef = useRef<HTMLInputElement>(null)

  const update = <K extends keyof AccountInput>(key: K, value: AccountInput[K]) => setInput((old) => ({ ...old, [key]: value }))
  const touchEndpoint = (role: 'incoming' | 'outgoing', field: EndpointSuggestionField) => {
    setTouches((old) => ({ ...old, [role]: { ...old[role], [field]: true } }))
  }
  const editing = current !== null
  const editProvider = editing ? resolveProvider(input.email_address, input.incoming) : undefined
  const suggestion = mailSuggestion(input.email_address, editProvider ?? explicitProvider)
  const activeProvider = suggestion.provider ?? (confirmedCustom ? customProvider : undefined)
  const expandIncoming = () => {
    if (incomingDetailsRef.current) incomingDetailsRef.current.open = true
  }
  const suggestedEndpoints = (old: AccountInput, next: ReturnType<typeof mailSuggestion>) => ({
    incoming: applyEndpointSuggestion(old.incoming, next.incoming, touches.incoming),
    outgoing: old.outgoing ? applyEndpointSuggestion(old.outgoing, next.outgoing, touches.outgoing) : null,
  })
  const selectProvider = (provider: ProviderPreset) => {
    setExplicitProvider(provider)
    setInput((old) => ({ ...old, ...suggestedEndpoints(old, mailSuggestion(old.email_address, provider)) }))
    if (provider.autoExpandIncoming) expandIncoming()
  }
  const updateEmail = (emailAddress: string) => {
    const next = mailSuggestion(emailAddress, explicitProvider)
    if (editing) {
      // Only new Bridge connections require typing a username from scratch.
      next.incoming.user_name = emailAddress
      next.outgoing.user_name = emailAddress
    }
    setConfirmedCustom(false)
    if (!editing && !explicitProvider && next.provider?.autoExpandIncoming && next.provider !== suggestion.provider) expandIncoming()
    setInput((old) => {
      const localPart = emailAddress.includes('@') ? emailAddress.split('@', 1)[0] ?? '' : ''
      return {
        ...old,
        ...suggestedEndpoints(old, next),
        email_address: emailAddress,
        name: touches.name ? old.name : localPart,
        full_name: touches.full_name ? old.full_name : displayNameFromEmail(emailAddress),
      }
    })
  }
  const confirmEmail = () => {
    if (!editing && !suggestion.provider && !suggestion.requiresOAuth && suggestion.hasDomain) {
      setConfirmedCustom(true)
      expandIncoming()
    }
  }
  const addingOutgoingBlocked = Boolean(current && current.outgoing === null && current.enabled)
  const removingOutgoingBlocked = Boolean(
    current
    && current.outgoing !== null
    && current.outgoing_binding !== null
    && current.outgoing_binding !== 'MISSING',
  )
  const sent = current && current.incoming === input.incoming && current.outgoing === input.outgoing
    && current.sent_folder_name === input.sent_folder_name && current.save_to_sent === input.save_to_sent
    ? current : previewSentCopy(input)
  const outgoingToggleDisabled = addingOutgoingBlocked || removingOutgoingBlocked
  const configuredGrants = input.allowed_mutations ?? globalGrants

  return (
    <ValidatedForm
      className="panel account-editor"
      onSubmit={(event) => {
        event.preventDefault()
        if (busy || isConflict(error)) return
        setBusy(true)
        setError(null)
        void (async () => {
          try {
            const request = { ...input, attachment_source_directories: attachmentAccess === 'inherit' ? null : attachmentAccess === 'disabled' ? [] : attachmentDirectories }
            if (current) {
              const addingOutgoing = current.outgoing === null && input.outgoing !== null
              const removingOutgoing = current.outgoing !== null && input.outgoing === null
              await api.updateAccount(current.name, { ...request, expected_revision: current.revision }, target)
              await onSaved(addingOutgoing
                ? 'smtpAdded'
                : removingOutgoing
                  ? 'outgoingDisabled'
                  : 'accountSaved')
            } else {
              const result = await api.createAccount(request, {
                incoming: incomingSecret,
                outgoing: input.outgoing ? outgoingSecret : null,
              }, catalogRevision, target)
              setIncomingSecret('')
              setOutgoingSecret('')
              const attention = [result.incoming, result.outgoing].filter(
                (outcome) => outcome && (outcome.state !== 'active' || outcome.cleanup_required > 0),
              )
              await onSaved(attention.length
                ? 'accountAddedWithCleanup'
                : 'accountAdded')
            }
          } catch (caught) {
            setError(caught)
            if (caught instanceof ApiError && caught.category === 'account_name_exists') {
              if (setupDetailsRef.current) setupDetailsRef.current.open = true
              accountNameRef.current?.focus()
            }
          } finally {
            setIncomingSecret('')
            setOutgoingSecret('')
            setBusy(false)
          }
        })()
      }}
    >
      <div className="editor-heading">
        <button type="button" className="text-button with-icon" onClick={onCancel} disabled={busy}><ArrowLeft size={17} aria-hidden="true" />{m.accounts}</button>
        <h1>{editing ? m.editAccount : m.addAccount}</h1>
      </div>
      {error && !isConflict(error) ? <StatusMessage message={errorMessage(error, m)} error /> : null}
      <ConflictNotice error={error} onReload={onReload} />

      {!editing ? (
        <div className="provider-picker" role="group" aria-label={m.mailProvider}>
          <div className="provider-grid">
            {providerPresets.map((provider) => (
              <button key={provider.id} type="button" className="provider-choice" aria-pressed={activeProvider?.id === provider.id} onClick={() => selectProvider(provider)}>
                <span className="provider-icon-well"><ProviderIcon provider={provider.id} /></span>{providerName(provider, m)}
              </button>
            ))}
          </div>
          <div className="provider-secondary">
            <button type="button" className="provider-choice" aria-pressed={activeProvider?.id === 'custom'} onClick={() => selectProvider(customProvider)}>
              <span className="provider-icon-well"><ProviderIcon provider="custom" /></span>{providerName(customProvider, m)}
            </button>
            <ProviderGuideLink provider={outlookProvider}>Outlook / M365 (OAuth2)</ProviderGuideLink>
          </div>
        </div>
      ) : null}
      <div className="form-grid primary-fields">
        <div className="field"><label htmlFor="email-address">{m.emailAddress}</label><ValidatedInput id="email-address" type="email" value={input.email_address} onChange={(event) => updateEmail(event.target.value)} onBlur={confirmEmail} required maxLength={320} autoComplete="email" inputMode="email" autoCapitalize="none" spellCheck={false} placeholder="you@example.com" /></div>
        {!editing ? <div className="field"><label htmlFor="incoming-secret">{m.passwordOrAppPassword}</label><ValidatedInput id="incoming-secret" type="password" autoComplete="current-password" value={incomingSecret} onChange={(event) => setIncomingSecret(event.target.value)} placeholder={m[(activeProvider ?? customProvider).placeholder]} aria-describedby={activeProvider ? 'provider-credential-hint' : undefined} required /></div> : null}
      </div>
      {editing ? (
        <div className="provider-edit-guide">
          {suggestion.requiresOAuth ? <ProviderGuideLink provider={outlookProvider}>{m.outlookGuide}</ProviderGuideLink>
            : <ProviderGuideLink provider={editProvider ?? customProvider}>{editProvider ? m.providerGuide(providerName(editProvider, m)) : m.providerSetup}</ProviderGuideLink>}
        </div>
      ) : suggestion.requiresOAuth ? (
        <div className="provider-context provider-note">
          <p>{m.outlookOAuthRequired}</p>
          <ProviderGuideLink provider={outlookProvider}>{m.setupGuide}</ProviderGuideLink>
        </div>
      ) : activeProvider ? (
        <div className="provider-context">
          <span className="provider-icon-well"><ProviderIcon provider={activeProvider.id} /></span>
          <p id="provider-credential-hint">{m[activeProvider.credHint]}</p>
          <ProviderGuideLink provider={activeProvider}>{m.setupGuide}</ProviderGuideLink>
        </div>
      ) : null}

      <div className="editor-sections">
        <details ref={incomingDetailsRef} className="setup-details">
          <summary>{m.incomingServer}</summary>
          <div className="details-body"><EndpointFields id="incoming" value={input.incoming} portTouched={touches.incoming.port} onChange={(value, field) => { touchEndpoint('incoming', field); update('incoming', value) }} /></div>
        </details>
        <details className="setup-details" open={current?.save_to_sent === true && !current.default_save_to_sent}>
          <summary>{m.outgoingMailSmtp}</summary>
          <div className="details-body">
            <label className="field-checkbox"><input type="checkbox" checked={input.outgoing !== null} disabled={outgoingToggleDisabled} onChange={(event) => {
              if (!event.target.checked) setOutgoingSecret('')
              if (event.target.checked) setTouches((old) => ({ ...old, outgoing: endpointTouches(false) }))
              update('outgoing', event.target.checked ? suggestion.outgoing : null)
            }} /> {m.enableSending}</label>
            {addingOutgoingBlocked ? <p className="hint">{m.pauseToAddOutgoing}</p> : null}
            {removingOutgoingBlocked ? <p className="hint">{m.removeOutgoingPasswordFirst}</p> : null}
            {input.outgoing ? (
              <>
                <EndpointFields id="outgoing" value={input.outgoing} portTouched={touches.outgoing.port} onChange={(value, field) => { touchEndpoint('outgoing', field); update('outgoing', value) }} />
                {!editing ? <div className="field"><label htmlFor="outgoing-secret">{m.outgoingPassword}</label><ValidatedInput id="outgoing-secret" type="password" autoComplete="current-password" value={outgoingSecret} onChange={(event) => setOutgoingSecret(event.target.value)} required /></div> : current.outgoing === null ? <p className="hint">{m.addOutgoingPasswordAfterSave}</p> : null}
                <fieldset className="sent-copy">
                  <legend>{m.saveToSent}</legend>
                  <div className="sent-choices">
                    <label><input type="radio" name="sent-copy" checked={input.save_to_sent === null} onChange={() => update('save_to_sent', null)} />{m.sentDefault} ({sent.default_save_to_sent ? m.on : m.off})</label>
                    <label><input type="radio" name="sent-copy" checked={input.save_to_sent === true} onChange={() => update('save_to_sent', true)} />{m.sentAlways}</label>
                    <label><input type="radio" name="sent-copy" checked={input.save_to_sent === false} onChange={() => update('save_to_sent', false)} />{m.off}</label>
                  </div>
                  <p aria-live="polite">{sent.save_to_sent_default_reason === 'provider_auto_saves'
                    ? m.sentProvider(input.outgoing.host.trim().toLowerCase())
                    : sent.save_to_sent_default_reason === 'custom_sent_folder' ? m.sentCustom : m.sentApp}</p>
                  <p className="hint">{m.sentBcc}</p>
                  {current?.save_to_sent === true && input.save_to_sent === true && !sent.default_save_to_sent ? (
                    <div className="warning">{m.sentDuplicate} <button type="button" className="secondary" onClick={() => update('save_to_sent', null)}>{m.sentReset}</button></div>
                  ) : null}
                </fieldset>
                {sent.effective_save_to_sent ? <div className="field"><label htmlFor="sent-folder">{m.sentFolder}</label><ValidatedInput id="sent-folder" value={input.sent_folder_name ?? ''} onChange={(event) => update('sent_folder_name', event.target.value || null)} maxLength={255} placeholder={m.chooseAutomatically} /></div> : null}
              </>
            ) : null}
          </div>
        </details>
        <details ref={setupDetailsRef} className="setup-details">
          <summary>{m.accountDetails}</summary>
          <div className="details-body form-grid">
            <div className="field"><label htmlFor="account-name">{m.accountNickname}</label><ValidatedInput ref={accountNameRef} id="account-name" value={input.name} onChange={(event) => { setTouches((old) => ({ ...old, name: true })); update('name', event.target.value) }} required maxLength={100} autoComplete="off" autoCapitalize="none" spellCheck={false} /><small>{m.nicknameHelp}</small></div>
            <div className="field"><label htmlFor="full-name">{m.nameOnSentMail}</label><ValidatedInput id="full-name" value={input.full_name} onChange={(event) => { setTouches((old) => ({ ...old, full_name: true })); update('full_name', event.target.value) }} required maxLength={200} autoComplete="name" /></div>
          </div>
          <SenderEditor entries={input.allowed_from_addresses} onChange={(entries) => update('allowed_from_addresses', entries)} />
        </details>
        <details className="setup-details" open={permissionsOpen} onToggle={(event) => setPermissionsOpen(event.currentTarget.open)}>
          <summary>{m.permissionsAndTags}</summary>
          <div className="details-body">
            <div className="permission-summary"><p>{input.allowed_mutations == null ? m.inheritsDefaults : m.accountOverride} · {grantSummary(configuredGrants, m)}</p><button type="button" className="secondary" onClick={() => update('allowed_mutations', input.allowed_mutations == null ? [...globalGrants] : null)}>{input.allowed_mutations == null ? m.customize : m.useDefaults}</button></div>
            {input.allowed_mutations != null ? <MutationGrants id="account-grants" value={input.allowed_mutations} onChange={(grants) => update('allowed_mutations', grants)} /> : null}
            <div className="field"><label htmlFor="drafts-mailbox">{m.draftsMailbox}</label><ValidatedInput id="drafts-mailbox" value={input.drafts_mailbox ?? ''} onChange={(event) => update('drafts_mailbox', event.target.value || null)} maxLength={1000} placeholder={m.chooseAutomatically} /></div>
            <div className="attachment-source-settings">
              <AttachmentSourceMode id="account-attachment-access" value={attachmentAccess} globalAccess={globalAttachmentAccess}
                onChange={(access) => setAttachmentAccess(access as typeof attachmentAccess)} />
              <p className="hint">{m.accountSourceDirectoriesHelp}</p>
              {attachmentAccess === 'restricted' ? <SourceDirectories id="account-source-directories" choose={canChooseDirectory ? api.chooseAttachmentDirectory : undefined}
                allowedDirectories={globalAttachmentDirectories} value={attachmentDirectories} onChange={setAttachmentDirectories} /> : null}
            </div>
            <div className="permission-block">
              <label className="field-checkbox"><input type="checkbox" checked={input.allow_protocol_commands ?? false} onChange={(event) => update('allow_protocol_commands', event.target.checked)} aria-describedby="protocol-impact" /> {m.allowProtocolCommands}</label>
              <p id="protocol-impact" className="hint">{m.protocolImpact}</p>
            </div>
            <div className="permission-block"><h2>{m.emailTags}</h2><TagEditor tags={input.tags} onChange={(next) => update('tags', next)} /></div>
          </div>
        </details>
      </div>
      <div className="button-row form-actions"><button disabled={busy || isConflict(error)}>{busy ? m.saving : editing ? m.saveChanges : m.addAccount}</button><button type="button" className="secondary" onClick={onCancel} disabled={busy}>{m.cancel}</button></div>
    </ValidatedForm>
  )
}
