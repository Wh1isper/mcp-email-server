import { act, renderHook } from '@testing-library/react'

import { LANGUAGE_STORAGE_KEY, matchBrowserLocale, useLanguagePreference } from './language'

beforeEach(() => { localStorage.clear() })
afterEach(() => { vi.restoreAllMocks(); localStorage.clear() })

test.each([
  [['zh-CN', 'en-US'], 'zh-Hans'],
  [['fr', 'ZH-hans-HK'], 'zh-Hans'],
  [['zh-SG'], 'zh-Hans'],
  [['zh'], 'zh-Hans'],
  [['zh-TW', 'zh-Hant-CN', 'fr'], 'en'],
  [['zh_Hans', 'zh-CN'], 'zh-Hans'],
  [['en-GB', 'zh-SG'], 'en'],
  [['fr', 'ja'], 'en'],
  [[], 'en'],
] as const)('matches browser locales %j to %s', (languages, expected) => {
  expect(matchBrowserLocale(languages)).toBe(expected)
})

test('ignores stale values, follows browser changes in Auto, and persists only explicit choices', () => {
  let languages = ['zh-CN']
  vi.spyOn(navigator, 'languages', 'get').mockImplementation(() => languages)
  localStorage.setItem(LANGUAGE_STORAGE_KEY, 'zh-Hant')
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
  expect(next.result.current.locale).toBe('en')
})

test('switches in the current page when localStorage is inaccessible', () => {
  vi.spyOn(navigator, 'languages', 'get').mockReturnValue(['fr'])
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
