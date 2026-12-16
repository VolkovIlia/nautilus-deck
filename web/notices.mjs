import { readFileSync } from 'node:fs'

const licenses = {
  svelte: 'svelte',
  '@lucide/svelte': 'lucide',
  clsx: 'clsx',
  vite: 'vite',
  'fancy-canvas': 'fancy-canvas',
  'lightweight-charts': 'lightweight-charts',
  '@fontsource-variable/inter': 'inter',
  '@fontsource/ibm-plex-mono': 'ibm-plex-mono',
}

// Include only code that reached a chunk, not every package installed by npm.
export function notices(output, preview = false) {
  const names = new Set(preview ? [] : ['@fontsource-variable/inter', '@fontsource/ibm-plex-mono'])
  for (const chunk of output) {
    if (chunk.type !== 'chunk') continue
    for (const [id, info] of Object.entries(chunk.modules)) {
      if (!info.renderedLength) continue
      if (id.startsWith('\0vite')) names.add('vite')
      const path = id.replaceAll('\\', '/')
      if (!path.includes('/node_modules/')) continue
      const parts = path.split('/node_modules/').at(-1).split('/')
      names.add(parts[0].startsWith('@') ? parts.slice(0, 2).join('/') : parts[0])
    }
  }
  return [...names]
    .sort()
    .map((name) => {
      if (!Object.hasOwn(licenses, name)) throw Error('Review bundled dependency license: ' + name)
      const file = new URL('../licenses/' + licenses[name] + '.txt', import.meta.url)
      return name + '\n' + readFileSync(file, 'utf8').trim()
    })
    .join('\n\n')
}
