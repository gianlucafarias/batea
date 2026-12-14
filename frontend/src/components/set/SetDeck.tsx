import { useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import type { Track } from '../../types'
import { formatKey, useKeyNotation } from '../../lib/keyNotation'
import { cleanTitle, fmtBpm } from '../../util'
import { KeyBadge, Sleeve } from '../bits'
import { IconAlert } from '../icons'
import { Pill } from '../meta'
import { fmtClock } from './setRows'
import { setToTrack, trackToSet, type Appearance, type SetTimeline } from './setTime'
import { draw as drawWave, palette, WaveLayer, type WaveGrid } from '../wave'
import { rgba } from '../wave/palette'
import type { Wave } from './setWave'

export type DeckRole = 'sale' | 'entra' | 'suena' | 'siguiente'
const ROLE_LABEL: Record<DeckRole, string> = { sale: 'Sale', entra: 'Entra', suena: 'Suena', siguiente: 'Siguiente' }

interface Props {
  side: 'left' | 'right'
  role: DeckRole
  app: Appearance
  tl: SetTimeline
  track: Track | undefined
  wave: Wave | undefined
  getTime: () => number
  onSeek: (t: number) => void
}

/** Una cara de la cabina: carátula, datos del tema, overview con cabezal y tiempos. El cabezal y los tiempos se mueven por cuadro sin renderizar React. */
export function SetDeck({ side, role, app, tl, track, wave, getTime, onSeek }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const head = useRef<HTMLDivElement>(null)
  const elapsed = useRef<HTMLSpanElement>(null)
  const left = useRef<HTMLSpanElement>(null)
  const sub = useRef<HTMLSpanElement>(null)
  const dur = wave?.w.duration || app.dur || 1
  const it = app.item
  const bpmFrom = app.bpm * app.multiple
  const [layer] = useState(() => new WaveLayer())
  const bars = wave?.w.downbeats
  const grid = useMemo<WaveGrid | null>(() => (bars && bars.length > 8 ? { bars, mode: 'phrases' } : null), [bars])

  // zonas de mezcla sobre el tema (fracción de su duración): la que entra y la que sale
  const zones: { from: number; to: number; k: string }[] = []
  const inn = tl.mixes[app.index - 1], out = tl.mixes[app.index]
  if (inn) zones.push({ from: app.trackStart, to: Math.min(app.trackEnd, setToTrack(app, inn.end)), k: 'in' })
  if (out) zones.push({ from: Math.max(app.trackStart, setToTrack(app, out.start)), to: app.trackEnd, k: 'out' })

  useLayoutEffect(() => {
    const cv = canvas.current, el = box.current
    if (!cv || !el) return
    const draw = () => {
      const w = el.clientWidth, h = el.clientHeight
      if (!w || !h) return
      const dpr = window.devicePixelRatio || 1
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr) }
      const ctx = cv.getContext('2d')
      if (!ctx) return
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, w, h)
      if (!wave) { ctx.fillStyle = rgba(palette().text, 0.18); ctx.fillRect(0, h / 2, w, 1); return }
      drawWave(ctx, { src: wave.src, t0: 0, t1: dur, w, h, dpr, layer, smooth: true, lit: [app.trackStart, app.trackEnd], grid })
    }
    draw()
    const ro = new ResizeObserver(draw)
    ro.observe(el)
    return () => ro.disconnect()
  }, [wave, app, dur, layer, grid])

  useEffect(() => {
    let raf = 0
    let x = NaN
    const frame = () => {
      raf = requestAnimationFrame(frame)
      const t = getTime()
      const tt = Math.min(app.trackEnd, Math.max(0, setToTrack(app, t)))
      const f = tt / dur
      if (head.current && f !== x) { x = f; head.current.style.left = `${f * 100}%` }
      const a = fmtClock(Math.max(0, t - app.setStart))
      if (elapsed.current && elapsed.current.textContent !== a) elapsed.current.textContent = a
      const rem = `−${fmtClock(Math.max(0, app.setEnd - Math.max(t, app.setStart)))}`
      if (left.current && left.current.textContent !== rem) left.current.textContent = rem
      let s = ''
      if (t < app.setStart) s = `entra en ${fmtClock(app.setStart - t)}`
      else if (t >= app.setEnd) s = 'ya terminó'
      else if (role === 'sale') s = `termina en ${fmtClock(app.setEnd - t)}`
      else if (role === 'entra') s = `entró hace ${fmtClock(t - app.setStart)}`
      if (sub.current && sub.current.textContent !== s) sub.current.textContent = s
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [app, dur, role, getTime])

  const click = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !box.current) return
    const r = box.current.getBoundingClientRect()
    const f = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width))
    const tt = Math.min(app.trackEnd, Math.max(app.trackStart, f * dur))
    onSeek(Math.min(app.setEnd - 0.01, Math.max(app.setStart, trackToSet(app, tt))))
  }

  const notation = useKeyNotation((x) => x.notation)
  const keyName = it.key ? formatKey(it.key, notation === 'camelot' ? 'classic' : 'camelot') : ''
  const deck = side === 'left' ? 'A' : 'B'
  return (
    <section className={`deck deck${deck}${role === 'siguiente' ? ' dim' : ''}`} aria-label={`Deck ${deck}: ${ROLE_LABEL[role]}`}>
      <div className="dtop">
        <div className="dsleeve"><Sleeve id={app.trackId} title={it.title} artist={it.artist} trackKey={it.key} bpm={it.bpm} hasArt={track?.has_art} online={it.online} size="m" px={100} /></div>
        <div className="dmeta">
          <div>
            <div className="dhead">
              <span className={`tag ${deck}`}>Deck {deck}: {ROLE_LABEL[role]}</span>
              <span className="pill num" ref={sub} />
            </div>
            <div className="dtitle ellipsis" title={cleanTitle(it.title)}>{cleanTitle(it.title)}</div>
            <div className="dartist ellipsis">{it.artist || ' '}</div>
          </div>
          <div className="dnums">
            <span className="bpmbig" title="BPM original → BPM del set. El tono no cambia.">{fmtBpm(bpmFrom)}<span className="arr">→</span>{fmtBpm(tl.bpm)}<small>BPM</small></span>
            <KeyBadge k={it.key} est={!!track?.key_est} />
            {keyName && <span className="keyname">{keyName}</span>}
            {app.stretchWarn && <Pill tone="warn" icon={<IconAlert size={12} />} title={`A ${fmtBpm(app.bpmDiff)} BPM del set: suena muy estirado`}>Muy estirado</Pill>}
          </div>
        </div>
      </div>
      <div className="dwave" ref={box} onPointerDown={click} title="Click para saltar dentro de este tema">
        <canvas ref={canvas} aria-hidden />
        {zones.map((z) => (
          <div key={z.k} className="dzone" style={{ left: `${z.from / dur * 100}%`, width: `${Math.max(0, z.to - z.from) / dur * 100}%` }}></div>
        ))}
        <div className="dhead-line" ref={head} aria-hidden />
      </div>
      <div className="dtimes num"><span><span ref={elapsed} /> <span className="muted">transcurrido</span></span><b ref={left} /></div>
    </section>
  )
}
