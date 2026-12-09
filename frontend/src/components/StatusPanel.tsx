import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Import, Plus, Power, RefreshCw, RotateCcw } from 'lucide-react'

import type { ManagementApi } from '../api'
import type { ManagementStatus } from '../types'
import { ConflictNotice, errorMessage, isConflict, problemMessage, StatusMessage } from './Feedback'

interface StatusPanelProps {
  api: ManagementApi
  refreshKey?: number
  catalogRevisionHint?: number | null
  onStatusChange?: (status: ManagementStatus) => void
  onNavigate?: (view: 'accounts' | 'settings') => void
  children?: (setupDetails: ReactNode, reloadStatus: () => Promise<ManagementStatus | null>) => ReactNode
}

const legacyHasContent = (status: ManagementStatus): boolean => Boolean(
  status.legacy_source
  && (
    status.legacy_source.account_count > 0
    || status.legacy_source.unsupported_provider_count > 0
    || status.legacy_source.policy_customized
  ),
)

const modeLabel = (mode: ManagementStatus['mode']): string => mode === 'managed' ? 'New account settings' : 'Previous settings'

export function StatusPanel({ api, refreshKey = 0, catalogRevisionHint = null, onStatusChange, onNavigate, children }: StatusPanelProps) {
  const [status, setStatus] = useState<ManagementStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState<unknown>(null)
  const autoAttemptedRevision = useRef<number | null>(null)
  const catalogRevisionHintRef = useRef<number | null>(null)
  const loadSequence = useRef(0)

  const load = useCallback(async () => {
    const sequence = ++loadSequence.current
    try {
      const next = await api.status()
      if (sequence !== loadSequence.current) return null
      const hint = catalogRevisionHintRef.current
      const resolved = hint !== null && next.report && hint > next.report.catalog_revision
        ? { ...next, report: { ...next.report, catalog_revision: hint } }
        : next
      setStatus(resolved)
      onStatusChange?.(resolved)
      setError(null)
      return resolved
    } catch (caught) {
      if (sequence === loadSequence.current) setError(caught)
      return null
    }
  }, [api, onStatusChange])

  useEffect(() => {
    setNotice('')
    void load()
  }, [load, refreshKey])
  useEffect(() => {
    catalogRevisionHintRef.current = catalogRevisionHint
    if (catalogRevisionHint === null) return
    setStatus((current) => current?.report && catalogRevisionHint > current.report.catalog_revision
      ? { ...current, report: { ...current.report, catalog_revision: catalogRevisionHint } }
      : current)
  }, [catalogRevisionHint])

  const act = useCallback(async (operation: () => Promise<void>, message: string): Promise<boolean> => {
    setBusy(true)
    setNotice('')
    setError(null)
    try {
      await operation()
      setNotice(message)
      await load()
      return true
    } catch (caught) {
      setError(caught)
      return false
    } finally {
      setBusy(false)
    }
  }, [load])

  useEffect(() => {
    if (
      !status
      || status.bootstrap_exists
      || status.bootstrap_revision !== 0
      || status.mode !== 'legacy'
      || status.selected_catalog
      || status.legacy_source_problem
      || legacyHasContent(status)
      || autoAttemptedRevision.current === status.bootstrap_revision
    ) return

    autoAttemptedRevision.current = status.bootstrap_revision
    void act(
      async () => { await api.initializeDefaultCatalog(status.bootstrap_revision, true) },
      '',
    )
  }, [act, api, status])

  const hasLegacy = status ? legacyHasContent(status) : false
  const revision = status?.report?.catalog_revision ?? 0
  const catalogProblems = status?.report?.problems.filter(
    (problem) => !(problem === 'no_enabled_account' && status.report?.account_count === 0),
  ) ?? []
  const settled = Boolean(
    status
    && status.mode === 'managed'
    && status.running_mode === 'managed'
    && !status.restart_required,
  )
  const emptyWorkspace = Boolean(
    status?.selected_catalog
    && status.report?.account_count === 0
    && !hasLegacy
    && !status.restart_required
    && !status.catalog_problem
    && !status.legacy_source_problem,
  )
  const needsRecovery = Boolean(status && (status.catalog_problem || (status.selected_catalog && !status.report)))
  const hideBanner = !needsRecovery && !status?.legacy_source_problem && (settled || emptyWorkspace)

  const prepare = async () => {
    if (!status) return
    const succeeded = await act(
      () => api.initializeDefaultCatalog(status.bootstrap_revision, false).then(() => undefined),
      hasLegacy
        ? ''
        : 'Account storage is ready.',
    )
    if (succeeded) onNavigate?.(hasLegacy ? 'settings' : 'accounts')
  }

  const mainContent = () => {
    if (!status) return error ? <button type="button" className="secondary" onClick={() => void load()}>Reload settings</button> : <strong>Loading settings…</strong>
    const restartMessage = status.mode === 'legacy' ? 'Restart your MCP client to use your previous settings.' : 'Restart your MCP client to use these settings.'
    if (needsRecovery) return <div className="setup-copy"><strong>Account storage is unavailable</strong><span>{status.restart_required && status.mode === 'legacy' ? restartMessage : 'Refresh the status or use your previous settings.'}</span></div>
    if (status.legacy_source_problem) return <div className="setup-copy"><strong>Existing settings need attention</strong><span>Review your earlier configuration, then refresh.</span></div>
    if (status.restart_required) return <strong>{restartMessage}</strong>
    if (!status.selected_catalog) {
      return hasLegacy ? (
        <>
          <div className="setup-copy"><strong>Previous settings found</strong><span>Review the accounts and settings to import.</span></div>
          <button type="button" className="with-icon" disabled={busy || isConflict(error)} onClick={() => void prepare()}><Import size={17} aria-hidden="true" />Import legacy settings</button>
        </>
      ) : (
        <>
          <div className="setup-copy"><strong>{busy ? 'Preparing account settings…' : 'Account storage is not ready'}</strong></div>
          {!busy ? <button type="button" className="with-icon" disabled={isConflict(error)} onClick={() => void prepare()}><Plus size={17} aria-hidden="true" />Prepare account settings</button> : null}
        </>
      )
    }
    if (!status.report) return null
    if (status.mode === 'legacy' && status.report.account_count === 0) {
      return hasLegacy ? (
        <>
          <div className="setup-copy"><strong>Ready to review import</strong></div>
          <button type="button" className="with-icon" onClick={() => onNavigate?.('settings')}><Import size={17} aria-hidden="true" />Review import</button>
        </>
      ) : (
        <div className="setup-copy"><strong>Account storage is ready</strong></div>
      )
    }
    if (status.mode === 'legacy') {
      return (
        <>
          <div className="setup-copy"><strong>Your accounts are ready</strong><span>Select these settings for the next launch.</span></div>
          <button type="button" className="with-icon" disabled={busy || isConflict(error)} onClick={() => void act(
            () => api.selectMode('managed', status.bootstrap_revision, revision),
            'Restart your MCP client to use these accounts.',
          )}><Power size={17} aria-hidden="true" />Use these accounts</button>
        </>
      )
    }
    return null
  }

  const setupDetails = status ? (
    <details className="technical-details">
          <summary>Setup details</summary>
          <div className="technical-grid">
            <dl className="compact-dl">
              <div><dt>Next restart will use</dt><dd>{modeLabel(status.mode)}</dd></div>
              <div><dt>Mail server is using</dt><dd>{modeLabel(status.running_mode)}</dd></div>
              <div><dt>Setup version</dt><dd>{status.bootstrap_revision}</dd></div>
            </dl>
            {status.selected_catalog ? <p className="bounded-text"><strong>Settings file</strong><br /><code>{status.selected_catalog}</code></p> : null}
            <div className="button-row">
              <button type="button" className="secondary with-icon" disabled={busy || isConflict(error)} onClick={() => void load()}><RefreshCw size={16} aria-hidden="true" />Refresh setup</button>
              {status.mode === 'managed' && (hasLegacy || needsRecovery) ? <button type="button" className="secondary with-icon" disabled={busy || isConflict(error)} onClick={() => void act(
                () => api.selectMode('legacy', status.bootstrap_revision),
                'Previous settings will be used after restart.',
              )}><RotateCcw size={16} aria-hidden="true" />Use previous settings after restart</button> : null}
            </div>
          </div>
        </details>
  ) : null
  const hasFeedback = !hideBanner || notice || error || catalogProblems.length > 0
  return (
    <>
      {hasFeedback ? (
        <section className="setup-area" aria-label="Account setup status">
          {!hideBanner ? <div className={`setup-banner${needsRecovery || status?.legacy_source_problem || status?.restart_required ? ' setup-banner-attention' : ''}`} role="status">{mainContent()}</div> : null}
          <StatusMessage message={notice} />
          {error && !isConflict(error) ? <StatusMessage message={errorMessage(error)} error /> : null}
          <ConflictNotice error={error} onReload={load} />
          {catalogProblems.length ? <div className="warning" role="status"><strong>Setup needs attention</strong><ul>{catalogProblems.map((problem) => <li key={problem}>{problemMessage(problem)}</li>)}</ul></div> : null}
          {needsRecovery || status?.legacy_source_problem ? setupDetails : null}
        </section>
      ) : null}
      {children?.(needsRecovery || status?.legacy_source_problem ? null : setupDetails, load)}
    </>
  )
}
