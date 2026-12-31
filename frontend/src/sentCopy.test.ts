import { previewSentCopy } from './sentCopy'
import { blankEndpoint } from './providerPresets'
import cases from './test/sentCopyCases.json'

test.each(cases)('previews the same Sent decision as the server: %o', ({ smtp, imap, folder, user, reason }) => {
  const enabled = reason !== 'provider_auto_saves'
  for (const save_to_sent of [null, false, true]) {
    expect(previewSentCopy({
      incoming: { ...blankEndpoint(993), host: imap ?? 'imap.example.test', user_name: 'alice' },
      outgoing: smtp ? { ...blankEndpoint(465), host: smtp, user_name: user ?? 'alice' } : null,
      save_to_sent,
      sent_folder_name: folder ?? null,
    })).toEqual({
      save_to_sent,
      effective_save_to_sent: save_to_sent ?? enabled,
      default_save_to_sent: enabled,
      save_to_sent_default_reason: reason,
    })
  }
})
