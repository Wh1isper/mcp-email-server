import { useEffect, useLayoutEffect, useMemo, useState } from 'react'
import { ChevronDown, Globe, LogOut, Mail, Settings2 } from 'lucide-react'

import type { ManagementApi } from './api'
import type { CatalogTarget, ManagementStatus } from './types'
import { AccountsPanel } from './components/AccountsPanel'
import { errorMessage, StatusMessage } from './components/Feedback'
import { SettingsPanel } from './components/SettingsPanel'
import { StatusPanel } from './components/StatusPanel'
import { isExplicitLocale, useLanguagePreference } from './i18n/language'
import { LocaleContext, locales } from './i18n/messages'

type View = 'accounts' | 'settings'

const legacyHasContent = (status: ManagementStatus | null): boolean => Boolean(
  status?.legacy_source
  && (
    status.legacy_source.account_count > 0
    || status.legacy_source.unsupported_provider_count > 0
    || status.legacy_source.policy_customized
  ),
)

export function App({ api, bootstrapToken }: { api: ManagementApi; bootstrapToken: string | null }) {
  const { preference, locale, selectLanguage } = useLanguagePreference()
  const m = locales[locale].messages
  const [auth, setAuth] = useState<'loading' | 'ready' | 'failed' | 'logged-out'>('loading')
  const [authError, setAuthError] = useState<unknown>(null)
  const [view, setView] = useState<View>('accounts')
  const [loggingOut, setLoggingOut] = useState(false)
  const [logoutFailed, setLogoutFailed] = useState(false)
  const [managementStatus, setManagementStatus] = useState<ManagementStatus | null>(null)
  const [statusRefreshKey, setStatusRefreshKey] = useState(0)
  const [catalogRevisionHint, setCatalogRevisionHint] = useState<{ workspace: string; revision: number } | null>(null)

  useLayoutEffect(() => {
    document.documentElement.lang = locale
    document.title = m.appTitle
  }, [locale, m.appTitle])

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        if (bootstrapToken) await api.exchangeBootstrap(bootstrapToken)
        else await api.session()
        if (active) setAuth('ready')
      } catch (error) {
        if (active) {
          setAuthError(error)
          setAuth('failed')
        }
      }
    })()
    return () => { active = false }
  }, [api, bootstrapToken])

  const selectedCatalog = managementStatus?.selected_catalog ?? null
  const selectedBootstrapRevision = managementStatus?.bootstrap_revision ?? null
  const catalogTarget = useMemo<CatalogTarget | null>(() => selectedCatalog && selectedBootstrapRevision !== null
    ? {
        expected_bootstrap_revision: selectedBootstrapRevision,
        expected_catalog: selectedCatalog,
      }
    : null, [selectedBootstrapRevision, selectedCatalog])
  const workspaceKey = catalogTarget
    ? `${catalogTarget.expected_bootstrap_revision}:${catalogTarget.expected_catalog}`
    : 'unavailable'
  const activeRevisionHint = catalogRevisionHint?.workspace === workspaceKey
    ? catalogRevisionHint.revision
    : null
  const catalogReady = Boolean(catalogTarget && managementStatus?.report)
  const notifyConfigurationChanged = () => setStatusRefreshKey((current) => current + 1)
  const selectedLanguageLabel = preference === 'auto' ? m.autoLanguageShort : locales[preference].label

  return (
    <LocaleContext.Provider value={locale}>
      <div className="app-shell">
        {auth === 'ready' ? <a className="skip-link" href="#main-content">{m.skipToMain}</a> : null}
        <header className="topbar">
          <div className="topbar-inner">
            <div className="brand"><img className="brand-mark" src="./mark.svg" alt="" width="28" height="28" /><strong>mcp-email-server</strong></div>
            {auth === 'ready' ? (
              <nav className="primary-nav" aria-label={m.settingsSections}>
                <button type="button" className="with-icon" aria-current={view === 'accounts' ? 'page' : undefined} onClick={() => setView('accounts')}><Mail size={16} aria-hidden="true" />{m.accounts}</button>
                <button type="button" className="with-icon" aria-current={view === 'settings' ? 'page' : undefined} onClick={() => setView('settings')}><Settings2 size={16} aria-hidden="true" />{m.settings}</button>
              </nav>
            ) : null}
            <div className="header-utilities">
              <label className="language-picker" title={m.language}>
                <Globe size={15} aria-hidden="true" />
                <span className="language-label" aria-hidden="true">{selectedLanguageLabel}</span>
                <ChevronDown className="language-chevron" size={14} aria-hidden="true" />
                <span className="sr-only">{m.language}</span>
                <select value={preference} onChange={(event) => {
                  const next = event.target.value
                  if (next === 'auto' || isExplicitLocale(next)) selectLanguage(next)
                }}>
                  <option value="auto" aria-label={m.autoLanguage}>{m.autoLanguageShort}</option>
                  {Object.entries(locales).map(([tag, { label }]) => (
                    <option key={tag} value={tag} lang={tag}>{label}</option>
                  ))}
                </select>
              </label>
              {auth === 'ready' ? (
                <>
                  <span className="topbar-divider" aria-hidden="true" />
                  <button type="button" className="sign-out text-button with-icon" disabled={loggingOut} onClick={() => {
                    setLogoutFailed(false)
                    setLoggingOut(true)
                    void api.logout().then(() => setAuth('logged-out')).catch(() => setLogoutFailed(true)).finally(() => setLoggingOut(false))
                  }}><LogOut size={16} aria-hidden="true" />{loggingOut ? m.signingOut : m.signOut}</button>
                </>
              ) : null}
            </div>
          </div>
        </header>
        {auth === 'ready' ? (
          <main id="main-content" className="content">
            <StatusMessage message={logoutFailed ? m.signOutFailed : ''} error />
            <StatusPanel api={api} refreshKey={statusRefreshKey} catalogRevisionHint={activeRevisionHint} onStatusChange={setManagementStatus} onNavigate={setView}>
              {(setupDetails, reloadStatus) => catalogReady && catalogTarget ? (
                view === 'accounts'
                  ? <AccountsPanel key={workspaceKey} api={api} target={catalogTarget} canChooseDirectory={managementStatus?.directory_picker_available} onChanged={notifyConfigurationChanged} />
                  : <SettingsPanel
                      key={workspaceKey}
                      api={api}
                      target={catalogTarget}
                      hasLegacySource={legacyHasContent(managementStatus)}
                      canChooseDirectory={managementStatus?.directory_picker_available}
                      onChanged={notifyConfigurationChanged}
                      onPolicyRevision={(revision) => setCatalogRevisionHint({ workspace: workspaceKey, revision })}
                      reloadStatus={reloadStatus}
                      setupDetails={setupDetails}
                    />
              ) : null}
            </StatusPanel>
          </main>
        ) : (
          <main className="centered">
            {auth === 'loading' ? <><div className="spinner" aria-hidden="true" /><p role="status">{m.openingSettings}</p></> : null}
            {auth === 'failed' ? <section className="auth-card" role="alert"><h1>{m.openFreshLink}</h1><p>{errorMessage(authError, m)}</p></section> : null}
            {auth === 'logged-out' ? <section className="auth-card"><h1>{m.signedOut}</h1></section> : null}
          </main>
        )}
      </div>
    </LocaleContext.Provider>
  )
}
