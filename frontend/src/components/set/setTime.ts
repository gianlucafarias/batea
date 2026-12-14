/**
 * Tiempo del set (etapa 2): función pura, sin audio ni React. Cuenta dónde cae cada tema en una línea de tiempo
 * única («segundos del set») con un BPM fijo S, y convierte ida y vuelta entre segundos del set y segundos del tema.
 *
 * UNIDADES (una sola, documentada acá):
 *  - «segundos del set»: el reloj de la reproducción. 0 = principio del primer tema.
 *  - «segundos del tema»: posición en el archivo original (como `downbeats` de la grilla).
 *  - COMPASES de las curvas y del largo de la mezcla (`automation[*].at`, `length`) = compases del set a S BPM,
 *    o sea `240 / S` segundos del set cada uno, valga el BPM propio que valga cada tema. (El laboratorio los mide en
 *    compases de A; coinciden cuando el tema A va a S sin mitad/doble.)
 *  - `mixBar` / `startBar` siguen siendo índices en el array `downbeats` de cada tema (no cambian de unidad).
 *  - `nudge` está en segundos del tema A original, y se convierte con `/ speedA`.
 *
 * Velocidad de un tema: speed = S / (bpmEfectivo · m), con m ∈ {½, 1, 2} elegido para que bpmEfectivo·m quede lo más
 * cerca posible de S (un tema de 70 BPM en un set a 140 suena a velocidad 1 con m = 2). El tempo cambia SIN cambiar el
 * tono (master tempo); el motor lo hace con WSOLA. bpmEfectivo sale del ajuste lineal de los downbeats
 * (240·N / (db[N] − db[0])), no de `grid.bpm`: es el que hace que los compases del tema caigan donde el modelo los calcula.
 *
 * Temas salteados:
 *  - mismo tema dos veces seguidas → suena una sola vez; la mezcla que sale de la repetición (guardada o automática,
 *    sus compases son del mismo tema) pasa a salir del primero.
 *  - sin archivo (offline) o sin grilla → se saltea. El par nuevo (anterior → siguiente) no existe en el plan del
 *    backend, que solo da pares contiguos. Se arma así: 1) si el llamador pasa `mixFor`, se usa lo que devuelva
 *    (origin 'auto'); 2) si no, una mezcla automática mínima en TypeScript (`fallbackMix`: las mismas reglas por
 *    defecto de automix.py sin cues ni graves: largo por outro/intro, entrada alineada a 8 compases, «graves», «corte»
 *    si el BPM difiere más de 4 %), con origin 'fallback' y `skippedBetween` con los temas salteados, para que la
 *    interfaz la marque «Revisar».
 */
import type { SetPlanItem, SetPlanTransition } from '../../types'
import { evaluate, type SavedMix } from '../mixlab/automation'
import { KEY_LIMIT, stretchFactor } from '../mixlab/model'
import { normalizeMix } from './setModel'

export type Multiple = 0.5 | 1 | 2
export type SkipReason = 'same_track' | 'offline' | 'no_grid'

/** Más que esto de diferencia de BPM (ya elegido ½/1/2) y el tema se marca «muy estirado». */
export const STRETCH_WARN_BPM = 5
export interface GridInfo { downbeats: number[]; bpm: number | null; duration: number | null }

export interface TimeInput {
  items: SetPlanItem[]
  transitions: SetPlanTransition[]
  /** Grilla de cada tema (`GET /api/tracks/{id}/grid`), por track_id. Sin grilla → el tema se saltea. */
  grids: Record<number, GridInfo | undefined>
  /** BPM fijo del set. */
  bpm: number
  /** Velocidades del editor de mezcla, por aparición. El set usa su propio cálculo de BPM. */
  playback?: { tracks: Record<number, { speed: number; vinyl: boolean }>; barSec: number }
  /** Gancho para pares nuevos por temas salteados: devuelve una mezcla (cruda, como `transition.mix`) o null. */
  mixFor?: (a: Appearance, b: Appearance) => unknown | null
}

