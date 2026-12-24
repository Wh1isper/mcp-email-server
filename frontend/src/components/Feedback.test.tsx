import { render, screen } from '@testing-library/react'

import { ApiError, RevisionConflictError } from '../api'
import { LocaleContext, locales } from '../i18n/messages'
import { ConflictNotice, errorMessage, problemMessage, UiError } from './Feedback'

const en = locales.en.messages
const zh = locales['zh-Hans'].messages

test('localizes stable error categories without displaying raw failure details', () => {
  expect(errorMessage(new ApiError(400, 'account_name_exists', 'fixed backend message'), en))
    .toBe('That account nickname is already in use. Choose a different nickname, re-enter the password, and try again.')
  expect(errorMessage(new ApiError(400, 'credential_store_unavailable', 'fixed backend message'), en))
    .toBe('Local password storage is unavailable. Check access to the account storage, then try again.')
  expect(errorMessage(new ApiError(400, 'import_credential_conflict', 'sensitive detail'), zh))
    .toBe(zh.importCredentialConflictError)
  expect(errorMessage(new ApiError(400, 'import_preview_stale', 'fixed backend message'), zh))
    .toBe('旧版设置已变更，或导入预览已过期。请生成新的导入预览并核对。')
  expect(errorMessage(new ApiError(400, 'invalid_input', 'fixed backend message'), en))
    .toBe('Some entered values are invalid. Review the form and try again.')
  expect(errorMessage(new UiError('accountStorageChangedBeforeCleanup'), zh))
    .toBe('选用的账号存储已变更。请先刷新账号，再执行清理。')
  expect(errorMessage(new ApiError(500, 'unknown', 'unexpected details'), zh)).toBe('请求失败，请重试。')
  expect(errorMessage(new Error('unexpected details'), zh)).toBe('操作出错，请重试。')
})

test('maps known setup problem codes while preserving account names', () => {
  expect(problemMessage('account_incomplete:work:incoming', en))
    .toBe('work needs complete incoming mail settings and a saved password.')
  expect(problemMessage('active_secret_unavailable:team:west:outgoing', zh))
    .toBe('team:west 的发信密码不可用，请重新保存。')
  expect(problemMessage('no_enabled_account', en))
    .toBe('Enable at least one account before using these settings.')
})

test('preserves paths and user-owned values while retranslating a displayed conflict', () => {
  const error = new RevisionConflictError({
    category: 'conflict',
    message: 'Settings changed.',
    current: {
      selected_catalog: '/private/managed.sqlite3',
      name: 'Settings',
      revision: 7,
      has_outgoing: false,
      incoming: { host: 'imap.example.test' },
      incoming_binding: 'internal-only',
      mode: 'managed',
    },
  })
  const notice = <ConflictNotice error={error} onReload={async () => {}} />
  const { rerender } = render(<LocaleContext.Provider value="en">{notice}</LocaleContext.Provider>)
  expect(screen.getByText('New account settings')).toBeVisible()
  expect(screen.getByText(en.accountName).nextElementSibling).toHaveTextContent('Settings')
  expect(screen.getByText(en.accountVersion).nextElementSibling).toHaveTextContent('7')
  expect(screen.getByText(en.outgoingMailSmtp).nextElementSibling).toHaveTextContent(en.off)
  expect(screen.queryByText('internal-only')).not.toBeInTheDocument()

  rerender(<LocaleContext.Provider value="zh-Hans">{notice}</LocaleContext.Provider>)
  expect(screen.getByText('新版账号设置')).toBeVisible()
  expect(screen.getByText(zh.outgoingMailSmtp).nextElementSibling).toHaveTextContent(zh.off)
  expect(screen.getByText('/private/managed.sqlite3')).toBeVisible()
  expect(screen.getByText('Settings')).toBeVisible()
})
