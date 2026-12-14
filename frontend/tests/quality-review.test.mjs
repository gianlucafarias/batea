import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/components/QualityReviewButton.tsx', import.meta.url))],
  bundle: true,
  jsx: 'automatic',
  platform: 'node',
  packages: 'external',
  write: false,
})
const module = { exports: {} }
new Function('module', 'require', compiled.text)(module, createRequire(import.meta.url))
const { QualityReviewButton } = module.exports

const render = (disabled) => renderToStaticMarkup(createElement(QualityReviewButton, { disabled, onReview: () => {} }))

test('con la lista cargada permite revisar la calidad con una etiqueta simple', () => {
  const html = render(false)
  assert.doesNotMatch(html, /disabled/)
  assert.match(html, />Revisar calidad<\/button>/)
})

test('mientras carga la lista conserva la etiqueta y deshabilita el botón', () => {
  const html = render(true)
  assert.match(html, / disabled=""/)
  assert.match(html, />Revisar calidad<\/button>/)
})
