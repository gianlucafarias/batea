import { useEffect, useImperativeHandle, useLayoutEffect, useRef, type PointerEvent, type Ref } from 'react'
import { keyColor } from '../../util'
import { IconMinus, IconPlus } from '../icons'
import { fmtClock, trackName } from './setRows'
import { setToTrack, type SetTimeline } from './setTime'
import { draw as drawWave, palette } from '../wave'
import { rgba } from '../wave/palette'
import type { Wave } from './setWave'

export interface StripHandle {
  zoomBy: (factor: number) => void
  fitMix: (k: number) => void
  fitAll: () => void
}

interface Props {
  ref: Ref<StripHandle>
  tl: SetTimeline
  waves: Map<number, Wave>
  wavesVer: number
  getTime: () => number
  playing: boolean
  onSeek: (t: number) => void
}

const RULER = 16
const ROW = 24
const GAP = 2
export const STRIP_HEIGHT = 88
const MIN_SPAN = 60
const DRAG = 4
const WARN = '#eacb86'

interface View { left: number; span: number }
interface Drag { id: number; x: number; y: number; moved: boolean; t: number }

const TICKS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]

export function SetStrip(props: Props) {
  const data = useRef(props)
  data.current = props
  const surface = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const head = useRef<HTMLDivElement>(null)
  const tip = useRef<HTMLDivElement>(null)
  const scrub = useRef<HTMLDivElement>(null)
  const thumb = useRef<HTMLDivElement>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const view = useRef<View>({ left: 0, span: Math.max(1, props.tl.total) })
  const size = useRef({ w: 0, h: 0 })
  const dirty = useRef(true)
  const hold = useRef(0)
  const drag = useRef<Drag | null>(null)
  const full = useRef(true)

  const total = () => Math.max(1, data.current.tl.total)
  const setView = (left: number, span: number) => {
    const T = total()
    const s = Math.min(T, Math.max(Math.min(MIN_SPAN, T), span))
    const l = Math.min(Math.max(0, left), T - s)
    if (l === view.current.left && s === view.current.span) return
    view.current = { left: l, span: s }
    full.current = s >= T - 0.01
    dirty.current = true
  }
  const timeAt = (clientX: number) => {
    const box = surface.current!.getBoundingClientRect()
    const { left, span } = view.current
    return Math.min(total(), Math.max(0, left + (clientX - box.left) / box.width * span))
  }
  const zoomBy = (factor: number, anchor = 0.5) => {
    const { left, span } = view.current
    const next = Math.min(total(), Math.max(Math.min(MIN_SPAN, total()), span * factor))
    hold.current = performance.now() + 2500
    setView(left + (span - next) * anchor, next)
  }
  const fitMix = (k: number) => {
    const { tl } = data.current
    const m = tl.mixes[k]
    if (!m) return
    const pad = 20 * tl.barSec
    hold.current = performance.now() + 2500
    const left = Math.max(0, m.start - pad)
    setView(left, Math.max(MIN_SPAN, m.end + pad - left))
  }
  useImperativeHandle(props.ref, () => ({
    zoomBy: (f) => zoomBy(f),
    fitMix,
    fitAll: () => { hold.current = performance.now() + 2500; setView(0, total()) },
  }))

  // un set nuevo (otro BPM, ediciones) cambia el largo: si se veía todo, se sigue viendo todo
  useLayoutEffect(() => {
    if (full.current) view.current = { left: 0, span: total() }
    else setView(view.current.left, view.current.span)
    dirty.current = true
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.tl])
  useEffect(() => { dirty.current = true }, [props.waves, props.wavesVer])

  const draw = () => {
    const cv = canvas.current, el = surface.current
    const { w, h } = size.current
    if (!cv || !el || !w || !h) return
    const ctx = cv.getContext('2d')
    if (!ctx) return
    const { tl, waves } = data.current
    const { left, span } = view.current
    const dt = span / w
    const xAt = (t: number) => (t - left) / dt
    ctx.clearRect(0, 0, w, h)

    // regla
    ctx.font = '10px "JetBrains Mono Variable", monospace'
    ctx.textAlign = 'left'
    const step = TICKS.find((s) => s / dt >= 78) ?? 3600
    for (let t = Math.ceil(left / step) * step; t < left + span; t += step) {
      const x = Math.round(xAt(t))
      ctx.fillStyle = '#2e2a26'
      ctx.fillRect(x, 0, 1, RULER)
      ctx.fillStyle = '#8a8278'
      ctx.fillText(fmtClock(t), x + 4, 11)
    }
    ctx.fillStyle = '#2e2a26'
    ctx.fillRect(0, RULER - 1, w, 1)

    // zonas de mezcla (detrás de los bloques)
    for (const m of tl.mixes) {
      const x0 = xAt(m.start), x1 = xAt(m.end)
      if (x1 < 0 || x0 > w) continue
      ctx.fillStyle = 'rgba(236, 230, 220, 0.045)'
      ctx.fillRect(x0, RULER + 1, Math.max(1, x1 - x0), h - RULER - 1)
    }

    // bloques: borde y barra izquierda del color del tono, waveform en dos colores y el nombre en una pastilla
    ctx.font = '10px "JetBrains Mono Variable", monospace'
    for (const app of tl.apps) {
      const x0 = xAt(app.setStart), x1 = xAt(app.setEnd)
      if (x1 < 0 || x0 > w) continue
      const y0 = RULER + 4 + (app.index % 2) * (ROW + GAP)
      const mid = y0 + ROW / 2
      const a = Math.max(0, Math.floor(x0)), b = Math.min(w, Math.ceil(x1))
      const kc = keyColor(app.item.key)
      ctx.fillStyle = '#1b1917'
      ctx.fillRect(a, y0, Math.max(1, b - a), ROW)
      const wave = waves.get(app.trackId)
      if (wave) {
        const from = Math.max(a, Math.floor(x0) + 4)
        if (b - from > 1) {
          ctx.save()
          ctx.translate(from, y0)
          drawWave(ctx, {
            src: wave.src, t0: setToTrack(app, left + from * dt), t1: setToTrack(app, left + b * dt), w: b - from, h: ROW, dpr: ctx.getTransform().a,
            range: [app.trackStart, app.trackEnd],
          })
          ctx.restore()
        }
      } else {
        ctx.fillStyle = rgba(palette().text, 0.18)
        ctx.fillRect(a, mid, Math.max(1, b - a), 1)
      }
      // borde y barra del tono
      ctx.globalAlpha = 0.5
      ctx.strokeStyle = kc
      ctx.lineWidth = 1
      ctx.strokeRect(Math.round(x0) + 0.5, y0 + 0.5, Math.max(1, Math.round(x1) - Math.round(x0)) - 1, ROW - 1)
      ctx.globalAlpha = 1
      ctx.fillStyle = kc
      ctx.fillRect(Math.round(x0), y0, Math.min(3, Math.max(1, x1 - x0)), ROW)
      if (app.stretchWarn) {
        ctx.fillStyle = WARN
        ctx.fillRect(a, y0 + ROW - 2, Math.max(1, b - a), 2)
      }
      if (x1 - x0 > 54) {
        const label = trackName(app.item)
        const tx = Math.max(x0, 0) + 7
        const room = Math.min(x1, w) - tx - 8
        let text = label
        ctx.textAlign = 'left'
        while (text.length > 2 && ctx.measureText(text).width > room) text = text.slice(0, -2)
        if (text !== label) text += '…'
        if (room > 24) {
          ctx.fillStyle = 'rgba(14, 13, 12, 0.82)'
          ctx.beginPath(); ctx.roundRect(tx - 3, y0 + 2, ctx.measureText(text).width + 10, 15, 3); ctx.fill()
          ctx.fillStyle = '#ece6dc'
          ctx.fillText(text, tx + 2, y0 + 13)
        }
      }
    }
  }

  // bucle de cuadros: cabezal, seguir al cabezal con zoom y dibujar si algo cambió
  useEffect(() => {
    let raf = 0
    let headX = NaN
    const frame = () => {
      raf = requestAnimationFrame(frame)
      const { w } = size.current
      if (!w) return
      const t = data.current.getTime()
      let { left, span } = view.current
      if (data.current.playing && !drag.current && !full.current && performance.now() >= hold.current && (t < left || t > left + span)) {
        setView(t - span * 0.18, span)
        ;({ left, span } = view.current)
      }
      if (dirty.current) {
        dirty.current = false
        draw()
        const th = thumb.current, sc = scroll.current
        if (th && sc) {
          sc.style.visibility = full.current ? 'hidden' : 'visible'
          th.style.left = `${left / total() * 100}%`
          th.style.width = `${span / total() * 100}%`
        }
      }
      const el = head.current
      if (el) {
        const f = (t - left) / span
        const hidden = f < 0 || f > 1
        if (el.hidden !== hidden) el.hidden = hidden
        const x = f * w
        if (!hidden && x !== headX) { headX = x; el.style.transform = `translate3d(${x}px, 0, 0)` }
      }
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useLayoutEffect(() => {
    const el = surface.current, cv = canvas.current
    if (!el || !cv) return
    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight
      const dpr = window.devicePixelRatio || 1
      cv.width = Math.round(w * dpr)
      cv.height = Math.round(h * dpr)
      cv.getContext('2d')?.setTransform(dpr, 0, 0, dpr, 0, 0)
      size.current = { w, h }
      dirty.current = true
    }
    const ro = new ResizeObserver(resize)
    ro.observe(el)
    resize()
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      if (drag.current) return
      const k = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? size.current.w : 1
      const box = el.getBoundingClientRect()
      if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
        const d = (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) * k
        hold.current = performance.now() + 2500
        setView(view.current.left + d * view.current.span / size.current.w, view.current.span)
      } else zoomBy(Math.exp(Math.max(-1.5, Math.min(1.5, e.deltaY * k * (e.ctrlKey ? 0.013 : 0.005)))), (e.clientX - box.left) / box.width)
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => { ro.disconnect(); el.removeEventListener('wheel', wheel) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const showTip = (e: PointerEvent<HTMLDivElement>) => {
    const el = tip.current, box = surface.current?.getBoundingClientRect()
    if (!el || !box) return
    const { tl } = data.current
    const t = timeAt(e.clientX)
    const inside = tl.mixes.find((m) => t >= m.start && t < m.end)
    let text: string
    if (inside) {
      text = `${fmtClock(t)}\nMezcla ${inside.index + 1} → ${inside.index + 2}`
    } else {
      const apps = tl.apps.filter((a) => a.setStart <= t && t < a.setEnd)
      const app = apps[0] ?? tl.apps.find((a) => a.setStart > t) ?? tl.apps[tl.apps.length - 1]
      text = app ? `${fmtClock(t)}\n${trackName(app.item)}` : fmtClock(t)
      if (app?.stretchWarn) text += `\nMuy estirado (${Math.round(app.bpmDiff)} BPM de diferencia)`
    }
    if (el.textContent !== text) el.textContent = text
    el.hidden = false
    const x = e.clientX - box.left
    el.style.transform = `translate3d(${Math.max(4, Math.min(box.width - el.offsetWidth - 4, x + 12))}px, ${RULER + 4}px, 0)`
  }

  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || drag.current) return
    drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: false, t: timeAt(e.clientX) }
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d) { showTip(e); return }
    if (d.id !== e.pointerId) return
    if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) > DRAG) d.moved = true
    if (!d.moved) return
    d.t = timeAt(e.clientX)
    if (tip.current) tip.current.hidden = true
    const s = scrub.current, box = surface.current!.getBoundingClientRect()
    if (s) {
      s.hidden = false
      s.textContent = `Ir a ${fmtClock(d.t)}`
      const x = (d.t - view.current.left) / view.current.span * box.width
      s.style.transform = `translate3d(${Math.max(0, Math.min(box.width - s.offsetWidth, x - s.offsetWidth / 2))}px, ${RULER + 4}px, 0)`
      s.style.setProperty('--x', `${x}px`)
    }
  }
  const finish = (e: PointerEvent<HTMLDivElement>, cancelled = false) => {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    drag.current = null
    if (scrub.current) scrub.current.hidden = true
    if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId)
    if (cancelled) return
    if (d.moved) { data.current.onSeek(timeAt(e.clientX)); return }
    data.current.onSeek(timeAt(e.clientX))
  }

  const dragThumb = (e: PointerEvent<HTMLDivElement>) => {
    const sc = scroll.current
    if (!sc) return
    e.preventDefault()
    const box = sc.getBoundingClientRect()
    const grab = e.target === thumb.current ? e.clientX - thumb.current.getBoundingClientRect().left : thumb.current!.offsetWidth / 2
    const place = (cx: number) => {
      hold.current = performance.now() + 2500
      setView((cx - box.left - grab) / box.width * total(), view.current.span)
    }
    place(e.clientX)
    const mv = (ev: globalThis.PointerEvent) => place(ev.clientX)
    const up = () => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up) }
    window.addEventListener('pointermove', mv)
    window.addEventListener('pointerup', up)
  }

  return (
    <section className="set-strip" aria-label="Línea del set">
      <div className="set-strip-surface" ref={surface} style={{ height: STRIP_HEIGHT }} onPointerDown={down} onPointerMove={move}
        onPointerUp={(e) => finish(e)} onPointerCancel={(e) => finish(e, true)} onPointerLeave={() => { if (tip.current) tip.current.hidden = true }}>
        <canvas ref={canvas} aria-hidden />
        <div className="set-playhead" ref={head} aria-hidden />
        <div className="set-tip num" ref={tip} hidden />
        <div className="set-scrub num" ref={scrub} hidden />
      </div>
      <div className="set-strip-scroll" ref={scroll} style={{ visibility: 'hidden' }} onPointerDown={dragThumb}><div ref={thumb} /></div>
      <div className="set-zoom" role="group" aria-label="Zoom de la línea del set">
        <button className="btn ghost sm" onClick={() => { hold.current = performance.now() + 2500; setView(0, total()) }} title="Ver el set entero">Todo</button>
        <button className="btn ghost sm icon" aria-label="Alejar la línea del set" title="Alejar (−)" onClick={() => zoomBy(1.6)}><IconMinus size={14} /></button>
        <button className="btn ghost sm icon" aria-label="Acercar la línea del set" title="Acercar (+)" onClick={() => zoomBy(1 / 1.6)}><IconPlus size={14} /></button>
      </div>
    </section>
  )
}

