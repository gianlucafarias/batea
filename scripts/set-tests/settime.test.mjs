// Pruebas del motor del set sin audio: setTime.ts (tiempos), setCurves.ts (automatización a eventos),
// setLimiter.ts (limitador) y la identidad del estirado (stretch.ts vs la copia de referencia).
// Sin dependencias nuevas: se empaqueta con el esbuild que ya está en frontend/node_modules.
// Uso: node scripts/set-tests/settime.test.mjs
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const require = createRequire(path.join(root, 'frontend/package.json'))
const esbuild = require('esbuild')
const set = path.join(root, 'frontend/src/components/set')

async function bundle(entry, stdin) {
  const r = await esbuild.build({
    entryPoints: stdin ? undefined : [entry], stdin, bundle: true, write: false, format: 'esm', platform: 'node', target: 'node20',
    absWorkingDir: root, logLevel: 'error',
  })
  const code = r.outputFiles[0].text
  return import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
}

const T = await bundle(null, {
  contents: `export * from './setTime.ts'; export * from './setCurves.ts'; export * from './setLimiter.ts'; export { regionOf } from './setEngine.ts'; export { preset } from '../mixlab/automation.ts'`,
  resolveDir: set, sourcefile: 'entry.ts',
})
const ST = await bundle(path.join(root, 'frontend/src/components/mixlab/stretch.ts'))
const SR = await bundle(path.join(root, 'scripts/set-tests/stretch.reference.ts'))

let n = 0
const test = async (name, fn) => { try { await fn(); n++; console.log('ok  ', name) } catch (e) { console.error('FALLA', name); throw e } }
const near = (a, b, eps = 1e-6, msg) => assert.ok(Math.abs(a - b) <= eps, `${msg ?? ''} ${a} ≉ ${b}`)

// ── datos sintéticos ─────────────────────────────────────────────────────────────────────────────────────────
const grid = (bpm, bars, offset = 0) => ({ downbeats: Array.from({ length: bars }, (_, i) => offset + i * 240 / bpm), bpm, duration: offset + bars * 240 / bpm })
function mk(specs, mixes, bpm = 140) {
  const items = specs.map((s, occ) => ({
    occ, track_id: s.id ?? occ + 1, title: s.title ?? `T${occ}`, artist: null, bpm: s.bpm ?? 140, key: null,
    duration: (s.bars ?? 100) * 240 / (s.bpm ?? 140), online: s.online ?? true, grid: s.grid ?? 'rekordbox', bars: s.bars ?? 100,
    intro_bars: s.intro ?? 32, outro_bars: s.outro ?? 32,
  }))
  const grids = {}
  for (const s of specs) {
    const id = s.id ?? specs.indexOf(s) + 1
    grids[id] = s.db ? { downbeats: s.db, bpm: s.gbpm ?? s.bpm ?? 140, duration: s.db[s.db.length - 1] + 2 } : grid(s.bpm ?? 140, s.bars ?? 100)
  }
  const transitions = items.slice(0, -1).map((a, i) => {
    const m = mixes?.[i]
    return m === 'skip' || !m
      ? { i, a: a.track_id, b: items[i + 1].track_id, source: 'skip', mix: null, confidence: null, reasons: [], warnings: [], skip_reason: m === 'skip' ? 'same_track' : null }
      : { i, a: a.track_id, b: items[i + 1].track_id, source: m.source ?? 'auto', mix: m.mix, confidence: 'alta', reasons: [], warnings: m.warnings ?? [], skip_reason: null }
  })
  return { items, transitions, grids, bpm }
}
// automation real: la arma el propio setModel con preset() cuando viene null
const auto = (mixBar, over = {}) => ({ source: 'auto', mix: { v: 1, mixBar, startBar: over.startBar ?? 0, nudge: over.nudge ?? 0, style: over.style ?? 'bass', length: over.length ?? 16, custom: false, automation: null }, warnings: over.warnings })
const savedFull = (mixBar, over = {}) => {
  const a = auto(mixBar, over)
  return { source: 'saved', mix: { ...a.mix, automation: T.preset(a.mix.style, a.mix.length), tune: over.tune } }
}

const BAR = 240 / 140

