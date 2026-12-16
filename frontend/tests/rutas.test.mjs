import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'
import { build } from 'esbuild'

const { outputFiles: [compiled] } = await build({
  entryPoints: [fileURLToPath(new URL('../src/rutas.ts', import.meta.url))],
  bundle: true,
  format: 'esm',
  platform: 'node',
  write: false,
})
const R = await import(`data:text/javascript;base64,${Buffer.from(compiled.text).toString('base64')}`)

// Lo que hacía el código de antes (FoundMusic.tsx, TrackPanel.tsx, FolderTree.tsx y Welcome.tsx), copiado tal cual: las rutas de Mac tienen que dar lo mismo.
const HOME = /^\/Users\/[^/]+/
const antes = {
  parts(folder) {
    if (folder.startsWith('/Volumes/')) return folder.slice(9).split('/')
    if (HOME.test(folder)) return ['Tu Mac', ...folder.replace(HOME, '').split('/').filter(Boolean)]
    return folder.split('/').filter(Boolean)
  },
  topOf(folder) {
    const m = folder.match(/^(\/Volumes\/[^/]+|\/Users\/[^/]+)(\/[^/]+)?/)
    return m ? m[0] : folder
  },
  disk: (path) => (path?.startsWith('/Volumes/') ? path.split('/')[2] : null),
  nombre: (path) => path.split('/').pop() || path,
  elegida: (path) => path.split('/').filter(Boolean).pop(),
}

const mac = [
  '/Volumes/MUSICA/Techno/2024', '/Volumes/MUSICA', '/Volumes/Mi Disco [2]/Año', '/Volumes/MUSICA/', '/Volumes/X/Canción',
  '/Users/gian/Downloads', '/Users/gian/Music/Sets/2024', '/Users/gian', '/Users/otro/Escritorio', '/Users/gian/Música/Año Nuevo',
  '/Music/Sets', '/', '/Volumes/', '/Volumes/Mi Disco/Ñandú/a b', '/opt/música/Techno',
]

test('rutas de Mac: mismo resultado que el código de antes', () => {
  for (const r of mac) {
    assert.deepEqual(R.partes(r), antes.parts(r), `partes ${r}`)
    assert.equal(R.topOf(r), antes.topOf(r), `topOf ${r}`)
    assert.equal(R.nombreDisco(r), antes.disk(r), `nombreDisco ${r}`)
    assert.equal(R.nombreCarpeta(r), antes.nombre(r), `nombreCarpeta ${r}`)
    assert.equal(R.nombreElegida(r), antes.elegida(r), `nombreElegida ${r}`)
    assert.equal(R.rutaDeLink(r), r, `rutaDeLink ${r}`)
  }
  assert.equal(R.nombreDisco(null), null)
  assert.equal(R.nombreDisco(undefined), null)
})

test('tabla de Mac', () => {
  assert.deepEqual(R.partes('/Volumes/MUSICA/Techno/2024'), ['MUSICA', 'Techno', '2024'])
  assert.deepEqual(R.partes('/Users/x/Downloads'), ['Tu Mac', 'Downloads'])
  assert.deepEqual(R.partes('/Users/x'), ['Tu Mac'])
  assert.equal(R.topOf('/Volumes/MUSICA/Techno/2024'), '/Volumes/MUSICA/Techno')
  assert.equal(R.topOf('/Users/x/Music/Sets'), '/Users/x/Music')
  assert.equal(R.nombreDisco('/Volumes/MUSICA/Techno'), 'MUSICA')
  assert.equal(R.nombreDisco('/Users/x/a.mp3'), null)
  assert.equal(R.esDisco('/Volumes/MUSICA/a.mp3'), true)
  assert.equal(R.esDisco('/Users/x/a.mp3'), false)
  assert.equal(R.esCasa('/Users/x/Downloads'), true)
  assert.equal(R.esCasa('/Volumes/Users/x'), false)
})

test('tabla de Windows', () => {
  assert.deepEqual(R.partes('D:/Música/Techno'), ['D:', 'Música', 'Techno'])
  assert.deepEqual(R.partes('D:/'), ['D:'])
  assert.deepEqual(R.partes('d:/x'), ['d:', 'x'])
  assert.deepEqual(R.partes('C:/Users/x/Downloads', 'Tu PC'), ['Tu PC', 'Downloads'])
  assert.deepEqual(R.partes('C:/Users/x', 'Tu PC'), ['Tu PC'])
  assert.deepEqual(R.partes('//srv/share/Sets'), ['srv', 'share', 'Sets'])
  assert.equal(R.topOf('D:/Música/Techno/2024'), 'D:/Música')
  assert.equal(R.topOf('D:/Música'), 'D:/Música')
  assert.equal(R.topOf('D:/'), 'D:/')
  assert.equal(R.topOf('C:/Users/x/Music/Sets'), 'C:/Users/x/Music')
  assert.equal(R.topOf('C:/Users/x'), 'C:/Users/x')
  assert.equal(R.nombreDisco('D:/Música/a.mp3'), 'D:')
  assert.equal(R.nombreDisco('D:'), 'D:')
  assert.equal(R.nombreDisco('C:/Users/x/a.mp3'), 'C:')
  assert.equal(R.esDisco('D:/Música/a.mp3'), true)
  assert.equal(R.esDisco('Dx/a.mp3'), false)
  assert.equal(R.esCasa('C:/Users/x/Downloads'), true)
  assert.equal(R.esCasa('D:/Música'), false)
  assert.equal(R.nombreCarpeta('D:/Música/Sets'), 'Sets')
  assert.equal(R.nombreElegida('D:\\Música\\Sets'), 'Sets')
  assert.equal(R.nombreElegida('D:\\'), 'D:')
  assert.equal(R.nombreElegida('\\\\srv\\share\\Sets'), 'Sets')
  assert.equal(R.nombreElegida('D:/Música/Sets'), 'Sets')
  assert.equal(R.rutaDeLink('D:\\Música\\Sets'), 'D:/Música/Sets')
  assert.equal(R.rutaDeLink('D:/Música/Sets'), 'D:/Música/Sets')
})

test('una carpeta de Mac con barra invertida en el nombre no se parte', () => {
  assert.equal(R.nombreElegida('/Volumes/X/a\\b'), 'a\\b')
  assert.equal(R.rutaDeLink('/Volumes/X/a\\b'), '/Volumes/X/a\\b')
})
