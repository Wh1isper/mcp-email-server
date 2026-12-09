import type { Endpoint } from './types'

const providersPage = 'https://mcp-email-server.wh1isper.top/providers/'

type PasswordPreset = {
  name: string
  guide: string
  incomingHost: string
  outgoingHost: string
  startTls?: true
}

type Provider = PasswordPreset | { name: string; guide: string; requiresOAuth: true }

const gmail: PasswordPreset = { name: 'Gmail', guide: 'gmail', incomingHost: 'imap.gmail.com', outgoingHost: 'smtp.gmail.com' }
const icloud: PasswordPreset = { name: 'iCloud Mail', guide: 'icloud', incomingHost: 'imap.mail.me.com', outgoingHost: 'smtp.mail.me.com', startTls: true }
const microsoft: Provider = { name: 'Outlook', guide: 'outlook-microsoft-365', requiresOAuth: true }
const netease = (domain: string): PasswordPreset => ({ name: 'NetEase Mail', guide: 'netease', incomingHost: `imap.${domain}`, outgoingHost: `smtp.${domain}` })

const presets = new Map<string, Provider>([
  ['gmail.com', gmail], ['googlemail.com', gmail],
  ['icloud.com', icloud], ['me.com', icloud], ['mac.com', icloud],
  ['hotmail.com', microsoft], ['live.com', microsoft], ['outlook.com', microsoft],
  ['fastmail.com', { name: 'Fastmail', guide: 'fastmail', incomingHost: 'imap.fastmail.com', outgoingHost: 'smtp.fastmail.com' }],
  ['yahoo.com', { name: 'Yahoo Mail', guide: 'yahoo', incomingHost: 'imap.mail.yahoo.com', outgoingHost: 'smtp.mail.yahoo.com' }],
  ['zoho.com', { name: 'Zoho Mail', guide: 'zoho', incomingHost: 'imap.zoho.com', outgoingHost: 'smtp.zoho.com' }],
  ['qq.com', { name: 'QQ Mail', guide: 'qq-mail', incomingHost: 'imap.qq.com', outgoingHost: 'smtp.qq.com' }],
  ['163.com', netease('163.com')], ['126.com', netease('126.com')], ['yeah.net', netease('yeah.net')],
])

export const blankEndpoint = (port: number): Endpoint => ({
  host: '', port, user_name: '', use_ssl: true, start_ssl: false, verify_ssl: true,
})

export function mailSuggestion(email: string) {
  const domain = /^[^@\s]+@([^@\s]+)$/.exec(email.trim().toLowerCase())?.[1] ?? ''
  const provider = presets.get(domain)
  const preset = provider && !('requiresOAuth' in provider) ? provider : undefined
  const requiresOAuth = Boolean(provider && 'requiresOAuth' in provider)
  const startTls = preset?.startTls === true
  return {
    provider: provider?.name,
    requiresOAuth,
    hasPreset: Boolean(preset),
    hasDomain: domain.includes('.'),
    guideUrl: provider ? `${providersPage}#${provider.guide}` : providersPage,
    incoming: { ...blankEndpoint(993), host: preset?.incomingHost ?? (domain && !requiresOAuth ? `imap.${domain}` : ''), user_name: email },
    outgoing: { ...blankEndpoint(startTls ? 587 : 465), host: preset?.outgoingHost ?? (domain && !requiresOAuth ? `smtp.${domain}` : ''), user_name: email, use_ssl: !startTls, start_ssl: startTls },
  }
}
