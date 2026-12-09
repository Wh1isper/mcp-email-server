import { mailSuggestion } from './providerPresets'

test.each(['qq.com', '163.com', '126.com', 'yeah.net'])('suggests TLS hosts for %s', (domain) => {
  const preset = mailSuggestion(`fiction@${domain}`)
  expect(preset.incoming).toMatchObject({ host: `imap.${domain}`, port: 993, use_ssl: true })
  expect(preset.outgoing).toMatchObject({ host: `smtp.${domain}`, port: 465, use_ssl: true })
  expect(preset.guideUrl).toBe(`https://mcp-email-server.wh1isper.top/providers/#${domain === 'qq.com' ? 'qq-mail' : 'netease'}`)
})

test.each(['outlook.com', 'hotmail.com', 'live.com'])('leaves servers blank for OAuth-only %s', (domain) => {
  const suggestion = mailSuggestion(`fiction@${domain}`)
  expect(suggestion.requiresOAuth).toBe(true)
  expect(suggestion.incoming.host).toBe('')
  expect(suggestion.outgoing.host).toBe('')
  expect(suggestion.guideUrl).toBe('https://mcp-email-server.wh1isper.top/providers/#outlook-microsoft-365')
})

test('does not embed user data in a guide URL for an unknown address', () => {
  const suggestion = mailSuggestion('fiction+alias@company.example.test')
  expect(suggestion.hasPreset).toBe(false)
  expect(suggestion.incoming.host).toBe('imap.company.example.test')
  expect(suggestion.guideUrl).toBe('https://mcp-email-server.wh1isper.top/providers/')
})
