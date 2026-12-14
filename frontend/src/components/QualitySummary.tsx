import { Chip, HeadMeta, Pill } from './meta'
import { IconAlert, IconAudio, IconCheck, IconSpark } from './icons'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import type { QualitySummary } from '../types'

const BANDS: { key: keyof QualitySummary['grades']; label: string; color: string }[] = [
  { key: 'excelente', label: 'Lista para el club', color: 'var(--ok)' },
  { key: 'bien', label: 'Bien', color: 'color-mix(in srgb, var(--ok) 55%, var(--text-2))' },
  { key: 'aceptable', label: 'Aceptable', color: 'var(--warn)' },
  { key: 'floja', label: 'Floja', color: 'var(--danger)' },
  { key: 'mala', label: 'Mala', color: 'color-mix(in srgb, var(--danger) 60%, var(--bg))' },
]

const n = (v: number) => v.toLocaleString('es-AR')

/** Tarjeta de "Analizar e importar": cómo está la calidad de los archivos de la librería. */
export function QualitySummaryCard() {
  const { jobs, trackJob, toast, libraryVersion, go, loadMeta } = useApp()
  const [s, setS] = useState<QualitySummary | null>(null)
  const scanning = jobs.some((j) => j.kind === 'quality_scan' && j.status === 'running')
  useEffect(() => { if (!scanning) api.qualitySummary().then(setS).catch(() => {}) }, [libraryVersion, scanning])
  useEffect(() => { if (!scanning) void loadMeta() }, [scanning]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!s) return null
  const low = (s.grades.floja ?? 0) + (s.grades.mala ?? 0)

  return (
    <div className="card qsum">
      <div className="card-h">
        <h3>Calidad para el club</h3>
        {s.rated > 0 && <HeadMeta><Chip icon={<IconCheck size={13} />} n={n(s.rated)} unit={`de ${n(s.total)} con nota`} /><Chip icon={<IconAudio size={13} />} n={n(s.listened)} unit="analizados" />{s.universe && <Chip icon={<IconSpark size={13} />} n={s.universe} title="Universo activo" />}</HeadMeta>}
      </div>
      {s.rated > 0 && (
        <>
          <div className="qsum-bar" role="img" aria-label={BANDS.map((b) => `${b.label}: ${s.grades[b.key] ?? 0}`).join(', ')}>
            {BANDS.map((b) => (s.grades[b.key] ? <i key={b.key} style={{ flexGrow: s.grades[b.key], background: b.color }} title={`${b.label}: ${n(s.grades[b.key] ?? 0)}`} /> : null))}
          </div>
          <div className="qsum-legend">
            {BANDS.map((b) => (
              <span key={b.key}><i style={{ background: b.color }} />{b.label} <b className="num">{n(s.grades[b.key] ?? 0)}</b></span>
            ))}
          </div>
          {(s.flags.cdj > 0 || s.flags.inflado > 0 || s.flags.recodificado > 0) && (
            <p className="qsum-flags">
              {s.flags.cdj > 0 && <Pill tone="warn" icon={<IconAlert size={13} />}>{n(s.flags.cdj)} no cargan en un CDJ</Pill>}
              {s.flags.inflado > 0 && <Pill tone="warn" icon={<IconAlert size={13} />}>{n(s.flags.inflado)} WAV/FLAC inflados</Pill>}
              {s.flags.recodificado > 0 && <Pill tone="warn" icon={<IconAlert size={13} />}>{n(s.flags.recodificado)} MP3 recodificados</Pill>}
            </p>
          )}
        </>
      )}
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <button className="btn" disabled={scanning} onClick={async () => {
          try { trackJob(await api.qualityScan()) } catch (e) { toast((e as Error).message, 'error') }
        }}>{scanning ? 'Revisando…' : s.rated ? 'Actualizar las fichas' : 'Revisar las fichas de toda la librería'}</button>
        {low > 0 && <button className="btn" onClick={() => go('crate', 'quality_low')}>Ver los {n(low)} flojos</button>}
      </div>
    </div>
  )
}
