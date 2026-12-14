/**
 * Automatización del set compilada a eventos de AudioParam (no se evalúa por frame). Funciones puras: producen listas
 * de puntos `{ t, v }` en SEGUNDOS DEL SET, unidos por rampas lineales. `scheduleParam` los vuelca en un AudioParam
 * de cualquier contexto (AudioContext en vivo u OfflineAudioContext al exportar), así suenan igual.
 *
 *  - Ley del crossfader «graves» (y «corte»): ganancia A = min(1, 2(1−x)), B = min(1, 2x). Es lineal a tramos en x y
 *    por tanto en el tiempo, con un quiebre en x = 0,5: se inserta el punto exacto del quiebre.
 *  - Ley «fundido»: A = cos(x·π/2), B = sin(x·π/2) (A vale 0 en x = 1). Se muestrea cada 1/8 de compás del set.
 *  - Saltos duros (dos puntos con el mismo `at`): rampa de JUMP segundos (8 ms) a partir del salto.
 *  - EQ: lineal en dB entre puntos, igual que `evaluate` en el laboratorio.
 */
import type { LaneId, Point } from '../mixlab/automation'
import type { SetTimeline } from './setTime'

export interface Pt { t: number; v: number }

/** Duración de la rampa de un salto duro. */
export const JUMP = 0.008
const MIN_STEP = 1e-4

export interface MixLanes {
  gainA: Pt[]
  gainB: Pt[]
  /** [grave, medio, agudo] en dB */
  eqA: [Pt[], Pt[], Pt[]]
  eqB: [Pt[], Pt[], Pt[]]
}

/** Puntos de una curva en el tiempo del set; los saltos (mismo `at`) se vuelven rampas cortas. */
function lanePoints(points: Point[], t0: number, barSec: number, empty: number): Pt[] {
  if (!points.length) return [{ t: t0, v: empty }]
  const out: Pt[] = []
  for (const p of points) {
    const t = t0 + p.at * barSec
    const prev = out[out.length - 1]
    if (prev && t <= prev.t + MIN_STEP) {
      if (prev.v === p.v) continue
      out.push({ t: prev.t + JUMP, v: p.v })
    } else out.push({ t, v: p.v })
  }
  return out
}

/** Valor de una lista de puntos en `t`: lineal entre puntos, quieta antes del primero y después del último. */
export function valueAt(pts: Pt[], t: number): number {
  const n = pts.length
  if (!n) return 0
  if (t <= pts[0].t) return pts[0].v
  if (t >= pts[n - 1].t) return pts[n - 1].v
  let lo = 0, hi = n - 1
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (pts[mid].t <= t) lo = mid; else hi = mid }
  const a = pts[lo], b = pts[hi]
  return b.t === a.t ? b.v : a.v + (b.v - a.v) * (t - a.t) / (b.t - a.t)
}

const xClamp = (v: number) => Math.max(0, Math.min(1, v))
const bassA = (x: number) => Math.min(1, 2 * (1 - x))
const bassB = (x: number) => Math.min(1, 2 * x)
const blendA = (x: number) => x >= 1 ? 0 : Math.cos(x * Math.PI / 2)
const blendB = (x: number) => Math.sin(x * Math.PI / 2)

/** Crossfader en el tiempo → ganancias de A y B según la ley. */
function crossfader(x: Pt[], law: 'blend' | 'bass', barSec: number): { gainA: Pt[]; gainB: Pt[] } {
  const xs = x.map((p) => ({ t: p.t, v: xClamp(p.v) }))
  const times: Pt[] = []
  if (law === 'bass') {
    // quiebre exacto en x = 0,5
    for (let i = 0; i < xs.length; i++) {
      times.push(xs[i])
      const a = xs[i], b = xs[i + 1]
      if (b && (a.v - 0.5) * (b.v - 0.5) < 0) {
        times.push({ t: a.t + (0.5 - a.v) / (b.v - a.v) * (b.t - a.t), v: 0.5 })
      }
    }
    return { gainA: times.map((p) => ({ t: p.t, v: bassA(p.v) })), gainB: times.map((p) => ({ t: p.t, v: bassB(p.v) })) }
  }
  const step = barSec / 8
  for (let i = 0; i < xs.length; i++) {
    times.push(xs[i])
    const a = xs[i], b = xs[i + 1]
    if (!b || b.t - a.t <= step * 1.001) continue
    const n = Math.ceil((b.t - a.t) / step)
    for (let j = 1; j < n; j++) {
      const f = j / n
      times.push({ t: a.t + f * (b.t - a.t), v: a.v + f * (b.v - a.v) })
    }
  }
  return { gainA: times.map((p) => ({ t: p.t, v: blendA(p.v) })), gainB: times.map((p) => ({ t: p.t, v: blendB(p.v) })) }
}