await test('encadena mezclas guardadas y automáticas (BPM igual)', () => {
  const tl = T.buildTimeline(mk([{}, {}, {}], [savedFull(80, { nudge: 0.1 }), auto(72)]))
  assert.equal(tl.apps.length, 3)
  near(tl.apps[0].setStart, 0)
  near(tl.mixes[0].start, 80 * BAR)
  near(tl.mixes[0].cue, 80 * BAR + 0.1)
  near(tl.apps[1].setStart, 80 * BAR + 0.1)
  assert.equal(tl.mixes[0].origin, 'saved')
  assert.equal(tl.mixes[1].origin, 'auto')
  near(tl.mixes[1].start, tl.apps[1].setStart + 72 * BAR)
  near(tl.mixes[0].len, 16 * BAR)
  // A sale cuando termina el fundido; el último suena entero
  near(tl.apps[0].setEnd, 80 * BAR + 16 * BAR)
  near(tl.apps[2].setEnd, tl.apps[2].setStart + 100 * BAR)
  near(tl.total, tl.apps[2].setEnd)
  assert.equal(tl.fixedTempo, true)
})

await test('nudge y velocidad: el nudge se convierte con /speedA', () => {
  const tl = T.buildTimeline(mk([{ bpm: 135 }, { bpm: 140 }], [savedFull(80, { nudge: 0.2 })]))
  const sp = 140 / 135
  near(tl.apps[0].speed, sp, 1e-9)
  const a = tl.apps[0]
  near(tl.mixes[0].start, a.setStart + a.db[80] / sp)
  near(tl.mixes[0].cue, tl.mixes[0].start + 0.2 / sp)
  near(tl.apps[1].setStart, tl.mixes[0].cue)
  // los compases de A caen a 240/S en el set
  near(a.db[81] / sp - a.db[80] / sp, 240 / 140, 1e-9)
})

await test('mitad / doble y avisos de más de 5 BPM', () => {
  const tl = T.buildTimeline(mk([{ bpm: 70 }, { bpm: 280 }, { bpm: 146 }, { bpm: 144 }, { bpm: 75 }, { bpm: 133 }], [auto(60), auto(60), auto(60), auto(60), auto(60)]))
  const [a, b, c, d, e, f] = tl.apps
  assert.equal(a.multiple, 2); near(a.speed, 1, 1e-9); assert.equal(a.stretchWarn, false)
  assert.equal(b.multiple, 0.5); near(b.speed, 1, 1e-9)
  assert.equal(c.multiple, 1); assert.equal(c.stretchWarn, true)   // 6 BPM
  assert.equal(d.stretchWarn, false)                                // 4 BPM
  assert.equal(e.multiple, 2); assert.equal(e.stretchWarn, true)    // 150 vs 140
  assert.equal(f.stretchWarn, true)                                 // 7 BPM
  assert.deepEqual(tl.stretched, [2, 4, 5])
  near(e.bpmDiff, 10)
})

await test('BPM efectivo = ajuste lineal de la grilla (tempo variable), no grid.bpm', () => {
  const db = []
  let t = 0
  for (let i = 0; i < 32; i++) { db.push(t); t += 240 / 130 }
  for (let i = 0; i < 33; i++) { db.push(t); t += 240 / 150 }
  const N = db.length - 1
  const eff = 240 * N / (db[N] - db[0])
  assert.ok(Math.abs(eff - 130) > 5 && Math.abs(eff - 150) > 5)
  const tl = T.buildTimeline(mk([{ db, gbpm: 130, bpm: 130, bars: db.length }, {}], [auto(40)], 140))
  near(tl.apps[0].bpm, eff, 1e-9)
  near(tl.apps[0].speed, 140 / eff, 1e-9)
  near(T.effectiveBpm(db, 130), eff, 1e-9)
  assert.equal(T.effectiveBpm([], 128), 128)
})

await test('BPM por defecto = mediana redondeada a 0,5 (con ½/2 llevados a la misma octava)', () => {
  const m = mk([{ bpm: 138 }, { bpm: 141 }, { bpm: 142 }, { bpm: 70 }, { bpm: 139.5 }])
  assert.equal(T.defaultSetBpm(m.items, m.grids), 140)
  const m2 = mk([{ bpm: 140 }, { bpm: 141 }])
  assert.equal(T.defaultSetBpm(m2.items, m2.grids), 140.5)
  assert.equal(T.defaultSetBpm([], {}), 120)
})

