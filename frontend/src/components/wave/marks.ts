import type { CueDto } from '../../api'
import { cueColor, cueLabel, type RGB } from '../../lib/cues'
import { palette, rgba } from './palette'
import { isSmall } from './render'

/** El área donde se dibuja: `w` x `h` px css, con el tema visible entre t0 y t1. */
export interface Area { w: number; h: number; t0: number; t1: number; dpr: number }

const MONO = 'ui-monospace, Menlo, monospace'
const xOf = (a: Area, t: number) => ((t - a.t0) / (a.t1 - a.t0)) * a.w
const snap = (a: Area, x: number) => Math.round(x * a.dpr) / a.dpr

// ---- rejilla
export interface WaveGrid {
  /** Tiempo de cada compás (el primer beat de cada uno). */
  bars: number[]
  /** Beats sueltos; si faltan se parten los compases en 4. */
  beats?: number[]
  /** 'full': compases y beats (vistas de detalle); 'phrases': solo las frases de 16 y 32 compases. */
  mode: 'full' | 'phrases'
  /** Líneas más gruesas y claras (al corregir la grilla). */
  strong?: boolean
}

function firstBar(bars: number[], t: number): number {
  let lo = 0, hi = bars.length
  while (lo < hi) { const m = (lo + hi) >> 1; if (bars[m] < t) lo = m + 1; else hi = m }
  return lo
}

/** Alto de la regla de compases cuando hay rejilla y el área da para números. */
export const RULER_H = 12
export const rulerFor = (h: number) => (isSmall(h) ? 0 : RULER_H)

/**
 * Rejilla discreta, como rekordbox: una línea fina por beat (blanca, muy tenue), el primer beat de cada compás un poco
 * más marcado, con una marquita arriba y el número de compás en la regla; las frases de 16 y 32 compases, una marquita más
 * larga y la línea apenas más clara. Va DETRÁS de la onda.
 */
export function paintGrid(ctx: CanvasRenderingContext2D, a: Area, g: WaveGrid): void {
  const { bars } = g
  if (bars.length < 2) return
  const pal = palette()
  const span = a.t1 - a.t0
  const bar = bars[1] - bars[0]
  const pxBar = (bar / span) * a.w, pxBeat = pxBar / 4
  const full = g.mode === 'full'
  const small = isSmall(a.h)
  const every = !full ? 16 : pxBar >= 10 ? 1 : pxBar >= 5 ? 4 : pxBar >= 2.5 ? 8 : 16
  const labelEvery = pxBar >= 90 ? 1 : pxBar >= 40 ? 2 : pxBar >= 20 ? 4 : pxBar >= 10 ? 8 : pxBar >= 4 ? 16 : 32
  const strong = !!g.strong
  const line = (x: number, al: number, y0 = 0, len = a.h) => {
    ctx.fillStyle = rgba(pal.text, strong ? Math.min(1, al * 2.6) : al)
    ctx.fillRect(snap(a, x) - (strong ? 0.5 : 0), y0, strong ? 2 : 1, len)
  }
  ctx.font = `10px ${MONO}`; ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left'
  if (full && g.beats && pxBeat >= 6) {
    const bar0 = new Set(bars.map((b) => Math.round(b * 1000)))
    for (const t of g.beats) {
      if (t < a.t0) continue
      if (t > a.t1) break
      if (!bar0.has(Math.round(t * 1000))) line(xOf(a, t), 0.18)
    }
  }
  for (let i = Math.max(0, firstBar(bars, a.t0 - bar) - 1); i < bars.length; i++) {
    const tb = bars[i]
    if (tb > a.t1 + bar) break
    const x = xOf(a, tb)
    if (x < -1 || x > a.w + 1) continue
    if (full && !g.beats && pxBeat >= 6) {
      const nb = bars[i + 1] ?? tb + bar
      for (let k = 1; k < 4; k++) { const bx = xOf(a, tb + ((nb - tb) / 4) * k); if (bx >= 0 && bx <= a.w) line(bx, 0.18) }
    }
    const phrase = i % 16 === 0
    if (i % every === 0 || phrase) {
      line(x, phrase ? 0.45 : full ? 0.35 : 0.25)
      const tick = phrase ? 9 : 5
      ctx.fillStyle = rgba(pal.text, phrase ? 0.8 : 0.5); ctx.fillRect(snap(a, x), 0, 1, small ? Math.min(tick, 4) : tick)
    }
    if (!small && i % labelEvery === 0 && x > 2 && x < a.w - 24) {
      ctx.fillStyle = rgba(pal.text, phrase ? 0.85 : 0.5)
      ctx.fillText(String(i + 1), x + 3, 9)
    }
  }
}

