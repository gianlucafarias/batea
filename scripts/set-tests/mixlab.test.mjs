// Pruebas de «Probar mezcla»: exportación (tempo, tono) y grilla por golpe, sin audio real.
// Se renderiza con un contexto de audio falso: cada fuente anota dónde y a qué velocidad suena, y de ahí se calcula
// en qué segundo de la salida cae cada golpe del tema (un clic sintético en cada golpe).
// Uso: node scripts/set-tests/mixlab.test.mjs
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const require = createRequire(path.join(root, 'frontend/package.json'))
const esbuild = require('esbuild')
const comps = path.join(root, 'frontend/src/components')

const r = await esbuild.build({
  stdin: {
    contents: `export { mixExportSource } from './mixlab/mixExport.ts'
export { prepareAppearance, armAppearance, createSetGraph } from './set/setEngine.ts'
export * from './mixlab/model.ts'
export { stretch } from './mixlab/stretch.ts'
export { preset } from './mixlab/automation.ts'`,
    resolveDir: comps, sourcefile: 'entry.ts',
  },
  bundle: true, write: false, format: 'esm', platform: 'node', target: 'node20', absWorkingDir: root, logLevel: 'error',
  define: { 'import.meta.url': '"file:///x"' },
})
globalThis.window = globalThis
globalThis.AudioBuffer = class {
  constructor({ numberOfChannels, length, sampleRate }) {
    this.numberOfChannels = numberOfChannels; this.length = length; this.sampleRate = sampleRate; this.duration = length / sampleRate
    this.ch = Array.from({ length: numberOfChannels }, () => new Float32Array(length))
  }
  getChannelData(i) { return this.ch[i] }
  copyToChannel(d, i) { this.ch[i].set(d) }
}
const M = await import('data:text/javascript;base64,' + Buffer.from(r.outputFiles[0].text).toString('base64'))

let n = 0, failed = 0
const test = async (name, fn) => { try { await fn(); n++; console.log('ok  ', name) } catch (e) { failed++; console.error('FALLA', name, '-', e.message.split('\n')[0]) } }
const near = (a, b, eps, msg) => assert.ok(Math.abs(a - b) <= eps, `${msg ?? ''} ${a} ≉ ${b} (±${eps})`)

// ── contexto falso ───────────────────────────────────────────────────────────────────────────────────────────
const param = () => ({ value: 0, cancelScheduledValues() {}, setValueAtTime() {}, linearRampToValueAtTime() {}, setTargetAtTime() {} })
const node = () => new Proxy({}, {
  get: (t, k) => k === 'connect' ? (x) => x : k in t ? t[k] : (t[k] = param()),
  set: (t, k, v) => { t[k] = v; return true },
})
function fakeCtx() {
  const sources = []
  return {
    sources, destination: node(),
    createGain: node, createBiquadFilter: node,
    createBufferSource() {
      const s = node()
      s.playbackRate = { value: 1 }
      s.start = (c, off) => { s.c = c; s.off = off }
      s.stop = (t) => { s.t = t }
      sources.push(s)
      return s
    },
  }
}

// ── pista sintética: un clic en cada golpe (grilla a `bpm`, primer compás en `first`) ────────────────────────────
const SR = 8000
function clickTrack(bpm, bars, first = 0) {
  const beat = 60 / bpm
  const dur = first + bars * 4 * beat + 1
  const b = new AudioBuffer({ numberOfChannels: 2, length: Math.round(dur * SR), sampleRate: SR })
  // base continua (ruido determinista + tono) para que la correlación del estirado tenga qué comparar, como en música real
  let seed = 7
  for (let k = 0; k < b.length; k++) {
    seed = (seed * 1664525 + 1013904223) >>> 0
    const v = 0.03 * (seed / 2 ** 32 - 0.5) + 0.02 * Math.sin(2 * Math.PI * 220 * k / SR)
    b.ch[0][k] = v; b.ch[1][k] = v
  }
  for (let i = 0; i < bars * 4; i++) {
    const at = Math.round((first + i * beat) * SR)
    for (let k = 0; k < 0.12 * SR && at + k < b.length; k++) { // bombo: seno de 55 Hz con caída, ataque instantáneo
      const v = Math.exp(-k / (0.04 * SR)) * Math.sign(Math.sin(2 * Math.PI * 55 * k / SR) + 0.3) * 0.9
      b.ch[0][at + k] += v; b.ch[1][at + k] += v
    }
  }
  return b
}
const deckOf = (id, bpm, bars, first = 0, key = '8A') => {
  const buf = clickTrack(bpm, bars, first)
  const bar = 240 / bpm
  const db = Array.from({ length: bars }, (_, i) => first + i * bar)
  return {
    buf, bar, db, dur: buf.duration,
    t: { id, title: `T${id}`, artist: null, key, online: true, intro_bars: 16, outro_bars: 16 },
    g: { bpm, downbeats: db, duration: buf.duration, approx: false }, w: null, w2: null,
  }
}
const fakeWorker = () => {
  const w = { onmessage: null, onerror: null, terminate() {}, postMessage({ channels, sampleRate, rate }) { const out = M.stretch(channels, sampleRate, rate); queueMicrotask(() => w.onmessage({ data: out })) } }
  return w
}

