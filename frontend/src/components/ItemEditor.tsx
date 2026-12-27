import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react'
import { Plus, Trash2 } from 'lucide-react'

import { useMessages } from '../i18n/messages'
import { ValidatedInput } from './FormValidation'

export function ItemEditor({
  id,
  title,
  itemLabel,
  removeLabel,
  addLabel,
  help,
  values,
  onChange,
  pathInput = false,
  minimum = 0,
  maximum,
  renderAdd,
}: {
  id: string
  title: string
  itemLabel: (index: number) => string
  removeLabel: (index: number, value: string) => string
  addLabel: string
  help: string
  values: string[]
  onChange: (values: string[]) => void
  pathInput?: boolean
  minimum?: number
  maximum?: number
  renderAdd?: (props: { add: (value?: string) => void; disabled: boolean }) => ReactNode
}) {
  const m = useMessages()
  const inputs = useRef<Array<HTMLInputElement | null>>([])
  const pendingFocus = useRef<number | null>(null)
  const addButton = useRef<HTMLButtonElement>(null)
  const rows = values.length || !minimum ? values : ['']
  const latest = useRef({ rows, onChange })
  useLayoutEffect(() => { latest.current = { rows, onChange } })

  useEffect(() => {
    if (pendingFocus.current === null) return
    const target = inputs.current[pendingFocus.current] ?? addButton.current
    target?.focus()
    pendingFocus.current = null
  }, [values])

  const emptyRow = (items: string[]) => pathInput ? items.findIndex((item) => !item.trim()) : -1
  const add = (value?: string) => {
    // A picker can finish after the user edited another row.
    const { rows: current, onChange: change } = latest.current
    if (value !== undefined && current.includes(value)) return
    const empty = emptyRow(current)
    if (empty !== -1) {
      if (value === undefined) inputs.current[empty]?.focus()
      else change(current.map((item, index) => index === empty ? value : item))
      return
    }
    if (maximum !== undefined && current.length >= maximum) return
    if (value === undefined) pendingFocus.current = current.length
    change([...current, value ?? ''])
  }
  const addDisabled = maximum !== undefined && rows.length >= maximum && emptyRow(rows) === -1

  return (
    <fieldset className={pathInput ? 'item-editor path-editor' : 'item-editor'} aria-describedby={`${id}-help`}>
      <legend>{title}</legend>
      <small id={`${id}-help`}>{help}</small>
      {rows.length ? (
        <div className="item-list">
          {rows.map((value, index) => {
            const input = (
              <ValidatedInput
                ref={(element) => { inputs.current[index] = element }}
                id={`${id}-${index}`}
                value={value}
                onChange={(event) => onChange(rows.map((item, itemIndex) => itemIndex === index ? event.target.value : item))}
                aria-label={itemLabel(index + 1)}
                inputMode={pathInput ? 'text' : 'email'}
                maxLength={pathInput ? 4096 : undefined}
                pattern={pathInput ? String.raw`.*\S.*` : undefined}
                autoCapitalize="none"
                spellCheck={false}
                required
              />
            )
            return <div className="item-row" key={`${id}-${index}`}>
              {pathInput ? <div className="item-path">
                {value ? <span className="path-value" aria-hidden="true">{value}</span> : null}
                {input}
              </div> : input}
              <button
                type="button"
                className="secondary with-icon item-remove"
                aria-label={removeLabel(index + 1, value)}
                onClick={() => {
                  const remaining = rows.filter((_item, itemIndex) => itemIndex !== index)
                  pendingFocus.current = remaining.length || minimum ? Math.max(0, Math.min(index, remaining.length - 1)) : -1
                  onChange(remaining)
                }}
              ><Trash2 size={16} aria-hidden="true" /><span>{m.remove}</span></button>
            </div>
          })}
        </div>
      ) : null}
      {renderAdd ? renderAdd({ add, disabled: addDisabled }) : (
        <button type="button" className="secondary with-icon item-add" ref={addButton} disabled={addDisabled} onClick={() => add()}><Plus size={16} aria-hidden="true" />{addLabel}</button>
      )}
    </fieldset>
  )
}
