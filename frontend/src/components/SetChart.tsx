import { Pill, Stat, Stats } from './meta'
import { Sleeve } from './bits'
import { IconArrowRight, IconBan, IconChart, IconGauge, IconHourglass, IconList, IconMusic, IconTrendDown } from './icons'
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { formatKey, useKeyNotation } from '../lib/keyNotation'
import { fmtEnergy, readSet, type Harmony, type Issue, type PassInfo } from '../lib/setAnalysis'
import { useApp, usePlayer } from '../store'
import type { Suggestion, Track } from '../types'
import { cleanTitle, fmtBpm, keyColor, plural } from '../util'
import { IconAlert, IconAudio, IconMix, IconPlay, IconPlus, IconSwap } from './icons'

/** Más que esto ya no es un set: es una biblioteca, y el gráfico no dice nada. */
export const CHART_MAX = 150
/** Con muchos avisos: los importantes se ven siempre (hasta ISSUES_MAX), los leves completan hasta ISSUES_MIN y el resto queda tras «Ver N más». */
const ISSUES_MIN = 5
const ISSUES_MAX = 12

const PAD_L = 36
const PAD_R = 14
const E_TOP = 44, E_H = 230, E_BOTTOM = 10
const B_H = 84
const K_H = 30
const X_H = 22
const GAP = 14

const HARMONY_COLOR: Record<Harmony, string> = {
  ok: 'var(--ok)', risky: 'var(--warn)', clash: 'var(--danger)', unknown: 'var(--faint)',
}
const HARMONY_LABEL: Record<Harmony, string> = { ok: 'compatible', risky: 'arriesgada', clash: 'choque', unknown: 'sin tono' }

function fmtMin(m: number | null): string {
  if (m == null) return '–'
  const r = Math.round(m)
  return r >= 60 ? `${Math.floor(r / 60)} h ${String(r % 60).padStart(2, '0')}` : `${r} min`
}

interface Props {
  tracks: Track[]
  /** cómo está ordenada la lista si no es el orden de la caja */
  orderNote: string | null
  /** sesión del historial: todas sus pasadas ya se tocaron al menos una vez */
  session?: boolean
  /** se puede reordenar arrastrando en el gráfico (caja propia o playlist, en el orden de la caja) */
  onReorder?: (ids: number[]) => void
  /** caja propia: agregar un tema en una posición o cambiar uno por otro */
  onInsert?: (index: number, trackId: number) => Promise<void>
  onReplace?: (index: number, trackId: number) => Promise<void>
  /** caja que no se puede editar (playlist importada, sesión): ofrecer una copia propia */
  onDuplicate?: () => void
  /** sesión: cuántas de las reproducciones fueron temas que volviste a poner */
  repeats?: number
  /** cabezal del set (vista Crear set): posición en casillas, índice del tema + avance 0–1. Se lee por cuadro, sin renderizar. */
  playPos?: () => number | null
  /** click en el gráfico (vista Crear set): índice del tema y avance 0–1 dentro de su casilla; reemplaza a «ver el tema» */
  onSeek?: (index: number, frac: number) => void
}

type SuggestState = { issueId: string; mode: 'bridge' | 'replace'; at: number; items: Suggestion[] | null; error?: string }

function moveItem<T>(list: T[], from: number, to: number): T[] {
  const out = list.slice()
  const [x] = out.splice(from, 1)
  out.splice(to, 0, x)
  return out
}

