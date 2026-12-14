/**
 * Filas de mezcla del set continuo: una por mezcla de la línea de tiempo (no por transición del plan), porque con
 * temas salteados el par que suena puede no estar en el plan. Funciones puras, sin React ni audio.
 */
import type { SetPlan, SetPlanItem, SetPlanTransition } from '../../types'
import { cleanTitle, fmtBpm } from '../../util'
import type { Appearance, MixWindow, SetTimeline, SkipReason } from './setTime'
import { pairKey, type Kind } from './setModel'

export interface MixRow {
  /** Índice en tl.mixes (mezcla k = apps[k] → apps[k+1]). */
  k: number
  key: string
  a: number
  b: number
  A: SetPlanItem
  B: SetPlanItem
  appA: Appearance
  appB: Appearance
  w: MixWindow
  kind: Kind
  reasons: string[]
  origin: MixWindow['origin']
  /** Transición del plan que corresponde a este par (null en pares nuevos por temas salteados). */
  direct: SetPlanTransition | null
  /** Avisos de la mezcla (revisar, salteados, tempo ignorado, problemas de encadenado). */
  notes: string[]
  /** Avisos de temas a más de 5 BPM del set (regla explícita del usuario). */
  stretch: string[]
  /** Versión corta del aviso de estirado, para la lista. */
  stretchShort: string
}

const SKIP_SHORT: Record<SkipReason, string> = { same_track: 'repetido seguido', offline: 'sin archivo', no_grid: 'sin grilla' }

export const stretchMessage = (app: Appearance, bpm: number) =>
  `“${cleanTitle(app.item.title)}” tiene ${fmtBpm(app.bpm * app.multiple)} BPM y el set va a ${fmtBpm(bpm)}: ${fmtBpm(app.bpmDiff)} de diferencia, suena muy estirado`

export function buildRows(tl: SetTimeline, plan: SetPlan): MixRow[] {
  return tl.mixes.map((w) => {
    const appA = tl.apps[w.index], appB = tl.apps[w.index + 1]
    // la transición del plan sale del último de una racha de repetidos de A y entra directo a B
    let j = plan.items.indexOf(appA.item)
    while (j >= 0 && plan.items[j + 1] && tl.skipped.some((s) => s.reason === 'same_track' && s.occ === plan.items[j + 1].occ)) j++
    const tr = j >= 0 && plan.items[j + 1] === appB.item ? plan.transitions[j] : undefined
    const direct = tr && tr.source !== 'skip' ? tr : null

    const notes: string[] = []
    if (w.origin === 'fallback') notes.push(w.skippedBetween.length ? 'Par nuevo por temas salteados: revisá la mezcla' : 'Mezcla armada sin datos del plan: revisala')
    for (const occ of w.skippedBetween) {
      const it = plan.items.find((x) => x.occ === occ)
      const why = tl.skipped.find((s) => s.occ === occ)?.reason
      if (it) notes.push(`“${cleanTitle(it.title)}” no suena${why ? ` (${SKIP_SHORT[why]})` : ''}: esta mezcla va entre los dos de al lado`)
    }
    if (w.tempoIgnored) notes.push(`Tenía tempo propio guardado: en el set todo va a ${fmtBpm(tl.bpm)} BPM y no se usa`)
    if (w.keyAIgnored) notes.push('Tenía un cambio de tono en A: no se aplica porque A ya entró con su tono')
    for (const x of w.warnings) if (!x.startsWith('Mezcla armada sin el backend')) notes.push(x)
    notes.push(...w.issues)

    const stretch = [appA, appB].filter((a) => a.stretchWarn).map((a) => stretchMessage(a, tl.bpm))
    const warnApps = [['A', appA], ['B', appB]].filter(([, a]) => (a as Appearance).stretchWarn) as [string, Appearance][]
    const stretchShort = warnApps.length
      ? `Muy estirado: ${warnApps.map(([side, a]) => `${side} a ${fmtBpm(a.bpm * a.multiple)} BPM`).join(' y ')}, el set va a ${fmtBpm(tl.bpm)}`
      : ''
    const review = w.origin === 'fallback' || w.skippedBetween.length > 0 || w.confidence === 'baja' || w.warnings.some((x) => !x.startsWith('Mezcla armada sin el backend')) || w.issues.length > 0
    const kind: Kind = w.origin === 'saved' ? 'saved' : review ? 'review' : 'auto'
    return {
      k: w.index, key: pairKey(appA.trackId, appB.trackId), a: appA.trackId, b: appB.trackId, A: appA.item, B: appB.item,
      appA, appB, w, kind, reasons: w.reasons, origin: w.origin, direct, notes, stretch, stretchShort,
    }
  })
}

/** Mezcla más cercana al instante `t` (la que lo contiene o, si no, la de borde más cerca; ante empate, la próxima). */
export function nearestMix(tl: SetTimeline, t: number): MixWindow | null {
  let best: MixWindow | null = null, bd = Infinity
  for (const m of tl.mixes) {
    const d = t < m.start ? m.start - t : t > m.end ? t - m.end : 0
    if (d <= bd) { bd = d; best = m }
  }
  return best
}

export const LEAD_BARS_SET = 16

/** Dónde se arranca para escuchar una mezcla: 16 compases del set antes de que empiece. */
export const mixSeekTime = (tl: SetTimeline, w: MixWindow) => Math.max(0, w.start - LEAD_BARS_SET * tl.barSec)

/** Tramos que «Solo las mezclas» se saltea: de 16 compases después del fin de una mezcla a 16 antes de la próxima. */
export function soloGaps(tl: SetTimeline): { from: number; to: number }[] {
  const gaps: { from: number; to: number }[] = []
  for (let k = 0; k + 1 < tl.mixes.length; k++) {
    const from = tl.mixes[k].end + LEAD_BARS_SET * tl.barSec
    const to = tl.mixes[k + 1].start - LEAD_BARS_SET * tl.barSec
    if (to > from + 1) gaps.push({ from, to })
  }
  return gaps
}

export const mixesOnlyLength = (tl: SetTimeline) => tl.total - soloGaps(tl).reduce((s, g) => s + (g.to - g.from), 0)

/** 32:14 o 2:24:10. */
export function fmtClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec + 1e-6))
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, r = s % 60
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`
}

export const trackName = (it: SetPlanItem) => `${it.artist ? `${it.artist} – ` : ''}${cleanTitle(it.title)}`
