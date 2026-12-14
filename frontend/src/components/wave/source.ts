import type { Waveform } from '../../types'
import type { Peaks } from '../mixlab/peaks'
import { sampleSpan } from './columns'

/** Columnas ya decimadas, una por píxel de dispositivo, todo en 0..1 sobre la misma escala. */
export interface WaveColumns {
  n: number
  pk: Float32Array          // pico total
  rms: Float32Array         // núcleo (energía) total
  lo: Float32Array          // pico de graves, medios y agudos
  mi: Float32Array
  hi: Float32Array
  loR: Float32Array         // núcleo de cada banda
  miR: Float32Array
  hiR: Float32Array
}

export const newColumns = (n: number): WaveColumns => ({
  n, pk: new Float32Array(n), rms: new Float32Array(n),
  lo: new Float32Array(n), mi: new Float32Array(n), hi: new Float32Array(n),
  loR: new Float32Array(n), miR: new Float32Array(n), hiR: new Float32Array(n),
})

/**
 * De dónde sale la onda. Un origen solo tiene que poder decir cómo se ve el tramo [t0, t1] repartido en `out.n` columnas;
 * el dibujo no sabe de dónde vienen los datos. Para sumar un origen más fino (por ejemplo bandas y RMS reales desde el
 * backend) alcanza con otra implementación de esta interfaz: ningún dibujo cambia.
 */
export interface WaveSource {
  /** Identifica los datos: dos orígenes con el mismo id dibujan lo mismo (clave de las cachés). */
  id: string
  duration: number
  fill(t0: number, t1: number, out: WaveColumns): void
}

const BAND_BOOST = [2.4, 0.9]           // medios y agudos traen menos energía que los graves: se realzan para que se lean
const CORE = 0.8                        // núcleo / pico cuando el origen no trae RMS

let counter = 0
const ids = new WeakMap<object, string>()
const idOf = (o: object, kind: string) => { let v = ids.get(o); if (!v) { v = `${kind}${++counter}`; ids.set(o, v) } return v }

/**
 * Origen de /api/tracks/{id}/waveform: alturas (`h`) y bandas (`low`, `mid`, `high`) de 0 a 255 por columna.
 * Cada banda mide su propia amplitud (como mucho la altura de la columna).
 * Si hay menos columnas que píxeles se interpola (coseno), sin estirar la columna en un bloque.
 */
export function waveformSource(wf: Waveform): WaveSource {
  const n = wf.h.length
  const pk = new Float32Array(n), lo = new Float32Array(n), mi = new Float32Array(n), hi = new Float32Array(n)
  for (let i = 0; i < n; i++) {
    const a = wf.h[i] / 255
    pk[i] = a
    lo[i] = a * (wf.low[i] / 255)                           // cada banda con su propia amplitud (el backend las normaliza por separado)
    mi[i] = a * Math.min(1, (wf.mid[i] / 255) * BAND_BOOST[0])
    hi[i] = a * Math.min(1, (wf.high[i] / 255) * BAND_BOOST[1])
  }
  const dur = wf.duration || 1
  return {
    id: idOf(wf, 'w'), duration: dur,
    fill(t0, t1, out) {
      const bw = dur / n, dt = (t1 - t0) / out.n
      for (let i = 0; i < out.n; i++) {
        const a = (t0 + i * dt) / bw, b = a + dt / bw
        if (!n || b <= 0 || a >= n) continue
        out.pk[i] = sampleSpan(pk, a, b)
        out.lo[i] = sampleSpan(lo, a, b); out.mi[i] = sampleSpan(mi, a, b); out.hi[i] = sampleSpan(hi, a, b)
        out.rms[i] = out.pk[i] * CORE
        out.loR[i] = out.lo[i] * CORE; out.miR[i] = out.mi[i] * CORE; out.hiR[i] = out.hi[i] * CORE
      }
    },
  }
}

/** Una waveform plana (sin datos de bandas), para darle contorno a un tema que solo tiene audio. */
export const flatWaveform = (duration: number): Waveform => ({ duration, h: [255, 255], low: [85, 85], mid: [85, 85], high: [85, 85] })

/** Mayor valor absoluto del tema (para llevar la onda al alto disponible). */
export function peaksMax(peaks: Peaks): number {
  const top = peaks.levels[peaks.levels.length - 1]
  let m = 0
  for (let i = 0; i < top.max.length; i++) m = Math.max(m, top.max[i], -top.min[i])
  return Math.max(0.05, m / 32767)
}

/**
 * Onda a nivel de muestra: el contorno sale de la pirámide de picos (y de las muestras mismas si hay `buffer` y el zoom
 * pasa de una muestra por ~64 píxeles) y el reparto en bandas, de la waveform del backend (interpolado), reescalado al pico real.
 */