export function SetChart({ tracks: all, orderNote, session, onReorder, onInsert, onReplace, onDuplicate, repeats, playPos, onSeek }: Props) {
  const { select, selectedId, openMix, analyzeTracks, analysisQueue } = useApp()
  const play = usePlayer((s) => s.play)
  const notation = useKeyNotation((s) => s.notation)
  const base = useMemo(() => all.slice(0, CHART_MAX), [all])
  const ids = useMemo(() => base.map((t) => t.id), [base])
  // arrastrar un tema en el gráfico: mientras se arrastra, todo se recalcula con el orden nuevo
  const [drag, setDrag] = useState<{ from: number; to: number; moved: boolean; x0: number } | null>(null)
  const tracks = useMemo(() => (drag?.moved ? moveItem(base, drag.from, drag.to) : base), [base, drag])
  const svgRef = useRef<SVGSVGElement>(null)
  const headRef = useRef<SVGLineElement>(null)
  const geom = useRef({ step: 0 })
  const posRef = useRef(playPos)
  posRef.current = playPos
  useEffect(() => {
    if (!playPos) return
    let raf = 0, last = NaN
    const frame = () => {
      raf = requestAnimationFrame(frame)
      const el = headRef.current, p = posRef.current?.()
      if (!el || p == null) return
      const x = PAD_L + geom.current.step * p
      if (x === last) return
      last = x
      el.setAttribute('x1', String(x)); el.setAttribute('x2', String(x))
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [!!playPos]) // eslint-disable-line react-hooks/exhaustive-deps
  const [info, setInfo] = useState<PassInfo[]>([])

  useEffect(() => {
    let alive = true
    setInfo([])
    if (ids.length > 1) api.setTransitions(ids).then((r) => alive && setInfo(r.transitions)).catch(() => { /* sin datos de pasadas: el gráfico igual sirve */ })
    return () => { alive = false }
  }, [ids])

  const fk = (k: string | null) => formatKey(k, notation) || 'sin tono'
  const reading = useMemo(() => readSet(tracks, info, fk), [tracks, info, notation]) // eslint-disable-line react-hooks/exhaustive-deps

  const wrap = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(800)
  useLayoutEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, Math.floor(e.contentRect.width))))
    ro.observe(el)
    return () => ro.disconnect()
  }, [tracks.length >= 2]) // eslint-disable-line react-hooks/exhaustive-deps

  const [hover, setHover] = useState<number | null>(null)
  const [focus, setFocus] = useState<Issue | null>(null)
  const [allIssues, setAllIssues] = useState(false)
  const [sugg, setSugg] = useState<SuggestState | null>(null)
  useEffect(() => { setAllIssues(false); setSugg(null) }, [ids])
  const marked = useMemo(() => new Set(focus?.at ?? []), [focus])

  const n = tracks.length
  if (n < 2) return <div className="empty"><h3>Hacen falta al menos dos temas</h3></div>

  const plotW = width - PAD_L - PAD_R
  const step = plotW / n
  geom.current.step = step
  const x = (i: number) => PAD_L + step * (i + 0.5)
  // El eje de energía se acerca al rango del set (como el de BPM): un set de techno fuerte vive entre 8 y 10
  // y con la escala entera de 1 a 10 se vería una línea plana arriba de todo.
  const E = reading.energy
  const known = E.map((e, i) => [e, i] as const).filter((e): e is readonly [number, number] => e[0] != null)
  const eLo = known.length ? Math.min(...known.map(([e]) => e)) : 1
  const eHi = known.length ? Math.max(...known.map(([e]) => e)) : 10
  let yMin = Math.max(1, Math.floor(eLo - 0.3))
  const yMax = Math.min(10, Math.ceil(eHi + 0.2))
  if (yMax - yMin < 2) yMin = Math.max(1, yMax - 2)
  const eY = (e: number) => E_TOP + ((yMax - e) / (yMax - yMin)) * (E_H - E_TOP - E_BOTTOM)
  const eTicks = yMax - yMin <= 4 ? Array.from({ length: yMax - yMin + 1 }, (_, k) => yMin + k)
    : [yMin, Math.round(yMin + (yMax - yMin) / 3), Math.round(yMin + (2 * (yMax - yMin)) / 3), yMax]
  const bTop = E_H + GAP
  const kTop = bTop + B_H + GAP
  const xTop = kTop + K_H + 4
  const H = xTop + X_H

  // energía: línea continua donde hay datos, punteada donde falta un tema en el medio
  const solid: string[] = []
  const dashed: string[] = []
  let seg = ''
  let last: number | null = null
  E.forEach((e, i) => {
    if (e == null) { if (seg) solid.push(seg); seg = ''; return }
    const p = `${x(i).toFixed(1)},${eY(e).toFixed(1)}`
    if (last != null && last !== i - 1) dashed.push(`M${x(last).toFixed(1)},${eY(E[last]!).toFixed(1)}L${p}`)
    seg += seg ? `L${p}` : `M${p}`
    last = i
  })
  if (seg) solid.push(seg)
  // muchos temas: los puntos se vuelven ruido, así que se dibuja la tendencia (promedio de 5 temas)
  const dense = step < 9
  let trend = ''
  if (dense) {
    tracks.forEach((_, i) => {
      const w = E.slice(Math.max(0, i - 2), i + 3).filter((e): e is number => e != null)
      if (!w.length) return
      const p = `${x(i).toFixed(1)},${eY(w.reduce((a, b) => a + b, 0) / w.length).toFixed(1)}`
      trend += trend ? `L${p}` : `M${p}`
    })
  }

  // BPM: escalones, un tramo por tema
  const bpms = tracks.map((t) => t.bpm).filter((b): b is number => !!b)
  const bMin = bpms.length ? Math.floor(Math.min(...bpms)) - 1 : 120
  const bMax = bpms.length ? Math.ceil(Math.max(...bpms)) + 1 : 130
  const bY = (b: number) => bTop + 8 + (1 - (b - bMin) / Math.max(bMax - bMin, 1)) * (B_H - 16)
  let bpmPath = ''
  tracks.forEach((t, i) => {
    if (!t.bpm) return
    const x0 = PAD_L + step * i, x1 = x0 + step, y = bY(t.bpm).toFixed(1)
    const prev = tracks[i - 1]
    bpmPath += prev?.bpm ? `L${x0.toFixed(1)},${y}L${x1.toFixed(1)},${y}` : `M${x0.toFixed(1)},${y}L${x1.toFixed(1)},${y}`
  })

  const r = step < 9 ? 2.5 : 4
  const tickEvery = Math.max(1, Math.ceil(30 / step))
  const showKeyText = step >= 30
  const peak = reading.peak

  const playedPasses = reading.passes.filter((p) => (p.info?.played ?? 0) > (session ? 1 : 0)).length
  const harmonic = reading.passes.filter((p) => p.harmony === 'ok').length
  const withKey = reading.passes.filter((p) => p.harmony !== 'unknown').length
  const energies = known.map(([e]) => e)
  const avgE = energies.length ? energies.reduce((s, e) => s + e, 0) / energies.length : null

  const seriousCount = reading.issues.filter((i) => i.severity === 'serious').length
  const shownCount = reading.issues.length <= ISSUES_MIN + 2 ? reading.issues.length : Math.max(ISSUES_MIN, Math.min(seriousCount, ISSUES_MAX))
  const shownIssues = allIssues ? reading.issues : reading.issues.slice(0, shownCount)
  const hiddenIssues = allIssues ? 0 : reading.issues.length - shownCount
  const leveCount = reading.issues.length - seriousCount

  const ht = hover != null ? tracks[hover] : null
  const hp = hover != null ? reading.passes[hover] : null
  const tipLeft = hover != null ? Math.min(Math.max(x(hover) + 14, 8), width - 250) : 0
  const flip = hover != null && x(hover) + 260 > width

  const openSuggest = (iss: Issue, mode: 'bridge' | 'replace') => {
    if (sugg?.issueId === iss.id && sugg.mode === mode) { setSugg(null); return }
    const [a, b] = iss.at
    const prev = tracks[a].id
    const next = mode === 'bridge' ? tracks[b].id : tracks[b + 1]?.id ?? null
    const st: SuggestState = { issueId: iss.id, mode, at: mode === 'bridge' ? b : b, items: null }
    setSugg(st)
    api.setSuggest(prev, next, all.map((t) => t.id))
      .then((r) => setSugg((cur) => (cur?.issueId === st.issueId && cur.mode === mode ? { ...cur, items: r.items } : cur)))
      .catch((e) => setSugg((cur) => (cur?.issueId === st.issueId ? { ...cur, items: [], error: (e as Error).message } : cur)))
  }

  const inQueue = new Set(analysisQueue.ids)
  if (analysisQueue.now_kind === 'music' && analysisQueue.now !== null) inQueue.add(analysisQueue.now)
  const missingOnline = reading.missing.map((i) => tracks[i]).filter((t) => t.online)
  const analyzable = missingOnline.filter((t) => t.source === 'local' && t.unanalyzed === 'pending' && !inQueue.has(t.id)).map((t) => t.id)
  const qualityIds = [...analyzable, ...missingOnline.filter((t) => t.source !== 'local').map((t) => t.id)]

  return (
    <div className="setchart">
      <Stats className="tiles sc-facts">
        <Stat label="Duración" n={fmtMin(reading.totalMin)} />
        {peak != null && <Stat label="Pico en el tema" n={peak + 1} />}
        {avgE != null && <Stat label="Energía media" n={avgE.toFixed(1).replace('.', ',')} />}
        {withKey > 0 && <Stat label="Tonos compatibles" n={`${harmonic} de ${withKey}`} unit="mezclas" />}
        {info.length > 0 && playedPasses > 0 && <Stat label={session ? 'Repetidas de otras noches' : 'Ya las tocaste'} n={playedPasses} />}
      </Stats>

      {(orderNote || all.length > CHART_MAX || !!repeats) && (
        <p className="setchart-note muted">
          {repeats ? `${plural(all.length, 'reproducción', 'reproducciones')}, ${repeats} repetidas. ` : ''}
          {all.length > CHART_MAX ? `Primeros ${CHART_MAX} de ${all.length} temas. ` : ''}
          {orderNote ? `Sigue el orden de la lista: ${orderNote}.` : ''}
        </p>
      )}

      <div className="setchart-plot" ref={wrap} onMouseLeave={() => setHover(null)}>
        <svg ref={svgRef} width={width} height={H} role="img" aria-label="Energía, BPM y tono de cada tema en el orden de la lista"
          className={drag?.moved ? 'dragging' : undefined}
          onPointerMove={(e) => {
            if (!drag || !onReorder) return
            const left = svgRef.current!.getBoundingClientRect().left
            const to = Math.max(0, Math.min(n - 1, Math.floor((e.clientX - left - PAD_L) / step)))
            const moved = drag.moved || Math.abs(e.clientX - drag.x0) > 5
            if (moved !== drag.moved || to !== drag.to) setDrag({ ...drag, to, moved })
          }}
          onPointerUp={(e) => {
            if (!drag) return
            if (drag.moved && drag.to !== drag.from && onReorder) onReorder(moveItem(base, drag.from, drag.to).map((t) => t.id))
            else if (!drag.moved) {
              if (onSeek) {
                const left = svgRef.current!.getBoundingClientRect().left
                onSeek(drag.from, Math.min(0.999, Math.max(0, (e.clientX - left - PAD_L) / step - drag.from)))
              } else select(base[drag.from].id)
            }
            setDrag(null)
          }}
          onPointerCancel={() => setDrag(null)}>
          {/* fases */}
          {reading.phases.map((p, k) => {
            const x0 = PAD_L + step * p.from, x1 = PAD_L + step * (p.to + 1)
            return (
              <g key={p.name}>
                {k % 2 === 1 && <rect x={x0} y={0} width={x1 - x0} height={E_H} className="sc-phase" />}
                {x1 - x0 > 46 && <text x={x0 + 6} y={34} className="sc-phase-label">{p.name}</text>}
              </g>
            )
          })}
          {/* grilla de energía */}
          {eTicks.map((e) => (
            <g key={e}>
              <line x1={PAD_L} x2={width - PAD_R} y1={eY(e)} y2={eY(e)} className="sc-grid" />
              <text x={PAD_L - 8} y={eY(e) + 4} className="sc-axis" textAnchor="end">{e}</text>
            </g>
          ))}
          <text x={4} y={12} className="sc-axis">Energía</text>

          {/* temas marcados por el aviso elegido */}
          {[...marked].map((i) => <rect key={i} x={PAD_L + step * i} y={0} width={step} height={kTop + K_H} className="sc-mark" />)}
          {hover != null && <line x1={x(hover)} x2={x(hover)} y1={0} y2={kTop + K_H} className="sc-cross" />}

          {dashed.map((d, k) => <path key={k} d={d} className="sc-line dashed" />)}
          {solid.map((d, k) => <path key={k} d={d} className={`sc-line${dense ? ' raw' : ''}`} />)}
          {dense && <path d={trend} className="sc-line" />}
          {/* puntos solo en el tema elegido y en los marcados por un aviso */}
          {!dense && tracks.map((t, i) => E[i] != null && (marked.has(i) || t.id === selectedId) && (
            <circle key={`${t.id}:${i}`} cx={x(i)} cy={eY(E[i]!)} r={r + (i === hover || t.id === selectedId ? 2 : 0)}
              className={`sc-dot${marked.has(i) ? ' marked' : ''}${t.id === selectedId ? ' sel' : ''}`} />
          ))}
          {peak != null && E[peak] != null && (
            <g>
              <circle cx={x(peak)} cy={eY(E[peak]!)} r={r + 5} className="sc-peak" />
            </g>
          )}

          {/* BPM */}
          <line x1={PAD_L} x2={width - PAD_R} y1={bTop + B_H} y2={bTop + B_H} className="sc-grid" />
          <text x={4} y={bTop + 4} className="sc-axis">BPM</text>
          <text x={PAD_L - 8} y={bY(bMax - 1) + 4} className="sc-axis" textAnchor="end">{bMax - 1}</text>
          <text x={PAD_L - 8} y={bY(bMin + 1) + 4} className="sc-axis" textAnchor="end">{bMin + 1}</text>
          <path d={bpmPath} className="sc-bpm" />

          {/* tono: un bloque por tema y una marca en cada pasada */}
          <text x={4} y={kTop + K_H / 2 + 4} className="sc-axis">Tono</text>
          {tracks.map((t, i) => {
            const w = Math.max(2, Math.min(step - 3, 44))
            return (
              <g key={`${t.id}:${i}`}>
                <rect x={x(i) - w / 2} y={kTop} width={w} height={K_H} rx={4} className="sc-keybox" />
                {showKeyText && <text x={x(i)} y={kTop + K_H / 2 + 4} textAnchor="middle" className="sc-key" style={{ fill: t.key ? `color-mix(in oklab, ${keyColor(t.key)} 76%, white)` : undefined, opacity: t.key_est ? 0.7 : 1 }}>{t.key ? formatKey(t.key, notation) : '–'}</text>}
              </g>
            )
          })}
          {reading.passes.filter((p) => p.harmony !== 'ok').map((p) => (
            <rect key={p.i} x={PAD_L + step * (p.i + 1) - 1.5} y={kTop + 4} width={3} height={K_H - 8} rx={1.5} fill={HARMONY_COLOR[p.harmony]} />
          ))}

          {/* eje: número de tema */}
          {tracks.map((_, i) => ((i % tickEvery === 0 && n - 1 - i >= tickEvery / 2) || i === n - 1) && (
            <text key={i} x={x(i)} y={xTop + 14} textAnchor="middle" className="sc-axis">{i + 1}</text>
          ))}

          {playPos && <line ref={headRef} x1={PAD_L} x2={PAD_L} y1={0} y2={xTop} className="sc-head" />}
          {/* el tema que se está moviendo */}
          {drag?.moved && <rect x={PAD_L + step * drag.to} y={0} width={step} height={xTop} className="sc-drag" />}
          {/* zonas para el mouse, más grandes que las marcas */}
          {tracks.map((t, i) => (
            <rect key={`${t.id}:${i}`} x={PAD_L + step * i} y={0} width={step} height={xTop} fill="transparent"
              onMouseEnter={() => !drag && setHover(i)} onDoubleClick={() => t.online && play(t)}
              onPointerDown={(e) => {
                if (e.button !== 0) return
                if (onReorder) svgRef.current?.setPointerCapture(e.pointerId)
                setHover(null)
                setDrag({ from: i, to: i, moved: false, x0: e.clientX })
              }}
              style={{ cursor: onReorder ? (drag?.moved ? 'grabbing' : 'grab') : 'pointer' }} />
          ))}
        </svg>

        {ht && hover != null && !drag && (
          <div className="sc-tip" style={flip ? { right: width - x(hover) + 14 } : { left: tipLeft }}>
            <div className="sc-tip-h"><span className="num faint">{hover + 1}</span> <b className="ellipsis">{cleanTitle(ht.title) || 'Sin título'}</b></div>
            {ht.artist && <div className="muted ellipsis">{ht.artist}</div>}
            <div className="sc-tip-kv num">
              <span>Energía <b>{fmtEnergy(E[hover])}</b>{ht.energy_user != null && <span className="faint"> (tuya)</span>}</span>
              <span><b>{fmtBpm(ht.bpm)}</b> BPM</span>
              <span>Tono <b>{ht.key ? formatKey(ht.key, notation) : '–'}</b></span>
              {reading.starts[hover] != null && <span>min <b>{Math.round(reading.starts[hover]!)}</b></span>}
            </div>
            {hp && hover < n - 1 && (
              <div className="sc-tip-pass">
                <div><span className="muted">Pasada al {hover + 2}:</span> <span style={{ color: HARMONY_COLOR[hp.harmony] }}>●</span> {hp.harmonyLabel}</div>
                {hp.bpmPct != null && <div>{hp.bpmPct >= 0 ? '+' : ''}{hp.bpmPct.toFixed(1).replace('.', ',')}% de tempo</div>}
                {(hp.info?.played ?? 0) > 0 && <div>La tocaste {plural(hp.info!.played, 'vez', 'veces')}</div>}
                {hp.info?.avoid && <div>Marcada para evitar</div>}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="sc-legend muted">
        <span>Entre temas:</span>
        {(['risky', 'clash'] as Harmony[]).map((h) => <span key={h}><i style={{ background: HARMONY_COLOR[h] }} /> {HARMONY_LABEL[h]}</span>)}
      </div>

      <section className="sc-issues">
        <div className="sc-h">
          <h3>Para revisar</h3>
          <Stats>{seriousCount > 0 && <Stat n={seriousCount} unit={seriousCount === 1 ? 'importante' : 'importantes'} />}{leveCount > 0 && <Stat n={leveCount} unit={leveCount === 1 ? 'leve' : 'leves'} />}</Stats>
        </div>
        {reading.issues.length === 0 ? <p className="muted note">Nada para revisar.</p> : (
          <ul>
            {shownIssues.map((iss) => {
              const pair = iss.id.startsWith('pass-') ? [tracks[iss.at[0]], tracks[iss.at[1]]] : null
              const tip = [iss, ...iss.others].map((p) => (p.detail ? `${p.title}: ${p.detail}` : p.title)).join('\n')
              const open = sugg?.issueId === iss.id
              return (
                <li key={iss.id} className={`${iss.severity}${focus?.id === iss.id ? ' on' : ''}${open ? ' open' : ''}`}
                  onMouseEnter={() => setFocus(iss)} onMouseLeave={() => setFocus(null)}>
                  {pair ? (
                    <div className="sc-pair" title={tip}>
                      <PairTrack t={pair[0]} n={iss.at[0] + 1} />
                      <span className="sc-link" aria-hidden="true"><IconArrowRight size={14} /></span>
                      <PairTrack t={pair[1]} n={iss.at[1] + 1} />
                    </div>
                  ) : (
                    <div className="sc-what" title={tip}>
                      <span className="sc-ico"><IssueIcon kind={iss.kind} size={17} /></span>
                      <span className="sc-wt">{iss.title}</span>
                    </div>
                  )}
                  <IssueChips iss={iss} tracks={tracks} energy={E} notation={notation} />
                  <div className="sc-issue-act">
                    {pair && (
                      <div className="sc-quiet">
                        <button className={`btn ghost sm icon${sugg?.issueId === iss.id && sugg.mode === 'bridge' ? ' on' : ''}`} onClick={() => openSuggest(iss, 'bridge')}
                          aria-label="Tema puente" title={`Tema puente: temas que entran entre el ${iss.at[0] + 1} y el ${iss.at[1] + 1}`}><IconPlus size={15} /></button>
                        <button className={`btn ghost sm icon${sugg?.issueId === iss.id && sugg.mode === 'replace' ? ' on' : ''}`} onClick={() => openSuggest(iss, 'replace')}
                          aria-label={`Reemplazar el ${iss.at[1] + 1}`} title={`Reemplazar el ${iss.at[1] + 1}: temas para poner en su lugar`}><IconSwap size={15} /></button>
                      </div>
                    )}
                    {pair && pair[0].online && pair[1].online && (
                      <button className="btn sm" onClick={() => openMix(pair[0].id, pair[1].id)} title="Abrir esta pasada en Probar mezcla"><IconMix size={15} /> Probar mezcla</button>
                    )}
                    {iss.kind === 'missing' && analyzable.length > 0 && (
                      <button className="btn sm" onClick={() => analyzeTracks(analyzable, qualityIds)}><IconAudio size={14} /> Analizar {analyzable.length}</button>
                    )}
                    {iss.kind !== 'missing' && iss.kind !== 'plateau' && !pair && (
                      <button className="btn sm" onClick={() => select(tracks[iss.at[iss.at.length - 1]].id)}>Ver tema</button>
                    )}
                  </div>
                  {sugg?.issueId === iss.id && <SuggestList state={sugg} tracks={tracks} notation={notation}
                    onClose={() => setSugg(null)} onInsert={onInsert} onReplace={onReplace} onDuplicate={onDuplicate} />}
                </li>
              )
            })}
          </ul>
        )}
        {hiddenIssues > 0 && (
          <button className="btn ghost sm sc-more" onClick={() => setAllIssues(true)}>Ver {hiddenIssues} más</button>
        )}
        {allIssues && reading.issues.length > shownCount && (
          <button className="btn ghost sm sc-more" onClick={() => setAllIssues(false)}>Ver menos</button>
        )}
      </section>
    </div>
  )
}

const ISSUE_ICON = { bpm: IconGauge, key: IconMusic, drop: IconTrendDown, ends: IconHourglass, avoid: IconBan, peak: IconChart, plateau: IconList, missing: IconAlert } as const
function IssueIcon({ kind, size = 13 }: { kind: Issue['kind']; size?: number }) {
  const Ic = ISSUE_ICON[kind]
  return <Ic size={size} />
}

/** Un tema de la pasada: su número en la lista, la tapa y el nombre (hasta dos líneas). */
function PairTrack({ t, n }: { t: Track; n: number }) {
  return (
    <span className="sc-t" title={`${n}. ${cleanTitle(t.title)}${t.artist ? `, ${t.artist}` : ''}`}>
      <span className="sc-n num">{n}</span>
      <span className="sc-cover"><Sleeve id={t.id} title={t.title} artist={t.artist} trackKey={t.key} bpm={t.bpm} hasArt={t.has_art} online={t.online} size="s" px={36} stamp={false} /></span>
      <span className="sc-tt">{cleanTitle(t.title)}</span>
    </span>
  )
}

const keyTint = (k: string | null) => ({ color: k ? `color-mix(in oklab, ${keyColor(k)} 76%, white)` : undefined })

/** El problema principal con su dato corto; los otros, solo el ícono (el detalle va en el tooltip). */
function IssueChips({ iss, tracks, energy, notation }: { iss: Issue; tracks: Track[]; energy: (number | null)[]; notation: ReturnType<typeof useKeyNotation.getState>['notation'] }) {
  const [ia, ib] = iss.at
  const a = tracks[ia], b = tracks[ib]
  const all = [{ kind: iss.kind, serious: iss.severity === 'serious', title: iss.title, detail: iss.detail }, ...iss.others]
  const short = (f: (typeof all)[number]): React.ReactNode => {
    switch (f.kind) {
      case 'bpm': return a?.bpm && b?.bpm ? `${b.bpm >= a.bpm ? '+' : '−'}${Math.abs(Math.round(b.bpm - a.bpm))} BPM` : 'Tempo'
      case 'key': return <><span style={keyTint(a.key)}>{formatKey(a.key, notation)}</span><IconArrowRight size={11} /><span style={keyTint(b.key)}>{formatKey(b.key, notation)}</span></>
      case 'drop': return `Energía ${fmtEnergy(energy[ia])} → ${fmtEnergy(energy[ib])}`
      case 'ends': return 'Poco margen'
      case 'avoid': return 'A evitar'
      case 'peak': return `Tema ${ia + 1}`
      case 'plateau': return `Temas ${ia + 1} a ${iss.at[iss.at.length - 1] + 1}`
      default: return null
    }
  }
  return (
    <div className="sc-chips">
      {all.slice(0, 3).map((f, i) => {
        const text = i === 0 ? short(f) : null
        return <Pill key={f.kind} tone={f.serious ? 'bad' : 'warn'} icon={<IssueIcon kind={f.kind} />} title={`${f.serious ? 'Importante. ' : ''}${f.detail ? `${f.title}: ${f.detail}` : f.title}`}>{text}</Pill>
      })}
    </div>
  )
}

const pctTxt = (p: number | null | undefined) => (p == null ? '' : `${p >= 0 ? '+' : ''}${p.toFixed(1).replace('.', ',')}%`)

function SuggestList({ state, tracks, notation, onClose, onInsert, onReplace, onDuplicate }: {
  state: SuggestState
  tracks: Track[]
  notation: ReturnType<typeof useKeyNotation.getState>['notation']
  onClose: () => void
  onInsert?: Props['onInsert']
  onReplace?: Props['onReplace']
  onDuplicate?: Props['onDuplicate']
}) {
  const { openMix, select } = useApp()
  const play = usePlayer((s) => s.play)
  const [busy, setBusy] = useState<number | null>(null)
  const a = tracks[state.at - 1]
  const b = state.mode === 'bridge' ? tracks[state.at] : tracks[state.at + 1]
  const replaced = state.mode === 'replace' ? tracks[state.at] : null
  const editable = state.mode === 'bridge' ? !!onInsert : !!onReplace
  const label = state.mode === 'bridge'
    ? `Entre el ${state.at} y el ${state.at + 1}`
    : `En lugar del ${state.at + 1}${replaced ? ` (${cleanTitle(replaced.title)})` : ''}`
  const use = async (s: Suggestion) => {
    setBusy(s.id)
    try {
      if (state.mode === 'bridge') await onInsert?.(state.at, s.id)
      else await onReplace?.(state.at, s.id)
      onClose()
    } finally { setBusy(null) }
  }
  const fitTxt = (f: Suggestion['fit']['from_prev'], from: Track | undefined, to: string) => f && from
    ? <span title={f.key}><span style={{ color: f.key_ok ? 'var(--ok)' : 'var(--warn)' }}>●</span> {to}: <b>{pctTxt(f.bpm_pct)}</b> {f.key}</span>
    : null
  return (
    <div className="sc-sugg" onMouseEnter={(e) => e.stopPropagation()}>
      <div className="sc-sugg-h">
        <b>{label}</b>
        <span className="muted">{state.items ? '' : 'Buscando…'}</span>
        <span className="grow" />
        {!editable && onDuplicate && <button className="btn ghost sm" onClick={onDuplicate} title="Esta lista no se edita aquí">Hacer una copia editable</button>}
        <button className="btn ghost sm" onClick={onClose}>Cerrar</button>
      </div>
      {state.error && <p className="muted">{state.error}</p>}
      {state.items && !state.items.length && !state.error && <p className="muted">No encontré temas que entren bien. Prueba con otro universo.</p>}
      {state.items && state.items.length > 0 && (
        <ul>
          {state.items.map((s) => (
            <li key={s.id}>
              <button className="pbtn" onClick={() => s.track.online && play(s.track)} disabled={!s.track.online} aria-label="Escuchar"><IconPlay size={12} /></button>
              <div className="sc-sugg-t" onClick={() => select(s.id)}>
                <div className="ellipsis"><b>{cleanTitle(s.track.title)}</b> <span className="muted">{s.track.artist}</span></div>
                <div className="sc-sugg-fit num">
                  <span>{fmtBpm(s.track.bpm)} BPM</span>
                  <span style={keyTint(s.track.key)}>{formatKey(s.track.key, notation) || 'sin tono'}</span>
                  <span>Energía {fmtEnergy(s.track.energy_user ?? s.track.energy_fine ?? s.track.energy)}</span>
                  {fitTxt(s.fit.from_prev, a, `desde el ${state.at}`)}
                  {fitTxt(s.fit.to_next, b, b ? `al ${state.mode === 'bridge' ? state.at + 1 : state.at + 2}` : '')}
                </div>
                {s.why.length > 0 && <div className="tpm" title={s.why.join(', ')}>{s.why.slice(0, 2).map((w) => <Pill sm key={w}>{w}</Pill>)}</div>}
              </div>
              {a && s.track.online && a.online && <button className="btn ghost sm" onClick={() => openMix(a.id, s.id)} title="Probar cómo entra después del anterior"><IconMix size={13} /> Probar</button>}
              {editable && <button className="btn sm" disabled={busy != null} onClick={() => use(s)}>{state.mode === 'bridge' ? 'Agregar aquí' : 'Cambiar'}</button>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