/** Renderiza (falso) el export de una mezcla: devuelve por tema los segundos de salida donde cae cada clic. */
async function clicksOf(source, decks) {
  const tl = source.timeline
  const ctx = fakeCtx()
  const graph = M.createSetGraph(ctx, tl.apps.length)
  const byId = { [decks.A.t.id]: decks.A.buf, [decks.B.t.id]: decks.B.buf }
  const decoder = { decodeAudioData: (raw, ok) => { ok(byId[raw]); return Promise.resolve(byId[raw]) } }
  const res = []
  for (const [i, app] of tl.apps.entries()) {
    const p = await M.prepareAppearance(app, decoder, new AbortController().signal, async (id) => id, fakeWorker)
    const before = ctx.sources.length
    M.armAppearance(ctx, graph, tl, app, p, 0, (t) => t, 0, { stripIndex: i, offline: true })
    const s = ctx.sources[before]
    const data = p.buffer.getChannelData(0)
    const rate = s.playbackRate.value
    const out = []
    for (let k = 0; k < data.length; k++) {
      if (Math.abs(data[k]) > 0.3 && !(k >= 1 && Math.abs(data[k - 1]) > 0.3) && !data.subarray(Math.max(0, k - 400), k).some((v) => Math.abs(v) > 0.3)) {
        const t = s.c + (k / p.buffer.sampleRate - s.off) / rate
        if (t >= s.c - 1e-9 && t <= s.t) out.push(t)
      }
    }
    res.push({ app, clicks: out, src: s, applied: p.applied })
  }
  return res
}
const gaps = (xs) => xs.slice(1).map((x, i) => x - xs[i])
const mean = (xs) => xs.reduce((a, b) => a + b, 0) / xs.length

const mixOf = (over = {}) => ({ v: 1, mixBar: 20, startBar: 0, nudge: 0, style: 'bass', length: 8, custom: false, automation: M.preset('bass', 8), tune: undefined, ...over })

const tune = (o = {}) => ({ tempoA: 0, tempoB: 0, keyA: 0, keyB: 0, sync: true, ...o })


/** Desvío (s) de cada golpe del tema respecto de donde debería caer según el tempo (`speed`) con el que se pidió. */
function beatErrors(o, deck, speed) {
  const beat = 60 / deck.g.bpm
  const errs = []
  for (let i = 0; i < deck.db.length * 4; i++) {
    const want = o.src.c + (deck.db[0] + i * beat - o.src.off * o.applied) / speed
    if (want < o.src.c + 0.05 || want > o.src.t - 0.05) continue
    let best = Infinity
    for (const c of o.clicks) if (Math.abs(c - want) < Math.abs(best)) best = c - want
    if (Math.abs(best) < 0.1) errs.push(best)
  }
  return errs
}