await test('repetido seguido suena una vez y la mezcla de salida sale del primero', () => {
  const m = mk([{ id: 7 }, { id: 7 }, { id: 9 }], ['skip', savedFull(70)])
  const tl = T.buildTimeline(m)
  assert.deepEqual(tl.apps.map((a) => a.trackId), [7, 9])
  assert.deepEqual(tl.skipped.map((s) => [s.occ, s.reason]), [[1, 'same_track']])
  assert.equal(tl.mixes[0].origin, 'saved')
  assert.equal(tl.mixes[0].mixBar, 70)
})

await test('tema offline / sin grilla: se saltea y el par nuevo se arma (fallback o gancho)', () => {
  const m = mk([{ id: 1, outro: 32, intro: 32 }, { id: 2, online: false }, { id: 3 }, { id: 4, grid: 'none' }, { id: 5 }], [savedFull(80), savedFull(80), savedFull(80), savedFull(80)])
  m.grids[4] = { downbeats: [], bpm: null, duration: null }
  const tl = T.buildTimeline(m)
  assert.deepEqual(tl.apps.map((a) => a.trackId), [1, 3, 5])
  assert.deepEqual(tl.skipped.map((s) => [s.trackId, s.reason]), [[2, 'offline'], [4, 'no_grid']])
  assert.equal(tl.mixes[0].origin, 'fallback')
  assert.deepEqual(tl.mixes[0].skippedBetween, [1])
  assert.ok(tl.mixes[0].warnings.length > 0)
  // fallback: largo 32 (outro/intro de 32), entrada a múltiplo de 8 con outro de 32 sobre 100 compases → 64
  assert.equal(tl.mixes[0].mix.length, 32)
  assert.equal(tl.mixes[0].mixBar, 64)
  assert.equal(tl.mixes[0].mix.style, 'bass')
  // con gancho
  const hook = (a, b) => ({ v: 1, mixBar: 50, startBar: 4, nudge: 0, style: 'blend', length: 16, custom: false, automation: null })
  const tl2 = T.buildTimeline({ ...m, mixFor: hook })
  assert.equal(tl2.mixes[0].origin, 'auto')
  assert.equal(tl2.mixes[0].mixBar, 50)
  assert.equal(tl2.mixes[0].startBar, 4)
  near(tl2.apps[1].trackStart, tl2.apps[1].db[4])
  // BPM distinto > 4 % → corte
  const m3 = mk([{ id: 1, bpm: 140 }, { id: 2, online: false }, { id: 3, bpm: 148 }])
  assert.equal(T.buildTimeline(m3).mixes[0].mix.style, 'cut')
})

await test('mapas setTime ↔ trackTime ida y vuelta + entrada de B', () => {
  const tl = T.buildTimeline(mk([{ bpm: 136 }, { bpm: 142, bars: 90 }, { bpm: 138 }], [savedFull(70, { startBar: 8, nudge: -0.05 }), auto(60)]))
  for (const a of tl.apps) for (const tt of [a.trackStart, a.trackStart + 33.3, a.trackEnd]) {
    near(T.setToTrack(a, T.trackToSet(a, tt)), tt, 1e-9)
    near(T.trackToSet(a, T.setToTrack(a, a.setStart + 12.5)), a.setStart + 12.5, 1e-9)
  }
  const [A, B] = tl.apps
  near(T.trackToSet(B, B.db[8]), tl.mixes[0].cue, 1e-9)
  near(tl.mixes[0].cue, T.trackToSet(A, A.db[70]) - 0.05 / A.speed, 1e-9)
  // tema actual / temas que suenan
  assert.equal(T.appsAt(tl, 1).length, 1)
  assert.equal(T.appsAt(tl, tl.mixes[0].cue + 1).length, 2)
  assert.equal(T.currentApp(tl, tl.total).index, 2)
  assert.equal(T.mixNear(tl, 0).index, 0)
})

await test('duración total y encadenado (avisos de pisado)', () => {
  const tl = T.buildTimeline(mk([{ bars: 100 }, { bars: 100 }], [savedFull(84)]))
  near(tl.total, 84 * BAR + 100 * BAR)
  // mezcla de B que sale antes de que termine la anterior
  const bad = T.buildTimeline(mk([{}, {}, {}], [savedFull(80, { length: 32 }), savedFull(10)]))
  assert.ok(bad.mixes[1].issues.length > 0)
  const one = T.buildTimeline(mk([{}], []))
  near(one.total, 100 * BAR)
  assert.equal(T.buildTimeline(mk([{ online: false }], [])).total, 0)
})

