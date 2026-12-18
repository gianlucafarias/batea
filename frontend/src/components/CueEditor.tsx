import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type CueDto, type CuesInfo } from '../api'
import { spring, usePresence } from '../lib/motion'
import { useApp, usePlayer } from '../store'
import type { TrackDetail, Waveform } from '../types'
import { cleanTitle } from '../util'
import { Seg } from '../lib/Seg'
import { cueColor as colorOf, cueLabel, PADS, rgba as css } from '../lib/cues'
import { usePreciseAudio } from './cueeditor/engine'
import { paintRuler } from './cueeditor/paint'
import { bestSource, cuesOf, draw as drawWave, flatWaveform, useWave2, WaveLayer, type WaveGrid, type WaveSource } from './wave'
import { IconAlert, IconMore, IconPause, IconPlay, IconX } from './icons'
import { Glyph, IconKeyboard, IconMagnet, IconUndo, IconZoomIn, IconZoomOut } from './cueeditor/glyphs'
import { Pill, Stat } from './meta'
import { atajo } from '../plataforma'

const MIN_WIN = 0.12, MAX_WIN = 150
const clampWin = (w: number) => Math.min(MAX_WIN, Math.max(MIN_WIN, w))
const LOOPS = [1, 2, 4, 8, 16, 32] as const

function fmtMs(ms: number): string {
  const t = Math.max(0, ms) / 1000
  const m = Math.floor(t / 60)
  const s = t - m * 60
  return `${m}:${s.toFixed(3).padStart(6, '0')}`
}

/** Tiempos (s) de cada beat a partir de los compases de la grilla (o del BPM si no hay grilla). */
function beatsOf(downbeats: number[], bpm: number | null, dur: number): number[] {
  const out: number[] = []
  if (downbeats.length >= 2) {
    const first = (downbeats[1] - downbeats[0]) / 4
    for (let t = downbeats[0] - first; t >= 0; t -= first) out.unshift(t)
    for (let i = 0; i < downbeats.length; i++) {
      const step = ((downbeats[i + 1] ?? downbeats[i] + (downbeats[i] - downbeats[i - 1])) - downbeats[i]) / 4
      for (let k = 0; k < 4; k++) out.push(downbeats[i] + k * step)
    }
    return out
  }
  if (bpm) for (let t = 0; t < dur; t += 60 / bpm) out.push(t)
  return out
}

interface Grid { inizio: number; bpm: number; battito: number }

/** Beats y compases de una grilla fija (tempo constante). */
function gridBeats(g: Grid, dur: number): { beats: number[]; bars: number[] } {
  const beat = 60 / g.bpm
  const beats: number[] = [], bars: number[] = []
  const k0 = -Math.floor(g.inizio / beat)                      // primer beat con tiempo >= 0
  for (let k = k0; ; k++) {
    const t = g.inizio + k * beat
    if (t > dur) break
    if (t < 0) continue
    beats.push(t)
    if ((((k + g.battito - 1) % 4) + 4) % 4 === 0) bars.push(t)
  }
  return { beats, bars }
}

function nearest(sorted: number[], t: number): number {
  if (!sorted.length) return t
  let lo = 0, hi = sorted.length - 1
  while (lo < hi) { const mid = (lo + hi) >> 1; if (sorted[mid] < t) lo = mid + 1; else hi = mid }
  const a = sorted[Math.max(0, lo - 1)], b = sorted[lo]
  return Math.abs(a - t) <= Math.abs(b - t) ? a : b
}

/** Tiempo editable (m:ss.mmm o segundos): se aplica al salir del campo o con Enter. */
function TimeInput({ ms, onCommit }: { ms: number; onCommit: (ms: number) => void }) {
  const [text, setText] = useState(fmtMs(ms))
  useEffect(() => { setText(fmtMs(ms)) }, [ms])
  const commit = () => {
    const m = /^(?:(\d+):)?(\d+(?:[.,]\d+)?)$/.exec(text.trim())
    if (!m) { setText(fmtMs(ms)); return }
    const v = ((m[1] ? Number(m[1]) * 60 : 0) + Number(m[2].replace(',', '.'))) * 1000
    onCommit(Math.max(0, Math.round(v)))
  }
  return <input className="input ce-timein num" value={text} aria-label="Posición de la cue" onChange={(e) => setText(e.target.value)} onBlur={commit}
    onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
}

/** BPM editable: se escribe libremente y se aplica al salir del campo o con Enter. */
function BpmInput({ value, onCommit }: { value: number; onCommit: (v: number) => void }) {
  const [text, setText] = useState(value.toFixed(2))
  useEffect(() => { setText(value.toFixed(2)) }, [value])
  const commit = () => { const v = Number(text.replace(',', '.')); if (Number.isFinite(v) && v >= 40 && v <= 300) onCommit(Math.round(v * 100) / 100); else setText(value.toFixed(2)) }
  return <input className="input bpmin num" inputMode="decimal" value={text} aria-label="BPM de la grilla" title="Escribir un BPM"
    onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === 'Enter') { e.currentTarget.blur() } }} />
}

