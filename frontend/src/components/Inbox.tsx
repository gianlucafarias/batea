import { Chip, HeadMeta, Meta, Pill, Stat } from './meta'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import type { KeyStatus, Track } from '../types'
import { IconDrive, IconExport, IconList, IconMusic, IconSettings, IconSpark, IconSync } from './icons'
import { FoundMusic } from './FoundMusic'
import { QualitySummaryCard } from './QualitySummary'
import { ListView, sortTracks, type SortKey } from './ListView'
import { equipo } from '../plataforma'

export function Inbox() {
  const { status, jobs, trackJob, toast, libraryVersion, setExportOpen, setSourcesOpen } = useApp()
  const [ks, setKs] = useState<KeyStatus | null>(null)
  const keyJob = jobs.find((j) => j.kind === 'keys' && j.status === 'running')
  const [local, setLocal] = useState<Track[]>([])
  const [sort, setSort] = useState<[SortKey, 1 | -1]>(['date_added', -1])

  useEffect(() => { api.tracks('local').then(setLocal).catch(() => {}) }, [libraryVersion])
  useEffect(() => { api.keyStatus().then(setKs).catch(() => {}) }, [libraryVersion])
  const [grad, setGrad] = useState<Awaited<ReturnType<typeof api.gradual>> | null>(null)
  const refresh = () => { api.gradual().then(setGrad).catch(() => {}) }
  const gradJob = jobs.find((j) => j.kind === 'reanalyze' && j.status === 'running')
  useEffect(refresh, [libraryVersion, gradJob?.id])
  useEffect(() => {
    if (!gradJob) return
    const t = window.setInterval(refresh, 3000)
    return () => window.clearInterval(t)
  }, [gradJob?.id])               // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      <header className="viewhead">
        <div>
          <h1>Analizar e importar</h1>
          <div className="sub"><HeadMeta><Chip icon={<IconList size={13} />} n={(status?.local ?? 0).toLocaleString('es-AR')} unit={status?.local === 1 ? 'tema en tus carpetas' : 'temas en tus carpetas'} /></HeadMeta></div>
        </div>
        <div className="spacer" />
        <button className="btn" onClick={() => setSourcesOpen(true)} title="rekordbox, Traktor, Serato y la búsqueda al abrir Batea"><IconSettings size={15} /> Programas y búsqueda automática</button>
      </header>
      <div className="inbox">
        {!status?.sources && (
          <div className="card">
            <h3>rekordbox</h3>
            <p>
              Batea lee una copia. Nunca escribe en rekordbox.
            </p>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <button className="btn primary" disabled={!status?.rekordbox_found || jobs.some((j) => j.kind === 'sync' && j.status === 'running')} onClick={async () => trackJob(await api.sync())}>
                <IconSync size={14} /> Sincronizar ahora
              </button>
              <span className="muted note">{status?.rekordbox_found ? `Última: ${status.last_sync ? new Date(status.last_sync).toLocaleString('es-AR') : 'nunca'}` : `No encontré rekordbox en esta ${equipo()}`}</span>
            </div>
          </div>
        )}

        {grad && (grad.pending > 0 || gradJob) && (
          <div className="card reanalyze">
            <div className="card-h">
              <h3>Mejorar de a poco</h3>
              <HeadMeta><Chip icon={<IconList size={13} />} n={grad.pending.toLocaleString('es-AR')} unit={grad.pending === 1 ? 'tema con onda y grilla viejas' : 'temas con onda y grilla viejas'} /></HeadMeta>
            </div>
            <p>De a un tema, en segundo plano. Puedes dejarlo activado.</p>
            <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
              {!gradJob && <button className="btn" disabled={!grad.online} onClick={async () => { try { trackJob(await api.gradualStart()); setTimeout(refresh, 600) } catch (e) { toast((e as Error).message, 'error') } }}>Mejorar de a poco</button>}
              {gradJob && <button className="btn" onClick={async () => { await (grad.paused ? api.gradualResume() : api.gradualPause()); refresh() }}>{grad.paused ? 'Seguir' : 'Pausar'}</button>}
              {gradJob && <button className="btn" onClick={async () => { await api.gradualStop(); refresh() }}>Detener</button>}
              {grad.online < grad.pending && <Pill tone="warn" icon={<IconDrive size={12} />} title="Esos temas están en un disco que no está conectado">{(grad.pending - grad.online).toLocaleString('es-AR')} en disco desconectado</Pill>}
            </div>
            {gradJob && (
              <div className="job" style={{ background: 'var(--bg-2)' }}>
                <div style={{ display: 'flex', gap: 10, alignItems: 'center', minWidth: 0 }}>
                  {typeof gradJob.result.total === 'number' && <Stat n={String(gradJob.result.done ?? 0)} unit={`de ${gradJob.result.total}`} />}
                  {typeof gradJob.result.current === 'string' && <Meta icon={<IconMusic size={13} />} title={gradJob.result.current}>{gradJob.result.current.replace(/\.[^.]+$/, '')}</Meta>}
                  {gradJob.message && gradJob.message !== 'Re-analizando' && <Pill tone="warn">{gradJob.message}</Pill>}
                </div>
                <div className="bar"><i style={{ ['--p' as string]: gradJob.progress }} /></div>
              </div>
            )}
          </div>
        )}

        <FoundMusic />

        <QualitySummaryCard />

        <div className="card">
          <div className="card-h">
            <h3>Completar tonalidades</h3>
            {ks && <HeadMeta><Chip icon={<IconMusic size={13} />} n={(ks.missing - (ks.outdated ?? 0)).toLocaleString('es-AR')} unit={`sin tono de ${ks.total.toLocaleString('es-AR')}`} />{status?.universe && <Chip icon={<IconSpark size={13} />} n={status.universe.name} title="Universo activo" />}</HeadMeta>}
          </div>
          <p title="Si rekordbox analiza el tono (Preferencias → Análisis → KEY), Batea usa ese al sincronizar">
            {ks?.accuracy
              ? <>Batea acierta el <b className="num">{Math.round(ks.accuracy.exact * 100)}%</b> de los tonos.</>
              : 'Para los temas que tu programa de DJ no analizó.'}
          </p>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <button className="btn" disabled={!ks || !ks.missing_online || !!keyJob} onClick={async () => { try { trackJob(await api.keyFill()) } catch (e) { toast((e as Error).message, 'error') } }}>
              {ks?.missing_online ? `Completar ${ks.missing_online.toLocaleString('es-AR')} ${ks.missing_online === 1 ? 'tonalidad' : 'tonalidades'}` : 'Completar tonalidades'}
            </button>
            {keyJob && <button className="btn" onClick={() => api.cancelJob(keyJob.id)}>Detener</button>}
            <span className="muted note">
              {!ks ? '' : ks.missing === 0 ? 'No falta ninguna.' : ks.missing_online === 0 ? 'Los que faltan están en un disco desconectado.'
                : ks.missing_online < ks.missing ? `Otros ${(ks.missing - ks.missing_online).toLocaleString('es-AR')} están en un disco desconectado.` : ''}
              {ks?.estimated ? ` Ya completé ${ks.estimated.toLocaleString('es-AR')}.` : ''}
            </span>
          </div>
          {keyJob && (
            <div className="job" style={{ background: 'var(--bg-2)' }}>
              <div className="ellipsis">{keyJob.message}</div>
              <div className="bar"><i style={{ ['--p' as string]: keyJob.progress }} /></div>
            </div>
          )}
        </div>

        <div className="card tracks-card">
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '0 0 10px' }}>
            <h3>Temas</h3>
            <HeadMeta><Chip icon={<IconList size={13} />} n={local.length.toLocaleString('es-AR')} /></HeadMeta>
            <div style={{ flex: 1 }} />
            {local.length > 0 && <button className="btn sm" onClick={() => setExportOpen(true)}><IconExport size={14} /> Exportar…</button>}
          </div>
          {local.length ? (
            <div style={{ height: Math.min(520, 34 + local.length * 40), display: 'flex' }}>
              <ListView tracks={sortTracks(local, sort[0], sort[1])} sort={sort} onSort={setSort} />
            </div>
          ) : (
            <div className="empty" style={{ padding: '24px 20px 32px' }}>Nada todavía</div>
          )}
        </div>
      </div>
    </>
  )
}