await test('tono: keyB donde entra, keyA solo del primero; tempo guardado se ignora y se avisa', () => {
  const tune1 = { tempoA: 0, tempoB: 3, keyA: 2, keyB: 1, sync: true }
  const tune2 = { tempoA: 0, tempoB: 0, keyA: -3, keyB: -2, sync: true }
  const tl = T.buildTimeline(mk([{}, {}, {}], [savedFull(80, { tune: tune1 }), savedFull(80, { tune: tune2 })]))
  assert.deepEqual(tl.apps.map((a) => a.semis), [2, 1, -2])
  near(tl.apps[1].stretch, tl.apps[1].speed / 2 ** (1 / 12), 1e-12)
  assert.equal(tl.mixes[0].tempoIgnored, true)
  assert.equal(tl.mixes[1].tempoIgnored, false)
  assert.equal(tl.mixes[0].keyAIgnored, false)
  assert.equal(tl.mixes[1].keyAIgnored, true)
})

// ── curvas a eventos ─────────────────────────────────────────────────────────────────────────────────────────
function lanes(style, length = 16, custom) {
  const tl = T.buildTimeline(mk([{}, {}], [{ source: 'auto', mix: { v: 1, mixBar: 60, startBar: 0, nudge: 0, style, length, custom: false, automation: null } }]))
  if (custom) Object.assign(tl.mixes[0].mix.automation, custom)
  return { tl, l: T.compileMix(tl, 0), w: tl.mixes[0] }
}
const increasing = (pts) => pts.every((p, i) => i === 0 || p.t > pts[i - 1].t)

await test('curvas: ley «graves» con el quiebre exacto en x = 0,5', () => {
  const { tl, l, w } = lanes('bass', 16, { x: [{ at: 0, v: 0 }, { at: 10, v: 1 }] })
  const kink = l.gainA.find((p) => Math.abs(p.t - (w.start + 5 * tl.barSec)) < 1e-9)
  assert.ok(kink, 'punto del quiebre')
  near(kink.v, 1); near(l.gainB.find((p) => p.t === kink.t).v, 1)
  assert.equal(l.gainA.length, 3)
  near(T.valueAt(l.gainA, w.start + 7.5 * tl.barSec), 0.5)
  near(T.valueAt(l.gainB, w.start + 2.5 * tl.barSec), 0.5)
  assert.ok(increasing(l.gainA) && increasing(l.gainB))
  // preset bass: A y B nunca bajan de 0,5 en el cruce de graves
  const p = lanes('bass').l
  near(T.valueAt(p.gainA, p.gainA[0].t), 1)
  near(p.gainA[p.gainA.length - 1].v, 0)
})

await test('curvas: «fundido» muestreado cada 1/8 de compás con potencia pareja', () => {
  const { tl, l, w } = lanes('blend', 16)
  assert.equal(l.gainA.length, 16 * 8 + 1)
  for (const p of l.gainA) near(p.v ** 2 + T.valueAt(l.gainB, p.t) ** 2, 1, 1e-6)
  near(l.gainA[l.gainA.length - 1].v, 0)
  near(l.gainA[l.gainA.length - 1].t, w.start + 16 * tl.barSec)
  // EQ de graves del preset: lineal en dB, con el punto de -10 dB a mitad
  assert.ok(l.eqB[0].length >= 3)
  assert.ok(increasing(l.eqA[0]))
})

await test('curvas: salto duro = rampa de 8 ms; «corte»', () => {
  const { l, w } = lanes('cut')
  // 0 → 1 en 8 ms con el quiebre de la ley en el medio (x = 0,5)
  assert.equal(l.gainA.length, 3)
  near(l.gainA[0].v, 1); near(l.gainA[2].v, 0); near(l.gainA[1].v, 1)
  near(l.gainA[2].t - l.gainA[0].t, T.JUMP)
  near(l.gainA[0].t, w.start)
  near(l.gainB[0].v, 0); near(l.gainB[2].v, 1)
})

