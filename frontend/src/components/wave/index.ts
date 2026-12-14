import { WaveLayer } from './layer'
import { paintWave } from './render'
import { paintCues, paintGrid, paintHead, paintRegions, rulerFor, type Area, type WaveCue, type WaveGrid } from './marks'
import type { WavePaint } from './render'

export { WaveLayer } from './layer'
export { palette } from './palette'
export { isSmall, SMALL_MAX, type Half, type WavePaint } from './render'
export { paintCues, paintGrid, paintHead, paintRegions, cuesOf, type Area, type WaveCue, type WaveGrid } from './marks'
export { flatWaveform, sourceOf, pcmSourceOf, waveformSource, pcmSource, peaksMax, type WaveSource } from './source'

export interface WaveSpec extends WavePaint {
  /** Capa con la onda ya dibujada. Sin ella se dibuja directo cada vez (sin tenues de lo que falta sonar). */
  layer?: WaveLayer
  /** La vista se mueve sin parar (seguir al cabezal, arrastrar): la capa guarda un margen. */
  scroll?: boolean
  /** Tiempo del cabezal: lo que ya sonó se ve entero y lo que falta, más tenue. */
  played?: number | null
  /** Solo lo que cae en este tramo se ve entero (por ejemplo, la parte del tema que suena en el set). */
  lit?: [number, number]
  /** Zonas de mezcla: solo sombreado, sin texto. */
  mix?: { from: number; to: number; tone?: 'mix' | 'soft' }[]
  grid?: WaveGrid | null
  cues?: WaveCue[]
  /** Se llama después de la rejilla y antes de las cues (la escala de tiempo del detalle, por ejemplo). */
  extras?: (ctx: CanvasRenderingContext2D) => void
  /** Cabezal dibujado en el canvas (si el llamador usa uno de DOM, no se pasa). */
  head?: number | null
}

const DIM_FUTURE = 0.62, DIM_OUTSIDE = 0.4

/**
 * Dibuja la onda y sus marcas en el origen de `ctx` (ya escalado por `spec.dpr`): onda, sombreados, rejilla, cues y cabezal.
 * La onda sale de la capa si el tramo no cambió; lo demás se pinta en cada llamada y es barato.
 */
export function draw(ctx: CanvasRenderingContext2D, spec: WaveSpec): void {
  const { w, h, t0, t1, dpr } = spec
  const layer = spec.layer
  const scroll = !!spec.scroll
  const area: Area = { w, h, t0, t1, dpr }
  const ps: WavePaint = { ...spec, top: spec.grid ? rulerFor(h) : 0 }
  if (spec.mix?.length) paintRegions(ctx, area, spec.mix)                  // fondo y rejilla van detrás de la onda
  if (spec.grid) paintGrid(ctx, area, spec.grid)
  const x = (t: number) => Math.min(w, Math.max(0, ((t - t0) / (t1 - t0)) * w))
  const cuts = new Set([0, w])
  if (spec.played != null) cuts.add(x(spec.played))
  if (spec.lit) { cuts.add(x(spec.lit[0])); cuts.add(x(spec.lit[1])) }
  const edge = !layer ? [] : [...cuts].sort((a, b) => a - b)
  if (!layer) paintWave(ctx, ps)                                // sin capa: directo, sin tenues (la franja del set)
  for (let i = 0; i + 1 < edge.length; i++) {
    const a = edge[i], b = edge[i + 1], m = (a + b) / 2
    let alpha = 1
    if (spec.played != null && m > x(spec.played)) alpha = DIM_FUTURE
    if (spec.lit && (m < x(spec.lit[0]) || m > x(spec.lit[1]))) alpha = DIM_OUTSIDE
    layer?.blit(ctx, ps, scroll, a, b, alpha)
  }
  spec.extras?.(ctx)
  if (spec.cues?.length) paintCues(ctx, area, spec.cues)
  if (spec.head != null) paintHead(ctx, area, spec.head)
}
export { bestSource, loadWave2, PCM_BELOW, switchSource, useWave2, wave2Of, wave2Source } from './wave2'