export interface Appearance {
  /** Identidad estable entre recálculos: `${occ}:${trackId}`. */
  id: string
  /** Posición entre los temas que suenan (0..n-1). */
  index: number
  occ: number
  trackId: number
  item: SetPlanItem
  db: number[]
  dur: number
  /** BPM efectivo del tema (ajuste lineal de la grilla). */
  bpm: number
  multiple: Multiple
  /** Velocidad de reproducción respecto del original (S / (bpm·m)). */
  speed: number
  /** Semitonos de corrimiento de tono (tune.keyB de la mezcla de entrada; keyA de la de salida solo en el primero). */
  semis: number
  /** Factor del WSOLA: speed / 2^(semis/12). En vinilo, solo compensa el tono manual. */
  stretch: number
  /** Usa el archivo completo como entrada a WSOLA, igual que los decks en vivo de MixLab. */
  labPlayback: boolean
  /** La velocidad cambia el tono. Un corrimiento de tono manual sigue siendo independiente. */
  vinyl: boolean
  /** |bpm·m − S|, para el aviso. */
  bpmDiff: number
  /** BPM propio a más de STRETCH_WARN_BPM del BPM del set. */
  stretchWarn: boolean
  /** Dónde empieza a sonar en el tema (0 el primero; downbeat de startBar los demás) y dónde termina. */
  trackStart: number
  trackEnd: number
  setStart: number
  setEnd: number
}

export type MixOrigin = 'saved' | 'auto' | 'fallback'

export interface MixWindow {
  /** mixes[i] va de apps[i] a apps[i+1]. */
  index: number
  mix: SavedMix
  origin: MixOrigin
  confidence: SetPlanTransition['confidence']
  reasons: string[]
  /** Avisos del plan (backend) + los de este módulo. */
  warnings: string[]
  /** Problemas de encadenado calculados acá (se tocan, se pisan, etc.). */
  issues: string[]
  /** Compases ya acotados al largo de los temas. */
  mixBar: number
  startBar: number
  /** Segundos del set: comienzo de la zona de mezcla (compás mixBar de A), entrada de B (con nudge), largo y fin. */
  start: number
  cue: number
  len: number
  end: number
  /** La mezcla guardada traía tempo propio: en BPM fijo no se usa. */
  tempoIgnored: boolean
  /** La mezcla guardada traía keyA ≠ 0 y A no es el primer tema: no se aplica (A ya entró con su tono). */
  keyAIgnored: boolean
  /** occ de los temas salteados entre A y B (par nuevo armado por `mixFor`/fallback). */
  skippedBetween: number[]
}

export interface Skipped { occ: number; trackId: number; reason: SkipReason }

export interface SetTimeline {
  input: TimeInput
  bpm: number
  /** Segundos del set de un compás del set. */
  barSec: number
  apps: Appearance[]
  mixes: MixWindow[]
  skipped: Skipped[]
  /** Duración total del set (fin del último tema que suena). */
  total: number
  /** Siempre true: el tempo guardado en las mezclas no se usa (ver MixWindow.tempoIgnored). */
  fixedTempo: true
  /** Temas pasados de BPM (index de apps). */
  stretched: number[]
}

const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v))

/** BPM efectivo: ajuste lineal de los downbeats; con grilla de menos de 2 compases cae en `fallback`. */
export function effectiveBpm(db: number[], fallback: number | null): number | null {
  const n = db.length - 1
  if (n >= 1 && db[n] > db[0]) return 240 * n / (db[n] - db[0])
  return fallback && fallback > 0 ? fallback : null
}

/** Mitad / igual / doble que deja `bpm` más cerca de `target` (en escala logarítmica). */
export function pickMultiple(bpm: number, target: number): Multiple {
  let best: Multiple = 1, bestD = Infinity
  for (const m of [1, 0.5, 2] as const) {
    const d = Math.abs(Math.log((bpm * m) / target))
    if (d < bestD - 1e-9) { bestD = d; best = m }
  }
  return best
}

const median = (xs: number[]) => {
  const s = xs.slice().sort((a, b) => a - b)
  const n = s.length
  return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : 0
}

/** BPM por defecto del set: mediana de los BPM (llevados a la misma octava), redondeada a 0,5. */
export function defaultSetBpm(items: SetPlanItem[], grids: TimeInput['grids']): number {
  const raw: number[] = []
  for (const it of items) {
    const g = grids[it.track_id]
    const b = g ? effectiveBpm(g.downbeats, g.bpm ?? it.bpm) : it.bpm
    if (b && b > 0) raw.push(b)
  }
  if (!raw.length) return 120
  const m0 = median(raw)
  const folded = raw.map((b) => b * pickMultiple(b, m0))
  return Math.round(median(folded) * 2) / 2
}

const playableReason = (it: SetPlanItem, g: GridInfo | undefined, minBars: number): SkipReason | null =>
  !it.online ? 'offline' : !g || g.downbeats.length < minBars || it.grid === 'none' ? 'no_grid' : null

const snap = (n: number) => Math.max(0, Math.round(n))

/**
 * Mezcla automática mínima para pares que el backend no armó (ver cabecera). Largo = el más corto entre outro de A
 * e intro de B, hacia abajo a 16/32 (64 si los dos llegan), mínimo 16; entrada = inicio del outro alineado a 8
 * compases; «corte» si el BPM difiere más de 4 %, si no «graves».
 */
