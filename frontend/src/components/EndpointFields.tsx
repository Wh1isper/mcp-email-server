import type { Endpoint } from '../types'

export type EndpointSuggestionField = 'host' | 'port' | 'user_name' | 'transport' | 'verify_ssl'
export type EndpointTouches = Record<EndpointSuggestionField, boolean>

export const endpointTouches = (touched: boolean): EndpointTouches => ({
  host: touched, port: touched, user_name: touched, transport: touched, verify_ssl: touched,
})

export const applyEndpointSuggestion = (current: Endpoint, suggestion: Endpoint, touched: EndpointTouches): Endpoint => ({
  host: touched.host ? current.host : suggestion.host,
  port: touched.port || touched.transport ? current.port : suggestion.port,
  user_name: touched.user_name ? current.user_name : suggestion.user_name,
  use_ssl: touched.transport ? current.use_ssl : suggestion.use_ssl,
  start_ssl: touched.transport ? current.start_ssl : suggestion.start_ssl,
  verify_ssl: touched.verify_ssl ? current.verify_ssl : suggestion.verify_ssl,
})

export function EndpointFields({ id, value, portTouched, onChange }: {
  id: 'incoming' | 'outgoing'
  value: Endpoint
  portTouched: boolean
  onChange: (value: Endpoint, touchedField: EndpointSuggestionField) => void
}) {
  const incoming = id === 'incoming'
  const update = <K extends keyof Endpoint>(key: K, next: Endpoint[K], field: EndpointSuggestionField) => onChange({ ...value, [key]: next }, field)
  const transport = value.use_ssl ? 'tls' : value.start_ssl ? 'starttls' : 'plain'
  const standardPort = (next: string) => incoming ? (next === 'tls' ? 993 : 143) : (next === 'tls' ? 465 : 587)

  return (
    <div className="form-grid">
      <div className="field"><label htmlFor={`${id}-host`}>{incoming ? 'Incoming' : 'Outgoing'} mail server</label><input id={`${id}-host`} value={value.host} onChange={(event) => update('host', event.target.value, 'host')} required maxLength={255} placeholder={`${incoming ? 'imap' : 'smtp'}.example.com`} autoCapitalize="none" spellCheck={false} /></div>
      <div className="field"><label htmlFor={`${id}-username`}>Login name</label><input id={`${id}-username`} value={value.user_name} onChange={(event) => update('user_name', event.target.value, 'user_name')} required maxLength={320} autoComplete="username" autoCapitalize="none" spellCheck={false} /></div>
      <div className="field"><label htmlFor={`${id}-transport`}>Security</label><select id={`${id}-transport`} value={transport} onChange={(event) => {
        const next = event.target.value
        onChange({ ...value, port: portTouched ? value.port : standardPort(next), use_ssl: next === 'tls', start_ssl: next === 'starttls' }, 'transport')
      }}><option value="tls">TLS</option><option value="starttls">STARTTLS</option><option value="plain">No encryption</option></select></div>
      <div className="field"><label htmlFor={`${id}-port`}>Port</label><input id={`${id}-port`} type="number" inputMode="numeric" min="1" max="65535" value={Number.isNaN(value.port) ? '' : value.port} onChange={(event) => update('port', event.currentTarget.valueAsNumber, 'port')} required /></div>
      <label className="field-checkbox wide"><input type="checkbox" checked={value.verify_ssl} onChange={(event) => update('verify_ssl', event.target.checked, 'verify_ssl')} /> Verify the server certificate</label>
    </div>
  )
}
