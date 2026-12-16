import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import { notices } from './notices.mjs'

export default defineConfig({
  plugins: [
    svelte(),
    {
      name: 'deck-notices',
      apply: 'build',
      generateBundle(options, bundle) {
        if (options.format === 'iife') return // preview.mjs embeds its own notices
        this.emitFile({
          type: 'asset',
          fileName: 'THIRD_PARTY.txt',
          source: notices(Object.values(bundle)),
        })
      },
    },
  ],
})
