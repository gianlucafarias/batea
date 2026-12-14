import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/util.ts', import.meta.url))],
  platform: 'node',
  format: 'esm',
  write: false,
})
const { ANALYSIS_SECONDS, analysisSummary, qualityEstimate } = await import(`data:text/javascript;base64,${Buffer.from(compiled.text).toString('base64')}`)

test('estima el tiempo según las opciones marcadas', () => {
  assert.equal(analysisSummary(40, 40), '40 temas con BPM y estructura, 40 con calidad, unos 6 minutos')
  assert.equal(analysisSummary(40, 0), '40 con BPM y estructura, unos 4 minutos')
  assert.equal(analysisSummary(0, 18), '18 con calidad, alrededor de 1 minuto')
  assert.equal(analysisSummary(0, 0), '0 temas')
  assert.equal(analysisSummary(0, 650), '650 con calidad, unos 39 minutos')
})

test('nombra cada opción en singular', () => {
  assert.equal(analysisSummary(1, 0), '1 tema con BPM y estructura, unos 6 s')
  assert.equal(analysisSummary(0, 1), '1 tema con calidad, unos 4 s')
  assert.equal(analysisSummary(1, 1), '1 tema con BPM y estructura, 1 tema con calidad, unos 10 s')
})

test('muestra los dos conteos cuando la calidad incluye más temas', () => {
  assert.equal(analysisSummary(12, 30), '12 temas con BPM y estructura, 30 con calidad, unos 3 minutos')
})

test('la caja y el diálogo estiman la calidad con 3,6 segundos por tema', () => {
  assert.equal(ANALYSIS_SECONDS.quality, 3.6)
  assert.equal(qualityEstimate(3), '~11 s')
  assert.equal(analysisSummary(0, 3), '3 con calidad, unos 11 s')
})
