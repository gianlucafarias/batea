import { Meta, Pill } from './meta'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { hasMusicWork, useApp } from '../store'
import type { DiscoverState, FoundFolder } from '../types'
import { IconAudio, IconCheck, IconCircleCheck, IconClock, IconDrive, IconFinder, IconFolder, IconLaptop, IconSearch, IconSync } from './icons'

const HOME = /^\/Users\/[^/]+/

/** "/Volumes/MUSICA/Techno/2024" → ["MUSICA", "Techno", "2024"]; "/Users/x/Downloads" → ["Tu Mac", "Downloads"] */
function parts(folder: string): string[] {
  if (folder.startsWith('/Volumes/')) return folder.slice(9).split('/')
  if (HOME.test(folder)) return ['Tu Mac', ...folder.replace(HOME, '').split('/').filter(Boolean)]
  return folder.split('/').filter(Boolean)
}

/** Carpeta principal: la primera carpeta dentro de tu usuario o del disco (Downloads, Music, Mis temas…). */
function topOf(folder: string): string {
  const m = folder.match(/^(\/Volumes\/[^/]+|\/Users\/[^/]+)(\/[^/]+)?/)
  return m ? m[0] : folder
}

interface Group { top: string; count: number; analyzed: number; offline: number; pendingIds: number[]; folders: FoundFolder[] }

function group(folders: FoundFolder[]): Group[] {
  const map = new Map<string, Group>()
  for (const f of folders) {
    const t = topOf(f.folder)
    const g = map.get(t) ?? { top: t, count: 0, analyzed: 0, offline: 0, pendingIds: [], folders: [] }
    g.count += f.count; g.analyzed += f.analyzed; g.offline += f.offline; g.folders.push(f)
    for (const id of f.pending_ids) g.pendingIds.push(id)
    map.set(t, g)
  }
  return [...map.values()].sort((a, b) => b.count - a.count)
}

function Counts({ count }: { count: number }) {
  return <span className="fm-n num" title={`${count} ${count === 1 ? 'tema' : 'temas'}`}>{count.toLocaleString('es-AR')}</span>
}

/** De dónde es la carpeta: ícono (Mac o disco) + nombre, y el camino si hay. */
function Source({ parts }: { parts: string[] }) {
  const [root, ...trail] = parts
  if (!root) return null
  const Ic = root === 'Tu Mac' ? IconLaptop : IconDrive
  return <Meta icon={<Ic size={14} />}>{[root, ...trail].join(' › ')}</Meta>
}

/** «hoy», «ayer», «hace 3 días»; pasado un mes, la fecha corta. */
function ago(iso: string): string {
  const d = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000)
  if (d <= 0) return 'hoy'
  if (d === 1) return 'ayer'
  if (d < 30) return `hace ${d} días`
  return `el ${new Date(iso).toLocaleDateString('es-AR', { day: 'numeric', month: 'short' })}`
}

function Actions({ folder, offline, pendingIds, onIgnore }: { folder: string; offline: boolean; pendingIds: number[]; onIgnore: () => void }) {
  const analyzeTracks = useApp((s) => s.analyzeTracks)
  const busy = useApp(hasMusicWork)
  const mac = folder.startsWith('/Users/')
  return (
    <>
      <span className="fm-st">
        {offline
          ? <Pill tone="warn" icon={<IconDrive size={13} />} title={mac ? 'Algunos archivos ya no están en la Mac' : 'El disco no está conectado'}>{mac ? 'Faltan archivos' : 'Desconectado'}</Pill>
          : pendingIds.length > 0
            ? (
              <button className="btn sm" disabled={busy} title={busy ? 'Ya hay un análisis en curso' : undefined}
                onClick={(e) => { e.stopPropagation(); void analyzeTracks(pendingIds) }}>
                <IconAudio size={14} /> Analizar {pendingIds.length}
              </button>
            )
            : <Pill tone="ok" icon={<IconCheck size={13} />} title="Todos los temas ya están analizados">Al día</Pill>}
      </span>
      <span className="fm-qs">
        <button className="btn sm ghost fm-quiet" onClick={(e) => { e.stopPropagation(); api.revealFolder(folder).catch(() => {}) }} disabled={offline}><IconFinder size={14} /> Mostrar</button>
        <button className="btn sm ghost fm-quiet" onClick={(e) => { e.stopPropagation(); onIgnore() }} title="Saca la carpeta de Batea y no la vuelve a revisar">No es música</button>
      </span>
    </>
  )
}