/** Dónde caen los golpes de B respecto de los de A mientras suenan los dos: mediana (con signo) y percentil 90 del desvío (s); el detector pierde algún clic suelto, por eso no se usa el máximo. */
function overlap(out) {
  const [a, b] = out
  const lo = b.src.c + 0.5, hi = Math.min(a.src.t, b.src.t) - 0.5
  const d = b.clicks.filter((t) => t > lo && t < hi).map((t) => { let m = Infinity; for (const x of a.clicks) if (Math.abs(x - t) < Math.abs(m)) m = x - t; return m })
  d.sort((x, y) => x - y)
  const abs = d.map(Math.abs).sort((x, y) => x - y)
  return { n: d.length, med: d[d.length >> 1], worst: abs[Math.floor(abs.length * 0.9)] }
}

// WSOLA busca el empalme dentro de ±5 ms (stretch.ts): ese es el desvío esperable de un tema estirado.
const WSOLA = 0.0085
const render = (ab, bb, mix, t, keylock = true, bfirst = 0) => {
  const A = deckOf(1, ab, 80), B = deckOf(2, bb, 80, bfirst)
  const src = M.mixExportSource(A, B, mixOf({ ...mix, tune: t }), keylock, [A.dur, B.dur])
  return clicksOf(src, { A, B }).then((out) => ({ out, A, B, src }))
}

await test('export: sin sync, el tempo propio de B (+10 %) se respeta', async () => {
  const { out, B, src } = await render(128, 128, {}, tune({ sync: false, tempoB: 10 }))
  near(src.timeline.apps[1].speed, 1.10, 1e-9)
  const e = beatErrors(out[1], B, 1.10)
  assert.ok(e.length > 200 && Math.max(...e.map(Math.abs)) < WSOLA, `golpes de B fuera de tempo (${e.length})`)
})

await test('export: sin sync, tempo de A y de B por separado', async () => {
  const { out, A, B, src } = await render(128, 128, {}, tune({ sync: false, tempoA: 5, tempoB: -4 }))
  near(src.timeline.apps[0].speed, 1.05, 1e-9)
  near(src.timeline.apps[1].speed, 0.96, 1e-9)
  assert.ok(Math.max(...beatErrors(out[0], A, 1.05).map(Math.abs)) < WSOLA)
  assert.ok(Math.max(...beatErrors(out[1], B, 0.96).map(Math.abs)) < WSOLA)
})

await test('export: con sync, B sigue el tempo de A (+5 %) y los golpes coinciden', async () => {
  const { out, src } = await render(128, 124, {}, tune({ tempoA: 5 }))
  near(src.timeline.apps[0].speed, 1.05, 1e-9)
  near(src.timeline.apps[1].speed, 1.05 * 128 / 124, 1e-9)
  const o = overlap(out)
  assert.ok(o.n > 100 && o.worst < WSOLA * 2, JSON.stringify(o))
})

await test('export: tempo original (sin cambios) con B de otro BPM: B se estira a A y coinciden', async () => {
  const { out } = await render(128, 124, {}, tune())
  const o = overlap(out)
  assert.ok(o.n > 100 && o.worst < WSOLA * 2, JSON.stringify(o))
})

await test('export: B corrido un golpe, arrancando en su compás 9 y con fase en el archivo, coincide con A', async () => {
  const { out } = await render(128, 128, { nudge: 60 / 128, startBar: 8 }, tune(), true, 0.31)
  const o = overlap(out)
  assert.ok(o.n > 100 && o.worst < WSOLA * 2, JSON.stringify(o))
})

await test('export: modo vinilo (sin master tempo) suena a la velocidad de A', async () => {
  const { out, A } = await render(128, 128, {}, tune({ tempoA: 5 }), false)
  near(out[0].src.playbackRate.value, 1.05, 1e-6)
  assert.ok(Math.max(...beatErrors(out[0], A, 1.05).map(Math.abs)) < 0.002)
})

await test('export: tono de B +2 st cambia el tono sin tocar el tempo', async () => {
  const { out, B } = await render(128, 128, {}, tune({ keyB: 2 }))
  near(out[1].src.playbackRate.value, 2 ** (2 / 12), 1e-6)
  const e = beatErrors(out[1], B, 1)
  assert.ok(e.length > 200 && Math.max(...e.map(Math.abs)) < WSOLA * 1.3, String(Math.max(...e.map(Math.abs))))
})

console.log(`\n${n} pruebas ok, ${failed} fallan`)
if (failed) process.exit(1)
