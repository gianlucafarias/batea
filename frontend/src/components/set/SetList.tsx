import { useEffect, useRef } from 'react'
import { energyLevel } from '../../lib/setAnalysis'
import { formatKey, useKeyNotation } from '../../lib/keyNotation'
import type { SetPlan, Track } from '../../types'
import { cleanTitle, fmtBpm } from '../../util'
import { EnergyMeter, KeyBadge, Sleeve } from '../bits'
import { Item, openContextMenu, Sep } from '../ContextMenu'
import { IconAlert, IconChevron, IconMix, IconPlus } from '../icons'
import { Pill, Stat } from '../meta'
import type { Cabin } from './setCabin'
import { keyRelation } from './setCabin'
import { STYLES } from './setModel'
import { fmtClock, trackName, type MixRow } from './setRows'
import type { SetTimeline, SkipReason } from './setTime'

const SKIP_TEXT: Record<SkipReason, string> = { same_track: 'repetido seguido', offline: 'sin archivo', no_grid: 'sin grilla' }
const short = (s: string, n = 64) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s)

export interface ListActions {
  seek: (t: number) => void
  mix: (r: MixRow) => void
  replace: (pos: number) => void
  insertAfter: (pos: number) => void
  remove: (pos: number) => void
  open: (pos: number) => void
  add: () => void
  duplicate: () => void
}

interface Props {
  plan: SetPlan
  tl: SetTimeline
  rows: MixRow[]
  tracks: Map<number, Track>
  cabin: Cabin
  edited: Set<string>
  /** Se pueden agregar, cambiar y sacar temas (caja propia con todos sus temas a la vista). */
  canEdit: boolean
  /** Por qué no se puede editar, si no se puede. */
  lockReason: string | null
  busy: boolean
  act: ListActions
}

/** Lista por tema, con el conector de cada mezcla entre renglón y renglón. */
export function SetList({ plan, tl, rows, tracks, cabin, edited, canEdit, lockReason, busy, act }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const byOcc = new Map(tl.apps.map((a) => [a.occ, a]))
  const rowByOcc = new Map(rows.map((r) => [r.appA.occ, r]))
  const skipBy = new Map(tl.skipped.map((s) => [s.occ, s.reason]))
  const outOcc = tl.apps[cabin.left]?.occ
  const inOcc = cabin.mix != null && cabin.right != null ? tl.apps[cabin.right]?.occ : undefined

  // el renglón que suena queda a la vista
  useEffect(() => {
    box.current?.querySelector<HTMLElement>('[data-cur]')?.scrollIntoView({ block: 'nearest' })
  }, [outOcc])

  type Pt = { clientX: number; clientY: number; preventDefault: () => void; stopPropagation: () => void }
  const menu = (e: Pt, pos: number) => {
    const it = plan.items[pos]
    const off = !canEdit || busy
    openContextMenu(e, trackName(it), (close) => (
      <>
        <Item disabled={off} hint={lockReason ?? undefined} onClick={() => { close(); act.replace(pos) }}>Reemplazar…</Item>
        <Item disabled={off} hint={lockReason ?? undefined} onClick={() => { close(); act.insertAfter(pos) }}>Insertar después…</Item>
        <Item disabled={off} danger hint={lockReason ?? undefined} onClick={() => { close(); act.remove(pos) }}>Quitar del set</Item>
        <Sep />
        <Item onClick={() => { close(); act.open(pos) }}>Abrir en la batea</Item>
      </>
    ))
  }

  const notation = useKeyNotation((x) => x.notation)
  const otherName = (k: string | null) => (k ? formatKey(k, notation === 'camelot' ? 'classic' : 'camelot') : '')
  return (
    <div className="listwrap">
      <div className="lhead" role="row">
        <span style={{ textAlign: 'right' }}>#</span><span />
        <span style={{ display: 'flex', alignItems: 'center', gap: 12 }}>Tema
          {canEdit && <button className="btn sm" style={{ textTransform: 'none', letterSpacing: 0 }} disabled={busy} onClick={act.add}><IconPlus size={12} /> Agregar tema</button>}
        </span>
        <span>Artista</span><span>BPM → set</span><span>Tono</span><span>Energía</span><span style={{ textAlign: 'right' }}>Entra</span><span />
      </div>
      <div className="lbody" ref={box}>
        {plan.items.map((it, pos) => {
          const app = byOcc.get(it.occ)
          const skip = skipBy.get(it.occ)
          const track = tracks.get(it.track_id)
          const isOut = it.occ === outOcc, isIn = it.occ === inOcc
          const r = rowByOcc.get(it.occ)
          const level = track ? energyLevel(track) : null
          const cur = isOut || isIn
          return (
            <div key={it.occ}>
              <div className={`row${cur ? ' sel' : ''}${isIn ? ' b' : ''}${app ? '' : ' off'}`} role="row" data-cur={cur ? '' : undefined}
                onClick={() => app && act.seek(app.setStart)} title={app ? 'Saltar al comienzo de este tema' : undefined}>
                <span className="n">{pos + 1}</span>
                <span className="rsleeve"><Sleeve id={it.track_id} title={it.title} trackKey={it.key} hasArt={track?.has_art} online={it.online} size="s" px={26} /></span>
                <span className="tt ellipsis">
                  <span className="ellipsis">{cleanTitle(it.title)}</span>
                  {isOut && cabin.mix != null && <span className="tag A">Sale</span>}
                  {isIn && <span className="tag B">Entra</span>}
                  {!app && skip && <Pill tone="warn" icon={<IconAlert size={12} />}>No suena: {SKIP_TEXT[skip]}</Pill>}
                </span>
                <span className="ar ellipsis">{it.artist}</span>
                <span className="bpmc">{app ? <span>{fmtBpm(app.bpm * app.multiple)}<span className="arr"> → </span>{fmtBpm(tl.bpm)}</span> : <span>{fmtBpm(it.bpm)}</span>}{app?.stretchWarn && <Pill tone="warn" icon={<IconAlert size={12} />} title={`Muy estirado: a ${fmtBpm(app.bpmDiff)} BPM del set`} />}</span>
                <span className="keyc"><KeyBadge k={it.key} est={!!track?.key_est} /><span className="keyname">{otherName(it.key)}</span></span>
                <span><EnergyMeter value={level != null ? Math.round(level) : null} auto={!track?.energy_user} /></span>
                <span className="ent">{app ? fmtClock(app.setStart) : '–'}</span>
                <span className="pgm">
                  <button className="sbtn" aria-label={`Más acciones: ${cleanTitle(it.title)}`} title="Más acciones"
                    onClick={(e) => { e.stopPropagation(); const b = e.currentTarget.getBoundingClientRect(); menu({ clientX: b.left - 200, clientY: b.bottom + 4, preventDefault: () => e.preventDefault(), stopPropagation: () => e.stopPropagation() }, pos) }}
                    onContextMenu={(e) => { e.stopPropagation(); menu(e, pos) }}>
                    <svg width="16" height="16" viewBox="0 0 16 16"><circle cx="3.5" cy="8" r="1.3" fill="currentColor" /><circle cx="8" cy="8" r="1.3" fill="currentColor" /><circle cx="12.5" cy="8" r="1.3" fill="currentColor" /></svg>
                  </button>
                </span>
              </div>
              {r && <Connector r={r} edited={edited.has(r.key)} onClick={() => act.mix(r)} />}
            </div>
          )
        })}
        <div className="addrow">
          {canEdit
            ? <button className="addbtn" disabled={busy} onClick={act.add}><IconPlus size={13} /> Agregar tema</button>
            : <>
              <span className="hint">{lockReason}</span>
              {plan.crate.kind !== 'user' && !plan.truncated && <button className="btn sm" disabled={busy} onClick={act.duplicate} title="Hace una copia tuya de esta lista para poder cambiar temas">Hacer una copia editable</button>}
            </>}
        </div>
      </div>
    </div>
  )
}

