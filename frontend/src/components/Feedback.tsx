import { useId, useState } from 'react'
import { ApiError, RevisionConflictError } from '../api'
import { useMessages, type Messages, type TextKey } from '../i18n/messages'

const API_ERROR_KEYS: ReadonlyMap<string, TextKey> = new Map([
  ['account_limit_reached', 'accountLimitError'],
  ['account_name_exists', 'accountNameExistsError'],
  ['bootstrap_unavailable', 'bootstrapUnavailableError'],
  ['catalog_not_configured', 'catalogNotConfiguredError'],
  ['catalog_unavailable', 'catalogUnavailableError'],
  ['conflict', 'conflictError'],
  ['credential_store_unavailable', 'credentialStoreUnavailableError'],
  ['host_rejected', 'hostRejectedError'],
  ['import_credential_conflict', 'importCredentialConflictError'],
  ['import_preview_stale', 'importStaleError'],
  ['import_target_changed', 'importTargetChangedError'],
  ['internal_error', 'internalError'],
  ['invalid_input', 'invalidInputError'],
  ['invalid_request', 'invalidInputError'],
  ['management_error', 'managementError'],
  ['origin_rejected', 'originRejectedError'],
  ['request_context_rejected', 'originRejectedError'],
  ['csrf_rejected', 'invalidProtocolRequestError'],
  ['json_required', 'invalidProtocolRequestError'],
  ['not_found', 'invalidProtocolRequestError'],
  ['request_too_large', 'requestTooLargeError'],
  ['request_failed', 'requestFailedError'],
  ['storage_unavailable', 'storageUnavailableError'],
  ['response_too_large', 'responseTooLargeError'],
  ['bootstrap_rejected', 'bootstrapRejectedError'],
  ['session_required', 'sessionRequiredError'],
])

export class UiError extends Error {
  constructor(readonly textKey: TextKey) { super(textKey) }
}

export const errorMessage = (error: unknown, m: Messages): string => {
  if (error instanceof UiError) return m[error.textKey]
  if (error instanceof ApiError) return m[API_ERROR_KEYS.get(error.category) ?? 'requestFailedError']
  return m.unexpectedError
}

const accountProblem = (problem: string, category: string): { account: string; role: 'incoming' | 'outgoing' } | null => {
  const prefix = `${category}:`
  if (!problem.startsWith(prefix)) return null
  const role = problem.endsWith(':outgoing') ? 'outgoing' : problem.endsWith(':incoming') ? 'incoming' : null
  if (!role) return null
  const account = problem.slice(prefix.length, -(role.length + 1))
  return account ? { account, role } : null
}

export const problemMessage = (problem: string, m: Messages): string => {
  if (problem === 'no_enabled_account') return m.noEnabledAccount
  const incomplete = accountProblem(problem, 'account_incomplete')
  if (incomplete) return m.accountIncomplete(incomplete.account, incomplete.role === 'outgoing' ? m.outgoingMail : m.incomingMail)
  const unavailable = accountProblem(problem, 'active_secret_unavailable')
  if (unavailable) return m.activeSecretUnavailable(unavailable.account, unavailable.role === 'outgoing' ? m.outgoingMail : m.incomingMail)
  return m.reviewAccountSetup
}

const summaryKeys: ReadonlyMap<string, TextKey> = new Map([
  ['name', 'accountName'],
  ['email_address', 'emailAddress'],
  ['revision', 'accountVersion'],
  ['enabled', 'accountActive'],
  ['has_outgoing', 'outgoingMailSmtp'],
  ['allow_protocol_commands', 'allowProtocolCommands'],
  ['bootstrap_revision', 'setupVersion'],
  ['report', 'settingsVersion'],
  ['mode', 'settingsSource'],
  ['running_mode', 'activeSettingsSource'],
  ['selected_catalog', 'settingsFile'],
  ['running_catalog', 'activeSettingsFile'],
  ['restart_required', 'restartRequired'],
])

const summaryValue = (key: string, value: unknown, m: Messages): string | null => {
  if (key === 'report') {
    return value && typeof value === 'object' && 'catalog_revision' in value && typeof value.catalog_revision === 'number'
      ? String(value.catalog_revision) : null
  }
  if ((key === 'mode' || key === 'running_mode') && value === 'legacy') return m.previousSettings
  if ((key === 'mode' || key === 'running_mode') && value === 'managed') return m.newAccountSettings
  if (typeof value === 'boolean') return value ? m.on : m.off
  if (typeof value === 'string' || typeof value === 'number') return String(value)
  return null
}

export function StatusMessage({ message, error = false }: { message: string; error?: boolean }) {
  if (!message) return null
  return (
    <p className={error ? 'message message-error' : 'message'} role={error ? 'alert' : 'status'}>
      {message}
    </p>
  )
}

export const isConflict = (error: unknown): error is RevisionConflictError => error instanceof RevisionConflictError

export function ConflictNotice({ error, onReload }: { error: unknown; onReload: () => Promise<unknown> }) {
  const m = useMessages()
  const headingId = useId()
  const [reloading, setReloading] = useState(false)
  if (!isConflict(error)) return null
  return (
    <section className="conflict" role="alert" aria-labelledby={headingId}>
      <h3 id={headingId}>{m.settingsChangedElsewhere}</h3>
      <p>{m.reloadToReview}</p>
      <dl>
        {Array.from(summaryKeys, ([key, label]) => {
          const value = summaryValue(key, error.current[key], m)
          return value === null ? null : (
            <div key={key}><dt>{m[label]}</dt><dd>{value}</dd></div>
          )
        })}
      </dl>
      <button type="button" className="secondary" disabled={reloading} onClick={() => {
        setReloading(true)
        void onReload().finally(() => setReloading(false))
      }}>{reloading ? m.reloading : m.reloadSettings}</button>
    </section>
  )
}
