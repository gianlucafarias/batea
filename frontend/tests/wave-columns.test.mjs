import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/components/wave/columns.ts', import.meta.url))],
  platform: 'node',
  format: 'esm',
  write: false,
})
const { sampleSpan, runMax, boxBlur, smoothRadius } = await import(`data:text/javascript;base64,${Buffer.from(compiled.text).toString('base64')}`)

test('con menos de una columna por tramo interpola sin escalones', () => {
  const a = [0, 1, 0, 1]
  const v = Array.from({ length: 12 }, (_, i) => sampleSpan(a, 0.5 + i * 0.2, 0.5 + i * 0.2 + 0.05))
  for (let i = 1; i < v.length; i++) assert.ok(Math.abs(v[i] - v[i - 1]) < 0.35, 'salto brusco')
  assert.ok(Math.abs(sampleSpan(a, 1.45, 1.55) - 1) < 1e-9)           // en el centro de la columna 1 vale la columna
  assert.ok(Math.abs(sampleSpan(a, 1.95, 2.05) - 0.5) < 1e-9)         // entre dos centros, el punto medio
})

test('con una columna o más por tramo toma el máximo de las que toca', () => {
  assert.equal(sampleSpan([0, 0.2, 0.9, 0.1, 0], 0.5, 3.5), 0.9)
  assert.equal(sampleSpan([0.3, 0.4], 0, 2), 0.4)
})

test('máximo móvil y desenfoque conservan el largo y no inventan picos', () => {
  const a = Float32Array.from([0, 0, 1, 0, 0, 0])
  assert.deepEqual(Array.from(runMax(a, 1)), [0, 1, 1, 1, 0, 0])
  const b = boxBlur(Float32Array.from([0, 3, 0]), 1)
  assert.equal(b.length, 3)
  assert.ok(Math.max(...b) <= 3)
  assert.equal(runMax(a, 0), a)
})

test('a nivel de muestra no se suaviza', () => {
  assert.equal(smoothRadius(0.0001), 0)
  assert.equal(smoothRadius(0.01), 1)
  assert.ok(smoothRadius(0.001) <= 12)
})
