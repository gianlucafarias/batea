import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/lib/rango.ts', import.meta.url))],
  bundle: true,
  format: 'esm',
  platform: 'node',
  write: false,
})
const R = await import(`data:text/javascript;base64,${Buffer.from(compiled.text).toString('base64')}`)

test('limitarRango: vacío o texto no numérico no filtra', () => {
  assert.equal(R.limitarRango('', 40, 220), undefined)
  assert.equal(R.limitarRango('  ', 40, 220), undefined)
  assert.equal(R.limitarRango('abc', 40, 220), undefined)
})

test('limitarRango: respeta los límites al terminar de escribir', () => {
  assert.equal(R.limitarRango('1', 40, 220), 40)
  assert.equal(R.limitarRango('128', 40, 220), 128)
  assert.equal(R.limitarRango('999', 40, 220), 220)
  assert.equal(R.limitarRango('128.5', 40, 220), 128.5)
  assert.equal(R.limitarRango('0', 1, 10), 1)
})
