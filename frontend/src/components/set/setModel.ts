import type { SetPlanTransition } from '../../types'
import { parseSaved, preset, type SavedMix } from '../mixlab/automation'
import type { Transition } from '../mixlab/model'
import { equipo } from '../../plataforma'

/** Compases que se escuchan antes de la entrada y después del fin de la mezcla. */
export const LEAD_BARS = 16
export const TAIL_BARS = 16

export type Kind = 'saved' | 'auto' | 'review' | 'skip'

export const pairKey = (a: number, b: number) => `${a}-${b}`

const num = (v: unknown, d: number) => typeof v === 'number' && Number.isFinite(v) ? v : d

/** Mezcla lista para sonar: la guardada tal cual, o la automática con sus curvas armadas con preset(). */
export function normalizeMix(raw: unknown): SavedMix | null {
  const full = parseSaved(raw)
  if (full) return full
  if (!raw || typeof raw !== 'object') return null
  const m = raw as Record<string, unknown>
  if (typeof m.mixBar !== 'number' || !Number.isFinite(m.mixBar)) return null
  const style: Transition = m.style === 'blend' || m.style === 'cut' ? m.style : 'bass'
  const length = [8, 16, 32, 64].includes(m.length as number) ? m.length as number : 16
  return { v: 1, mixBar: m.mixBar, startBar: num(m.startBar, 0), nudge: num(m.nudge, 0), style, length, custom: false, automation: preset(style, length) }
}

export function kindOf(t: SetPlanTransition): Kind {
  if (t.source === 'skip') return 'skip'
  if (t.source === 'saved') return 'saved'
  return t.confidence === 'baja' || t.warnings.length > 0 ? 'review' : 'auto'
}

export const KIND_LABEL: Record<Kind, string> = { saved: 'Guardada', auto: 'Automática', review: 'Revisar', skip: 'Salteada' }

export const SKIP_TEXT: Record<string, string> = {
  same_track: 'El mismo tema dos veces seguidas',
  offline: 'Falta el archivo de audio',
  no_grid: 'Sin grilla de compases',
}

/** Menos de dos temas pueden sonar: cuántos fallan, dónde estaban y qué hacer. */
export function notEnoughHelp(items: { online: boolean; grid: string; disk?: string | null }[]): string {
  const offline = items.filter((i) => !i.online)
  const noGrid = items.filter((i) => i.online && i.grid === 'none').length
  const parts: string[] = []
  const disks = [...new Set(offline.flatMap((i) => (i.disk ? [i.disk] : [])))]
  for (const disk of disks) {
    const n = offline.filter((i) => i.disk === disk).length
    parts.push(`${n} de ${items.length} temas ${n === 1 ? 'está' : 'están'} en el disco “${disk}” y no ${n === 1 ? 'lo' : 'los'} encuentro: conectalo.`)
  }
  const local = offline.filter((i) => !i.disk).length
  if (local) parts.push(`${local} de ${items.length} temas no ${local === 1 ? 'tiene' : 'tienen'} el archivo en la ${equipo()}.`)
  if (noGrid) parts.push(`${noGrid} ${noGrid === 1 ? 'no tiene' : 'no tienen'} grilla de compases: ${noGrid === 1 ? 'analizalo' : 'analizalos'} desde la caja.`)
  if (!parts.length) parts.push('Hacen falta al menos dos temas distintos con grilla de compases.')
  return parts.join(' ')
}

export function fmtLong(s: number): string {
  const m = Math.round(s / 60)
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min` : `${m} min`
}

export function without<T>(o: Record<string, T>, key: string): Record<string, T> {
  const next = { ...o }
  delete next[key]
  return next
}

export const STYLES: { id: Transition; label: string; hint: string }[] = [
  { id: 'bass', label: 'Graves', hint: 'B entra sin graves y se los pasan a mitad de la mezcla' },
  { id: 'blend', label: 'Fundido', hint: 'Fundido parejo de uno al otro' },
  { id: 'cut', label: 'Corte', hint: 'B reemplaza a A de golpe' },
]
export const LENGTHS = [16, 32, 64] as const

