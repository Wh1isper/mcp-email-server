import { en } from './i18n/en'
import { customProvider, mailSuggestion, outlookProvider, providerGuideUrl, providerName, providerPresets, resolveProvider } from './providerPresets'

const providerFixtures = [
  ['gmail', 'Gmail', 'gmail', 'imap.gmail.com', 993, false, 'smtp.gmail.com', 465, false, ['gmail.com', 'googlemail.com'], 'App password'],
  ['icloud', 'iCloud', 'icloud', 'imap.mail.me.com', 993, false, 'smtp.mail.me.com', 587, true, ['icloud.com', 'me.com', 'mac.com'], 'App-specific password'],
  ['fastmail', 'Fastmail', 'fastmail', 'imap.fastmail.com', 993, false, 'smtp.fastmail.com', 465, false, ['fastmail.com'], 'App password'],
  ['yahoo', 'Yahoo', 'yahoo', 'imap.mail.yahoo.com', 993, false, 'smtp.mail.yahoo.com', 465, false, ['yahoo.com'], 'App password'],
  ['zoho', 'Zoho', 'zoho', 'imap.zoho.com', 993, false, 'smtp.zoho.com', 465, false, ['zoho.com'], 'App password'],
  ['proton', 'Proton Bridge', 'proton-mail-bridge', '127.0.0.1', 1143, true, '127.0.0.1', 1025, true, ['proton.me', 'protonmail.com', 'pm.me'], 'Bridge password'],
  ['qq', 'QQ Mail', 'qq-mail', 'imap.qq.com', 993, false, 'smtp.qq.com', 465, false, ['qq.com'], 'Authorization code'],
  ['netease', 'NetEase', 'netease', 'imap.163.com', 993, false, 'smtp.163.com', 465, false, ['163.com', '126.com', 'yeah.net'], 'Authorization code'],
  ['aliyun', 'Alibaba Mail', 'aliyun-mail', 'imap.qiye.aliyun.com', 993, false, 'smtp.qiye.aliyun.com', 465, false, [], 'Client password'],
  ['tencent', 'Tencent Exmail', 'tencent-exmail', 'imap.exmail.qq.com', 993, false, 'smtp.exmail.qq.com', 465, false, [], 'Client password'],
] as const

const guideBase = 'https://mcp-email-server.wh1isper.top/providers/#'

test.each([
  ['en', ''], ['zh-Hans', 'zh/'], ['zh-Hant', 'zh-tw/'], ['ja', 'ja/'], ['ko', 'ko/'],
  ['de', 'de/'], ['fr', 'fr/'], ['es', 'es/'], ['pt-BR', 'pt-br/'],
] as const)('links every %s preset to its localized guide', (locale, prefix) => {
  for (const provider of [...providerPresets, outlookProvider, customProvider]) {
    expect(providerGuideUrl(provider, locale)).toBe(`https://mcp-email-server.wh1isper.top/${prefix}providers/#${provider.guide}`)
  }
})

const endpoint = (host: string, port: number, startSsl: boolean, login: string) => ({
  host, port, use_ssl: !startSsl, start_ssl: startSsl, verify_ssl: true, user_name: login,
})

test('keeps the named presets in picker order', () => {
  expect(providerPresets.map(({ id }) => id)).toEqual(providerFixtures.map(([id]) => id))
})

test.each(providerFixtures.map((fixture) => ({ id: fixture[0], fixture })))('$id presets hosts, transport and static guide for a custom address', ({ fixture }) => {
  const [id, name, slug, imapHost, imapPort, imapStart, smtpHost, smtpPort, smtpStart, domains, placeholder] = fixture
  const provider = providerPresets.find((preset) => preset.id === id)!
  const email = 'fiction@company.example.test'
  const suggestion = mailSuggestion(email, provider)
  const login = id === 'proton' ? '' : email
  expect(suggestion.provider).toBe(provider)
  expect(providerName(provider, en)).toBe(name)
  expect(en[provider.placeholder]).toBe(placeholder)
  expect(suggestion.incoming).toEqual(endpoint(imapHost, imapPort, imapStart, login))
  expect(suggestion.outgoing).toEqual(endpoint(smtpHost, smtpPort, smtpStart, login))
  expect(providerGuideUrl(provider, 'en')).toBe(`${guideBase}${slug}`)
  expect(providerGuideUrl(provider, 'zh-Hans')).toBe(`https://mcp-email-server.wh1isper.top/zh/providers/#${slug}`)
  for (const domain of domains) expect(resolveProvider(`Fiction@${domain.toUpperCase()}`)).toBe(provider)
})

test.each(['163.com', '126.com', 'yeah.net'])('adapts automatic and explicit NetEase hosts for %s', (domain) => {
  const provider = providerPresets.find(({ id }) => id === 'netease')!
  for (const selected of [null, provider]) {
    const suggestion = mailSuggestion(`fiction@${domain}`, selected)
    expect(suggestion.incoming.host).toBe(`imap.${domain}`)
    expect(suggestion.outgoing.host).toBe(`smtp.${domain}`)
  }
})

test.each(['outlook.com', 'hotmail.com', 'live.com'])('leaves servers blank for OAuth-only %s unless a preset was chosen', (domain) => {
  const address = `fiction@${domain}`
  const suggestion = mailSuggestion(address)
  expect(suggestion.requiresOAuth).toBe(true)
  expect(suggestion.provider).toBeUndefined()
  expect(suggestion.incoming.host).toBe('')
  expect(suggestion.outgoing.host).toBe('')
  expect(providerGuideUrl(outlookProvider, 'en')).toBe(`${guideBase}outlook-microsoft-365`)
  expect(mailSuggestion(address, customProvider)).toMatchObject({ provider: customProvider, requiresOAuth: false })
})

test('guesses unknown hosts but keeps explicit Custom settings manual', () => {
  const email = 'fiction+alias@company.example.test'
  const implicit = mailSuggestion(email)
  expect(implicit.provider).toBeUndefined()
  expect(implicit.incoming.host).toBe('imap.company.example.test')
  expect(implicit.outgoing.host).toBe('smtp.company.example.test')
  const custom = mailSuggestion(email, customProvider)
  expect(custom.incoming).toEqual(endpoint('', 993, false, email))
  expect(custom.outgoing).toEqual(endpoint('', 465, false, email))
  expect(custom.provider).toBe(customProvider)
  expect(providerName(customProvider, en)).toBe('Custom IMAP/SMTP')
  expect(en[customProvider.placeholder]).toBe('Password or app password')
  expect(customProvider.autoExpandIncoming).toBe(true)
  expect(providerGuideUrl(customProvider, 'en')).toBe(`${guideBase}custom-imap-smtp`)
})

test.each([
  ['fiction@gmail.com', 'IMAP.QIYE.ALIYUN.COM', 993, 'aliyun'],
  ['fiction@example.test', 'imap.exmail.qq.com', 993, 'tencent'],
  ['fiction@example.test', 'imappro.zoho.com', 993, 'zoho'],
  ['fiction@example.test', 'imap.yeah.net', 993, 'netease'],
  ['fiction@example.test', '127.0.0.1', 1143, 'proton'],
  ['fiction@example.test', '127.0.0.1', 143, undefined],
  ['fiction@icloud.com', 'imap.example.test', 993, 'icloud'],
])('resolves %s with IMAP at %s:%d to %s', (email, host, port, id) => {
  expect(resolveProvider(email, { host, port })?.id).toBe(id)
})
