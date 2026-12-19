import { useState } from 'react'
import { DatabaseZap, Stethoscope } from 'lucide-react'

import { useMessages, type Messages } from '../i18n/messages'

import type { ManagementApi } from '../api'
import type { DoctorReport, IndexHealth } from '../types'
import { errorMessage, problemMessage, StatusMessage } from './Feedback'

const searchProblemMessage = (problem: string, m: Messages): string => {
  if (problem === 'partial_coverage') return m.partialSearchCoverage
  if (problem === 'index_unavailable') return m.searchStatusUnavailable
  return problemMessage(problem, m)
}

const searchStatusLabel = (status: IndexHealth['status'], m: Messages): string => {
  if (status === 'healthy') return m.healthy
  if (status === 'degraded') return m.needsAttention
  return m.unavailable
}

export function HealthPanel({ api }: { api: ManagementApi }) {
  const m = useMessages()
  const [doctor, setDoctor] = useState<DoctorReport | null>(null)
  const [index, setIndex] = useState<IndexHealth | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState<unknown>(null)

  const runDoctor = async () => {
    setBusy('doctor'); setError(null)
    try { setDoctor(await api.doctor()) } catch (caught) { setError(caught) } finally { setBusy('') }
  }
  const runIndex = async () => {
    setBusy('index'); setError(null)
    try { setIndex(await api.indexHealth()) } catch (caught) { setError(caught) } finally { setBusy('') }
  }

  return (
    <section aria-labelledby="health-heading">
      <h2 id="health-heading" className="sr-only">{m.diagnostics}</h2>
      {error ? <StatusMessage message={errorMessage(error, m)} error /> : null}
      <div className="split">
        <article className="panel action-stack">
          <h3>{m.accountSetup}</h3>
          <button type="button" className="with-icon" disabled={Boolean(busy)} onClick={() => void runDoctor()}><Stethoscope size={17} aria-hidden="true" />{busy === 'doctor' ? m.running : m.checkAccounts}</button>
          {doctor ? <div aria-live="polite"><dl className="compact-dl"><div><dt>{m.enabledAccounts}</dt><dd>{m.enabledCount(doctor.enabled_account_count, doctor.account_count)}</dd></div><div><dt>{m.oldPasswordsToClean}</dt><dd>{doctor.cleanup_required_bindings}</dd></div></dl>{doctor.problems.length ? <ul className="problem-list">{doctor.problems.map((problem) => <li key={problem}>{problemMessage(problem, m)}</li>)}</ul> : <StatusMessage message={m.noSetupProblems} />}</div> : null}
        </article>
        <article className="panel action-stack">
          <h3>{m.emailSearch}</h3>
          <button type="button" className="with-icon" disabled={Boolean(busy)} onClick={() => void runIndex()}><DatabaseZap size={17} aria-hidden="true" />{busy === 'index' ? m.checking : m.checkSearch}</button>
          {index ? <div aria-live="polite"><p className={`state state-${index.status}`}>{searchStatusLabel(index.status, m)}</p><dl className="compact-dl"><div><dt>{m.accountsReadyForSearch}</dt><dd>{index.indexed_accounts}</dd></div><div><dt>{m.searchUpdatesPending}</dt><dd>{index.pending_operations}</dd></div></dl>{index.problems.length ? <ul className="problem-list">{index.problems.map((problem) => <li key={problem}>{searchProblemMessage(problem, m)}</li>)}</ul> : <StatusMessage message={m.searchWorking} />}</div> : null}
        </article>
      </div>
    </section>
  )
}
