import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/store.ts', import.meta.url))],
  bundle: true,
  platform: 'node',
  packages: 'external',
  write: false,
})
const module = { exports: {} }
new Function('module', 'require', 'window', compiled.text)(module, createRequire(import.meta.url), {})
const { useApp } = module.exports

test('el diálogo cuenta solo pendientes y pide escuchar sin forzar', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async (url) =>
    Response.json({ count: url === '/api/quality/pending' ? 1 : 0 }))
  const ask = t.mock.method(useApp.getState(), 'askAnalyze', async () => ({ music: false, quality: true }))
  const toast = t.mock.method(useApp.getState(), 'toast', () => {})

  await useApp.getState().analyzeTracks([1], [1, 2, 2])

  assert.deepEqual(ask.mock.calls[0]?.arguments, [{ musicCount: 1, qualityCount: 1 }])
  assert.deepEqual(fetch.mock.calls.map(({ arguments: [url, request] }) => [url, JSON.parse(request.body)]), [
    ['/api/quality/pending', { track_ids: [1, 2] }],
    ['/api/quality/listen', { track_ids: [1, 2], again: false, confirmed: true }],
  ])
  assert.equal(toast.mock.callCount(), 1)
})

test('analizar sin pendientes muestra un aviso neutro y no abre el diálogo', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ count: 0 }))
  const toast = t.mock.method(useApp.getState(), 'toast', () => {})

  await useApp.getState().analyzeTracks([], [5])
  await useApp.getState().analyzeTracks([])

  assert.equal(useApp.getState().analyzePrompt, null)
  assert.deepEqual(fetch.mock.calls.map(({ arguments: [url, request] }) => [url, JSON.parse(request.body)]), [
    ['/api/quality/pending', { track_ids: [5] }],
  ])
  assert.deepEqual(toast.mock.calls.map(({ arguments: args }) => args), [
    ['Ya está todo analizado'],
    ['Ya está todo analizado'],
  ])
})

test('el diálogo recibe el motivo por el que no hay análisis musical', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({ count: 1 }))
  const ask = t.mock.method(useApp.getState(), 'askAnalyze', async () => null)
  const musicDisabledReason = 'Los temas de rekordbox ya vienen analizados desde rekordbox.'

  await useApp.getState().analyzeTracks([], [5], { musicDisabledReason })

  assert.deepEqual(ask.mock.calls[0]?.arguments, [{ musicCount: 0, qualityCount: 1, musicDisabledReason }])
})

test('revisar sin pendientes consulta los temas y muestra un aviso neutro', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ count: 0 }))
  const toast = t.mock.method(useApp.getState(), 'toast', () => {})

  const emptyMessage = 'Todo al día: ningún archivo cambió'
  await useApp.getState().listenQuality([5, 9], false, emptyMessage)

  const [url, request] = fetch.mock.calls[0].arguments
  assert.equal(fetch.mock.callCount(), 1)
  assert.equal(url, '/api/quality/listen')
  assert.deepEqual(JSON.parse(request.body), { track_ids: [5, 9], again: false, confirmed: false })
  assert.deepEqual(toast.mock.calls[0]?.arguments, [emptyMessage])
})