function Connector({ r, edited, onClick }: { r: MixRow; edited: boolean; onClick: () => void }) {
  const rel = keyRelation(r.A.key, r.B.key)
  const style = STYLES.find((s) => s.id === r.w.mix.style)?.label ?? 'Graves'
  const parts: string[] = []
  if (rel.clash) parts.push('tonos chocan')
  if (r.origin === 'fallback') parts.push('par nuevo')
  if (r.stretchShort) parts.push('muy estirado')
  const firstNote = r.notes.find((n) => !n.startsWith('Mezcla armada sin datos') && !n.startsWith('Par nuevo'))
  if (firstNote && r.kind === 'review' && !parts.length) parts.push(short(firstNote, 56))
  const warn = parts.length > 0
  const label = edited ? 'Editada' : r.kind === 'saved' ? 'Guardada' : 'Automática'
  const all = [...r.stretch, ...r.notes].join('\n')
  return (
    <div className="conn">
      <button className="cbtn" onClick={onClick} title={`${all ? `${all}\n\n` : ''}Abrir esta mezcla en «Probar mezcla»`}>
        <IconMix size={14} />
        <b>{r.w.mix.custom ? 'Curva editada' : style}</b>
        <Stat n={r.w.mix.length} unit="compases" />
        <Pill tone={warn || edited ? 'warn' : r.kind === 'saved' ? 'ok' : 'neutral'}>{label}</Pill>
        {parts.map((p) => <Pill key={p} tone="warn" icon={<IconAlert size={12} />}>{p.charAt(0).toUpperCase() + p.slice(1)}</Pill>)}
        <Pill tone={rel.tone === 'ok' ? 'ok' : rel.tone === 'risky' ? 'warn' : rel.tone === 'clash' ? 'bad' : 'neutral'}>{rel.word}</Pill>
        <span className="chint">Abrir en Probar mezcla<IconChevron size={12} /></span>
        <span className="cgo"><IconChevron size={12} /></span>
      </button>
    </div>
  )
}
