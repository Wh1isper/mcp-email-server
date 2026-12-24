import type { Endpoint } from './types'
import type { Locale, Messages, TextKey } from './i18n/messages'

const documentationOrigin = 'https://mcp-email-server.wh1isper.top'

type ConnectionPreset = { host: string; port: number; startTls?: true }
export type ProviderId = 'gmail' | 'icloud' | 'fastmail' | 'yahoo' | 'zoho' | 'proton' | 'qq' | 'netease' | 'aliyun' | 'tencent' | 'custom'
export type ProviderPreset = {
  id: ProviderId
  name: string | { key: TextKey }
  guide: string
  domains: readonly string[]
  credHint: TextKey
  placeholder: TextKey
  incoming?: ConnectionPreset
  outgoing?: ConnectionPreset
  autoExpandIncoming?: true
}

export const providerPresets: readonly ProviderPreset[] = [
  {
    id: 'gmail', name: 'Gmail', guide: 'gmail', domains: ['gmail.com', 'googlemail.com'],
    incoming: { host: 'imap.gmail.com', port: 993 }, outgoing: { host: 'smtp.gmail.com', port: 465 },
    credHint: 'gmailHint', placeholder: 'appPassword',
  },
  {
    id: 'icloud', name: 'iCloud', guide: 'icloud', domains: ['icloud.com', 'me.com', 'mac.com'],
    incoming: { host: 'imap.mail.me.com', port: 993 }, outgoing: { host: 'smtp.mail.me.com', port: 587, startTls: true },
    credHint: 'icloudHint', placeholder: 'appSpecificPassword',
  },
  {
    id: 'fastmail', name: 'Fastmail', guide: 'fastmail', domains: ['fastmail.com'],
    incoming: { host: 'imap.fastmail.com', port: 993 }, outgoing: { host: 'smtp.fastmail.com', port: 465 },
    credHint: 'fastmailHint', placeholder: 'appPassword',
  },
  {
    id: 'yahoo', name: 'Yahoo', guide: 'yahoo', domains: ['yahoo.com'],
    incoming: { host: 'imap.mail.yahoo.com', port: 993 }, outgoing: { host: 'smtp.mail.yahoo.com', port: 465 },
    credHint: 'yahooHint', placeholder: 'appPassword',
  },
  {
    id: 'zoho', name: 'Zoho', guide: 'zoho', domains: ['zoho.com'],
    incoming: { host: 'imap.zoho.com', port: 993 }, outgoing: { host: 'smtp.zoho.com', port: 465 },
    credHint: 'zohoHint', placeholder: 'appPassword',
  },
  {
    id: 'proton', name: 'Proton Bridge', guide: 'proton-mail-bridge', domains: ['proton.me', 'protonmail.com', 'pm.me'],
    incoming: { host: '127.0.0.1', port: 1143, startTls: true }, outgoing: { host: '127.0.0.1', port: 1025, startTls: true },
    credHint: 'protonHint', placeholder: 'bridgePassword', autoExpandIncoming: true,
  },
  {
    id: 'qq', name: { key: 'qqMail' }, guide: 'qq-mail', domains: ['qq.com'],
    incoming: { host: 'imap.qq.com', port: 993 }, outgoing: { host: 'smtp.qq.com', port: 465 },
    credHint: 'qqHint', placeholder: 'authorizationCode',
  },
  {
    id: 'netease', name: { key: 'neteaseMail' }, guide: 'netease', domains: ['163.com', '126.com', 'yeah.net'],
    incoming: { host: 'imap.163.com', port: 993 }, outgoing: { host: 'smtp.163.com', port: 465 },
    credHint: 'neteaseHint', placeholder: 'authorizationCode',
  },
  {
    id: 'aliyun', name: { key: 'alibabaMail' }, guide: 'aliyun-mail', domains: [],
    incoming: { host: 'imap.qiye.aliyun.com', port: 993 }, outgoing: { host: 'smtp.qiye.aliyun.com', port: 465 },
    credHint: 'aliyunHint', placeholder: 'clientPassword',
  },
  {
    id: 'tencent', name: { key: 'tencentExmail' }, guide: 'tencent-exmail', domains: [],
    incoming: { host: 'imap.exmail.qq.com', port: 993 }, outgoing: { host: 'smtp.exmail.qq.com', port: 465 },
    credHint: 'tencentHint', placeholder: 'clientPassword',
  },
]

export const customProvider: ProviderPreset = {
  id: 'custom', name: { key: 'customImapSmtp' }, guide: 'custom-imap-smtp', domains: [],
  credHint: 'customHint', placeholder: 'passwordOrAppPassword', autoExpandIncoming: true,
}

export const providerName = (provider: ProviderPreset, m: Messages): string =>
  typeof provider.name === 'string' ? provider.name : m[provider.name.key]

export const outlookProvider = { guide: 'outlook-microsoft-365' }
const outlookDomains = ['outlook.com', 'hotmail.com', 'live.com']

const guidePrefix: Record<Locale, string> = {
  en: '', 'zh-Hans': '/zh', 'zh-Hant': '/zh-tw', ja: '/ja', ko: '/ko',
  de: '/de', fr: '/fr', es: '/es', 'pt-BR': '/pt-br',
}

export const providerGuideUrl = (provider: { guide: string }, locale: Locale): string =>
  `${documentationOrigin}${guidePrefix[locale]}/providers/#${provider.guide}`

function emailDomain(email: string): string {
  return /^[^@\s]+@([^@\s]+)$/.exec(email.trim().toLowerCase())?.[1] ?? ''
}

export function resolveProvider(email: string, incoming?: Pick<Endpoint, 'host' | 'port'>): ProviderPreset | undefined {
  const host = incoming?.host.trim().toLowerCase()
  const domain = emailDomain(email)
  return (host ? providerPresets.find((provider) => (
    (host === provider.incoming?.host && (provider.id !== 'proton' || incoming?.port === provider.incoming.port))
    || (provider.id === 'zoho' && host === 'imappro.zoho.com')
    || (provider.id === 'netease' && provider.domains.some((alias) => host === `imap.${alias}`))
  )) : undefined) ?? providerPresets.find((provider) => provider.domains.includes(domain))
}

export const blankEndpoint = (port: number): Endpoint => ({
  host: '', port, user_name: '', use_ssl: true, start_ssl: false, verify_ssl: true,
})

export function mailSuggestion(email: string, explicitProvider: ProviderPreset | null = null) {
  const domain = emailDomain(email)
  const provider = explicitProvider ?? resolveProvider(email)
  const requiresOAuth = !provider && outlookDomains.includes(domain)
  const hasDomain = domain.includes('.')
  const guessHosts = hasDomain && !requiresOAuth && (!provider || (provider.id === 'netease' && provider.domains.includes(domain)))
  const login = provider?.id === 'proton' ? '' : email
  const endpoint = (preset: ConnectionPreset | undefined, fallbackPort: number, prefix: 'imap' | 'smtp'): Endpoint => ({
    ...blankEndpoint(preset?.port ?? fallbackPort),
    host: guessHosts ? `${prefix}.${domain}` : preset?.host ?? '',
    user_name: login,
    use_ssl: !preset?.startTls,
    start_ssl: preset?.startTls === true,
  })
  return {
    provider, requiresOAuth, hasDomain,
    incoming: endpoint(provider?.incoming, 993, 'imap'),
    outgoing: endpoint(provider?.outgoing, 465, 'smtp'),
  }
}