await test('canal: nivel de B sube en la entrada y el de A baja en la salida (concatenado y creciente)', () => {
  const tl = T.buildTimeline(mk([{}, {}, {}], [auto(80), auto(80)]))
  const s = T.compileStrip(tl, 1)
  assert.ok(increasing(s.level))
  near(s.level[0].v, 0)
  near(T.valueAt(s.level, tl.mixes[0].end + 0.01), 1)       // ya entró del todo, antes de salir
  near(T.valueAt(s.level, tl.mixes[1].start - 1), 1)
  near(s.level[s.level.length - 1].v, 0)
  const first = T.compileStrip(tl, 0)
  near(first.level[0].v, 1); near(first.level[0].t, 0)
  const last = T.compileStrip(tl, 2)
  near(last.level[last.level.length - 1].v, 1)
  for (const e of s.eq) assert.ok(increasing(e))
  // concat con salto de valor: rampa corta, sin romper el orden
  const c = T.concat([{ t: 0, v: 1 }, { t: 10, v: 1 }], [{ t: 5, v: 0 }, { t: 6, v: 0 }])
  assert.ok(increasing(c)); near(T.valueAt(c, 4.99), 1); near(T.valueAt(c, 6), 0)
})

await test('scheduleParam: valor del modelo en t0 + futuro reprogramado', () => {
  const calls = []
  const param = { cancelScheduledValues: (t) => calls.push(['cancel', t]), setValueAtTime: (v, t) => calls.push(['set', v, t]), linearRampToValueAtTime: (v, t) => calls.push(['ramp', v, t]) }
  const pts = [{ t: 10, v: 0 }, { t: 20, v: 1 }, { t: 30, v: 1 }]
  T.scheduleParam(param, pts, 15, 5, (t) => 100 + t)
  assert.deepEqual(calls, [['cancel', 5], ['set', 0.5, 5], ['ramp', 1, 120], ['ramp', 1, 130]])
  calls.length = 0
  T.scheduleParam(param, pts, 0, 5, (t) => 100 + t)
  assert.deepEqual(calls, [['cancel', 5], ['set', 0, 5], ['set', 0, 110], ['ramp', 1, 120], ['ramp', 1, 130]])
})

// ── limitador ────────────────────────────────────────────────────────────────────────────────────────────────
await test('limitador: respeta el techo de −1 dBFS y no toca lo que no pasa', () => {
  let Cls
  globalThis.AudioWorkletProcessor = class { constructor() {} }
  globalThis.sampleRate = 44100
  globalThis.registerProcessor = (name, c) => { Cls = c }
  new Function(T.LIMITER_CODE)()
  const lim = new Cls({ processorOptions: { headroomDb: 0 } })
  const ceil = 10 ** (-1 / 20), D = T.limiterLatencyFrames(sampleRate)
  const total = 44100
  const x = [new Float32Array(total), new Float32Array(total)]
  for (let i = 0; i < total; i++) {
    const loud = i > 10000 && i < 20000
    const a = loud ? 1.8 : 0.3
    x[0][i] = a * Math.sin(i * 0.05)
    x[1][i] = a * Math.sin(i * 0.031)
  }
  const y = [new Float32Array(total), new Float32Array(total)]
  for (let o = 0; o < total; o += 128) {
    const len = Math.min(128, total - o)
    lim.process([[x[0].subarray(o, o + len), x[1].subarray(o, o + len)]], [[y[0].subarray(o, o + len), y[1].subarray(o, o + len)]])
  }
  let peak = 0
  for (let i = 0; i < total; i++) peak = Math.max(peak, Math.abs(y[0][i]), Math.abs(y[1][i]))
  assert.ok(peak <= ceil + 1e-4, `pico ${peak} > ${ceil}`)
  assert.ok(peak > ceil * 0.9, 'sí limita cerca del techo')
  // sin pasar el techo: salida = entrada retrasada D muestras
  for (let i = 100; i < 9000; i++) near(y[0][i + D], x[0][i], 1e-6)
  const intersample = new Cls({ processorOptions: { headroomDb: 0 } })
  const xHigh = Float32Array.from({ length: 2048 }, (_, i) => i % 4 < 2 ? 0.86 : -0.86)
  const yHigh = new Float32Array(xHigh.length)
  intersample.process([[xHigh]], [[yHigh]])
  // A fs/4, el pico reconstruido es √2 veces el pico de las muestras para esta fase.
  assert.ok(Math.abs(yHigh[1200]) * Math.SQRT2 <= ceil * 1.01)
  const trimmed = new Cls({})
  trimmed.process([[xHigh]], [[yHigh]])
  near(yHigh[1200], xHigh[1200 - D] * 10 ** (T.LIMITER_HEADROOM_DB / 20), 1e-6)
})

