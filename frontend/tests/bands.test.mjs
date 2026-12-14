import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/components/mixlab/bands.ts', import.meta.url))],
  platform: 'node', format: 'esm', write: false,
})
const { buildBands } = await import(`data:text/javascript;base64,${Buffer.from(compiled.text).toString('base64')}`)

// 4 s a 44,1 kHz: 60 Hz en el primer segundo, 1 kHz en el segundo, 8 kHz en el tercero, silencio en el cuarto
const sr = 44100
const data = new Float32Array(sr * 4)
for (let i = 0; i < data.length; i++) {
  const s = Math.floor(i / sr), f = [60, 1000, 8000, 0][s]
  data[i] = f ? 0.5 * Math.sin(2 * Math.PI * f * i / sr) : 0
}
const buffer = { sampleRate: sr, length: data.length, duration: 4, numberOfChannels: 1, getChannelData: () => data }

const run = () => new Promise((ok) => buildBands(buffer, ok))
const at = (arr, rate, t) => arr[Math.floor(t * rate)]

test('cada banda responde solo a su zona del espectro, sin Web Audio', async () => {
  const b = await run()
  for (const [name, t, expected] of [['lo', 0.5, true], ['mi', 0.5, false], ['hi', 0.5, false],
    ['lo', 1.5, false], ['mi', 1.5, true], ['hi', 1.5, false],
    ['lo', 2.5, false], ['mi', 2.5, false], ['hi', 2.5, true],
    ['lo', 3.5, false], ['mi', 3.5, false], ['hi', 3.5, false]]) {
    const v = at(b[name], b.rate, t)
    assert.ok(expected ? v > 100 : v < 40, `${name} @${t}s = ${v}`)
  }
})

test('se corta si se cancela', async () => {
  let called = false
  const stop = buildBands(buffer, () => { called = true })
  stop()
  await new Promise((r) => setTimeout(r, 300))
  assert.equal(called, false)
})
