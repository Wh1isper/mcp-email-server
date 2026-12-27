import { useCallback, useState, type ReactNode } from 'react'
import { CircleHelp, Import, ShieldCheck } from 'lucide-react'

import { useMessages } from '../i18n/messages'

import type { ManagementApi } from '../api'
import type { CatalogTarget, ManagementStatus } from '../types'
import { HealthPanel } from './HealthPanel'
import { ImportPanel } from './ImportPanel'
import { PolicyPanel } from './PolicyPanel'

function SettingsDisclosure({
  icon,
  title,
  defaultOpen = false,
  children,
}: {
  icon: ReactNode
  title: string
  defaultOpen?: boolean
  children: ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <details className="settings-disclosure" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary><span className="settings-icon" aria-hidden="true">{icon}</span><strong>{title}</strong></summary>
      <div className="settings-body">{open ? children : null}</div>
    </details>
  )
}

export function SettingsPanel({
  api,
  target,
  hasLegacySource,
  canChooseDirectory,
  onChanged,
  onPolicyRevision,
  reloadStatus,
  setupDetails,
}: {
  api: ManagementApi
  target: CatalogTarget
  hasLegacySource: boolean
  canChooseDirectory?: boolean
  onChanged?: () => void
  onPolicyRevision?: (revision: number) => void
  reloadStatus: () => Promise<ManagementStatus | null>
  setupDetails: ReactNode
}) {
  const m = useMessages()
  const reloadTarget = useCallback(async () => {
    const status = await reloadStatus()
    return Boolean(status?.report && status.selected_catalog === target.expected_catalog && status.bootstrap_revision === target.expected_bootstrap_revision)
  }, [reloadStatus, target])

  return (
    <section aria-labelledby="settings-heading">
      <div className="page-heading"><h1 id="settings-heading">{m.settings}</h1></div>
      <div className="settings-list">
        <SettingsDisclosure icon={<ShieldCheck size={19} />} title={m.accessAndSafety}>
          <PolicyPanel api={api} target={target} canChooseDirectory={canChooseDirectory} onRevision={onPolicyRevision} onReloadTarget={reloadTarget} />
        </SettingsDisclosure>
        <SettingsDisclosure icon={<Import size={19} />} title={m.importLegacySettings} defaultOpen={hasLegacySource}>
          <ImportPanel api={api} hasLegacySource={hasLegacySource} onChanged={onChanged} onReloadTarget={reloadTarget} />
        </SettingsDisclosure>
        <SettingsDisclosure icon={<CircleHelp size={19} />} title={m.diagnosticsAndSetup}>
          <HealthPanel api={api} />
          {setupDetails}
        </SettingsDisclosure>
      </div>
    </section>
  )
}
