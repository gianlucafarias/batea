import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/plataforma.ts', import.meta.url))],
  bundle: true,
  format: 'esm',
  platform: 'node',
  write: false,
})
const P = await import(`data:text/javascript;base64,${Buffer.from(compiled.text).toString('base64')}`)

test('detecta Windows por el user agent (WebView2) y deja Mac para el resto', () => {
  assert.equal(P.detectar('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Edg/120.0'), 'windows')
  assert.equal(P.detectar('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15'), 'mac')
  assert.equal(P.detectar(''), 'mac')
})

test('Mac: los textos quedan como siempre', () => {
  assert.equal(P.equipo('mac'), 'Mac')
  assert.equal(`Tu ${P.equipo('mac')}`, 'Tu Mac')
  assert.equal(P.mostrarEnGestor('mac'), 'Mostrar en Finder')
  assert.equal(P.errorMostrarArchivo('mac'), 'No pude mostrar el archivo en Finder.')
  assert.equal(P.atajo('guardar', 'mac'), '⌘S')
  assert.equal(P.atajo('deshacer', 'mac'), '⌘Z')
  assert.equal(`Volver a donde estabas (${P.atajo('volver', 'mac')})`, 'Volver a donde estabas (⌘[)')
  assert.deepEqual(P.buscarEnTodo('mac'), { titulo: 'Toda la Mac y los discos', detalle: 'macOS te va a pedir permiso. Batea solo lee.' })
  assert.equal(P.pideAutorizacion('mac'), true)
})

test('Windows: no nombra la Mac ni Finder ni macOS', () => {
  assert.equal(P.equipo('windows'), 'PC')
  assert.equal(`en esta ${P.equipo('windows')}`, 'en esta PC')
  assert.equal(P.mostrarEnGestor('windows'), 'Mostrar en el Explorador')
  assert.equal(P.errorMostrarArchivo('windows'), 'No pude mostrar el archivo en el Explorador.')
  assert.equal(P.atajo('guardar', 'windows'), 'Ctrl+S')
  assert.equal(P.atajo('deshacer', 'windows'), 'Ctrl+Z')
  assert.equal(P.atajo('volver', 'windows'), 'Alt+←')
  assert.deepEqual(P.buscarEnTodo('windows'), { titulo: 'Toda la PC y los discos', detalle: 'Batea solo lee.' })
  assert.equal(P.pideAutorizacion('windows'), false)
  const todo = [P.equipo('windows'), P.mostrarEnGestor('windows'), P.errorMostrarArchivo('windows'), ...['guardar', 'deshacer', 'volver'].map((a) => P.atajo(a, 'windows')), ...Object.values(P.buscarEnTodo('windows'))].join(' ')
  assert.doesNotMatch(todo, /Mac|Finder|macOS|⌘/)
})

test('atajo de Volver: ⌘[ en Mac, Alt+← en Windows, y no se cruzan', () => {
  const tecla = (key, mods = {}) => ({ metaKey: false, altKey: false, key, ...mods })
  assert.equal(P.esAtajoVolver(tecla('[', { metaKey: true }), 'mac'), true)
  assert.equal(P.esAtajoVolver(tecla('[', { altKey: true }), 'mac'), false)
  assert.equal(P.esAtajoVolver(tecla('ArrowLeft', { altKey: true }), 'mac'), false)
  assert.equal(P.esAtajoVolver(tecla('[', { metaKey: true }), 'windows'), false)
  assert.equal(P.esAtajoVolver(tecla('ArrowLeft', { altKey: true }), 'windows'), true)
  assert.equal(P.esAtajoVolver(tecla('ArrowLeft'), 'windows'), false)
})

test('la ruta del registro y los avisos de «mostrar» siguen a la plataforma', () => {
  assert.equal(P.rutaLog('mac'), '~/Library/Logs/Batea.log')
  assert.equal(P.rutaLog('windows'), '%LOCALAPPDATA%\\Batea\\Logs\\Batea.log')
  assert.equal(P.errorMostrarCarpeta('mac'), 'No pude mostrar la carpeta en Finder.')
  assert.equal(P.errorMostrarCarpeta('windows'), 'No pude mostrar la carpeta en el Explorador.')
})