function GroupRow({ g, onIgnore }: { g: Group; onIgnore: (folder: string) => void }) {
  const [open, setOpen] = useState(false)
  const p = parts(g.top)
  const single = g.folders.length === 1 && g.folders[0].folder === g.top
  return (
    <>
      <div className={`fm-row${single ? '' : ' fm-top'}${g.offline > 0 ? ' fm-off' : ''}`} title={single ? g.top : `${g.top}\n${g.folders.length} ${g.folders.length === 1 ? 'carpeta' : 'carpetas'}`} onClick={() => !single && setOpen(!open)}>
        {single ? <IconFolder size={15} /> : <span className={`fm-caret${open ? ' open' : ''}`}>›</span>}
        <div className="fm-name">
          <div className="ellipsis fm-t">{p[p.length - 1]}</div>
          <Source parts={p.slice(0, -1)} />
        </div>
        <Counts count={g.count} />
        <Actions folder={g.top} offline={g.offline > 0} pendingIds={g.pendingIds} onIgnore={() => onIgnore(g.top)} />
      </div>
      {open && g.folders.map((f) => {
        const rel = f.folder === g.top ? '(sueltos en esta carpeta)' : f.folder.slice(g.top.length + 1).split('/').join(' › ')
        return (
          <div className={`fm-row fm-sub${f.offline > 0 ? ' fm-off' : ''}`} key={f.folder} title={f.folder}>
            <IconFolder size={14} />
            <div className="ellipsis fm-name fm-t">{rel}</div>
            <Counts count={f.count} />
            <Actions folder={f.folder} offline={f.offline > 0} pendingIds={f.pending_ids} onIgnore={() => onIgnore(f.folder)} />
          </div>
        )
      })}
    </>
  )
}

