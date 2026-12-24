// Starlight ships UI dictionaries by region. Public language tags match the local UI.
export const locales = {
  root: { label: 'English', lang: 'en', tag: 'en', og: 'en_US' },
  zh: { label: '简体中文', lang: 'zh-CN', tag: 'zh-Hans', og: 'zh_CN' },
  'zh-tw': { label: '繁體中文', lang: 'zh-TW', tag: 'zh-Hant', og: 'zh_TW' },
  ja: { label: '日本語', lang: 'ja', tag: 'ja', og: 'ja_JP' },
  ko: { label: '한국어', lang: 'ko', tag: 'ko', og: 'ko_KR' },
  de: { label: 'Deutsch', lang: 'de', tag: 'de', og: 'de_DE' },
  fr: { label: 'Français', lang: 'fr', tag: 'fr', og: 'fr_FR' },
  es: { label: 'Español', lang: 'es', tag: 'es', og: 'es_ES' },
  'pt-br': { label: 'Português (BR)', lang: 'pt', tag: 'pt-BR', og: 'pt_BR' },
}

export const origin = 'https://mcp-email-server.wh1isper.top'
export const prefix = (locale) => locale && locale !== 'root' ? `/${locale}/` : '/'
export const localeOf = (path) => Object.hasOwn(locales, path.split('/')[1]) ? path.split('/')[1] : 'root'
