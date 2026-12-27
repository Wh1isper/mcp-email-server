import { useEffect, useRef, useState } from 'react'
import { FolderOpen, Plus } from 'lucide-react'

import type { ManagementApi } from '../api'
import { useMessages } from '../i18n/messages'
import type { LocalAttachmentAccess } from '../types'
import { ItemEditor } from './ItemEditor'

export function AttachmentSourceMode({ id, value, onChange, globalAccess }: {
  id: string
  value: LocalAttachmentAccess | 'inherit'
  onChange: (mode: LocalAttachmentAccess | 'inherit') => void
  globalAccess?: LocalAttachmentAccess
}) {
  const m = useMessages()
  const labels = {
    disabled: m.localAttachmentsDisabled,
    restricted: m.localAttachmentsRestricted,
    unrestricted: m.localAttachmentsUnrestricted,
  }
  return (
    <div className="field">
      <label id={`${id}-label`} htmlFor={id}>{m.localAttachmentAccess}</label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value as typeof value)}>
        {globalAccess !== undefined ? <option value="inherit">{m.inheritsDefaults}</option> : null}
        <option value="disabled">{labels.disabled}</option>
        <option value="restricted">{labels.restricted}</option>
        {globalAccess === undefined ? <option value="unrestricted">{labels.unrestricted}</option> : null}
      </select>
      {globalAccess !== undefined ? <small>{m.localAttachmentGlobalMode(labels[globalAccess])}</small> : null}
    </div>
  )
}

type ChooseDirectory = ManagementApi['chooseAttachmentDirectory']

function DirectoryActions({ add, disabled, choose, suggestions }: {
  add: (path?: string) => void
  disabled: boolean
  choose?: ChooseDirectory
  suggestions: string[]
}) {
  const m = useMessages()
  const controls = useRef<HTMLDivElement>(null)
  const active = useRef<AbortController | null>(null)
  const [state, setState] = useState<'idle' | 'pending' | 'unavailable' | 'busy'>('idle')
  const cancel = () => { active.current?.abort(); active.current = null }
  useEffect(() => {
    const disclosure = controls.current?.closest('details')
    const onToggle = () => {
      if (disclosure?.open === false && active.current) { cancel(); setState('idle') }
    }
    disclosure?.addEventListener('toggle', onToggle)
    return () => { disclosure?.removeEventListener('toggle', onToggle); cancel() }
  }, [])

  const openPicker = async () => {
    if (!choose || active.current) return
    const controller = new AbortController()
    active.current = controller
    setState('pending')
    try {
      const result = await choose(controller.signal)
      if (controller.signal.aborted || controls.current?.closest('details:not([open])')) return
      if (result.status === 'selected') add(result.path)
      if (result.status === 'unavailable') add()
      setState(result.status === 'unavailable' || result.status === 'busy' ? result.status : 'idle')
    } catch {
      if (!controller.signal.aborted) { add(); setState('unavailable') }
    } finally {
      if (active.current === controller) active.current = null
    }
  }
  const native = choose && state !== 'unavailable'
  const enter = () => {
    if (active.current) { cancel(); setState('idle') }
    add()
  }
  return <div className="directory-actions" ref={controls}>
    <div className="button-row">
      {native ? <>
        <button className="secondary with-icon" type="button" disabled={disabled} aria-disabled={state === 'pending'}
          onClick={() => void openPicker()}><FolderOpen size={16} aria-hidden="true" />{m.chooseAttachmentDirectory}</button>
        <button className="text-button" type="button" disabled={disabled} onClick={enter}>{m.enterAttachmentDirectory}</button>
      </> : <button className="secondary with-icon" type="button" disabled={disabled}
        onClick={enter}><Plus size={16} aria-hidden="true" />{m.addAttachmentDirectory}</button>}
    </div>
    {suggestions.length ? <select className="directory-suggestions" aria-label={m.useGlobalAttachmentDirectory} value="" disabled={disabled}
      onChange={(event) => { if (event.target.value) { if (active.current) { cancel(); setState('idle') }; add(event.target.value) } }}>
      <option value="">{m.useGlobalAttachmentDirectory}</option>
      {suggestions.map((directory) => <option key={directory} value={directory}>{directory}</option>)}
    </select> : null}
    {state !== 'idle' ? <p className="hint" role="status">{m[state === 'pending' ? 'waitingForAttachmentDirectory' : state === 'busy' ? 'attachmentDirectoryPickerBusy' : 'attachmentDirectoryPickerUnavailable']}</p> : null}
  </div>
}

export function SourceDirectories({ id, value, onChange, choose, allowedDirectories = [] }: {
  id: string
  value: string[]
  onChange: (values: string[]) => void
  choose?: ChooseDirectory
  allowedDirectories?: string[]
}) {
  const m = useMessages()
  return <ItemEditor id={id} title={m.attachmentSourceDirectories} help={m.sourceDirectoriesHelp}
    itemLabel={(index) => `${m.attachmentDirectory} ${index}`} removeLabel={(index) => `${m.remove} ${m.attachmentDirectory} ${index}`}
    addLabel={m.addAttachmentDirectory} values={value} onChange={onChange} pathInput minimum={1} maximum={16}
    renderAdd={(props) => <DirectoryActions {...props} choose={choose} suggestions={allowedDirectories.filter((directory) => !value.includes(directory))} />} />
}
