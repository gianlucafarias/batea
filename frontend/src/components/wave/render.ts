import { smoothEnvelope } from './columns'
import type { RGB } from '../../lib/cues'
import { BANDS, rgba } from './palette'
import { columnsOf, type WaveSource } from './source'

export type Half = 'up' | 'down' | undefined

export interface WavePaint {
  src: WaveSource
  /** Segundos del tema en el borde izquierdo y derecho del área. */
  t0: number
  t1: number
  w: number
  h: number
  dpr: number
  /** Sin esto la onda es espejada; 'up' crece desde abajo y 'down' desde arriba (carriles del laboratorio). */
  half?: Half
  /** Solo se dibuja dentro de este tramo del tema (por defecto, todo el tema). */
  range?: [number, number]
  /** Suavizar el borde (vistas generales y alturas chicas). En el detalle va en false: cada golpe es un pico aparte. */
  smooth?: boolean
  /** Px de arriba que quedan libres (la regla de compases). */
  top?: number
}

/** Alto máximo de las vistas chicas (panel, franja del set): se suavizan solas. */
export const SMALL_MAX = 64
export const isSmall = (h: number) => h <= SMALL_MAX

const BAND_GAIN = { lo: 1, mi: 0.9, hi: 0.8 }

/**
 * Onda de 3 bandas como en rekordbox: tres siluetas opacas espejadas, de atrás hacia adelante graves (azul, la más alta),
 * medios (ámbar) y agudos (casi blancos); cada una con su propia amplitud. Sin transparencias entre bandas, contorno ni
 * desenfoque. Dibuja en el origen de `ctx` ya escalado por `dpr`.
 */
export function paintWave(ctx: CanvasRenderingContext2D, p: WavePaint): void {
  const { src, t0, t1, w, h, dpr, half } = p
  const N = Math.max(1, Math.ceil(w * dpr))
  const step = w / N, dtc = (t1 - t0) / N
  const [r0, r1] = p.range ?? [0, src.duration]
  const iA = Math.max(0, Math.ceil((r0 - t0) / dtc)), iB = Math.min(N - 1, Math.floor((r1 - t0) / dtc))
  if (iB < iA) return
  const cols = columnsOf(src, t0, t1, N)
  const smooth = p.smooth ?? isSmall(h)
  const top = p.top ?? 0

  const mid = half === 'up' ? h : half === 'down' ? top : top + (h - top) / 2
  const amp = half ? h - top - 3 : (h - top) / 2 - 2
  const dir = half === 'down' ? 1 : -1
  const trace = (a: Float32Array, g: number) => {
    const s = smooth ? smoothEnvelope(a, dtc) : a
    ctx.beginPath()
    for (let i = iA; i <= iB; i++) {
      const y = mid + dir * Math.max(0.5, Math.min(1, s[i] * g) * amp), x = i * step
      if (i === iA) ctx.moveTo(x, y); else ctx.lineTo(x, y)
    }
    for (let i = iB; i >= iA; i--) ctx.lineTo(i * step, half ? mid : mid - dir * Math.max(0.5, Math.min(1, s[i] * g) * amp))
    ctx.closePath()
  }
  const order: [RGB, Float32Array, number][] = [[BANDS.lo, cols.lo, BAND_GAIN.lo], [BANDS.mi, cols.mi, BAND_GAIN.mi], [BANDS.hi, cols.hi, BAND_GAIN.hi]]
  for (const [c, a, g] of order) { ctx.fillStyle = rgba(c, 1); trace(a, g); ctx.fill() }
}
