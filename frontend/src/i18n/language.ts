import { useEffect, useState } from 'react'

import { locales, type Locale } from './messages'

export const LANGUAGE_STORAGE_KEY = 'mcp-email-server:ui-language'
export type LanguagePreference = 'auto' | Locale

export const isExplicitLocale = (value: string | null): value is Locale => value !== null && Object.hasOwn(locales, value)

export function matchBrowserLocale(languages: readonly string[]): Locale {
  for (const language of languages) {
    if (!language) continue
    try {
      const locale = new Intl.Locale(language)
      // Preserve explicit Chinese scripts; infer the script from the region otherwise.
      const candidate = locale.language === 'zh' ? `zh-${locale.maximize().script}`
        : locale.language === 'pt' ? 'pt-BR' : locale.language
      if (isExplicitLocale(candidate)) return candidate
    } catch {
      // The browser (or a webview) may provide an invalid locale tag.
    }
  }
  return 'en'
}

function readPreference(): LanguagePreference {
  try {
    const stored = window.localStorage.getItem(LANGUAGE_STORAGE_KEY)
    if (isExplicitLocale(stored)) return stored
  } catch {
    // The UI still works when the browser disables storage.
  }
  return 'auto'
}

const browserLocale = () => matchBrowserLocale(navigator.languages.length ? navigator.languages : [navigator.language])

export function useLanguagePreference() {
  const [preference, setPreference] = useState(readPreference)
  const [automaticLocale, setAutomaticLocale] = useState(browserLocale)

  useEffect(() => {
    const syncLocale = () => setAutomaticLocale(browserLocale())
    window.addEventListener('languagechange', syncLocale)
    return () => window.removeEventListener('languagechange', syncLocale)
  }, [])

  const selectLanguage = (next: LanguagePreference) => {
    setPreference(next)
    if (next === 'auto') setAutomaticLocale(browserLocale())
    try {
      if (next === 'auto') window.localStorage.removeItem(LANGUAGE_STORAGE_KEY)
      else window.localStorage.setItem(LANGUAGE_STORAGE_KEY, next)
    } catch {
      // Apply the choice to this page even if it cannot be persisted.
    }
  }

  return { preference, locale: preference === 'auto' ? automaticLocale : preference, selectLanguage }
}
