import defaults from '../../mcp_email_server/sent_copy_defaults.json'
import type { Messages } from './i18n/messages'
import type { AccountInput, SentCopySettings } from './types'

const autoSaves = new Map<string, string | null>(Object.entries(defaults))

// Preview unsaved endpoint edits locally. Persisted accounts and imports use the server's decision.
export function previewSentCopy({ incoming, outgoing, sent_folder_name, save_to_sent }: Pick<AccountInput, 'incoming' | 'outgoing' | 'sent_folder_name' | 'save_to_sent'>): SentCopySettings {
  const requiredHost = outgoing && autoSaves.get(outgoing.host.trim().toLowerCase())
  const login = outgoing?.user_name.trim().toLowerCase()
  const sameAccount = login && login === incoming.user_name.trim().toLowerCase()
  const providerSaves = sameAccount && (requiredHost === null || requiredHost === incoming.host.trim().toLowerCase())
  const reason = sent_folder_name?.trim() ? 'custom_sent_folder' : providerSaves ? 'provider_auto_saves' : 'app_default'
  const enabled = reason !== 'provider_auto_saves'
  return {
    save_to_sent,
    effective_save_to_sent: save_to_sent ?? enabled,
    default_save_to_sent: enabled,
    save_to_sent_default_reason: reason,
  }
}

export function sentCopyLabel(account: SentCopySettings, m: Messages): string {
  if (account.save_to_sent === null) return `${m.sentDefault} (${account.effective_save_to_sent ? m.on : m.off})`
  return account.save_to_sent ? m.sentAlways : m.off
}