/** Todas las curvas de una mezcla en el tiempo del set (relativas a `start` = compás mixBar de A). */
export function compileMix(tl: SetTimeline, index: number): MixLanes {
  const w = tl.mixes[index]
  const lane = (id: LaneId, empty: number) => lanePoints(w.mix.automation[id], w.start, tl.barSec, empty)
  const x = lane('x', 0)
  const { gainA, gainB } = crossfader(x, w.mix.style === 'blend' ? 'blend' : 'bass', tl.barSec)
  return {
    gainA, gainB,
    eqA: [lane('A0', 0), lane('A1', 0), lane('A2', 0)],
    eqB: [lane('B0', 0), lane('B1', 0), lane('B2', 0)],
  }
}

/** Une dos tramos: el segundo manda desde su primer punto; si el valor no coincide, salta con rampa corta. */
export function concat(first: Pt[], next: Pt[]): Pt[] {
  if (!first.length) return next.slice()
  if (!next.length) return first.slice()
  const out = first.filter((p) => p.t < next[0].t - MIN_STEP)
  const held = out.length ? out[out.length - 1].v : first[0].v
  const n0 = next[0]
  if (Math.abs(held - n0.v) > 1e-9) {
    out.push({ t: n0.t, v: held })
    const gap = next[1] ? Math.min(JUMP, (next[1].t - n0.t) / 2) : JUMP
    out.push({ t: n0.t + gap, v: n0.v })
    for (let i = 1; i < next.length; i++) out.push(next[i])
  } else for (const p of next) out.push(p)
  return out
}

export interface StripEvents { level: Pt[]; eq: [Pt[], Pt[], Pt[]] }

/** Eventos del canal de un tema: su entrada (B de la mezcla anterior) seguida de su salida (A de la siguiente). */
export function compileStrip(tl: SetTimeline, appIndex: number): StripEvents {
  const app = tl.apps[appIndex]
  const inn = appIndex > 0 ? compileMix(tl, appIndex - 1) : null
  const out = appIndex < tl.mixes.length ? compileMix(tl, appIndex) : null
  const flat = (v: number): Pt[] => [{ t: app.setStart, v }]
  let level = inn ? inn.gainB : flat(1)
  const eq: [Pt[], Pt[], Pt[]] = [0, 1, 2].map((b) => inn ? inn.eqB[b] : flat(0)) as [Pt[], Pt[], Pt[]]
  if (out) {
    level = concat(level, out.gainA)
    for (let b = 0; b < 3; b++) eq[b] = concat(eq[b], out.eqA[b])
  }
  return { level, eq }
}

/**
 * Vuelca `pts` en `param` desde el instante `tFrom` (set) del reloj del contexto: `now` es el `currentTime` actual y
 * `ctxOf(t)` convierte segundos del set a segundos del contexto. Calcula el valor del modelo en `tFrom`, borra lo
 * programado desde `now` y reprograma el futuro (sin cancelAndHoldAtTime, que Safari no tiene).
 */
export function scheduleParam(param: AudioParam, pts: Pt[], tFrom: number, now: number, ctxOf: (t: number) => number) {
  if (!pts.length) return
  param.cancelScheduledValues(now)
  param.setValueAtTime(valueAt(pts, tFrom), now)
  let i = 0
  if (pts[0].t > tFrom) { param.setValueAtTime(pts[0].v, ctxOf(pts[0].t)); i = 1 }
  for (; i < pts.length; i++) if (pts[i].t > tFrom) param.linearRampToValueAtTime(pts[i].v, ctxOf(pts[i].t))
}
