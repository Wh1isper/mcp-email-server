import { act, renderHook } from '@testing-library/react'

import { isExplicitLocale, LANGUAGE_STORAGE_KEY, matchBrowserLocale, useLanguagePreference } from './language'
import { locales } from './messages'

beforeEach(() => { localStorage.clear() })
afterEach(() => { vi.restoreAllMocks(); localStorage.clear() })

test.each([
  [['zh-CN', 'en-US'], 'zh-Hans'],
  [['it', 'ZH-hans-HK'], 'zh-Hans'],
  [['zh-TW'], 'zh-Hant'],
  [['zh-HK'], 'zh-Hant'],
  [['zh-MO'], 'zh-Hant'],
  [['zh-Hant-CN'], 'zh-Hant'],
  [['ja-JP'], 'ja'],
  [['ko-KR'], 'ko'],
  [['de-AT'], 'de'],
  [['fr-CA'], 'fr'],
  [['es-419'], 'es'],
  [['pt'], 'pt-BR'],
  [['pt-PT'], 'pt-BR'],
  [['pt-BR'], 'pt-BR'],
  [['zh-SG'], 'zh-Hans'],
  [['zh'], 'zh-Hans'],
  [['zh-TW', 'zh-Hant-CN', 'fr'], 'zh-Hant'],
  [['zh_Hans', 'zh-CN'], 'zh-Hans'],
  [['en-GB', 'zh-SG'], 'en'],
  [['fr', 'ja'], 'fr'],
  [['it', 'nl', 'zh-Latn'], 'en'],
  [[], 'en'],
] as const)('matches browser locales %j to %s', (languages, expected) => {
  expect(matchBrowserLocale(languages)).toBe(expected)
})

test('ignores stale values, follows browser changes in Auto, and persists only explicit choices', () => {
  let languages = ['zh-CN']
  vi.spyOn(navigator, 'languages', 'get').mockImplementation(() => languages)
  localStorage.setItem(LANGUAGE_STORAGE_KEY, 'zh-TW')
  const { result, unmount } = renderHook(useLanguagePreference)
  expect(result.current).toMatchObject({ preference: 'auto', locale: 'zh-Hans' })

  act(() => result.current.selectLanguage('en'))
  expect(result.current).toMatchObject({ preference: 'en', locale: 'en' })
  expect(Object.entries(localStorage)).toEqual([[LANGUAGE_STORAGE_KEY, 'en']])
  unmount()

  const next = renderHook(useLanguagePreference)
  expect(next.result.current).toMatchObject({ preference: 'en', locale: 'en' })
  act(() => next.result.current.selectLanguage('auto'))
  expect(next.result.current).toMatchObject({ preference: 'auto', locale: 'zh-Hans' })
  expect(localStorage.length).toBe(0)

  languages = ['fr-FR']
  act(() => { window.dispatchEvent(new Event('languagechange')) })
  expect(next.result.current.locale).toBe('fr')
})

test('switches in the current page when localStorage is inaccessible', () => {
  vi.spyOn(navigator, 'languages', 'get').mockReturnValue(['it'])
  vi.spyOn(window, 'localStorage', 'get').mockImplementation(() => {
    throw new DOMException('Storage is unavailable', 'SecurityError')
  })
  const { result } = renderHook(useLanguagePreference)
  expect(result.current).toMatchObject({ preference: 'auto', locale: 'en' })
  act(() => result.current.selectLanguage('zh-Hans'))
  expect(result.current).toMatchObject({ preference: 'zh-Hans', locale: 'zh-Hans' })
  act(() => result.current.selectLanguage('auto'))
  expect(result.current).toMatchObject({ preference: 'auto', locale: 'en' })
})

test('only accepts explicit registry keys for storage', () => {
  for (const value of [null, 'auto', 'fr-FR', 'zh-TW', 'pt', 'toString', '__proto__']) {
    expect(isExplicitLocale(value)).toBe(false)
  }
  for (const tag of Object.keys(locales)) expect(isExplicitLocale(tag)).toBe(true)
})

test.each(Object.entries(locales))('%s renders counts and preserves user-supplied parameters', (_, { messages: m }) => {
  expect(Object.keys(m).sort()).toEqual(Object.keys(locales.en.messages).sort())
  expect(m.importCounts(17, 23)).toContain('17')
  expect(m.importCounts(17, 23)).toContain('23')
  for (const count of [0, 1, 2]) {
    expect(m.importedNeedsAttention(count)).toContain(String(count))
    expect(m.importReadyCount(count)).toContain(String(count))
    expect(m.unusedPasswordCopies(count)).toContain(String(count))
  }
  expect(m.confirmRemovePassword('IMAP', 'my-account')).toContain('my-account')
  expect(m.confirmRemovePassword('IMAP', 'my-account')).toContain('IMAP')
  expect(m.removeTag(3, 'Inbox:2026')).toContain('Inbox:2026')
  expect(m.removeTag(3, '')).not.toMatch(/[:：]\s*$/)
  expect(m.senderIdentity('user@example.test', 'Example')).toContain('user@example.test')
})

test('singular and plural notices match their counts', () => {
  expect(locales.en.messages.importedNeedsAttention(1)).toBe('1 password still needs attention.')
  expect(locales.en.messages.importedNeedsAttention(2)).toBe('2 passwords still need attention.')
  expect(locales.en.messages.unusedPasswordCopies(0)).toBe('0 unused password copies')
})
