import { ExternalLink } from 'lucide-react'

import { useLocale } from '../i18n/messages'
import { providerGuideUrl } from '../providerPresets'

export function ProviderGuideLink({ provider, children }: { provider: { guide: string }; children: string }) {
  const href = providerGuideUrl(provider, useLocale())
  return <a className="provider-guide-link with-icon" href={href} target="_blank" rel="noopener noreferrer">{children}<ExternalLink size={14} aria-hidden="true" /></a>
}
