import { useMessages, type Messages, type TextKey } from '../i18n/messages'
import type { MutationClass } from '../types'

export const ALL_MUTATIONS: MutationClass[] = ['draft', 'organize', 'delete', 'send', 'append']
const labels: Record<MutationClass, TextKey> = {
  draft: 'grantsDraft',
  organize: 'grantsOrganize',
  delete: 'grantsDelete',
  send: 'grantsSend',
  append: 'grantsAppend',
}
const shortLabels: Record<MutationClass, TextKey> = {
  draft: 'grantDraft',
  organize: 'grantOrganize',
  delete: 'grantDelete',
  send: 'grantSend',
  append: 'grantAppend',
}
const presets: Record<string, MutationClass[]> = {
  'read-write': ALL_MUTATIONS,
  readonly: [],
  'draft-assistant': ['draft'],
  organizer: ['draft', 'organize'],
}
const presetFor = (value: MutationClass[]) => Object.entries(presets).find(([, grants]) =>
  grants.length === value.length && grants.every((grant) => value.includes(grant)),
)?.[0] ?? 'custom'

export function grantSummary(grants: MutationClass[], m: Messages): string {
  return grants.length ? m.readPlusGrants(ALL_MUTATIONS.filter((grant) => grants.includes(grant)).map((grant) => m[shortLabels[grant]])) : m.readOnly
}

export function MutationGrants({ id, value, onChange, disabled = false }: {
  id: string
  value: MutationClass[]
  onChange: (value: MutationClass[]) => void
  disabled?: boolean
}) {
  const m = useMessages()
  return (
    <fieldset className="item-editor" disabled={disabled}>
      <legend className="sr-only">{m.emailPermissions}</legend>
      <label htmlFor={`${id}-preset`}>{m.permissionPreset}</label>
      <select id={`${id}-preset`} value={presetFor(value)} onChange={(event) => {
        const preset = presets[event.target.value]
        if (preset) onChange([...preset])
      }}>
        <option value="read-write">{m.readWrite}</option>
        <option value="readonly">{m.readOnly}</option>
        <option value="draft-assistant">{m.draftAssistant}</option>
        <option value="organizer">{m.organizer}</option>
        <option value="custom">{m.custom}</option>
      </select>
      <div className="checkbox-column">
        {ALL_MUTATIONS.map((grant) => <label key={grant}><input type="checkbox" checked={value.includes(grant)} onChange={(event) => onChange(ALL_MUTATIONS.filter((item) => item === grant ? event.target.checked : value.includes(item)))} />{m[labels[grant]]}</label>)}
      </div>
    </fieldset>
  )
}
