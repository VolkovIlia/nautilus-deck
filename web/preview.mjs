import { notices as bundledNotices } from './notices.mjs'
// Bundle just the order viewer and synthetic data. Never load a server's state directory.
import { build } from 'vite'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, openSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { resolve } from 'node:path'
const root = resolve('..')
const tmp = mkdtempSync(resolve(tmpdir(), 'deck-example-'))
const fork = process.env.FORK || resolve(root, '../nautilus_trader-moex-tbank')
const sample = JSON.parse(readFileSync('../tests/sample.json', 'utf8'))
if (sample.mode !== 'Backtest' || sample.data || sample.plugin) throw Error('Use generated candles only')
execFileSync(resolve(fork, 'python/.venv/bin/python'), ['-I', resolve(root, 'deck/launch.py')], {
  cwd: tmp,
  stdio: [openSync('../tests/sample.json', 'r'), 'ignore', 'inherit'],
  env: { FORK: fork, HOME: tmp, PATH: '/usr/bin:/bin' },
  timeout: 30000,
})
const { candles, order_log } = JSON.parse(readFileSync(resolve(tmp, 'status.json'), 'utf8'))
const data = JSON.stringify({
  id: 'synthetic',
  mode: 'Backtest',
  strategy: { name: 'EMA Trend', symbol: 'SBER' },
  candles,
  order_log,
}).replaceAll('<', '\\u003c')
const result = await build({
  build: {
    write: false,
    lib: { entry: 'src/preview.ts', formats: ['iife'], name: 'DeckPreview' },
    cssCodeSplit: false,
  },
})
const { output } = Array.isArray(result) ? result[0] : result
const js = output.find((x) => x.type === 'chunk').code.replace(/<\/script/gi, '<\\/script')
const css = output.find((x) => x.fileName.endsWith('.css')).source
const notices = ['LICENSE', 'COPYING']
  .map((file) => readFileSync(resolve(root, file), 'utf8'))
  .concat(bundledNotices(output, true))
  .join('\n')
  .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
writeFileSync(
  '../docs/preview.html',
  `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'"><title>Nautilus Deck · Заявки</title><style>${css}:root{--mono:monospace;font-family:Arial,sans-serif}body{margin:0;background:#111113}</style></head><body><div id="preview"></div><script id="sample" type="application/json">${data}</script><script>${js}</script><pre hidden>Nautilus Deck · LGPL-3.0-only · https://github.com/VolkovIlia/nautilus-deck\n${notices}</pre></body></html>`,
)
