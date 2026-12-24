import { globSync } from 'node:fs'

// Only authored files are eligible for discovery, never Starlight's fallback copies.
export const published = new Set(
  globSync('**/*.{md,mdx}', { cwd: 'src/content/docs' })
    .map(file => '/' + file.replaceAll('\\', '/').replace(/\.mdx?$/, '/').replace(/\bindex\/$/, ''))
)
