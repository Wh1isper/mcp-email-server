import { createContext, useContext } from 'react'

import { de } from './de'
import { en } from './en'
import { es } from './es'
import { fr } from './fr'
import { ja } from './ja'
import { ko } from './ko'
import { ptBR } from './pt-BR'
import { zhHans } from './zh-Hans'
import { zhHant } from './zh-Hant'

export type Messages = typeof en
export type TextKey = { [K in keyof Messages]: Messages[K] extends string ? K : never }[keyof Messages]

export const locales = {
  en: { label: 'English', messages: en },
  'zh-Hans': { label: '简体中文', messages: zhHans },
  'zh-Hant': { label: '繁體中文', messages: zhHant },
  ja: { label: '日本語', messages: ja },
  ko: { label: '한국어', messages: ko },
  de: { label: 'Deutsch', messages: de },
  fr: { label: 'Français', messages: fr },
  es: { label: 'Español', messages: es },
  'pt-BR': { label: 'Português (Brasil)', messages: ptBR },
} satisfies Record<string, { label: string; messages: Messages }>
export type Locale = keyof typeof locales
export const LocaleContext = createContext<Locale>('en')
export const useLocale = () => useContext(LocaleContext)
export const useMessages = () => locales[useLocale()].messages

// Keep feedback independent of the locale in which an operation started.
export type Notice = TextKey | { render: (copy: Messages) => string }
export const noticeText = (notice: Notice | null, copy: Messages): string =>
  typeof notice === 'string' ? copy[notice] : notice?.render(copy) ?? ''
