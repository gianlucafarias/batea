import { useEffect, useState } from 'react'
import { parseWave2, wave2Amp, type Wave2 } from '../../lib/wave2'
import { sampleSpan } from './columns'
import { pcmSourceOf, sourceOf, type WaveColumns, type WaveSource } from './source'
import type { Waveform } from '../../types'
import type { Peaks } from '../mixlab/peaks'

let counter = 0
const sources = new WeakMap<Wave2, WaveSource>()

/** Cada nivel de wave2 en floats 0..1 por banda: graves, medios, agudos (pico) y su RMS. Se arma una vez por nivel. */
interface LevelArrays { pk: Float32Array[]; rms: Float32Array[] }

/**
 * Origen de wave2 (backend/batea/wave2.py): picos y RMS por banda a 150 / 37,5 / 9,4 / 2,3 Hz. Para cada tramo usa el nivel
 * más grueso que todavía tiene una columna por píxel, y si hay menos columnas que píxeles las interpola (coseno).
 * Cada banda se lleva a su propia escala (percentil 99,5 del tema): la forma de cada una importa más que su nivel absoluto.
 * Los tiempos ya vienen en la línea de tiempo de Batea: acá no se corre nada.
 */
export function wave2Source(w: Wave2): WaveSource {
  const hit = sources.get(w)
  if (hit) return hit
  const lv: (LevelArrays | undefined)[] = []
  let tops: number[] | null = null
  const arrays = (i: number): LevelArrays => {
    const cached = lv[i]
    if (cached) return cached
    const { count, data } = w.levels[i]
    const amp = new Float32Array(256)
    for (let q = 0; q < 256; q++) amp[q] = wave2Amp(q, w.floorDb)
    const pk = [0, 1, 2].map(() => new Float32Array(count)), rms = [0, 1, 2].map(() => new Float32Array(count))
    for (let c = 0; c < count; c++) for (let b = 0; b < 3; b++) { pk[b][c] = amp[data[c * 6 + b]]; rms[b][c] = amp[data[c * 6 + 3 + b]] }
    if (!tops) {
      tops = pk.map((a) => {
        const s = Array.from(a.filter((_, k) => k % 5 === 0)).sort((x, y) => x - y)
        return Math.max(1e-4, s[Math.floor(s.length * 0.995)] ?? 1e-4)
      })
    }
    for (let b = 0; b < 3; b++) for (let c = 0; c < count; c++) { pk[b][c] = Math.min(1, pk[b][c] / tops[b]); rms[b][c] = Math.min(1, rms[b][c] / tops[b]) }
    return (lv[i] = { pk, rms })
  }
  arrays(0)                                                      // fija las escalas con el nivel más fino
  const src: WaveSource = {
    id: `v${++counter}`, duration: w.duration,
    fill(t0, t1, out: WaveColumns) {
      const dt = (t1 - t0) / out.n, pps = 1 / dt
      let li = 0
      for (let i = w.levels.length - 1; i >= 0; i--) if (w.levels[i].hz >= pps) { li = i; break }
      const hz = w.levels[li].hz, { pk, rms } = arrays(li)
      for (let i = 0; i < out.n; i++) {
        const a = (t0 + i * dt) * hz, b = a + dt * hz
        if (b <= 0 || a >= w.levels[li].count) continue
        const l = sampleSpan(pk[0], a, b), m = sampleSpan(pk[1], a, b), h = sampleSpan(pk[2], a, b)
        out.lo[i] = l; out.mi[i] = m; out.hi[i] = h
        out.pk[i] = Math.max(l, m, h)
        out.loR[i] = sampleSpan(rms[0], a, b); out.miR[i] = sampleSpan(rms[1], a, b); out.hiR[i] = sampleSpan(rms[2], a, b)
        out.rms[i] = Math.max(out.loR[i], out.miR[i], out.hiR[i])
      }
    },
  }
  sources.set(w, src)
  return src
}

/** Usa `fine` cuando cada píxel dura menos de `below` segundos (más fino que lo que da `coarse`), y `coarse` el resto del tiempo. */
export function switchSource(coarse: WaveSource, fine: WaveSource, below: number): WaveSource {
  return {
    id: `${coarse.id}|${fine.id}`, duration: coarse.duration,
    fill(t0, t1, out) { (((t1 - t0) / out.n) < below ? fine : coarse).fill(t0, t1, out) },
  }
}

// ---- carga por tema, con el ETag (el backend revalida siempre: si se re-analiza, cambia)
interface Entry { etag: string | null; wave: Wave2 | null }
const entries = new Map<number, Entry>()
const pending = new Map<number, Promise<Wave2 | null>>()
const listeners = new Set<() => void>()

/** La wave2 de un tema (null si todavía no hay: el tema es anterior al wave2 o no se pudo calcular). */
export function loadWave2(id: number): Promise<Wave2 | null> {
  const p = pending.get(id)
  if (p) return p
  const prev = entries.get(id)
  const run = (async () => {
    try {
      const res = await fetch(`/api/tracks/${id}/wave2`, prev?.etag ? { headers: { 'If-None-Match': prev.etag } } : undefined)
      if (res.status === 304 && prev) return prev.wave
      if (!res.ok) { entries.set(id, { etag: null, wave: null }); return null }
      const wave = parseWave2(await res.arrayBuffer())
      entries.set(id, { etag: res.headers.get('ETag'), wave })
      return wave
    } catch { return prev?.wave ?? null } finally { pending.delete(id); listeners.forEach((f) => f()) }
  })()
  pending.set(id, run)
  return run
}

/** La wave2 ya cargada (sin pedirla). */
export const wave2Of = (id: number): Wave2 | null => entries.get(id)?.wave ?? null

export function useWave2(id: number | null | undefined): Wave2 | null {
  const [, bump] = useState(0)
  useEffect(() => {
    if (id == null) return
    let alive = true
    const on = () => { if (alive) bump((v) => v + 1) }
    listeners.add(on)
    if (!entries.has(id)) void loadWave2(id)
    return () => { alive = false; listeners.delete(on) }
  }, [id])
  return id != null ? wave2Of(id) : null
}

/** Por debajo de este tiempo por píxel (≈ 225 px por segundo) wave2 ya no alcanza (150 Hz) y entra el audio decodificado. */
export const PCM_BELOW = 1 / 225

/**
 * La mejor onda disponible de un tema: wave2 si hay; si no, la waveform vieja. Con el audio decodificado (`peaks`), el
 * contorno sale de ahí: siempre si no hay wave2, y solo en zooms más profundos que los 150 Hz si la hay.
 */
export function bestSource(wf: Waveform | null, w2: Wave2 | null, peaks?: Peaks | null, buffer?: AudioBuffer | null, flat?: Waveform): WaveSource | null {
  const base = w2 ? wave2Source(w2) : wf ? sourceOf(wf) : null
  if (!peaks) return base
  const under = base ?? (flat ? sourceOf(flat) : null)
  if (!under) return null
  const deep = pcmSourceOf(under, peaks, buffer)
  return w2 ? switchSource(under, deep, PCM_BELOW) : deep
}
