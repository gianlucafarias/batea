import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, type AudioExportResult } from '../../api'
import { useAudioExport, usePlayer } from '../../store'
import { fmtTime } from '../../util'
import { Pill, Stat, Stats } from '../meta'
import { exportAudio, exportBytes, trackLabel, type AudioExportSource, type ExportProgress, type ExportSettings } from './audioExport'
import './audioExport.css'

const PROFILES = {
  upload: { label: 'Para subir', format: 'wav', bits: 24, rate: 44100, limiter: true },
  car: { label: 'Para el auto', format: 'mp3', bits: 16, rate: 44100, limiter: true },
  master: { label: 'Para masterizar', format: 'wav', bits: 24, rate: 48000, limiter: false },
} as const

type Profile = keyof typeof PROFILES
const FORMATS = { wav: 'WAV', aiff: 'AIFF', flac: 'FLAC', mp3: 'MP3, 320 kbps' } as const
const MB = new Intl.NumberFormat('es-AR', { maximumFractionDigits: 1 })

export function AudioExportButton({ source, onStart, disabled, title }: {
  source: () => AudioExportSource
  onStart?: () => void
  disabled?: boolean
  title?: string
}) {
  const [selected, setSelected] = useState<AudioExportSource | null>(null)
  const running = useAudioExport((s) => s.running)
  return <>
    <button type="button" className="btn ghost sm" disabled={disabled || running} title={title} onClick={() => setSelected(source())}>
      Exportar audio
    </button>
    {selected && <AudioExportDialog source={selected} onStart={onStart} onClose={() => setSelected(null)} />}
  </>
}