export function pcmSource(base: WaveSource, peaks: Peaks, buffer?: AudioBuffer | null): WaveSource {
  const gain = Math.min(20, 0.95 / peaksMax(peaks))
  const sr = peaks.sampleRate
  const chans = buffer ? Array.from({ length: buffer.numberOfChannels }, (_, c) => buffer.getChannelData(c)) : []
  const bands = peaks.bands
  const key = `${base.id}+${idOf(peaks, 'p')}${buffer ? 'b' : ''}${bands ? 'B' : ''}`
  return {
    id: key, duration: base.duration,
    fill(t0, t1, out) {
      base.fill(t0, t1, out)
      const dt = (t1 - t0) / out.n, spp = dt * sr
      let level = 0
      for (let k = 0; k < peaks.levels.length; k++) if (peaks.levels[k].block <= spp) level = k
      const L = peaks.levels[level]
      const raw = buffer && spp < 64
      for (let i = 0; i < out.n; i++) {
        const s0 = Math.floor((t0 + i * dt) * sr), s1 = Math.max(s0 + 1, Math.floor((t0 + (i + 1) * dt) * sr))
        let lo = 0, hi = 0, core = 0
        if (raw && buffer) {
          if (s1 <= 0 || s0 >= buffer.length) { out.pk[i] = out.rms[i] = 0; out.lo[i] = out.mi[i] = out.hi[i] = out.loR[i] = out.miR[i] = out.hiR[i] = 0; continue }
          const a = Math.max(0, s0), b = Math.min(buffer.length, s1)
          let q = 0, c = 0
          for (const ch of chans) for (let j = a; j < b; j++) { const v = ch[j]; if (v < lo) lo = v; if (v > hi) hi = v; q += v * v; c++ }
          core = Math.sqrt(q / Math.max(1, c)) * gain
        } else {
          const i0 = Math.max(0, Math.floor(s0 / L.block)), i1 = Math.min(L.min.length, Math.max(i0 + 1, Math.ceil(s1 / L.block)))
          if (i0 >= L.min.length || s1 <= 0) { out.pk[i] = out.rms[i] = 0; out.lo[i] = out.mi[i] = out.hi[i] = out.loR[i] = out.miR[i] = out.hiR[i] = 0; continue }
          let half = 0
          for (let j = i0; j < i1; j++) { if (L.min[j] < lo) lo = L.min[j]; if (L.max[j] > hi) hi = L.max[j]; half += (L.max[j] - L.min[j]) / 2 }
          lo /= 32767; hi /= 32767
          core = (half / Math.max(1, i1 - i0) / 32767) * CORE * gain
        }
        const env = Math.min(1, Math.max(-lo, hi) * gain)
        const rms = Math.min(env, core)
        if (bands) {                                               // bandas reales del audio: cada golpe es su propio pico
          const a = (t0 + i * dt) * bands.rate, b = a + dt * bands.rate
          const k = 1 / 255
          out.lo[i] = sampleSpan(bands.lo, a, b) * k; out.mi[i] = sampleSpan(bands.mi, a, b) * k; out.hi[i] = sampleSpan(bands.hi, a, b) * k
          const r = env > 1e-4 ? rms / env : 0
          out.pk[i] = env; out.rms[i] = rms
          out.loR[i] = out.lo[i] * r; out.miR[i] = out.mi[i] * r; out.hiR[i] = out.hi[i] * r
          continue
        }
        const ref = out.pk[i]
        const f = ref > 1e-3 ? env / ref : 0                       // reparto de la waveform, llevado al pico real
        const ratio = env > 1e-4 ? rms / env : 0
        out.pk[i] = env; out.rms[i] = rms
        out.lo[i] = Math.min(env, f ? out.lo[i] * f : env * 0.5); out.mi[i] = Math.min(env, f ? out.mi[i] * f : env * 0.5); out.hi[i] = Math.min(env, f ? out.hi[i] * f : env * 0.5)
        out.loR[i] = out.lo[i] * ratio; out.miR[i] = out.mi[i] * ratio; out.hiR[i] = out.hi[i] * ratio
      }
    },
  }
}

// ---- cachés: una fuente por waveform / por pirámide, y las columnas ya decimadas por (tema, tramo, ancho)
const waveSources = new WeakMap<Waveform, WaveSource>()
/** La fuente de una waveform (siempre la misma para el mismo objeto). */
export function sourceOf(wf: Waveform): WaveSource {
  let s = waveSources.get(wf)
  if (!s) { s = waveformSource(wf); waveSources.set(wf, s) }
  return s
}
const pcmSources = new WeakMap<Peaks, WeakMap<WaveSource, WaveSource>>()
/** La fuente `base` con el contorno de la pirámide de picos del navegador (y las muestras, si se pasan). */
export function pcmSourceOf(base: WaveSource, peaks: Peaks, buffer?: AudioBuffer | null): WaveSource {
  if (buffer) return pcmSource(base, peaks, buffer)
  let m = pcmSources.get(peaks)
  if (!m) { m = new WeakMap(); pcmSources.set(peaks, m) }
  let s = m.get(base)
  if (!s) { s = pcmSource(base, peaks); m.set(base, s) }
  return s
}

const cols = new Map<string, WaveColumns>()
/** Columnas del tramo [t0, t1] en `n` columnas; guarda las últimas para no repetir cuentas al redibujar lo mismo. */
export function columnsOf(src: WaveSource, t0: number, t1: number, n: number): WaveColumns {
  const key = `${src.id}|${t0.toFixed(6)}|${t1.toFixed(6)}|${n}`
  const hit = cols.get(key)
  if (hit) { cols.delete(key); cols.set(key, hit); return hit }
  const out = newColumns(n)
  src.fill(t0, t1, out)
  cols.set(key, out)
  if (cols.size > 24) cols.delete(cols.keys().next().value as string)
  return out
}
