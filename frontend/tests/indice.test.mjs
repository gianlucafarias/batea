import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/lib/indice.ts', import.meta.url))],
  bundle: true,
  format: 'esm',
  platform: 'node',
  write: false,
})
const I = await import(`data:text/javascript;base64,${Buffer.from(compiled.text).toString('base64')}`)

test('moverIndice: se queda dentro de la lista', () => {
  assert.equal(I.moverIndice(0, 1, 3), 1)
  assert.equal(I.moverIndice(2, 1, 3), 2)
  assert.equal(I.moverIndice(0, -1, 3), 0)
  assert.equal(I.moverIndice(2, -1, 3), 1)
})

test('moverIndice: con la lista vacía nunca da -1', () => {
  assert.equal(I.moverIndice(0, 1, 0), 0)
  assert.equal(I.moverIndice(0, -1, 0), 0)
})
