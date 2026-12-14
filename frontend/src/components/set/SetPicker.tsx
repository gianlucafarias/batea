import { Pill } from '../meta'
import { useEffect, useMemo, useState } from 'react'
import { api } from '../../api'
import { HoverList } from '../../lib/fluidHover'
import type { Suggestion, Track } from '../../types'
import { cleanTitle, fmtBpm } from '../../util'
import { KeyBadge, Sleeve } from '../bits'
import { IconSearch } from '../icons'

export interface PickerState { mode: 'replace' | 'insert'; pos: number }

interface Props {
  state: PickerState
  /** ids de los temas del set, en orden (por posición). */
  ids: number[]
  titles: (string | null)[]
  onPick: (trackId: number) => void
  onClose: () => void
}

/** Elegir el tema que entra: primero lo que Batea sugiere entre los dos vecinos, y una búsqueda en toda la librería. */
export function SetPicker({ state, ids, titles, onPick, onClose }: Props) {
  const { mode, pos } = state
  const prev = mode === 'replace' ? ids[pos - 1] ?? null : ids[pos] ?? null
  const next = mode === 'replace' ? ids[pos + 1] ?? null : ids[pos + 1] ?? null
  const inSet = useMemo(() => new Set(ids), [ids])
  const [sugg, setSugg] = useState<Suggestion[] | null>(null)
  const [q, setQ] = useState('')
  const [found, setFound] = useState<Track[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    api.setSuggest(prev, next, ids).then((r) => { if (alive) setSugg(r.items) }).catch(() => { if (alive) { setSugg([]); setFailed(true) } })
    return () => { alive = false }
  }, [prev, next, ids])

  const term = q.trim()
  useEffect(() => {
    if (term.length < 2) { setFound(null); return }
    let alive = true
    const t = setTimeout(() => {
      api.tracks('all', { q: term }).then((r) => { if (alive) setFound(r) }).catch(() => { if (alive) setFound([]) })
    }, 180)
    return () => { alive = false; clearTimeout(t) }
  }, [term])

  const searching = term.length >= 2
  const rows: { track: Track; why: string | null }[] = searching
    ? (found ?? []).filter((t) => !inSet.has(t.id) && t.online).slice(0, 30).map((t) => ({ track: t, why: null }))
    : (sugg ?? []).filter((s) => !inSet.has(s.id)).map((s) => ({ track: s.track, why: s.why.slice(0, 2).join(' · ') || null }))

  const where = mode === 'replace'
    ? `En lugar del ${pos + 1}: ${cleanTitle(titles[pos])}`
    : `Después del ${pos + 1}: ${cleanTitle(titles[pos])}`
  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal mixpicker" role="dialog" aria-modal="true" aria-label={mode === 'replace' ? 'Reemplazar tema' : 'Insertar tema'}
        onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onClose() } }}>
        <div className="mp-head">
          <h2>{mode === 'replace' ? 'Reemplazar con…' : 'Insertar después con…'}</h2>
          <div className="muted ellipsis">{where}</div>
        </div>
        <div className="mp-search">
          <IconSearch size={14} />
          <input className="input" autoFocus placeholder="Buscar un tema de la librería" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <div className="mp-list">
          {!searching && rows.length > 0 && <div className="eyebrow mp-eb">Sugeridos para este lugar</div>}
          <HoverList>
            {rows.map(({ track: t, why }) => {
              return (
                <button key={t.id} data-fh className="mp-row" onClick={() => onPick(t.id)}>
                  <div className="thumb"><Sleeve id={t.id} title={t.title} trackKey={t.key} hasArt={t.has_art} size="s" px={36} /></div>
                  <div className="mp-main">
                    <div className="t ellipsis">{cleanTitle(t.title)}</div>
                    <div className="meta tpm">{t.artist ? <span className="tpm-i ellipsis">{t.artist}</span> : null}{why ? <Pill sm>{why}</Pill> : null}</div>
                  </div>
                  <span className="num muted mp-bpm">{t.bpm ? fmtBpm(t.bpm) : ''}</span>
                  <KeyBadge k={t.key} est={!!t.key_est} />
                </button>
              )
            })}
          </HoverList>
          {!rows.length && <div className="faint mp-empty">
            {searching ? (found === null ? 'Buscando…' : 'Sin resultados (los temas que ya están en el set no aparecen)')
              : sugg === null ? 'Buscando sugerencias…' : failed ? 'No pude traer sugerencias. Buscá un tema.' : 'No hay sugerencias para este lugar. Buscá un tema.'}
          </div>}
        </div>
      </div>
    </div>
  )
}
