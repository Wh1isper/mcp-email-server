import { defineRouteMiddleware } from '@astrojs/starlight/route-data'
import { locales, origin, prefix } from './locales.mjs'
import { published } from './sources.mjs'

export const onRequest = defineRouteMiddleware(({ locals, url }) => {
  const route = locals.starlightRoute
  const locale = locales[route.locale ?? 'root']
  const slug = url.pathname.slice(prefix(route.locale).length)
  const { title, description, date_published } = route.entry.data
  const canonical = origin + (route.isFallback ? `/${slug}` : url.pathname)
  const image = `${origin}/og-docs-${slug === 'security/' ? 'page' : 'home'}.png`
  route.lang = locale.tag
  route.entryMeta = { ...route.entryMeta, lang: route.isFallback ? 'en' : locale.tag }
  route.head = route.head.filter(({ attrs }) => !attrs?.hreflang && attrs?.rel !== 'canonical' && !attrs?.property?.startsWith('og:'))
  const head = route.head
  if (route.isFallback || !published.has(url.pathname)) {
    head.push({ tag: 'meta', attrs: { name: 'robots', content: 'noindex' } })
    // A fallback shares its entry with the English page. Do not mutate that object.
    route.entry = { ...route.entry, data: { ...route.entry.data, pagefind: false } }
    if (!route.isFallback) return
  } else {
    for (const [key, { tag }] of Object.entries(locales)) {
      const path = prefix(key) + slug
      if (published.has(path)) head.push({ tag: 'link', attrs: { rel: 'alternate', hreflang: tag, href: origin + path } })
    }
    head.push({ tag: 'link', attrs: { rel: 'alternate', hreflang: 'x-default', href: `${origin}/${slug}` } })
    if (!slug || date_published) {
      const schema = {
        '@context': 'https://schema.org', url: canonical, inLanguage: locale.tag, description,
        ...(date_published ? {
          '@type': 'TechArticle', headline: title, mainEntityOfPage: canonical, datePublished: date_published,
          author: { '@type': 'Person', name: 'wh1isper', url: 'https://github.com/wh1isper' },
        } : {
          '@type': 'SoftwareApplication', name: route.siteTitle, applicationCategory: 'DeveloperApplication',
          operatingSystem: 'Windows, macOS, Linux', downloadUrl: 'https://pypi.org/project/mcp-email-server/',
          codeRepository: 'https://github.com/Wh1isper/mcp-email-server', license: 'https://opensource.org/license/bsd-3-clause',
        }),
      }
      head.push({ tag: 'script', attrs: { type: 'application/ld+json' }, content: JSON.stringify(schema).replaceAll('<', '\\u003c') })
    }
  }
  head.push({ tag: 'link', attrs: { rel: 'canonical', href: canonical } })
  const openGraph = { title, description, image, type: date_published ? 'article' : 'website', site_name: route.siteTitle, url: canonical, locale: route.isFallback ? locales.root.og : locale.og }
  for (const [key, content] of Object.entries(openGraph)) head.push({ tag: 'meta', attrs: { property: `og:${key}`, content } })
  for (const [key, content] of Object.entries({ title, description, image })) head.push({ tag: 'meta', attrs: { name: `twitter:${key}`, content } })
})