function AudioExportDialog({ source, onStart, onClose }: { source: AudioExportSource; onStart?: () => void; onClose: () => void }) {
  const [file, setFile] = useState<ExportSettings>(() => ({
    folder: source.kind === 'set' ? '~/Music/Batea/Sets' : '~/Music/Batea/Mezclas',
    name: source.name, format: 'wav', bits: 24, rate: 44100, limiter: source.defaultLimiter ?? true, artist: '',
  }))
  const [profile, setProfile] = useState<Profile | ''>(source.defaultLimiter === false ? '' : 'upload')
  const [progress, setProgress] = useState<ExportProgress | null>(null)
  const [canceling, setCanceling] = useState(false)
  const [result, setResult] = useState<(AudioExportResult & { job: string }) | null>(null)
  const [error, setError] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)
  const active = useRef<AbortController | null>(null)
  const live = useRef(true)
  const { timeline: tl } = source

  useLayoutEffect(() => {
    const el = dialog.current
    el?.showModal()
    return () => el?.close()
  }, [])
  useEffect(() => {
    live.current = true
    return () => { live.current = false; active.current?.abort() }
  }, [])

  const setOption = (patch: Partial<ExportSettings>) => {
    setFile((old) => ({ ...old, ...patch }))
    setProfile('')
  }
  const chooseProfile = (value: Profile | '') => {
    if (!value) return
    setProfile(value)
    const { format, bits, rate, limiter } = PROFILES[value]
    setFile((old) => ({ ...old, format, bits, rate, limiter }))
  }
  const chooseFolder = async () => {
    try {
      const folder = await window.pywebview?.api.pick_folder()
      if (folder) setFile((old) => ({ ...old, folder }))
    } catch { setError('No pude abrir el selector de carpetas.') }
  }
  const cancel = () => {
    if (active.current) {
      setCanceling(true)
      active.current.abort()
    } else onClose()
  }
  const go = async () => {
    if (active.current || useAudioExport.getState().running || !tl.apps.length) return
    const controller = new AbortController()
    active.current = controller
    useAudioExport.setState({ running: true })
    setProgress({ percent: 0, track: 1, tracks: tl.apps.length })
    setError('')
    try {
      usePlayer.getState().stop()
      onStart?.()
      const done = await exportAudio(source, file, controller.signal, (p) => { if (live.current) setProgress(p) })
      if (live.current) setResult(done)
    } catch (exc) {
      if (live.current && !(exc instanceof DOMException && exc.name === 'AbortError')) {
        setError(exc instanceof Error ? exc.message : 'No pude exportar el audio.')
      }
    } finally {
      active.current = null
      useAudioExport.setState({ running: false })
      if (live.current) { setProgress(null); setCanceling(false) }
    }
  }
  const reveal = async () => {
    if (!result) return
    try { await api.revealAudioExport(result.job) }
    catch (exc) { setError(exc instanceof Error ? exc.message : 'No pude mostrar el archivo en Finder.') }
  }

  const skipped = tl.skipped.flatMap((s) => {
    if (s.reason === 'same_track') return []
    const item = tl.input.items.find((it) => it.occ === s.occ)
    return item ? [{ ...s, label: trackLabel(item) }] : []
  })
  const size = exportBytes(tl, file) / 1_000_000
  const sizeNum = MB.format(size >= 1000 ? size / 1000 : size)
  const sizeUnit = size >= 1000 ? 'GB' : 'MB'
  const extension = `.${file.format}`

  return <dialog ref={dialog} className="modal audio-export" aria-labelledby="audio-export-title"
    onCancel={(e) => { e.preventDefault(); cancel() }} onKeyDown={(e) => e.stopPropagation()}>
    <header>
      <h2 id="audio-export-title">{source.kind === 'set' ? 'Exportar audio del set' : 'Exportar mezcla'}</h2>
      <p className="muted">{source.kind === 'set'
        ? `El set completo va a ${MB.format(tl.bpm)} BPM. Incluye la lista de temas con tiempos.`
        : 'De A a B, con tu mezcla.'}</p>
    </header>
    {progress ? <>
      <div className="audio-export-progress" role="status">
        <p>{canceling ? 'Cancelando…' : <Stats><Stat n={`${progress.percent} %`} unit="exportado" /><Stat n={progress.track} unit={`de ${progress.tracks} temas`} /></Stats>}</p>
        <progress value={progress.percent} max={100} aria-label="Progreso de exportación" />
        <p className="muted">La reproducción está pausada mientras exportás.</p>
      </div>
      <div className="audio-export-actions">
        <button type="button" className="btn" disabled={canceling || progress.percent === 100} onClick={cancel}>Cancelar</button>
      </div>
    </> : result ? <>
      <div role="status">
        <p>Audio exportado.</p>
        <p className="muted audio-export-path">{result.path}</p>
      </div>
      <div className="audio-export-actions">
        <button type="button" className="btn ghost" onClick={onClose}>Cerrar</button>
        <button type="button" className="btn primary" onClick={() => void reveal()}>Mostrar en Finder</button>
      </div>
    </> : <form onSubmit={(e) => { e.preventDefault(); void go() }}>
      {source.syncNotice && <p className="audio-export-notice">B se va a exportar sincronizado con A.</p>}
      {(skipped.length > 0 || (source.kind === 'set' && tl.stretched.length > 0)) && <div className="audio-export-notice">
        {source.kind === 'set' && tl.stretched.length > 0 && <div>
          <strong>Muy estirados (más de 5 BPM)</strong>
          <ul>{tl.stretched.map((index) => <li key={index}>{trackLabel(tl.apps[index].item)}</li>)}</ul>
        </div>}
        {skipped.length > 0 && <div>
          <strong>Se van a saltear</strong>
          <ul>{skipped.map((s) => <li key={s.occ}><span>{s.label}</span> <Pill tone="warn">{s.reason === 'offline' ? 'Sin conexión' : 'Sin grilla'}</Pill></li>)}</ul>
        </div>}
      </div>}
      <div className="audio-export-file">
        <label className="audio-export-field">
          <span>Nombre del archivo</span>
          <span className="audio-export-input"><input required maxLength={250} value={file.name}
            onChange={(e) => setFile({ ...file, name: e.target.value })} /><span className="num muted">{extension}</span></span>
        </label>
        <div className="audio-export-folder">
          <label className="audio-export-field">Carpeta
            <input required value={file.folder} onChange={(e) => setFile({ ...file, folder: e.target.value })} />
          </label>
          {window.pywebview?.api.pick_folder && <button type="button" className="btn sm" onClick={() => void chooseFolder()}>Elegir…</button>}
        </div>
        <label className="audio-export-field">Artista (opcional)
          <input maxLength={512} value={file.artist} onChange={(e) => setFile({ ...file, artist: e.target.value })} />
        </label>
      </div>
      <div className="audio-export-options">
        <label className="audio-export-field">Perfil
          <select value={profile} onChange={(e) => chooseProfile(e.target.value as Profile | '')}>
            <option value="" disabled>Personalizado</option>
            {Object.entries(PROFILES).map(([id, { label }]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label className="audio-export-field">Formato
          <select value={file.format} onChange={(e) => setOption({ format: e.target.value as ExportSettings['format'] })}>
            {Object.entries(FORMATS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label className="audio-export-field">Frecuencia
          <select value={file.rate} onChange={(e) => setOption({ rate: Number(e.target.value) as ExportSettings['rate'] })}>
            <option value={44100}>44,1 kHz</option><option value={48000}>48 kHz</option>
          </select>
        </label>
        {file.format !== 'mp3' && <label className="audio-export-field">Profundidad
          <select value={file.bits} onChange={(e) => setOption({ bits: Number(e.target.value) as ExportSettings['bits'] })}>
            <option value={16}>16 bit</option><option value={24}>24 bit</option>
          </select>
        </label>}
      </div>
      <div className="audio-export-summary">
        <label className="ce-check"><input type="checkbox" checked={file.limiter}
          onChange={(e) => setOption({ limiter: e.target.checked })} /> Limitador</label>
        <Stats><Stat n={fmtTime(tl.total)} unit="de audio" /><Stat n={sizeNum} unit={`${sizeUnit} aprox.`} title="Tamaño estimado" /></Stats>
      </div>
      <div className="audio-export-actions">
        <button type="button" className="btn ghost" onClick={onClose}>Cancelar</button>
        <button type="submit" className="btn primary" disabled={!file.name.trim() || !file.folder.trim()}>Exportar</button>
      </div>
    </form>}
    {error && <p className="audio-export-notice" role="alert">{error}</p>}
  </dialog>
}
