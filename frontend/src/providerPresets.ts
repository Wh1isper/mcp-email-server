import type { Endpoint } from './types'

const providersPage = 'https://mcp-email-server.wh1isper.top/providers/'

type ConnectionPreset = { host: string; port: number; startTls?: true }
export type ProviderId = 'gmail' | 'icloud' | 'fastmail' | 'yahoo' | 'zoho' | 'proton' | 'qq' | 'netease' | 'aliyun' | 'tencent' | 'custom'
export type ProviderPreset = {
  id: ProviderId
  name: string
  guide: string
  domains: readonly string[]
  credHint: string
  placeholder: string
  incoming?: ConnectionPreset
  outgoing?: ConnectionPreset
  autoExpandIncoming?: true
}

export const providerPresets: readonly ProviderPreset[] = [
  {
    id: 'gmail', name: 'Gmail', guide: 'gmail', domains: ['gmail.com', 'googlemail.com'],
    incoming: { host: 'imap.gmail.com', port: 993 }, outgoing: { host: 'smtp.gmail.com', port: 465 },
    credHint: 'Use a Google App Password (requires 2-Step Verification).', placeholder: 'App password',
  },
  {
    id: 'icloud', name: 'iCloud', guide: 'icloud', domains: ['icloud.com', 'me.com', 'mac.com'],
    incoming: { host: 'imap.mail.me.com', port: 993 }, outgoing: { host: 'smtp.mail.me.com', port: 587, startTls: true },
    credHint: 'Use an Apple App-Specific Password. IMAP login may be the part before @.', placeholder: 'App-specific password',
  },
  {
    id: 'fastmail', name: 'Fastmail', guide: 'fastmail', domains: ['fastmail.com'],
    incoming: { host: 'imap.fastmail.com', port: 993 }, outgoing: { host: 'smtp.fastmail.com', port: 465 },
    credHint: 'Create a Mail app password in Fastmail Privacy & Security settings.', placeholder: 'App password',
  },
  {
    id: 'yahoo', name: 'Yahoo', guide: 'yahoo', domains: ['yahoo.com'],
    incoming: { host: 'imap.mail.yahoo.com', port: 993 }, outgoing: { host: 'smtp.mail.yahoo.com', port: 465 },
    credHint: 'Generate an app password in Yahoo Account Security.', placeholder: 'App password',
  },
  {
    id: 'zoho', name: 'Zoho', guide: 'zoho', domains: ['zoho.com'],
    incoming: { host: 'imap.zoho.com', port: 993 }, outgoing: { host: 'smtp.zoho.com', port: 465 },
    credHint: 'Enable IMAP in Zoho Mail. Paid custom domains use imappro.zoho.com.', placeholder: 'App password',
  },
  {
    id: 'proton', name: 'Proton Bridge', guide: 'proton-mail-bridge', domains: ['proton.me', 'protonmail.com', 'pm.me'],
    incoming: { host: '127.0.0.1', port: 1143, startTls: true }, outgoing: { host: '127.0.0.1', port: 1025, startTls: true },
    credHint: 'Run Proton Bridge locally and enter the Bridge username and password.', placeholder: 'Bridge password', autoExpandIncoming: true,
  },
  {
    id: 'qq', name: 'QQ Mail', guide: 'qq-mail', domains: ['qq.com'],
    incoming: { host: 'imap.qq.com', port: 993 }, outgoing: { host: 'smtp.qq.com', port: 465 },
    credHint: 'Enable IMAP/SMTP in QQ Webmail and use the authorization code (授权码).', placeholder: 'Authorization code',
  },
  {
    id: 'netease', name: 'NetEase', guide: 'netease', domains: ['163.com', '126.com', 'yeah.net'],
    incoming: { host: 'imap.163.com', port: 993 }, outgoing: { host: 'smtp.163.com', port: 465 },
    credHint: 'Enable IMAP/SMTP in NetEase Webmail and use the authorization code (授权密码).', placeholder: 'Authorization code',
  },
  {
    id: 'aliyun', name: 'Alibaba Mail', guide: 'aliyun-mail', domains: [],
    incoming: { host: 'imap.qiye.aliyun.com', port: 993 }, outgoing: { host: 'smtp.qiye.aliyun.com', port: 465 },
    credHint: 'Enable third-party access in Alibaba Mail and use a client password.', placeholder: 'Client password',
  },
  {
    id: 'tencent', name: 'Tencent Exmail', guide: 'tencent-exmail', domains: [],
    incoming: { host: 'imap.exmail.qq.com', port: 993 }, outgoing: { host: 'smtp.exmail.qq.com', port: 465 },
    credHint: 'Enable third-party IMAP/SMTP and generate a client password (客户端专用密码).', placeholder: 'Client password',
  },
]

export const customProvider: ProviderPreset = {
  id: 'custom', name: 'Custom IMAP/SMTP', guide: 'custom-imap-smtp', domains: [],
  credHint: "Enter your provider's IMAP and SMTP server details below.", placeholder: 'Password or app password', autoExpandIncoming: true,
}

const outlookProvider = { guide: 'outlook-microsoft-365' }
const outlookDomains = ['outlook.com', 'hotmail.com', 'live.com']

export const providerGuideUrl = (provider: { guide: string }): string => `${providersPage}#${provider.guide}`
export const outlookGuideUrl = providerGuideUrl(outlookProvider)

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