export function CueEditor() {
  const id = useApp((s) => s.cueEditorId)
  const [shown, closing] = usePresence(id, spring.slow.exit)
  if (shown == null) return null
  return <Editor key={shown} id={shown} closing={closing} />
}

function Editor({ id, closing }: { id: number; closing: boolean }) {
  const close = useApp((s) => s.setCueEditor)
  const toast = useApp((s) => s.toast)
  const [track, setTrack] = useState<TrackDetail | null>(null)
  const [wave, setWave] = useState<Waveform | null>(null)
  const [downbeats, setDownbeats] = useState<number[]>([])
  const [info, setInfo] = useState<CuesInfo | null>(null)
  const [cues, setCues] = useState<CueDto[]>([])
  const [saved, setSaved] = useState('[]')
  const [error, setError] = useState<string | null>(null)
  const [sel, setSel] = useState<number | null>(null)
  const [win, setWin] = useState<number>(6)
  const [loopBeats, setLoopBeats] = useState<number>(4)
  const [loopMode, setLoopMode] = useState(false)
  const [quantize, setQuantize] = useState(true)
  const [time, setTime] = useState(0)
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState<'cues' | 'grid'>('cues')
  const [padMenu, setPadMenu] = useState(false)
  const [keysOpen, setKeysOpen] = useState(false)
  const padMenuRef = useRef<HTMLDivElement>(null)
  const keysRef = useRef<HTMLDivElement>(null)
  const [gridDraft, setGridDraft] = useState<Grid | null>(null)      // grilla corregida (null = la original del tema)
  const [gridSaved, setGridSaved] = useState<string>('null')
  const [baseGrid, setBaseGrid] = useState<Grid | null>(null)        // la grilla original, de donde se parte al corregir
  const [loopSlot, setLoopSlot] = useState<number | null>(null)      // loop que se está repitiendo
  const appliedLoop = useRef('')
  const detail = useRef<HTMLCanvasElement>(null)
  const overview = useRef<HTMLCanvasElement>(null)

  const eng = usePreciseAudio(id)
  const { buffer, peaks, playing } = eng
  const dur = buffer?.duration ?? wave?.duration ?? track?.duration ?? 0
  const grid = useMemo(() => (gridDraft ? gridBeats(gridDraft, dur) : null), [gridDraft, dur])
  const beats = useMemo(() => grid?.beats ?? beatsOf(downbeats, track?.bpm ?? null, dur), [grid, downbeats, track?.bpm, dur])
  const bars = grid?.bars ?? downbeats
  const online = !!track?.online && !eng.error
  const gridDirty = JSON.stringify(gridDraft) !== gridSaved
  const dirty = JSON.stringify(cues) !== saved || gridDirty

  // ---- carga
  const load = useCallback(async () => {
    try {
      const [t, w, g] = await Promise.all([api.track(id), api.waveform(id, 4000).catch(() => null), api.grid(id)])
      let c = await api.cues(id)
      if (c.source === 'none' && c.from_rekordbox && !c.has_rekordbox) {
        // todavía no se leyeron las cues de rekordbox: se leen ahora (de una copia de su base)
        try { await api.refreshCues(); c = await api.cues(id) } catch { /* sin rekordbox: se edita igual */ }
      }
      setTrack(t); setWave(w); setDownbeats(g.downbeats); setInfo(c)
      const list = c.cues.filter((q) => q.slot == null || q.slot < PADS.length)
      setCues(list); setSaved(JSON.stringify(list))
      // grilla original: la del primer tramo de rekordbox (o la que Batea calculó); si ya hay una corregida, esa
      const first = c.grid[0]
      const orig: Grid | null = first ? { inizio: Number(first.inizio), bpm: Number(first.bpm), battito: Number(first.battito) }
        : g.downbeats.length && (g.bpm ?? t.bpm) ? { inizio: g.downbeats[0], bpm: (g.bpm ?? t.bpm) as number, battito: 1 } : null
      setBaseGrid(orig)
      const mine = c.user_grid ? { inizio: c.user_grid.inizio, bpm: c.user_grid.bpm, battito: c.user_grid.battito } : null
      setGridDraft(mine); setGridSaved(JSON.stringify(mine))
    } catch (e) { setError((e as Error).message) }
  }, [id])
  useEffect(() => { void load() }, [load])

  // ---- reproducción
  useEffect(() => { usePlayer.getState().stop() }, [])
  useEffect(() => {
    let raf = 0
    const tick = () => { setTime(eng.position()); raf = requestAnimationFrame(tick) }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [eng])

  const releaseLoop = useCallback(() => { appliedLoop.current = ''; setLoopSlot(null); eng.setLoop(null) }, [eng])
  const seek = useCallback((t: number, keepLoop = false) => {
    if (!keepLoop) releaseLoop()
    const to = Math.min(Math.max(0, t), dur || t)
    eng.seek(to)
    setTime(to)
  }, [dur, eng, releaseLoop])
  const toggle = useCallback(() => {
    if (!online || !buffer) return
    if (playing) eng.pause(); else eng.play()
  }, [online, buffer, playing, eng])

  // el loop activo sigue a sus cambios (si se lo arrastra o se corrige la grilla, sigue sonando el tramo nuevo)
  const activeLoop = loopSlot != null ? cues.find((q) => q.kind === 'loop' && q.slot === loopSlot) : undefined
  const loopKey = activeLoop ? `${activeLoop.start_ms}-${activeLoop.end_ms}` : ''
  useEffect(() => {
    if (loopKey === appliedLoop.current) return
    appliedLoop.current = loopKey
    eng.setLoop(activeLoop && activeLoop.end_ms != null ? { start: activeLoop.start_ms / 1000, end: activeLoop.end_ms / 1000 } : null)
  }, [activeLoop, loopKey, eng])
  const engage = useCallback((q: CueDto) => {                       // empezar a repetir un loop
    if (q.end_ms == null || q.slot == null) return
    const lp = { start: q.start_ms / 1000, end: q.end_ms / 1000 }
    appliedLoop.current = `${q.start_ms}-${q.end_ms}`
    setLoopSlot(q.slot)
    eng.seek(lp.start); eng.setLoop(lp)
    if (online) eng.play(lp)
    setTime(lp.start)
  }, [eng, online])

  const snap = useCallback((t: number, free = false) => (quantize && !free ? nearest(beats, t) : t), [quantize, beats])
  const beatLen = useMemo(() => {
    const i = beats.findIndex((b) => b >= time)
    return i > 0 && i < beats.length ? beats[i] - beats[i - 1] : track?.bpm ? 60 / track.bpm : 0.5
  }, [beats, time, track?.bpm])

  // ---- cambios
  const sorted = (list: CueDto[]) => [...list].sort((a, b) => a.start_ms - b.start_ms)
  const addMemory = useCallback(() => {
    const ms = Math.round(snap(eng.position()) * 1000)
    if (cues.some((q) => q.kind === 'memory' && Math.abs(q.start_ms - ms) < 2)) return
    const cue: CueDto = { kind: 'memory', slot: null, start_ms: ms, end_ms: null, name: null, rgb: null }
    const next = sorted([...cues, cue])
    setCues(next); setSel(next.indexOf(cue))
  }, [snap, eng, cues])
  const pad = useCallback((slot: number) => {
    const at = cues.findIndex((q) => q.slot === slot)
    if (at >= 0) {                                                                   // pad ocupado: saltar ahí
      setSel(at)
      if (cues[at].kind === 'loop') {
        if (loopSlot === slot) releaseLoop(); else engage(cues[at])                  // segundo toque: soltar el loop
      } else seek(cues[at].start_ms / 1000)
      return
    }
    const start = Math.round(snap(eng.position()) * 1000)
    const cue: CueDto = loopMode
      ? { kind: 'loop', slot, start_ms: start, end_ms: Math.round(start + loopBeats * beatLen * 1000), name: null, rgb: null }
      : { kind: 'hot', slot, start_ms: start, end_ms: null, name: null, rgb: null }
    const next = sorted([...cues, cue])
    setCues(next); setSel(next.indexOf(cue))                                         // queda elegida, lista para afinar
    if (cue.kind === 'loop') engage(cue)                                             // un loop nuevo empieza a repetir
  }, [cues, seek, snap, eng, loopMode, loopBeats, beatLen, loopSlot, engage, releaseLoop])
  const remove = useCallback((i: number) => {
    setCues((l) => { if (l[i] && l[i].slot === loopSlot) releaseLoop(); return l.filter((_, k) => k !== i) })
    setSel(null)
  }, [loopSlot, releaseLoop])
  const patch = (i: number, p: Partial<CueDto>) => setCues((l) => l.map((q, k) => (k === i ? { ...q, ...p } : q)))
  /** Corre la cue elegida (y su final, si es un loop) a la posición dada. */
  const moveCue = useCallback((i: number, ms: number) => setCues((l) => l.map((q, k) => {
    if (k !== i) return q
    const to = Math.max(0, Math.round(ms))
    return { ...q, start_ms: to, end_ms: q.end_ms != null ? to + (q.end_ms - q.start_ms) : null }
  })), [])
  const selCue = sel != null ? cues[sel] ?? null : null

  const save = useCallback(async () => {
    setBusy(true)
    try {
      if (JSON.stringify(cues) !== saved) {
        await api.saveCues(id, cues)
        setSaved(JSON.stringify(cues))
        setInfo((i) => i && { ...i, source: 'batea' })
      }
      if (gridDirty) {
        if (gridDraft) await api.saveGrid(id, gridDraft); else await api.resetGrid(id)
        setGridSaved(JSON.stringify(gridDraft))
      }
      useApp.getState().bumpCues()
      toast(gridDirty ? 'Guardado. Cues y grilla se llevan a rekordbox al exportar con “Llevar cues y grilla”.' : 'Cues guardadas. Se llevan a rekordbox al exportar con “Llevar cues y grilla”.')
    } catch (e) { toast((e as Error).message, 'error') } finally { setBusy(false) }
  }, [cues, saved, gridDirty, gridDraft, id, toast])

  // ---- grilla
  const gridNow = gridDraft ?? baseGrid
  const editGrid = (p: Partial<Grid>) => { if (gridNow) setGridDraft({ ...gridNow, ...p }) }
  const shiftGrid = (ms: number) => { if (gridNow) setGridDraft({ ...gridNow, inizio: Math.round((gridNow.inizio + ms / 1000) * 1000) / 1000 }) }
  const setOne = () => { if (gridNow) setGridDraft({ ...gridNow, inizio: Math.round(eng.position() * 1000) / 1000, battito: 1 }) }   // el beat 1 queda en el cabezal
  const requestClose = useCallback(() => {
    if (dirty && !window.confirm('Hay cambios sin guardar. ¿Cerrar igual?')) return
    close(null)
  }, [dirty, close])

  // ---- teclado
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement | null)?.closest('input, textarea, select')
      if (e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation()
        if (padMenu || keysOpen) { setPadMenu(false); setKeysOpen(false) } else requestClose()
        return
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); if (dirty) void save(); return }
      if (typing || e.metaKey || e.ctrlKey) return
      if (e.code === 'Space') { e.preventDefault(); toggle() }
      else if (mode === 'grid' && (/^[1-8]$/.test(e.key) || ['m', '[', ']', 'delete', 'backspace'].includes(e.key.toLowerCase()))) return   // las cues no se ven en Grilla
      else if (/^[1-8]$/.test(e.key)) { e.preventDefault(); pad(Number(e.key) - 1) }
      else if (e.key.toLowerCase() === 'm') { e.preventDefault(); addMemory() }
      else if (e.key === 'Delete' || e.key === 'Backspace') { if (sel != null) { e.preventDefault(); remove(sel) } }
      else if (e.key === '+' || e.key === '=') { e.preventDefault(); setWin((w) => clampWin(w / 1.5)) }
      else if (e.key === '-' || e.key === '_') { e.preventDefault(); setWin((w) => clampWin(w * 1.5)) }
      else if ((e.key === '[' || e.key === ']') && selCue && sel != null) {              // ajuste fino de la cue elegida
        e.preventDefault()
        moveCue(sel, selCue.start_ms + (e.key === '[' ? -1 : 1) * (e.shiftKey ? 10 : 1))
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault()
        const dir = e.key === 'ArrowLeft' ? -1 : 1
        seek(eng.position() + dir * (e.altKey ? (e.shiftKey ? 0.001 : 0.01) : e.shiftKey ? beatLen * 4 : beatLen))
      } else return
      e.stopPropagation()
    }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [addMemory, beatLen, dirty, eng, keysOpen, mode, moveCue, pad, padMenu, remove, requestClose, save, seek, sel, selCue, toggle])

  // los menús se cierran al tocar fuera
  useEffect(() => {
    if (!padMenu && !keysOpen) return
    const away = (e: PointerEvent) => {
      const t = e.target as Node
      if (!padMenuRef.current?.contains(t)) setPadMenu(false)
      if (!keysRef.current?.contains(t)) setKeysOpen(false)
    }
    document.addEventListener('pointerdown', away, true)
    return () => document.removeEventListener('pointerdown', away, true)
  }, [padMenu, keysOpen])

  // ---- dibujo: la onda sale de una capa guardada; por cuadro solo se repintan el cabezal, las cues y lo que falta sonar
  const [detailLayer] = useState(() => new WaveLayer())
  const [overviewLayer] = useState(() => new WaveLayer())
  const w2 = useWave2(id)
  const flat = useMemo(() => (dur ? flatWaveform(dur) : undefined), [dur])
  const src = useMemo<WaveSource | null>(() => bestSource(wave, w2, peaks, buffer, flat), [wave, w2, peaks, buffer, flat])
  const marks = useMemo(() => cuesOf(cues, { sel, loopSlot }), [cues, sel, loopSlot])
  const detailGrid = useMemo<WaveGrid | null>(() => (bars.length > 1 ? { bars, beats, mode: 'full', strong: mode === 'grid' } : null), [bars, beats, mode])
  const overviewGrid = useMemo<WaveGrid | null>(() => (bars.length > 1 ? { bars, mode: 'phrases' } : null), [bars])
  const paint = useCallback((cv: HTMLCanvasElement | null, t0: number, t1: number, big: boolean) => {
    if (!cv) return
    const dpr = window.devicePixelRatio || 1
    const w = cv.clientWidth, h = cv.clientHeight
    if (!w || !h) return
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr) }
    const ctx = cv.getContext('2d')!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    if (!src) return
    drawWave(ctx, {
      src, t0, t1, w, h, dpr, layer: big ? detailLayer : overviewLayer, scroll: big, smooth: !big, played: time, head: time,
      grid: big ? detailGrid : overviewGrid, cues: marks,
      extras: big ? (c) => paintRuler(c, w, h, t0, t1 - t0) : undefined,
    })
    if (!big) {                                                  // en la vista general: qué tramo muestra el detalle
      const wa = ((time - win / 2 - t0) / (t1 - t0)) * w, wb = ((time + win / 2 - t0) / (t1 - t0)) * w
      ctx.strokeStyle = 'rgba(255,255,255,0.7)'; ctx.lineWidth = 1
      ctx.strokeRect(Math.round(wa) + 0.5, 0.5, Math.max(3, Math.round(wb - wa)), h - 1)
    }
  }, [src, detailLayer, overviewLayer, detailGrid, overviewGrid, marks, time, win])

  useEffect(() => {
    paint(detail.current, time - win / 2, time + win / 2, true)
    paint(overview.current, 0, dur || 1, false)
  }, [paint, time, win, dur])

  // ---- zoom con la rueda (alrededor del cabezal)
  useEffect(() => {
    const cv = detail.current
    if (!cv) return
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const d = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX
      setWin((w) => clampWin(w * Math.pow(1.0022, d)))
    }
    cv.addEventListener('wheel', wheel, { passive: false })
    return () => cv.removeEventListener('wheel', wheel)
  })

  // ---- ratón: en el detalle, arrastrar una marca la mueve; arrastrar el fondo recorre el tema
  const onDetailDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const cv = e.currentTarget
    const r = cv.getBoundingClientRect()
    const px = e.clientX - r.left
    const t0 = time - win / 2
    const xOf = (ms: number) => ((ms / 1000 - t0) / win) * r.width
    const hit = e.shiftKey || mode === 'grid' ? -1 : cues.findIndex((q) => Math.abs(xOf(q.start_ms) - px) <= 6)
    let lastX = e.clientX
    cv.setPointerCapture(e.pointerId)
    if (e.shiftKey && gridNow) {                                   // Mayús + arrastrar: corre la grilla
      const base = gridNow
      const move = (ev: PointerEvent) => setGridDraft({ ...base, inizio: Math.round((base.inizio + ((ev.clientX - e.clientX) / r.width) * win) * 1000) / 1000 })
      const up = () => { cv.removeEventListener('pointermove', move); cv.removeEventListener('pointerup', up) }
      cv.addEventListener('pointermove', move); cv.addEventListener('pointerup', up)
    } else if (hit >= 0) {
      setSel(hit)
      const move = (ev: PointerEvent) => {
        const t = t0 + ((ev.clientX - r.left) / r.width) * win
        moveCue(hit, snap(t, ev.altKey) * 1000)
      }
      const up = () => { cv.removeEventListener('pointermove', move); cv.removeEventListener('pointerup', up); setCues((l) => sorted(l)) }
      cv.addEventListener('pointermove', move); cv.addEventListener('pointerup', up)
    } else {
      const move = (ev: PointerEvent) => { seek(eng.position() - ((ev.clientX - lastX) / r.width) * win); lastX = ev.clientX }
      const up = () => { cv.removeEventListener('pointermove', move); cv.removeEventListener('pointerup', up) }
      cv.addEventListener('pointermove', move); cv.addEventListener('pointerup', up)
    }
  }
  const onOverviewClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    seek(((e.clientX - r.left) / r.width) * dur)
  }

  if (error) return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && close(null)}>
      <div className="modal" role="dialog"><h2>Cues</h2><p className="muted">{error}</p><button className="btn" onClick={() => close(null)}>Cerrar</button></div>
    </div>
  )

  const bySlot = new Map(cues.map((q, i) => [q.slot, i] as const).filter(([s]) => s != null))
  const memories = cues.map((q, i) => ({ q, i })).filter((m) => m.q.kind === 'memory')
  const bpmShown = gridNow ? gridNow.bpm.toFixed(2) : track?.bpm ? track.bpm.toFixed(2) : null
  const isGrid = mode === 'grid'
  const bpmStep = (v: number) => Math.min(300, Math.max(40, Math.round(v * 100) / 100))
  const moveBtns = (label: string, steps: [number, 1 | 2 | 3][], go: (ms: number) => void) => (
    <div className="mvg">
      {steps.map(([ms, bars]) => {
        const text = `Mueve ${label} ${Math.abs(ms)} ms ${ms < 0 ? 'atrás' : 'adelante'}`
        return <button key={ms} className="btn sm icon" title={text} aria-label={text} onClick={() => go(ms)}><Glyph dir={ms < 0 ? -1 : 1} bars={bars} /></button>
      })}
    </div>
  )
  const cueSteps: [number, 1 | 2 | 3][] = [[-10, 3], [-1, 1], [1, 1], [10, 3]]
  const gridSteps: [number, 1 | 2 | 3][] = [[-10, 3], [-1, 2], [1, 2], [10, 3]]
  const gridSource = info && info.grid.length > 0 ? 'rekordbox' : 'análisis'
  return (
    <div className={`modal-bg${closing ? ' closing' : ''}`} onMouseDown={(e) => e.target === e.currentTarget && requestClose()}>
      <div className="modal cue-editor" role="dialog" aria-modal="true" aria-labelledby="cue-title">
        <div className="ce-head">
          <div className="ttl">{track ? <><b className="ellipsis" id="cue-title">{cleanTitle(track.title)}</b>{track.artist ? <span className="ellipsis">{track.artist}</span> : null}</> : <b id="cue-title">Cargando…</b>}</div>
          {bpmShown && (
            <div className="ce-bpmbox">
              {isGrid && gridNow
                ? <span className="stat"><span className="stat-v"><BpmInput value={gridNow.bpm} onCommit={(bpm) => editGrid({ bpm })} /><span className="stat-u">BPM</span></span></span>
                : <Stat n={bpmShown} unit="BPM" />}
            </div>
          )}
          <div style={{ flex: 1 }} />
          {dirty && <Pill tone="warn">Sin guardar</Pill>}
          <Seg label="Modo">
            <button className={mode === 'cues' ? 'on' : ''} onClick={() => setMode('cues')}>Cues</button>
            <button className={mode === 'grid' ? 'on' : ''} onClick={() => setMode('grid')}>Grilla</button>
          </Seg>
          <button className="btn ghost sm icon" aria-label="Cerrar" title="Cerrar (Esc)" onClick={requestClose}><IconX size={16} /></button>
        </div>

        <canvas ref={overview} className="ce-overview" onClick={onOverviewClick} aria-label="Todo el tema" />
        <canvas ref={detail} className="ce-detail" onPointerDown={onDetailDown} aria-label="Detalle: arrastrar para recorrer, la rueda hace zoom, o arrastrar una marca para moverla" />

        <div className="ce-transport">
          <button className="playbtn" disabled={!online || !buffer} onClick={toggle} aria-label={playing ? 'Pausar' : 'Reproducir'}>
            {playing ? <IconPause size={22} /> : <IconPlay size={22} />}
          </button>
          {!isGrid && <button className="memb" onClick={addMemory} title="Marca una memory cue en el cabezal (tecla M)">Memory</button>}
          <span className="num ce-time">{fmtMs(time * 1000)}</span>
          <div className="ce-zoom" role="group" aria-label="Zoom">
            <button className="btn sm icon" title="Alejar (tecla −)" aria-label="Alejar" onClick={() => setWin((w) => clampWin(w * 1.5))}><IconZoomOut /></button>
            <button className="btn sm icon" title="Acercar (tecla +)" aria-label="Acercar" onClick={() => setWin((w) => clampWin(w / 1.5))}><IconZoomIn /></button>
          </div>
          {!isGrid && <button className={`btn sm${quantize ? ' on' : ''}`} aria-pressed={quantize} onClick={() => setQuantize((v) => !v)}
            title="Las cues nuevas y las que se mueven caen en el beat más cercano. Con Alt al arrastrar, quedan libres."><IconMagnet /> Pegar al beat</button>}
          {loopSlot != null && <button className="ce-chip on" onClick={releaseLoop} title="Soltar el loop">↻ Loop {PADS[loopSlot]} activo: soltar</button>}
          {eng.loading && <Pill>Preparando el audio…</Pill>}
          {buffer && !peaks && <Pill>Afinando la onda…</Pill>}
          {(eng.error || (track && !track.online)) && <Pill tone="warn" icon={<IconAlert size={12} />}>{eng.error ?? 'El archivo no está disponible'}: no se puede escuchar</Pill>}
        </div>

        {!isGrid ? (
          <>
            <div className="sec">
              <div className="ce-sh">Hot cues
                <div className="relw" ref={padMenuRef}>
                  <button className={`btn ghost sm icon opts${padMenu ? ' on' : ''}`} aria-label="Opciones de los pads" title="Opciones de los pads" aria-expanded={padMenu} onClick={() => setPadMenu((v) => !v)}><IconMore size={16} /></button>
                  {padMenu && (
                    <div className="popover omenu">
                      <label className="ce-check"><input type="checkbox" checked={loopMode} onChange={(e) => setLoopMode(e.target.checked)} /> Pads vacíos crean un loop de</label>
                      <div className="ce-zoom">{LOOPS.map((n) => <button key={n} className={`ce-chip${loopBeats === n ? ' on' : ''}`} onClick={() => setLoopBeats(n)}>{n}</button>)}<span>beats</span></div>
                    </div>
                  )}
                </div>
              </div>
              <div className="ce-pads" role="group" aria-label="Pads">
                {PADS.split('').map((name, slot) => {
                  const i = bySlot.get(slot)
                  const q = i != null ? cues[i] : null
                  const c = q ? colorOf(q) : null
                  return (
                    <button key={slot} className={`ce-pad${q ? ' set' : ''}${i === sel ? ' sel' : ''}${loopSlot === slot ? ' looping' : ''}`} style={c ? { ['--pad' as string]: css(c) } : undefined}
                      title={q ? (q.kind === 'loop' ? 'Repetir este loop (otro toque lo suelta)' : 'Ir a esta cue (se puede mover arrastrando, o borrar con Supr)') : `Marcar la cue ${name} en el cabezal (tecla ${slot + 1})`}
                      onClick={() => pad(slot)} onContextMenu={(e) => { e.preventDefault(); if (i != null) remove(i) }}>
                      <b>{name}</b>
                      {q ? <span className="num">{fmtMs(q.start_ms)}</span> : null}
                      <span className={`pn${q ? '' : ' faint'}`}>{q ? q.name : 'Marcar'}</span>
                      {q?.kind === 'loop' && <i className="ce-loop">↻ {Math.max(1, Math.round(((q.end_ms ?? 0) - q.start_ms) / 1000 / beatLen))}</i>}
                    </button>
                  )
                })}
              </div>
            </div>

            {memories.length > 0 && (
              <div className="mchips">
                {memories.map(({ q, i }) => (
                  <div key={`${q.start_ms}-${i}`} className={`mchip${i === sel ? ' sel' : ''}`}>
                    <button className="mchip-go" title="Ir a esta memory cue" onClick={() => { setSel(i); seek(q.start_ms / 1000) }}>
                      <span className="ce-badge" style={{ background: css(colorOf(q)) }}>M</span>
                      <span className="num">{fmtMs(q.start_ms)}</span>
                    </button>
                    <button className="btn ghost sm icon" aria-label="Borrar la cue" title="Borrar" onClick={() => remove(i)}><IconX size={13} /></button>
                  </div>
                ))}
              </div>
            )}

            {selCue && sel != null && (
              <div className="sec">
                <div className="ce-sh">Cue elegida</div>
                <div className="ce-fine" role="group" aria-label="Cue elegida">
                  <span className="ce-badge" style={{ background: css(colorOf(selCue)) }}>{cueLabel(selCue)}</span>
                  <TimeInput ms={selCue.start_ms} onCommit={(ms) => moveCue(sel, ms)} />
                  <input className="input ce-name" placeholder="Nombre" aria-label="Nombre de la cue" value={selCue.name ?? ''} onChange={(e) => patch(sel, { name: e.target.value || null })} />
                  {moveBtns('la cue', cueSteps, (ms) => moveCue(sel, selCue.start_ms + ms))}
                  <button className="btn sm" onClick={() => moveCue(sel, Math.round(nearest(beats, selCue.start_ms / 1000) * 1000))} title="Lleva la cue al beat más cercano">Ajustar al beat</button>
                  <button className="btn sm" onClick={() => moveCue(sel, Math.round(eng.position() * 1000))} title="Mueve la cue a la posición del cabezal">Mover al cabezal</button>
                  <button className="btn sm" onClick={() => seek(selCue.start_ms / 1000)} title="Lleva el cabezal a la cue">Ir a la cue</button>
                  {selCue.kind === 'loop' && selCue.slot != null && (
                    <button className={`btn sm${loopSlot === selCue.slot ? ' on' : ''}`} onClick={() => pad(selCue.slot as number)} title="Repetir este loop">↻ {loopSlot === selCue.slot ? 'Repitiendo' : 'Repetir'} hasta {fmtMs(selCue.end_ms ?? 0)}</button>
                  )}
                  <button className="btn sm danger" onClick={() => remove(sel)} title="Borra la cue"><IconX size={13} /> Borrar</button>
                </div>
              </div>
            )}
          </>
        ) : (
          <>
            {gridNow ? (
              <div className="gcols">
                <div className="sec"><div className="ce-sh">Tempo</div>
                  <div className="ce-zoom">
                    <button className="btn sm icon" title="Baja el BPM 0,01" aria-label="Bajar el BPM" onClick={() => editGrid({ bpm: bpmStep(gridNow.bpm - 0.01) })}>−</button>
                    <button className="btn sm icon" title="Sube el BPM 0,01" aria-label="Subir el BPM" onClick={() => editGrid({ bpm: bpmStep(gridNow.bpm + 0.01) })}>+</button>
                    <button className="btn sm" title="Mitad de BPM" onClick={() => editGrid({ bpm: bpmStep(gridNow.bpm / 2) })}>÷2</button>
                    <button className="btn sm" title="Doble de BPM" onClick={() => editGrid({ bpm: bpmStep(gridNow.bpm * 2) })}>×2</button>
                  </div>
                </div>
                <div className="sec"><div className="ce-sh">Mover grilla</div>{moveBtns('la grilla', gridSteps, shiftGrid)}</div>
                <div className="sec"><div className="ce-sh">Beat 1</div>
                  <div className="ce-zoom">
                    <button className="btn sm" onClick={setOne} title="El beat 1 queda en la posición del cabezal">Marcar beat 1</button>
                    <Pill title={`La grilla marca el beat ${gridNow.battito} aquí`}>Beat 1 en <b className="num">{gridNow.inizio.toFixed(3).replace('.', ',')}</b> s</Pill>
                  </div>
                </div>
              </div>
            ) : <div><Pill tone="warn" icon={<IconAlert size={12} />}>Este tema todavía no tiene grilla. Primero hay que analizarlo.</Pill></div>}
            {(gridDraft || (info && info.grid.length > 1)) && (
              <div className="ce-tools">
                {gridDraft && <Pill tone="warn">Grilla editada</Pill>}
                {gridDraft && <button className="btn sm" onClick={() => setGridDraft(null)} title={`Vuelve a la grilla de ${gridSource}`}><IconUndo /> Deshacer</button>}
                {!gridDraft && info && info.grid.length > 1 && <>
                  <Pill title="La grilla viene de rekordbox con varios tramos">{info.grid.length} tramos de rekordbox</Pill>
                  <Pill title="Al editarla, la grilla con cambios de tempo se reemplaza por una fija">Al editarla pasa a ser una grilla fija</Pill>
                </>}
              </div>
            )}
          </>
        )}

        <div className="ce-foot">
          <div className="kwrap" ref={keysRef}>
            <button className={`btn icon${keysOpen ? ' on' : ''}`} aria-label="Atajos de teclado" title="Atajos de teclado" aria-expanded={keysOpen} onClick={() => setKeysOpen((v) => !v)}><IconKeyboard /></button>
            {keysOpen && (
              <div className="popover ce-keypop">
                <span><kbd>Espacio</kbd>Play</span><span><kbd>1</kbd>–<kbd>8</kbd>Pads</span>
                <span><kbd>M</kbd>Memory cue</span><span><kbd>←</kbd><kbd>→</kbd>Un beat</span>
                <span><kbd>Mayús</kbd>+<kbd>←</kbd><kbd>→</kbd>Cuatro beats</span><span><kbd>Alt</kbd>+<kbd>←</kbd><kbd>→</kbd>10 ms</span>
                <span><kbd>Alt</kbd><kbd>Mayús</kbd>+<kbd>←</kbd><kbd>→</kbd>1 ms</span><span><kbd>+</kbd><kbd>−</kbd>Zoom</span>
                <span><kbd>[</kbd><kbd>]</kbd>Ajuste fino (Mayús: 10 ms)</span><span><kbd>Supr</kbd>Borrar la cue</span>
                <span><kbd>{atajo('guardar')}</kbd>Guardar</span><span><kbd>Esc</kbd>Cerrar</span>
              </div>
            )}
          </div>
          <div style={{ flex: 1 }} />
          <button className="btn ghost" onClick={requestClose}>Cerrar</button>
          <button className="btn primary" disabled={!dirty || busy} onClick={() => void save()}>{busy ? 'Guardando…' : 'Guardar cues'}</button>
        </div>
      </div>
    </div>
  )
}
