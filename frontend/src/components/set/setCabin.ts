/**
 * Lo que muestra la cabina en cada instante del set: qué tema está en cada deck y qué valores tiene el mixer.
 * Funciones puras (sin React ni audio) para evaluarlas por cuadro y probarlas sin interfaz.
 */
import { evaluate } from '../mixlab/automation'
import { harmony, type Harmony } from '../../lib/setAnalysis'
import { currentApp, type SetTimeline } from './setTime'

export interface Cabin {
  /** Índice en tl.mixes si el cabezal está dentro de una mezcla (el deck izquierdo sale y el derecho entra). */
  mix: number | null
  /** Índice en tl.apps del deck izquierdo: el que sale, o el que suena si no hay mezcla. */
  left: number
  /** Deck derecho: el que entra, o «Siguiente» (atenuado) fuera de una mezcla. null en el último tema. */
  right: number | null
}

export function cabinAt(tl: SetTimeline, t: number): Cabin {
  const m = tl.mixes.find((x) => t >= x.start && t < x.end)
  if (m) return { mix: m.index, left: m.index, right: m.index + 1 }
  const c = currentApp(tl, t)
  const left = c ? c.index : 0
  return { mix: null, left, right: left + 1 < tl.apps.length ? left + 1 : null }
}

export type Triple = [number, number, number]
export interface MixValues { x: number; a: Triple; b: Triple }
export const FLAT_MIX: MixValues = { x: 0, a: [0, 0, 0], b: [0, 0, 0] }

/** Valores de crossfader (0 = A, 1 = B) y EQ en dB de la mezcla `k` en el instante `t` (segundos del set). */
export function mixValuesAt(tl: SetTimeline, k: number | null, t: number): MixValues {
  const w = k == null ? undefined : tl.mixes[k]
  if (!w) return FLAT_MIX
  const at = (t - w.start) / tl.barSec
  const au = w.mix.automation
  const e = (id: 'A0' | 'A1' | 'A2' | 'B0' | 'B1' | 'B2') => evaluate(au[id], at, 0)
  return { x: Math.min(1, Math.max(0, evaluate(au.x, at, 0))), a: [e('A0'), e('A1'), e('A2')], b: [e('B0'), e('B1'), e('B2')] }
}

export interface KeyRelation { tone: Harmony; word: string; clash: boolean }

/** La relación de tono entre dos temas en una palabra, la misma lectura que usa el gráfico. */
export function keyRelation(a: string | null, b: string | null): KeyRelation {
  const [tone, label] = harmony(a, b)
  const word = label === 'misma tonalidad' ? 'misma' : label === 'tonalidad vecina' ? 'vecina' : label === 'relativa mayor/menor' ? 'relativa'
    : label === 'salto de +2' ? '+2 arriesgada' : label === 'diagonal' ? 'diagonal' : label === 'choque de tono' ? 'chocan' : 'sin tono'
  return { tone, word, clash: tone === 'clash' }
}
