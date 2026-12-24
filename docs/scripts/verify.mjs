import assert from 'node:assert/strict'
import { existsSync, globSync, readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
import { load } from 'cheerio'
import { locales, localeOf, origin, prefix } from '../src/locales.mjs'
import { published } from '../src/sources.mjs'

const site = '../site'
const text = path => readFileSync(site + path, 'utf8')
const legacy = JSON.parse(readFileSync('scripts/published-headings.json', 'utf8'))
const languages = Object.entries(locales)
const articles = 'blog/local-email-mcp-architecture-and-imap-quirks/'
const ids = new Map()
const links = []
const titles = new Set()
const descriptions = new Set()
const unique = (values, value, path) => {
  assert(value?.trim() && !values.has(value), `${path}: empty or duplicate ${value}`)
  values.add(value)
}
const paths = new Set(globSync('**/index.html', { cwd: site }).map(file => '/' + file.replaceAll('\\', '/').slice(0, -10)))
const english = [...published].filter(path => localeOf(path) === 'root')
assert.equal(published.size, 64)
assert.deepEqual(paths, new Set(languages.flatMap(([key]) => english.map(path => prefix(key) + path.slice(1)))))

for (const path of paths) {
  const $ = load(text(path + 'index.html'))
  const key = localeOf(path)
  const { tag, lang } = locales[key]
  const slug = path.slice(prefix(key).length)
  const real = published.has(path)
  const canonical = origin + (real ? path : `/${slug}`)
  const one = selector => {
    const nodes = $(selector)
    assert.equal(nodes.length, 1, `${path}: expected one ${selector}`)
    return nodes
  }
  const meta = name => one(`meta[${name.startsWith('og:') ? 'property' : 'name'}="${name}"]`).attr('content')
  assert.equal(one('html').attr('lang'), tag, path)
  assert.equal(one('main').attr('lang'), real ? tag : 'en', path)
  assert.equal(one('link[rel=canonical]').attr('href'), canonical, path)
  assert.equal(meta('og:url'), canonical)
  assert.equal(one('link[rel="shortcut icon"]').attr('href'), '/favicon.svg')
  assert.equal(one('.brand img').attr('src'), '/favicon.svg')
  assert.equal($('.bar starlight-lang-select option').length, languages.length)
  assert.equal(one('main h1').text().trim().length > 0, true)
  assert.equal($('main[data-pagefind-body]').length, Number(real), path)
  const alternates = $('link[hreflang]').toArray().map(node => [$(node).attr('hreflang'), $(node).attr('href')])
  const schemas = $('script[type="application/ld+json"]').toArray().map(node => JSON.parse($(node).html()))
  if (real) {
    unique(titles, one('title').text(), path)
    unique(descriptions, meta('description'), path)
    assert.equal($('meta[name=robots], .fallback').length, 0, path)
    const expected = languages.filter(([code]) => published.has(prefix(code) + slug))
      .map(([code, locale]) => [locale.tag, origin + prefix(code) + slug])
    expected.push(['x-default', `${origin}/${slug}`])
    assert.deepEqual(alternates.sort(), expected.sort(), path)
    const image = meta('og:image')
    assert.equal(image, meta('twitter:image'))
    assert.equal(new URL(image).origin, origin)
    const png = readFileSync(site + new URL(image).pathname)
    assert.equal(png.toString('ascii', 1, 4), 'PNG')
    assert.deepEqual([png.readUInt32BE(16), png.readUInt32BE(20)], [1200, 630])
    assert.equal(meta('twitter:card'), 'summary_large_image')
    assert.equal(meta('twitter:title'), meta('og:title'))
    assert.equal(meta('og:description'), meta('description'))
    assert.equal(meta('twitter:description'), meta('description'))
    assert.equal(meta('og:type'), slug === articles ? 'article' : 'website')
    if (!slug || slug === articles) {
      assert.equal(schemas.length, 1)
      assert.equal(schemas[0]['@type'], slug ? 'TechArticle' : 'SoftwareApplication')
      assert.equal(schemas[0].datePublished, slug ? '2026-12-18' : undefined)
      assert.equal(schemas[0].inLanguage, tag)
      assert.equal(schemas[0].url, canonical)
    } else assert.deepEqual(schemas, [])
    if (!slug) {
      assert.deepEqual($('[role=tab]').toArray().map(el => $(el).text().trim()), ['Claude Desktop', 'Cursor', 'Claude Code', 'Codex', 'OpenClaw', 'Hermes Agent'])
      assert.equal($('[role=tabpanel] button[data-code]').length, 6)
      one('button[data-code="uvx mcp-email-server@latest ui"]')
      assert.equal($('.providers a').length, 12)
    }
  } else {
    assert.equal(meta('robots'), 'noindex', path)
    assert.deepEqual(alternates, [], path)
    assert.deepEqual(schemas, [], path)
    const dictionary = JSON.parse(readFileSync(`src/content/i18n/${lang}.json`, 'utf8'))
    assert.equal(one('.fallback').text().trim(), dictionary['i18n.untranslatedContent'], path)
    one('main [data-pagefind-ignore] .sl-markdown-content')
  }
  if (slug === articles || slug === 'validation/') {
    const svg = one('.diagram svg.flowchart')
    assert(svg.find('path').length && svg.find('text').length, path)
    assert(!svg.text().includes('Syntax error'), path)
    if (path === `/zh/${articles}`) assert.match(svg.find('text').text(), /用户操作的管理面/)
  }
  assert.equal($('pre[data-language=mermaid], script[src*=mermaid]').length, 0)
  const prose = $('main .sl-markdown-content').clone()
  prose.find('pre, code, script, style').remove()
  assert.doesNotMatch(prose.text(), /\*\*[^*\n]{1,80}\*\*/, `${path}: unrendered Markdown bold`)
  const anchors = new Set($('[id]').toArray().map(node => node.attribs.id))
  ids.set(path, anchors)
  for (const id of legacy[path] ?? []) assert(anchors.has(id), `${path} lost #${id}`)
  for (const link of $('a[href], img[src], script[src], link[rel=stylesheet]').toArray()) {
    const href = link.attribs.href ?? link.attribs.src
    const url = new URL(href, origin + path)
    if (url.origin === origin) links.push([path, url.pathname, decodeURIComponent(url.hash.slice(1))])
  }
}
for (const path of Object.keys(legacy)) assert(ids.has(path), `Missing published route: ${path}`)
for (const [path, dest, anchor] of links) {
  if (ids.has(dest)) {
    if (anchor) assert(ids.get(dest).has(anchor), `${path} → ${dest}#${anchor}`)
  } else assert(!dest.endsWith('/') && existsSync(site + dest), `${path} → ${dest}`)
}

const sitemaps = new Set()
const pagefind = JSON.parse(text('/pagefind/pagefind-entry.json'))
for (const [key, { tag }] of languages) {
  const base = prefix(key)
  const pages = [...published].filter(path => localeOf(path) === key)
  const urls = pages.map(path => origin + path).sort()
  const map = load(text(`${base}sitemap.xml`), { xml: true })
  assert.deepEqual(map('url > loc').toArray().map(node => map(node).text()).sort(), urls, key)
  sitemaps.add(`Sitemap: ${origin}${base}sitemap.xml`)
  const index = text(`${base}llms.txt`)
  assert.deepEqual([...index.matchAll(/\[[^\]]+\]\(([^)]+)\)/g)].map(m => m[1]).sort(), urls)
  assert.doesNotMatch(index, /(?:password|token|secret)\s*=|#bootstrap=|Bearer\s+\S+|https?:\/\/[^/\s]+@/i)
  assert.equal(pagefind.languages[tag.toLowerCase()].page_count, pages.length)
}
assert.deepEqual(new Set(text('/robots.txt').split('\n').filter(line => line.startsWith('Sitemap:'))), sitemaps)
assert.deepEqual(globSync('sitemap*.xml', { cwd: site }), ['sitemap.xml'])
const indexed = globSync('pagefind/fragment/*.pf_fragment', { cwd: site }).map(file => {
  const data = gunzipSync(readFileSync(`${site}/${file}`)).toString()
  return JSON.parse(data.slice(data.indexOf('{'))).url
})
assert.deepEqual(indexed.sort(), [...published].sort())
assert(text('/pagefind/pagefind.js').length > 0)
const headers = text('/_headers')
for (const field of ['X-Content-Type-Options: nosniff', 'Referrer-Policy: strict-origin-when-cross-origin', 'Permissions-Policy: camera=(), microphone=(), geolocation=()', '/_astro/*\n  Cache-Control: public, max-age=31536000, immutable']) assert(headers.includes(field), field)
const notFound = load(text('/404.html'))
assert.match(notFound('main h1').text(), /404/)
assert.equal(notFound('meta[name=robots]').attr('content'), 'noindex')
console.log(`Verified ${published.size} authored pages, ${paths.size - published.size} fallbacks, ${Object.values(legacy).flat().length} published IDs, ${links.length} internal links, ${indexed.length} Pagefind entries and ${sitemaps.size} sitemaps.`)