export function fallbackMix(A: Appearance, B: Appearance): SavedMix {
  const outro = A.item.outro_bars, intro = B.item.intro_bars
  const room = Math.min(outro ?? 16, intro ?? 16)
  const length = room >= 64 && outro != null && intro != null ? 64 : room >= 32 ? 32 : 16
  const bars = A.db.length
  let mixBar = Math.floor((bars - Math.max(outro ?? 16, length)) / 8) * 8
  while (mixBar + length > bars && mixBar > 0) mixBar -= 8
  mixBar = Math.max(0, mixBar)
  const ratio = (A.bpm * A.multiple) / (B.bpm * B.multiple)
  const style = Math.abs(ratio - 1) > 0.04 ? 'cut' : 'bass'
  const raw = { v: 1, mixBar, startBar: 0, nudge: 0, style, length, custom: false, automation: null }
  return normalizeMix(raw) as SavedMix
}

const tuneTempo = (m: SavedMix) => !!m.tune && (m.tune.tempoA !== 0 || m.tune.tempoB !== 0 || m.tune.sync === false)

export const setToTrack = (a: Appearance, t: number) => a.trackStart + (t - a.setStart) * a.speed
export const trackToSet = (a: Appearance, t: number) => a.setStart + (t - a.trackStart) / a.speed

/** Temas que suenan en el instante `t` del set (1 solo, o 2 durante una mezcla; 3 si se pisan). */
export function appsAt(tl: SetTimeline, t: number): Appearance[] {
  return tl.apps.filter((a) => a.setStart <= t && t < a.setEnd)
}

/** Tema «actual»: el último que ya empezó en `t` (el primero si todavía no empezó ninguno). */
export function currentApp(tl: SetTimeline, t: number): Appearance | null {
  let cur: Appearance | null = null
  for (const a of tl.apps) if (a.setStart <= t) cur = a
  return cur ?? tl.apps[0] ?? null
}

/** Mezcla que contiene a `t`, o si no la próxima, o si no la última. */
export function mixNear(tl: SetTimeline, t: number): MixWindow | null {
  const inside = tl.mixes.find((m) => t >= m.start && t < m.end)
  if (inside) return inside
  return tl.mixes.find((m) => m.start > t) ?? tl.mixes[tl.mixes.length - 1] ?? null
}

/** Compases del set → segundos del set. */
export const barsToSec = (tl: SetTimeline, bars: number) => bars * tl.barSec