// ── estirado: memoria menor, mismo sonido ────────────────────────────────────────────────────────────────────
await test('stretch: salida idéntica bit a bit a la versión anterior (mono, estéreo, 3 canales)', () => {
  const sr = 44100, len = sr * 3
  let seed = 12345
  const rnd = () => (seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296 - 0.5
  const make = (c) => Array.from({ length: c }, (_, k) => { const a = new Float32Array(len); for (let i = 0; i < len; i++) a[i] = 0.4 * Math.sin(i * (0.03 + 0.01 * k)) * (1 + Math.sin(i * 0.0007)) + 0.1 * rnd(); return a })
  for (const c of [1, 2, 3]) for (const rate of [1.07, 0.93, 1.4, 0.72]) {
    const ch = make(c)
    const a = ST.stretch(ch, sr, rate), b = SR.stretch(ch, sr, rate)
    assert.equal(a.length, b.length)
    for (let k = 0; k < c; k++) {
      assert.equal(a[k].length, b[k].length)
      assert.ok(Buffer.compare(Buffer.from(a[k].buffer), Buffer.from(b[k].buffer)) === 0, `canal ${k} rate ${rate} difiere`)
    }
  }
  const ch = make(2)
  let t0 = performance.now(); SR.stretch(ch, sr, 1.05); const tOld = performance.now() - t0
  t0 = performance.now(); ST.stretch(ch, sr, 1.05); const tNew = performance.now() - t0
  console.log(`      tiempo 3 s estéreo: antes ${tOld.toFixed(0)} ms, ahora ${tNew.toFixed(0)} ms`)
})

await test('modo vinilo: la velocidad se aplica sin WSOLA y el nudge sigue el reloj de A', () => {
  const input = mk([{}, {}], [savedFull(80, { startBar: 3, nudge: 0.1 })], 154)
  input.playback = { tracks: { 0: { speed: 1.1, vinyl: true }, 1: { speed: 1.1, vinyl: false } }, barSec: 240 / 154 }
  const tl = T.buildTimeline(input)
  assert.equal(tl.apps[0].vinyl, true)
  near(tl.apps[0].speed, 1.1)
  near(tl.apps[0].stretch, 1)
  near(tl.apps[1].stretch, 1.1)
  near(tl.mixes[0].cue, (80 * BAR + 0.1) / 1.1)
  near(tl.apps[1].trackStart, 3 * BAR)
  near(tl.apps[0].setEnd, tl.apps[0].dur / 1.1)
})

await test('vinilo con corrimiento de tono manual conserva la velocidad elegida', () => {
  const input = mk([{}, {}], [savedFull(80, { tune: { tempoA: 10, tempoB: 0, keyA: 2, keyB: 0, sync: true } })], 154)
  input.playback = { tracks: { 0: { speed: 1.1, vinyl: true } }, barSec: 240 / 154 }
  const [a] = T.buildTimeline(input).apps
  near(a.stretch, 2 ** (-2 / 12))
  near(a.speed / a.stretch, 1.1 * 2 ** (2 / 12))
})

await test('el export de MixLab estira desde la muestra cero aunque B entre más adelante', () => {
  const input = mk([{}, {}], [savedFull(64, { startBar: 12, nudge: -0.033 })])
  input.playback = { tracks: { 0: { speed: 1.002, vinyl: false }, 1: { speed: 0.998, vinyl: false } }, barSec: BAR / 1.002 }
  const tl = T.buildTimeline(input)
  const [a, b] = tl.apps
  near(b.setStart, (64 * BAR - 0.033) / a.speed)
  near(T.setToTrack(b, tl.mixes[0].cue), 12 * BAR)
  near(a.stretch, 1.002)
  near(b.stretch, 0.998)
  assert.deepEqual(T.regionOf(b), { from: 0, to: b.dur })
  assert.ok(T.regionOf(T.buildTimeline({ ...input, playback: undefined }).apps[1]).from > 0)
})

console.log(`\n${n} pruebas ok`)
