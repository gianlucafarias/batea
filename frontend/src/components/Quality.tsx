import { IconAlert } from './icons'
import { useEffect, useId, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'
import type { QualityItem, QualityReport } from '../types'
import { IconAudio, IconChevron, IconSync } from './icons'

/** Color de la nota: verde lista para el club, ámbar se puede notar, rojo floja. */
function qualityColor(v: number): string {
  if (v >= 9) return 'var(--ok)'
  if (v >= 7.5) return 'color-mix(in srgb, var(--ok) 55%, var(--text-2))'
  if (v >= 6) return 'var(--warn)'
  return 'var(--danger)'
}

const fmtScore = (v: number) => v.toFixed(1).replace('.', ',')
const fmtDb = (v: number, digits = 1) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits).replace('.', ',')}`
const fmtKhz = (hz: number) => fmtScore(hz / 1000).replace(/,0$/, '')
const CODEC: Record<string, string> = { mp3: 'MP3', aac: 'AAC', wav: 'WAV', aiff: 'AIFF', flac: 'FLAC', alac: 'ALAC', vorbis: 'OGG', opus: 'Opus', wma: 'WMA', ape: 'APE', wavpack: 'WavPack' }
const LOSSLESS = new Set(['wav', 'aiff', 'flac', 'alac', 'wavpack', 'ape'])
const OPEN_KEY = 'batea:quality-open'
const pct = (value: number, min: number, max: number) => `${Math.max(0, Math.min(100, (value - min) / (max - min) * 100))}%`

/** Nota chica para listas. Con borde punteado cuando sale solo de la ficha. */
export function QualityBadge({ value, full }: { value: number | null | undefined; full?: number | boolean | null }) {
  if (value == null) return <span className="faint num" title="Sin nota de calidad todavía">–</span>
  return (
    <span className={`qbadge num${full ? '' : ' prov'}`} style={{ ['--q' as string]: qualityColor(value) }}
      title={full ? `Calidad ${fmtScore(value)}/10` : `Calidad ${fmtScore(value)}/10 · provisional: sale de la ficha del archivo`}>
      {fmtScore(value)}
    </span>
  )
}

function QualityRing({ score, provisional }: Pick<QualityReport, 'score' | 'provisional'>) {
  if (score == null) return <span className="faint num" title="Sin nota de calidad todavía">–</span>

  const radius = 19
  const circumference = 2 * Math.PI * radius
  const progress = Math.max(0, Math.min(1, score / 10))
  const value = fmtScore(score)

  return (
    <svg className="q-ring" viewBox="0 0 42 42" width="42" height="42" role="img"
      aria-label={`Calidad ${value} de 10${provisional ? ', sin analizar' : ''}`}
      style={{ color: qualityColor(score) }}>
      <circle className="q-ring-track" cx="21" cy="21" r={radius} />
      <circle className="q-ring-arc" cx="21" cy="21" r={radius} transform="rotate(-90 21 21)"
        strokeDashoffset={circumference * (1 - progress)} strokeLinecap="round"
        style={{ ['--q-ring-length' as string]: circumference }}
        opacity={progress === 0 ? 0 : provisional ? 0.65 : 1} />
      <text className="num" x="21" y="21" textAnchor="middle" dominantBaseline="central">{value}</text>
    </svg>
  )
}

function QualityFile({ info }: { info: QualityReport['info'] }) {
  const codec = info.codec || info.ext
  const lossless = !!codec && LOSSLESS.has(codec)
  return (
    <div className="kv" role="group" aria-label="El archivo">
      <div><span className="eyebrow">Formato</span><span className="v">{codec ? CODEC[codec] ?? codec.toUpperCase() : '–'}</span></div>
      <div>
        <span className="eyebrow">{lossless ? 'Profundidad' : 'Bitrate'}</span>
        <span className="v">
          {lossless
            ? info.bits ? <>{info.bits}<small> bits</small></> : '–'
            : info.kbps ? <>{info.vbr ? '~' : ''}{info.kbps}<small> kbps</small></> : '–'}
        </span>
      </div>
      <div><span className="eyebrow">Muestreo</span><span className="v">{info.sample_rate ? <>{fmtKhz(info.sample_rate)}<small> kHz</small></> : '–'}</span></div>
    </div>
  )
}

function QualitySound({ measure }: { measure: NonNullable<QualityReport['measure']> }) {
  const { lufs, true_peak_db: peak, cutoff_hz: cutoff, hf_extent: extent } = measure
  const hf = cutoff ?? extent
  const lufsInClubRange = lufs != null && lufs >= -9 && lufs <= -6
  const peakLevel = peak != null && peak > 3 ? 'bad' : peak != null && peak > 0 ? 'warn' : 'ok'
  const hfLevel = cutoff != null && cutoff < 19300 ? 'bad' : 'ok'
  return (
    <div className="kv" role="group" aria-label="El sonido">
      <div>
        <span className="eyebrow">Volumen</span>
        <span className="v">{lufs != null ? <>{fmtDb(lufs)}<small> LUFS</small></> : '–'}</span>
        <div className={`q-meter ${lufsInClubRange ? 'q-ok' : 'q-warn'}`} aria-hidden="true">
          <span className="q-band" style={{ left: pct(-9, -16, -2), right: `calc(100% - ${pct(-6, -16, -2)})` }} />
          {lufs != null && <span className="q-marker" style={{ left: pct(lufs, -16, -2) }} />}
        </div>
      </div>
      <div>
        <span className="eyebrow">Pico</span>
        <span className="v">{peak != null ? <>{fmtDb(peak)}<small> dB</small></> : '–'}</span>
        <div className={`q-meter q-${peakLevel}`} aria-hidden="true">
          <span className="q-tick" style={{ left: pct(0, -9, 3) }} />
          {peak != null && <span className="q-marker" style={{ left: pct(peak, -9, 3) }} />}
        </div>
      </div>
      <div>
        <span className="eyebrow">Agudos</span>
        <span className="v">{hf != null ? <><small>hasta </small>{fmtKhz(hf)}<small> kHz</small></> : '–'}</span>
        <div className={`q-meter q-hf q-${hfLevel}`} aria-hidden="true">
          {hf != null && <span className="q-fill" style={{ width: pct(hf, 0, 22000) }} />}
          <span className="q-tick" style={{ left: pct(20000, 0, 22000) }} />
        </div>
      </div>
    </div>
  )
}

function measuredDate(updated: string | null) {
  if (!updated) return null
  // SQLite devuelve CURRENT_TIMESTAMP en UTC, sin sufijo de zona.
  const date = new Date(updated.includes('T') ? updated : updated.replace(' ', 'T') + 'Z')
  return Number.isNaN(date.getTime()) ? null : date.toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit' })
}

/** Un problema en una línea; el texto completo, si es más largo, va en el tooltip. */
function QualityProblem({ item }: { item: QualityItem }) {
  const label = (item.short || item.text).split(' · ')[0]
  const full = `${item.text}${item.delta < 0 ? ` (${fmtDb(item.delta, 2).replace(/0$/, '')} puntos en la nota)` : ''}`
  return (
    <li className={`q-${item.level}`} title={full !== label ? full : undefined}>
      <IconAlert size={14} className="q-ic" />
      <span>{label}</span>
    </li>
  )
}

/** Sección "Calidad para el club" de la ficha del tema. */
export function QualityCard({ trackId, online }: { trackId: number; online: boolean }) {
  const { listenQuality, analysisQueue, libraryVersion } = useApp()
  const qualityPatch = useApp((s) => s.lastPatch?.id === trackId && 'quality' in s.lastPatch ? s.lastPatch : null)
  const [report, setReport] = useState<{ id: number; quality: QualityReport | null }>()
  const [open, setOpen] = useState(() => {
    try { return localStorage.getItem(OPEN_KEY) === '1' } catch { return false }
  })
  const bodyId = useId()

  useEffect(() => {
    let alive = true
    api.trackQuality(trackId)
      .then(({ quality }) => { if (alive) setReport({ id: trackId, quality }) })
      .catch(() => { if (alive) setReport({ id: trackId, quality: null }) })
    return () => { alive = false }
  }, [trackId, libraryVersion, qualityPatch])

  const q = report?.id === trackId ? report.quality : undefined
  if (q === undefined) return null
  if (q === null) {
    return (
      <div className="section">
        <div className="section-h"><span className="eyebrow">Calidad para el club</span></div>
        <span className="faint" style={{ fontSize: 12 }}>{online ? 'No pude leer el archivo.' : 'Conectá el disco para ver la calidad.'}</span>
      </div>
    )
  }

  const now = analysisQueue.now_kind === 'quality' && analysisQueue.now === trackId
  const waiting = !now && analysisQueue.quality_ids.includes(trackId)
  const busy = now || waiting
  // Solo lo que hay que mirar: los problemas, y el silencio (la nota queda vacía).
  const problems = q.items.filter((item) => item.level === 'bad' || item.level === 'warn' || item.key === 'silent')
  const label = q.provisional ? 'Nota provisoria: falta analizar el audio' : q.grade === 'excelente' ? 'Lista' : q.label
  const date = q.provisional ? null : measuredDate(q.updated)
  const rerun = (again: boolean) => void listenQuality([trackId], again)

  const toggle = () => {
    const next = !open
    setOpen(next)
    try { localStorage.setItem(OPEN_KEY, next ? '1' : '0') } catch { /* la ficha sigue funcionando sin almacenamiento */ }
  }

  if (q.provisional) {
    return (
      <div className="section quality">
        <div className="section-h">
          <span className="eyebrow">Calidad para el club</span>
          {online && <button type="button" className="btn sm" disabled={busy} onClick={() => rerun(false)}><IconAudio size={15} /> {now ? 'Analizando…' : waiting ? 'En la fila…' : 'Analizar audio'}</button>}
        </div>
        {problems.length > 0
          ? <ul className="q-items">{problems.map((item) => <QualityProblem key={`${item.key}:${item.text}`} item={item} />)}</ul>
          : null}
      </div>
    )
  }

  return (
    <div className={`section quality${open ? ' open' : ''}`}>
      <div className="q-head">
        {/* El clic en la nota también abre y cierra; con teclado se usa la flecha. */}
        <div className="q-toggle" onClick={toggle}>
          <QualityRing score={q.score} provisional={q.provisional} />
          <span className="q-summary">
            <span className="eyebrow">Calidad para el club</span>
            <span className="q-summary-line">{label}</span>
          </span>
        </div>
        {online && q.provisional && (
          <button type="button" className="btn sm primary" disabled={busy} onClick={() => rerun(false)}>
            <IconAudio size={15} /> {now ? 'Analizando…' : waiting ? 'En la fila…' : 'Analizar'}
          </button>
        )}
        <button type="button" className="q-chevron-btn" aria-expanded={open} aria-controls={bodyId}
          aria-label="Detalles técnicos del archivo" onClick={toggle}>
          <IconChevron size={12} className="q-chevron" aria-hidden="true" />
        </button>
      </div>
      {problems.length > 0 && (
        <ul className="q-items">
          {problems.map((item) => <QualityProblem key={`${item.key}:${item.text}`} item={item} />)}
        </ul>
      )}
      <div id={bodyId} className="q-disclosure" inert={!open}>
        <div className="q-disclosure-inner">
          <div className="q-content">
            <QualityFile info={q.info} />
            {q.measure && <QualitySound measure={q.measure} />}
            {!q.provisional && (
              <div className="section-h q-footer">
                <span>{date ? `Analizado el ${date}` : 'Analizado'}</span>
                {online && (
                  <button type="button" className="btn sm" disabled={busy} onClick={() => rerun(true)}>
                    <IconSync size={14} /> {now ? 'Analizando…' : waiting ? 'En la fila…' : 'Volver a analizar'}
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
