import { createContext, useContext, useLayoutEffect, useRef, useState, type ComponentProps, type FormEvent } from 'react'

import { useMessages } from '../i18n/messages'

type ValidationKey = 'validationRequired' | 'validationEmail' | 'validationPort' | 'validationField'
const ValidationContext = createContext<{ fieldId: string; key: ValidationKey } | null>(null)

const validationKey = (field: HTMLInputElement): ValidationKey => {
  if (field.validity.valueMissing) return 'validationRequired'
  if (field.type === 'email' && field.validity.typeMismatch) return 'validationEmail'
  if (field.type === 'number') return 'validationPort'
  return 'validationField'
}

export function ValidatedForm(props: Omit<ComponentProps<'form'>, 'ref' | 'onInvalid'>) {
  const formRef = useRef<HTMLFormElement>(null)
  const [validation, setValidation] = useState<{ fieldId: string; key: ValidationKey } | null>(null)

  // Recheck the browser's validity after committing input edits, preset
  // suggestions or conditional fields. Update only when the visible error changes.
  useLayoutEffect(() => {
    if (!validation) return
    const field = formRef.current?.elements.namedItem(validation.fieldId)
    if (!(field instanceof HTMLInputElement) || !field.willValidate || field.validity.valid) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- Sync native validity after the input commits.
      setValidation(null)
    } else {
      const key = validationKey(field)
      if (key !== validation.key) setValidation({ fieldId: field.id, key })
    }
  }, [props.children, validation])

  const onInvalid = (event: FormEvent<HTMLFormElement>) => {
    const field = event.target
    if (!(field instanceof HTMLInputElement)) return
    // Native constraints still block submission. Show the first error inline so
    // the message follows the app language rather than the browser language.
    event.preventDefault()
    const firstInvalid = Array.from(event.currentTarget.elements).find(
      (input) => input instanceof HTMLInputElement && input.willValidate && !input.validity.valid,
    )
    if (firstInvalid !== field) return

    for (let parent = field.parentElement; parent; parent = parent.parentElement) {
      if (parent instanceof HTMLDetailsElement) parent.open = true
    }
    setValidation({ fieldId: field.id, key: validationKey(field) })
    field.focus()
  }

  return (
    <ValidationContext.Provider value={validation}>
      <form {...props} ref={formRef} onInvalid={onInvalid} />
    </ValidationContext.Provider>
  )
}

export function ValidatedInput({ id, 'aria-describedby': describedBy, ...props }: ComponentProps<'input'> & { id: string }) {
  const m = useMessages()
  const validation = useContext(ValidationContext)
  const error = validation?.fieldId === id ? m[validation.key] : null
  const errorId = `${id}-error`
  return (
    <>
      <input {...props} id={id} aria-invalid={error ? true : props['aria-invalid']}
        aria-describedby={error ? [describedBy, errorId].filter(Boolean).join(' ') : describedBy} />
      {error ? <small id={errorId} className="field-error" role="alert">{error}</small> : null}
    </>
  )
}
