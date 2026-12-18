import { useEffect, useRef, type MouseEvent, type ReactNode } from 'react'
import { GlyphSwap } from '../../lib/fluidHover'
import { IconPause, IconPlay } from '../icons'
import { Pill } from '../meta'
import type { EngineState } from './setEngine'
import { fmtClock, mixesOnlyLength } from './setRows'
import type { SetTimeline } from './setTime'
import { atajo } from '../../plataforma'

/** Tiempo transcurrido / total y en qué mezcla va: se actualiza por cuadro sin renderizar React. */
function Clock({ tl, getTime, status }: { tl: SetTimeline; getTime: () => number; status: ReactNode }) {
  const now = useRef<HTMLElement>(null)
  const sub = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    let raf = 0
    const frame = () => {
      raf = requestAnimationFrame(frame)
      const t = getTime()
      const a = fmtClock(t)
      if (now.current && now.current.textContent !== a) now.current.textContent = a
      const inside = tl.mixes.find((m) => t >= m.start && t < m.end)
      const next = tl.mixes.find((m) => m.start > t)
      const b = inside ? `Mezcla ${inside.index + 1} → ${inside.index + 2}`
        : next ? `Mezcla ${next.index + 1} en ${fmtClock(next.start - t)}` : ''
      if (sub.current && sub.current.textContent !== b) sub.current.textContent = b
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [tl, getTime])
  return (
    <>
      <div className="time num" title="Tiempo transcurrido / duración total del set"><b ref={now} /><span> / {fmtClock(tl.total)}</span></div>
      <span className="tstate">{status}<span className="pill" ref={sub} /></span>
    </>
  )
}

const SHORTCUTS = [
  ['Espacio', 'Reproducir o pausar'],
  ['← / →', 'Saltar 4 compases'],
  ['⇧← / ⇧→', 'Saltar 16 compases'],
  [',  /  .', 'Mezcla anterior o siguiente'],
  ['Inicio / Fin', 'Ir al principio o al final'],
  ['M  /  ⇧M', 'Que B entre donde está el cabezal (⇧: en la próxima frase)'],
  ['Enter', 'Abrir en «Probar mezcla» la mezcla que suena o la próxima'],
  [atajo('deshacer'), 'Deshacer el último cambio'],
  ['− / +', 'Alejar o acercar la línea del set'],
  ['Esc', 'Salir (frena el audio)'],
  ['Clic', 'Saltar a ese punto de la línea del set, de un deck o del gráfico'],
  ['Arrastrar', 'Recorrer; salta al soltar'],
  ['Rueda', 'Zoom de la línea del set; con Mayús la desplaza'],
  ['Renglón de la lista', 'Salta al comienzo de ese tema'],
  ['Botón entre renglones', 'Abre esa mezcla en «Probar mezcla»; al guardar, el set sigue desde el mismo punto'],
] as const

function Help({ open, toggle }: { open: boolean; toggle: (e: MouseEvent<HTMLButtonElement>) => void }) {
  return (
    <div className="mx-help set-help">
      <button className="btn ghost sm icon help-btn" aria-label="Atajos y gestos" aria-expanded={open} aria-controls="set-shortcuts" onClick={toggle}>?</button>
      {open && <div className="mx-help-menu" id="set-shortcuts">
        <h3>Atajos y gestos</h3>
        <dl>{SHORTCUTS.map(([key, label]) => <div key={key}><dt><kbd>{key}</kbd></dt><dd>{label}</dd></div>)}</dl>
      </div>}
    </div>
  )
}

export interface TransportProps {
  tl: SetTimeline
  getTime: () => number
  state: EngineState | null
  /** Quiere sonar (suena o está preparando). */
  intent: boolean
  onToggle: () => void
  solo: boolean
  setSolo: (on: boolean) => void
  limiter: boolean
  setLimiter: (on: boolean) => void
  help: boolean
  toggleHelp: (e: MouseEvent<HTMLButtonElement>) => void
}

export function SetTransport(p: TransportProps) {
  const s = p.state
  const status = !s ? '' : s.status === 'error' ? s.message ?? 'No pude reproducir'
    : s.blocked ? 'El sistema bloqueó el audio: tocá play'
      : s.status === 'preparing' ? 'Preparando…'
        : s.late ? 'Cargando el siguiente tema…'
          : s.status === 'playing' ? 'Sonando' : s.status === 'ended' ? 'Terminó' : s.message ?? 'Pausado'
  const busy = s?.status === 'preparing' || !!s?.late
  const bad = s?.status === 'error' || s?.blocked
  return (
    <footer className="transport">
      <button className="playbtn set-play" onClick={p.onToggle} aria-label={p.intent ? 'Pausar' : 'Reproducir'} title={p.intent ? 'Pausar (Espacio)' : 'Reproducir (Espacio)'}>
        <GlyphSwap on={p.intent} a={<IconPlay size={16} />} b={<IconPause size={16} />} />
      </button>
      <Clock tl={p.tl} getTime={p.getTime} status={status ? <span role="status"><Pill tone={bad ? 'bad' : busy ? 'info' : 'neutral'}>{status}</Pill></span> : null} />
      <div className="grow" />
      <button className={`btn pill${p.solo ? ' on' : ''}`} aria-pressed={p.solo} onClick={() => p.setSolo(!p.solo)}
        title={`Después de cada mezcla suena 16 compases más y salta a 16 compases antes de la siguiente${p.solo ? ` (solo mezclas: ${fmtClock(mixesOnlyLength(p.tl))})` : ''}`}>
        <i className={`dot${p.solo ? '' : ' off'}`} aria-hidden />Solo las mezclas
      </button>
      <button className={`btn pill${p.limiter ? ' on' : ''}`} aria-pressed={p.limiter} onClick={() => p.setLimiter(!p.limiter)}
        title="Limitador suave en la salida (techo −1 dBFS) para que el cambio de graves no sature">
        <i className={`dot${p.limiter ? '' : ' off'}`} aria-hidden />Limitador
      </button>
      <Help open={p.help} toggle={p.toggleHelp} />
    </footer>
  )
}