export function buildTimeline(input: TimeInput): SetTimeline {
  const S = input.bpm > 0 ? input.bpm : 120
  const barSec = input.playback?.barSec ?? 240 / S
  const skipped: Skipped[] = []

  // 1. temas que suenan: sin offline/sin grilla, y sin repetidos seguidos
  const kept: { it: SetPlanItem; idx: number }[] = []
  input.items.forEach((it, idx) => {
    const why = playableReason(it, input.grids[it.track_id], input.playback ? 1 : 2)
    if (why) { skipped.push({ occ: it.occ, trackId: it.track_id, reason: why }); return }
    kept.push({ it, idx })
  })
  const run: { it: SetPlanItem; idx: number }[][] = []
  for (const k of kept) {
    const last = run[run.length - 1]
    if (!input.playback && last && last[0].it.track_id === k.it.track_id) {
      last.push(k)
      skipped.push({ occ: k.it.occ, trackId: k.it.track_id, reason: 'same_track' })
    } else run.push([k])
  }

  const apps: Appearance[] = run.map((r, index) => {
    const { it } = r[0]
    const g = input.grids[it.track_id]!
    const db = g.downbeats
    const bpm = effectiveBpm(db, g.bpm ?? it.bpm) ?? S
    const multiple = pickMultiple(bpm, S)
    const playback = input.playback?.tracks[it.occ]
    const speed = playback?.speed ?? S / (bpm * multiple)
    const dur = it.duration ?? g.duration ?? (db[db.length - 1] + 240 / bpm)
    const bpmDiff = Math.abs(bpm * multiple - S)
    return {
      id: `${it.occ}:${it.track_id}`, index, occ: it.occ, trackId: it.track_id, item: it, db, dur,
      bpm, multiple, speed, semis: 0, stretch: speed, labPlayback: !!playback, vinyl: playback?.vinyl ?? false,
      bpmDiff, stretchWarn: bpmDiff > STRETCH_WARN_BPM,
      trackStart: 0, trackEnd: dur, setStart: 0, setEnd: 0,
    }
  })

  // 2. mezcla de cada par que suena
  const mixes: MixWindow[] = []
  for (let k = 0; k + 1 < apps.length; k++) {
    const A = apps[k], B = apps[k + 1]
    const lastA = run[k][run[k].length - 1], firstB = run[k + 1][0]
    // la transición del plan sirve si sale de (una repetición de) A y llega directo a B
    const tr = firstB.idx === lastA.idx + 1 ? input.transitions[lastA.idx] : undefined
    let raw: unknown = null
    let origin: MixOrigin = 'fallback'
    let confidence: SetPlanTransition['confidence'] = 'baja'
    let reasons: string[] = []
    const warnings: string[] = []
    const between: number[] = []
    if (tr && tr.source !== 'skip' && tr.mix) {
      raw = tr.mix
      origin = tr.source === 'saved' ? 'saved' : 'auto'
      confidence = tr.confidence
      reasons = tr.reasons
      warnings.push(...tr.warnings)
    } else {
      for (const s of skipped) if (s.occ > lastA.it.occ && s.occ < firstB.it.occ && s.reason !== 'same_track') between.push(s.occ)
      const hooked = input.mixFor?.(A, B)
      if (hooked) { raw = hooked; origin = 'auto' }
      reasons = [between.length ? 'par nuevo por tema salteado' : 'par sin mezcla del plan']
      warnings.push('Mezcla armada sin el backend: revisala')
    }
    const mix = normalizeMix(raw) ?? fallbackMix(A, B)
    if (!normalizeMix(raw)) origin = 'fallback'
    mixes.push({
      index: k, mix, origin, confidence, reasons, warnings, issues: [],
      mixBar: clamp(snap(mix.mixBar), 0, A.db.length - 1), startBar: clamp(snap(mix.startBar), 0, B.db.length - 1),
      start: 0, cue: 0, len: mix.length * barSec, end: 0,
      tempoIgnored: !input.playback && tuneTempo(mix), keyAIgnored: k > 0 && !!mix.tune && mix.tune.keyA !== 0, skippedBetween: between,
    })
  }

  // 3. tono: keyB de la mezcla donde entra; keyA solo del primero
  for (const a of apps) {
    const m = a.index === 0 ? mixes[0]?.mix.tune?.keyA : mixes[a.index - 1].mix.tune?.keyB
    a.semis = clamp(Math.round(m ?? 0), -KEY_LIMIT, KEY_LIMIT)
    const pitch = 2 ** (a.semis / 12) * (a.vinyl ? a.speed : 1)
    a.stretch = stretchFactor(a.speed, pitch)
  }

  // 4. tiempos, encadenando
  if (apps.length) { apps[0].setStart = 0; apps[0].trackStart = 0 }
  for (let k = 0; k < apps.length; k++) {
    const A = apps[k]
    const fileEnd = A.setStart + (A.dur - A.trackStart) / A.speed
    const w = mixes[k]
    if (!w) { A.setEnd = fileEnd }
    else {
      const B = apps[k + 1]
      let mixT = A.db[w.mixBar]
      if (mixT < A.trackStart) { w.issues.push('La mezcla empieza antes de que A entre'); mixT = A.trackStart }
      w.start = A.setStart + (mixT - A.trackStart) / A.speed
      w.cue = w.start + w.mix.nudge / A.speed
      // A sale de escena cuando termina el fundido (si el crossfader termina en 1); si no, suena hasta el final
      const x = w.mix.automation.x
      const lastAt = x.length ? x[x.length - 1].at : 0
      const out = w.mix.style === 'cut' || evaluate(x, Infinity) >= 0.999
      w.len = Math.max(w.mix.length, lastAt, 0) * barSec
      w.end = w.start + w.len
      A.setEnd = out && !input.playback ? Math.min(w.end, fileEnd) : fileEnd
      B.setStart = w.cue
      B.trackStart = B.db[w.startBar]
      if (w.cue >= fileEnd) w.issues.push('B entra después de que termina A')
    }
    A.trackEnd = Math.min(A.dur, A.trackStart + (A.setEnd - A.setStart) * A.speed)
  }
  for (let k = 1; k < mixes.length; k++) {
    if (mixes[k].start < mixes[k - 1].end - 1e-6) mixes[k].issues.push('Empieza antes de que termine la mezcla anterior')
    if (mixes[k].start < mixes[k - 1].cue - 1e-6) mixes[k].issues.push('Sale antes de haber entrado')
  }

  return {
    input, bpm: S, barSec, apps, mixes, skipped, fixedTempo: true,
    total: apps.reduce((m, a) => Math.max(m, a.setEnd), 0),
    stretched: apps.filter((a) => a.stretchWarn).map((a) => a.index),
  }
}
