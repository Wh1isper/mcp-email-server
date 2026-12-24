import { readFileSync, renameSync, unlinkSync } from 'node:fs'
import { defineConfig } from 'astro/config'
import { unified } from '@astrojs/markdown-remark'
import starlight from '@astrojs/starlight'
import sitemap from '@astrojs/sitemap'
import { locales, localeOf, origin, prefix } from './src/locales.mjs'
import { published } from './src/sources.mjs'
import { diagrams, headings } from './src/markdown.mjs'

const languages = Object.entries(locales)
const dictionaries = Object.values(locales).map(({ lang }) => [lang, JSON.parse(readFileSync(`src/content/i18n/${lang}.json`, 'utf8'))])
function text(key) {
  const translations = Object.fromEntries(dictionaries.map(([lang, values]) => [lang, values[key]]))
  return { label: translations.en, translations }
}
const page = (slug, key = slug) => ({ slug, ...text(key) })

export default defineConfig({
  site: origin,
  outDir: '../site',
  trailingSlash: 'always',
  build: { format: 'directory' },
  markdown: { processor: unified({ remarkPlugins: [headings, diagrams] }) },
  integrations: [
    starlight({
      title: 'mcp-email-server',
      favicon: '/favicon.svg',
      defaultLocale: 'root',
      locales: Object.fromEntries(languages.map(([key, { label, lang }]) => [key, { label, lang }])),
      routeMiddleware: './src/route.mjs',
      editLink: { baseUrl: 'https://github.com/Wh1isper/mcp-email-server/edit/main/docs/' },
      customCss: ['./src/styles/docs.css'],
      components: {
        Header: './src/components/Header.astro',
        MobileMenuFooter: './src/components/MobileMenuFooter.astro',
        PageTitle: './src/components/PageTitle.astro',
        MarkdownContent: './src/components/MarkdownContent.astro',
        FallbackContentNotice: './src/components/Fallback.astro',
      },
      expressiveCode: { themes: ['github-light', 'github-dark'] },
      sidebar: [
        { ...text('start'), items: [page('index', 'overview'), page('getting-started', 'gettingStarted'), page('security')] },
        { ...text('clients'), items: [
          { slug: 'clients/claude-desktop', label: 'Claude Desktop' },
          { slug: 'clients/claude-code', label: 'Claude Code' },
          { slug: 'clients/codex', label: 'Codex' },
          { slug: 'clients/openclaw', label: 'OpenClaw' },
          { slug: 'clients/hermes-agent', label: 'Hermes Agent' },
        ] },
        { ...text('providers'), items: [
          page('providers', 'allProviders'),
          { slug: 'providers/gmail-imap', label: 'Gmail' },
          { slug: 'providers/icloud-mail', label: 'iCloud Mail' },
          { slug: 'providers/fastmail', label: 'Fastmail' },
          { slug: 'providers/proton-mail-bridge', label: 'Proton Mail Bridge' },
          { slug: 'providers/qq-netease-mail', label: 'QQ Mail & NetEase' },
        ] },
        { ...text('reference'), items: [page('configuration'), page('tools'), page('transports'), page('guides'), page('troubleshooting')] },
        { ...text('development'), items: [page('validation'), page('blog/local-email-mcp-architecture-and-imap-quirks', 'architecture')] },
      ],
    }),
    sitemap({
      filter: url => published.has(new URL(url).pathname),
      chunks: Object.fromEntries(languages.map(([key]) => [key, item => localeOf(new URL(item.url).pathname) === key ? item : undefined])),
    }),
    {
      name: 'published-sitemap-paths',
      hooks: {
        'astro:build:done'({ dir }) {
          // Keep the original sitemap URLs and expose only the locale maps in robots.txt.
          for (const [key] of languages) {
            renameSync(new URL(`sitemap-${key}-0.xml`, dir), new URL(`${prefix(key).slice(1)}sitemap.xml`, dir))
          }
          unlinkSync(new URL('sitemap-index.xml', dir))
        },
      },
    },
  ],
})