export function FoundMusic() {
  const { jobs, trackJob, toast, libraryVersion, bump, loadMeta, go, analysisQueue, analysisJobId } = useApp()
  const [st, setSt] = useState<DiscoverState | null>(null)
  const [showIgnored, setShowIgnored] = useState(false)
  const searching = jobs.find((j) => j.kind === 'discover' && j.status === 'running')
  const analyzing = analysisQueue.now_kind === 'music'
    ? jobs.find((j) => j.id === analysisJobId && j.status === 'running') : undefined
  const refresh = () => api.discoverState().then(setSt).catch(() => {})

  useEffect(() => { void refresh() }, [libraryVersion, searching?.id])

  const search = async (paths?: string[]) => {
    try { trackJob(await api.discover(paths)) } catch (e) { toast((e as Error).message, 'error') }
  }
  const pick = async () => {
    if (!window.pywebview?.api) { toast('Elegir carpeta funciona dentro de la app de Batea', 'error'); return }
    const p = await window.pywebview.api.pick_folder()
    if (p) void search([p])
  }
  const ignore = async (folder: string) => {
    const name = parts(folder).slice(-1)[0]
    if (!window.confirm(`¿Sacar “${name}” de Batea? Sus temas salen y no se vuelve a revisar la carpeta (los que ya etiquetaste quedan ocultos).`)) return
    try {
      const r = await api.ignoreFolder(folder)
      toast(`“${name}” ignorada${r.ocultos ? `. ${r.ocultos} con datos tuyos quedaron ocultos` : ''}`)
      await loadMeta(); bump(); void refresh()
    } catch (e) { toast((e as Error).message, 'error') }
  }
  const unignore = async (folder: string) => {
    try { trackJob(await api.unignoreFolder(folder)); void refresh() } catch (e) { toast((e as Error).message, 'error') }
  }

  const last = st?.last

  return (
    <div className="card">
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 12 }}>
        <h3>Carpetas</h3>
        <div style={{ flex: 1 }} />
        <button className="btn" onClick={pick}><IconFolder size={14} /> Traer una carpeta…</button>
        <button className="btn primary" disabled={!!searching} onClick={() => search()} title="Busca temas de 2 minutos o más en tu Mac y tus discos. Saltea samples, loops y lo que ya está en tus programas."><IconSearch size={15} /> Buscar ahora</button>
      </div>
      
      {searching ? (
        <div className="job" style={{ background: 'var(--bg-2)' }}>
          <div className="ellipsis">{searching.message || 'Buscando…'}</div>
          {!last && <div className="muted note">La primera vez tarda unos minutos.</div>}
          <div className="bar"><i style={{ ['--p' as string]: searching.progress }} /></div>
        </div>
      ) : last ? (
        <div className="fm-status" title={`Última búsqueda: ${new Date(last.fecha).toLocaleString('es-AR', { dateStyle: 'long', timeStyle: 'short' })}${st?.copies ? `\n${st.copies.toLocaleString('es-AR')} ya estaban en rekordbox` : ''}`}>
          <Meta icon={<IconClock size={14} />}>Buscado {ago(last.fecha)}</Meta>
          {last.nuevos
            ? <Pill tone="info" icon={<IconSync size={13} />}>{last.nuevos} {last.nuevos === 1 ? 'nuevo' : 'nuevos'}</Pill>
            : <Pill tone="ok" icon={<IconCircleCheck size={13} />}>Nada nuevo</Pill>}
          {last.movidos ? <Pill title="Cambiaron de lugar en el disco">{last.movidos} {last.movidos === 1 ? 'movido' : 'movidos'}</Pill> : null}
        </div>
      ) : (
        <div className="fm-status"><Meta icon={<IconClock size={14} />}>Todavía no buscaste</Meta></div>
      )}
      {analyzing && !searching && (
        <div className="job" style={{ background: 'var(--bg-2)' }}>
          <div className="ellipsis">Analizando BPM, tono y energía…</div>
          <div className="bar"><i style={{ ['--p' as string]: analyzing.progress }} /></div>
        </div>
      )}

      {st && st.folders.length > 0 && (
        <div className="fm-list">
          <div className="fm-head"><span className="fm-name">Carpeta</span><span className="fm-n">Temas</span><span className="fm-st" /><span className="fm-qs" /></div>
          {group(st.folders).map((g) => <GroupRow key={g.top} g={g} onIgnore={ignore} />)}
        </div>
      )}
      {st && st.folders.length > 0 && (
        <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
          <button className="btn sm" onClick={() => go('crate', 'local')}>Ver los temas</button>
        </div>
      )}

      {st && st.ignored.length > 0 && (
        <div>
          <button className="btn sm ghost" onClick={() => setShowIgnored(!showIgnored)}>
            {showIgnored ? 'Ocultar' : 'Ver'} carpetas ignoradas ({st.ignored.length})
          </button>
          {showIgnored && (
            <div className="fm-list" style={{ marginTop: 8 }}>
              {st.ignored.map((f) => {
                const p = parts(f)
                return (
                  <div className="fm-row" key={f} title={f}>
                    <IconFolder size={15} />
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div className="ellipsis" style={{ fontWeight: 600 }}>{p[p.length - 1]}</div>
                      <Source parts={p.slice(0, -1)} />
                    </div>
                    <button className="btn sm" onClick={() => unignore(f)}>Volver a incluir</button>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
