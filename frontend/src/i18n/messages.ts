import { createContext, useContext } from 'react'

import { en } from './en'
import { zhHans } from './zh-Hans'

export type Messages = typeof en
export type TextKey = { [K in keyof Messages]: Messages[K] extends string ? K : never }[keyof Messages]

export const messages = { en, 'zh-Hans': zhHans }
export type Locale = keyof typeof messages
export const LocaleContext = createContext<Locale>('en')
export const useLocale = () => useContext(LocaleContext)
export const useMessages = () => messages[useLocale()]

// Keep feedback independent of the locale in which an operation started.
export type Notice = TextKey | { render: (copy: Messages) => string }
export const noticeText = (notice: Notice | null, copy: Messages): string =>
  typeof notice === 'string' ? copy[notice] : notice?.render(copy) ?? ''
