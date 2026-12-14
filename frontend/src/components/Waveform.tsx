import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { api, type CueDto } from '../api'
import { audioClock, useApp, usePlayer } from '../store'
import { bestSource, cuesOf, draw, palette, useWave2, WaveLayer, type WaveGrid } from './wave'
import { rgba } from './wave/palette'
import type { Track, Waveform as WF } from '../types'

// Solo se guardan las waveforms que existen: un tema sin analizar no tiene, pero puede tenerla
// unos segundos después, así que "no hay" nunca se recuerda.
const cache = new Map<number, WF>()

/** Igual que useWaveform pero fuera de React (comparte la caché). */
export async function loadWaveform(id: number): Promise<WF | null> {
  const hit = cache.get(id)
  if (hit) return hit
  try {
    const w = await api.waveform(id)
    cache.set(id, w)
    return w
  } catch {
    return null
  }
}

export function useWaveform(id: number | null | undefined): WF | null {
  const [data, setData] = useState<WF | null>(id != null ? cache.get(id) ?? null : null)
  // cuando este tema termina de analizarse, volver a pedirla
  const patch = useApp((s) => s.lastPatch)
  const analyzedNow = patch && patch.id === id && 'unanalyzed' in patch ? patch : null
  useEffect(() => {
    if (id == null) { setData(null); return }
    if (analyzedNow) cache.delete(id)
    const hit = cache.get(id)
    if (hit) { setData(hit); return }
    let alive = true
    setData(null)
    loadWaveform(id).then((w) => { if (alive) setData(w) })
    return () => { alive = false }
  }, [id, analyzedNow])
  return data
}

interface Props {
  data: WF | null
  progress?: number           // 0..1
  onSeek?: (fraction: number) => void
  introBars?: number | null
  outroBars?: number | null
  cues?: CueDto[]             // marcas: hot cues, memory cues y loops
  id?: number | null          // el tema: con él se pide la waveform de alta resolución
}

/** Las cues de un tema (de rekordbox o editadas en Batea); se vuelven a pedir cuando se guardan cambios. */
export function useCues(id: number | null | undefined): CueDto[] {
  const version = useApp((s) => s.cueVersion)
  const [cues, setCues] = useState<CueDto[]>([])
  useEffect(() => {
    if (id == null) { setCues([]); return }
    let alive = true
    api.cues(id).then((c) => { if (alive) setCues(c.cues) }).catch(() => { if (alive) setCues([]) })
    return () => { alive = false }
  }, [id, version])
  return cues
}

/** Waveform de un tema (panel, Tagger, overlays): un envoltorio del dibujo compartido de components/wave. */
export function Waveform({ data, progress = 0, onSeek, introBars, outroBars, cues, id }: Props) {
  const ref = useRef<HTMLCanvasElement>(null)
  const layer = useRef<WaveLayer | null>(null)
  const w2 = useWave2(id)
  const src = useMemo(() => bestSource(data, w2), [data, w2])
  const bars = data?.downbeats
  const grid = useMemo<WaveGrid | null>(() => (bars && bars.length > 8 ? { bars, mode: 'phrases' } : null), [bars])
  const marks = useMemo(() => (cues?.length ? cuesOf(cues) : undefined), [cues])
  const paint = () => {
    const cv = ref.current
    if (!cv) return
    const dpr = window.devicePixelRatio || 1
    const w = cv.clientWidth, h = cv.clientHeight
    if (!w || !h) return
    // reasignar el tamaño borra y reserva el canvas de nuevo: solo cuando cambió de verdad
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr) }
    const ctx = cv.getContext('2d')!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    if (!src) {
      ctx.fillStyle = rgba(palette().text, 0.14)
      for (let x = 0; x < w; x += 3) ctx.fillRect(x, h / 2 - 0.5, 2, 1)
      return
    }
    const dur = data?.duration ?? w2?.duration ?? 0
    const regions: { from: number; to: number; tone: 'soft' }[] = []
    if (data && bars && bars.length > 8 && dur) {
      if (introBars && introBars > 0 && bars[introBars]) regions.push({ from: 0, to: bars[introBars], tone: 'soft' })
      if (outroBars && outroBars > 0 && bars[bars.length - outroBars]) regions.push({ from: bars[bars.length - outroBars], to: dur, tone: 'soft' })
    }
    if (!layer.current) layer.current = new WaveLayer()
    draw(ctx, {
      src, t0: 0, t1: dur, w, h, dpr, layer: layer.current, played: progress > 0 ? progress * dur : null, head: progress > 0 ? progress * dur : null,
      mix: regions, grid, cues: marks,
    })
  }
  const latest = useRef(paint)
  useLayoutEffect(() => { latest.current = paint })
  useEffect(paint)                                         // en cada cuadro del cabezal solo se repinta lo de arriba
  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const ro = new ResizeObserver(() => latest.current())
    ro.observe(cv)
    return () => ro.disconnect()
  }, [])

  return (
    <canvas
      ref={ref}
      onClick={(e) => {
        if (!onSeek) return
        const r = e.currentTarget.getBoundingClientRect()
        onSeek((e.clientX - r.left) / r.width)
      }}
    />
  )
}

/**
 * Waveform de un tema con cabezal de reproducción. El cabezal sale del reloj real del audio, cuadro a cuadro,
 * y la posición se mide contra la duración de la propia waveform (la exacta), no contra la que estima el reproductor.
 * Un click salta ahí mismo: si el tema no es el que suena, lo arranca desde ese punto.
 */
export function LiveWaveform({ track, data, introBars, outroBars }: {
  track: Track | null
  data: WF | null
  introBars?: number | null
  outroBars?: number | null
}) {
  const current = usePlayer((s) => s.track)
  const playing = usePlayer((s) => s.playing)
  const stored = usePlayer((s) => s.time)
  const reported = usePlayer((s) => s.duration)
  const isCur = !!track && current?.id === track.id
  const cues = useCues(track?.id)
  const total = data?.duration || reported || track?.duration || 0
  const [t, setT] = useState(0)

  useEffect(() => {
    if (!isCur) return
    setT(audioClock())
    if (!playing) return
    let raf = 0
    const tick = () => { setT(audioClock()); raf = requestAnimationFrame(tick) }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [isCur, playing, stored])

  const progress = isCur && total ? Math.min(1, Math.max(0, t / total)) : 0
  return (
    <Waveform id={track?.id} data={data} progress={progress} introBars={introBars} outroBars={outroBars} cues={cues}
      onSeek={(f) => {
        if (!track || !total) return
        const player = usePlayer.getState()
        if (isCur) player.seek(f * total)
        else if (track.online) player.playFrom(track, f * total)
      }} />
  )
}
