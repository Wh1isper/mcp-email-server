import { ExternalLink } from 'lucide-react'

export function ProviderGuideLink({ href, children }: { href: string; children: string }) {
  return <a className="provider-guide-link with-icon" href={href} target="_blank" rel="noopener noreferrer">{children}<ExternalLink size={14} aria-hidden="true" /></a>
}
