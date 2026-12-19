import { useEffect, useState } from 'react'

import type { Locale } from './messages'

export const LANGUAGE_STORAGE_KEY = 'mcp-email-server:ui-language'
export type LanguagePreference = 'auto' | Locale

export const isExplicitLocale = (value: string | null): value is Locale => value === 'en' || value === 'zh-Hans'

export function matchBrowserLocale(languages: readonly string[]): Locale {
  for (const language of languages) {
    // Use likely subtags so zh-CN and zh-SG match, while zh-Hant and zh-TW
    // do not silently select a different writing system.
    if (!language) continue
    try {
      const locale = new Intl.Locale(language)
      if (locale.language === 'en') return 'en'
      if (locale.language === 'zh' && locale.maximize().script === 'Hans') return 'zh-Hans'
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