// ---- zonas de mezcla: un aclarado apenas visible del fondo, detrás de la onda (sin texto)
export function paintRegions(ctx: CanvasRenderingContext2D, a: Area, regions: { from: number; to: number; tone?: 'mix' | 'soft' }[]): void {
  const pal = palette()
  for (const r of regions) {
    const x0 = Math.max(0, xOf(a, r.from)), x1 = Math.min(a.w, xOf(a, r.to))
    if (x1 <= x0) continue
    ctx.fillStyle = rgba(pal.text, r.tone === 'soft' ? 0.04 : 0.07)
    ctx.fillRect(x0, 0, x1 - x0, a.h)
  }
}

// ---- cues
export interface WaveCue { t: number; end?: number | null; rgb: RGB; label: string; sel?: boolean; active?: boolean }

/** Cues del backend a marcas: color y letra salen de lib/cues.ts. `from`/`to` recortan (en segundos del tema). */
export function cuesOf(list: CueDto[], opts: { sel?: number | null; loopSlot?: number | null; from?: number; to?: number } = {}): WaveCue[] {
  const out: WaveCue[] = []
  list.forEach((q, i) => {
    const t = q.start_ms / 1000
    if ((opts.from != null && t < opts.from - 1e-3) || (opts.to != null && t > opts.to)) return
    out.push({
      t, end: q.end_ms != null ? q.end_ms / 1000 : null, rgb: cueColor(q), label: cueLabel(q),
      sel: i === opts.sel, active: q.slot != null && q.slot === opts.loopSlot,
    })
  })
  return out
}

/**
 * Línea de cada cue y, arriba, su bandera con la letra. Las banderas no se pisan: si una cae sobre otra baja a la fila
 * de abajo (hasta 3 filas según el alto) y, si tampoco cabe, queda solo el triángulo. La cue elegida tiene prioridad.
 * Si el área es chica (poco alto o ancho) van la línea y un triángulo.
 */
export function paintCues(ctx: CanvasRenderingContext2D, a: Area, cues: WaveCue[], opts: { top?: number; flags?: boolean; rows?: number } = {}): void {
  if (!cues.length) return
  const pal = palette()
  const flags = opts.flags ?? (a.h >= 56 && a.w >= 280)
  const rowH = 14, rows = opts.rows ?? (a.h >= 100 ? 3 : a.h >= 70 ? 2 : 1)
  const top = opts.top ?? 0
  ctx.font = `700 11px ${MONO}`; ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left'
  const used: [number, number][][] = Array.from({ length: rows }, () => [])
  const order = cues.filter((q) => { const x = xOf(a, q.t); return x > -40 && x < a.w + 40 }).sort((p, q) => Number(!!q.sel) - Number(!!p.sel) || p.t - q.t)
  for (const q of order) {                                       // regiones de loop detrás
    if (q.end == null) continue
    const x0 = xOf(a, q.t), x1 = xOf(a, q.end)
    ctx.fillStyle = rgba(q.rgb, q.active ? 0.42 : 0.18)
    ctx.fillRect(x0, 0, Math.max(2, x1 - x0), a.h)
  }
  for (const q of order) {
    const x = xOf(a, q.t)
    ctx.fillStyle = rgba(q.rgb, q.sel ? 1 : 0.9)
    const lw = q.sel ? 2 : 1
    ctx.fillRect(snap(a, x) - (q.sel ? 0.5 : 0), 0, lw, a.h)
    if (!flags) { ctx.beginPath(); ctx.moveTo(x - 3, 0); ctx.lineTo(x + 4.5, 0); ctx.lineTo(x + 0.75, 5); ctx.fill(); continue }
    const tw = Math.ceil(ctx.measureText(q.label).width) + 10
    const fx = Math.max(0, Math.min(snap(a, x), a.w - tw))
    let row = -1
    for (let r = 0; r < rows && row < 0; r++) if (used[r].every(([s, e]) => fx >= e + 2 || fx + tw <= s - 2)) row = r
    if (row < 0) { ctx.beginPath(); ctx.moveTo(x - 3, top); ctx.lineTo(x + 4.5, top); ctx.lineTo(x + 0.75, top + 5); ctx.fill(); continue }
    used[row].push([fx, fx + tw])
    const y = top + row * rowH
    ctx.fillStyle = rgba(q.rgb, 1)
    ctx.fillRect(fx, y, tw, 13)
    ctx.fillStyle = pal.ink
    ctx.fillText(q.label, fx + 5, y + 10.5)
  }
}

// ---- cabezal
export function paintHead(ctx: CanvasRenderingContext2D, a: Area, t: number): void {
  const x = xOf(a, t)
  if (x < -6 || x > a.w + 6) return
  ctx.fillStyle = palette().played
  ctx.fillRect(x - 0.75, 0, 1.5, a.h)
  if (a.h > 40) {
    ctx.beginPath(); ctx.moveTo(x - 4, 0); ctx.lineTo(x + 4, 0); ctx.lineTo(x, 5); ctx.closePath(); ctx.fill()
    ctx.beginPath(); ctx.moveTo(x - 4, a.h); ctx.lineTo(x + 4, a.h); ctx.lineTo(x, a.h - 5); ctx.closePath(); ctx.fill()
  }
}
