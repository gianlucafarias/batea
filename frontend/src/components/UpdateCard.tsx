import { useState } from 'react'
import { useUpdater } from '../lib/useUpdater'
import { MenuShell } from './ContextMenu'
import { Pill } from './meta'

const DISMISS_KEY = 'batea.update.dismissed'
const dismissed = (v: string) => { try { return sessionStorage.getItem(DISMISS_KEY) === v } catch { return false } }

/**
 * Aviso de versión nueva: una etiqueta bajo el logo que abre un cuadro chico con las novedades y el botón.
 * Se baja, se comprueba y se instala sin salir de Batea; mientras trabaja, la etiqueta muestra el avance.
 */
export function UpdatePill() {
  const { update, st, install, restart, manual, restarting, busy } = useUpdater()
  const [hidden, setHidden] = useState(false)
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null)
  const ready = st.state === 'ready'
  const failed = st.state === 'error'
  const latest = st.version ?? update?.latest
  if (!update || update.must_update) return null
  if (!ready && !busy && !failed && !update.update_available) return null
  if (hidden || (!busy && !ready && st.state === 'idle' && update.latest && dismissed(update.latest))) return null

  const later = () => {
    if (update.latest) { try { sessionStorage.setItem(DISMISS_KEY, update.latest) } catch { /* sin storage */ } }
    setPos(null)
    setHidden(true)
  }
  const pct = Math.round(st.progress * 100)
  const label = failed ? 'No se pudo actualizar'
    : ready ? 'Reiniciar para actualizar'
      : st.state === 'downloading' ? `Descargando ${pct} %`
        : busy ? 'Instalando…'
          : `${latest} disponible`
  const tone = failed ? 'bad' : 'info'
  return (
    <div className="side-update">
      <button className="upd-pill" aria-haspopup="dialog" aria-expanded={!!pos} role="status" aria-live="polite" title="Ver la actualización"
        onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); setPos(pos ? null : { x: r.left, y: r.bottom + 6 }) }}>
        <Pill tone={tone} icon={<i className="upd-dot" aria-hidden />}>{label}</Pill>
      </button>
      <MenuShell live={pos} close={() => setPos(null)}>{() => (
        // el cuadro es un formulario chico, no una lista de renglones: Enter y Espacio son de sus botones
        <div className="upd-pop" onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') e.stopPropagation() }}>
          <div className="upd-head">
            <b>Batea {latest}</b>
            <Pill>Tienes la {update.current}</Pill>
          </div>
          {st.state === 'downloading' && (
            <div className="uc-bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${pct}%` }} /></div>
          )}
          {(st.state === 'verifying' || st.state === 'staging') && (
            <>
              <div className="uc-bar indeterminate"><i /></div>
              <p>{st.message || 'Instalando…'}</p>
            </>
          )}
          {ready && <p>Reinicia Batea para terminar de instalar la {latest}. Tu librería y tus datos no se tocan.</p>}
          {failed && <p className="upd-err">{st.error ?? 'Prueba de nuevo o descárgala a mano.'}</p>}
          {update.notes && !busy && (
            <div className="upd-notes-box">
              <span className="upd-label">Qué trae</span>
              <div className="uc-notes" onWheel={(e) => e.stopPropagation()}>{update.notes}</div>
            </div>
          )}
          <div className="uc-actions">
            {st.state === 'idle' && (
              <>
                <button className="btn ghost sm" onClick={later}>Más tarde</button>
                {update.can_install
                  ? <button className="btn primary sm" onClick={() => void install()}>Actualizar</button>
                  : <button className="btn primary sm" onClick={manual}>Descargar</button>}
              </>
            )}
            {ready && <button className="btn primary sm" disabled={restarting} onClick={() => void restart()}>{restarting ? 'Reiniciando…' : 'Reiniciar ahora'}</button>}
            {failed && (
              <>
                {update.can_install && <button className="btn sm" onClick={() => void install()}>Reintentar</button>}
                <button className="btn primary sm" onClick={manual}>Descargar a mano</button>
              </>
            )}
          </div>
        </div>
      )}</MenuShell>
    </div>
  )
}
