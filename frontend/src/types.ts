export interface Track {
  id: number
  title: string | null
  artist: string | null
  album: string | null
  label: string | null
  genre: string | null
  remixer: string | null
  bpm: number | null
  key: string | null
  duration: number | null
  rating: number
  energy: number | null
  energy_user: number | null
  energy_auto: number | null
  /** energía 1-10 con decimales (percentil en la librería) */
  energy_fine?: number | null
  intro_bars: number | null
  outro_bars: number | null
  breaks: number | null
  date_added: string | null
  play_count: number
  last_played: string | null
  source: string
  sources?: string[]
  color: string | null
  has_art: number
  year: number | null
  filetype: string | null
  bitrate: number | null
  hidden: number
  key_est?: number | null
  reviewed?: number
  /** pending = fuera de rekordbox sin analizar · error = no se pudo leer · rb = rekordbox no lo analizó */
  unanalyzed?: 'pending' | 'error' | 'rb' | null
  /** puntuación de calidad 0-10 (null = sin ficha todavía) */
  quality?: number | null
  /** 1 = la nota incluye una medición de audio; 0 = solo de la ficha del archivo (provisional) */
  quality_full?: number | null
  /** 1 = falta medir según la ficha guardada */
  quality_pending?: number
  tags: number[]
  online: boolean
}

export interface Relation {
  id: number
  a: number
  b: number
  kind: 'mix' | 'similar' | 'mashup' | 'avoid' | 'history'
  source: 'user' | 'history' | `history:${string}` | 'feedback'
  count: number
  note: string | null
  other_id: number
  title: string | null
  artist: string | null
  bpm: number | null
  key: string | null
  energy: number | null
  has_art: number
  direction: 'in' | 'out'
  /** [A, B] de la mezcla guardada con este tema (A sale, B entra), si la hay */
  mix?: [number, number] | null
}

export interface TrackDetail extends Track {
  path: string | null
  notes: string | null
  rb_comment: string | null
  key_raw: string | null
  analyzed: string | null
  rb_id: string | null
  tag_sources: Record<number, 'user' | 'auto' | 'rekordbox'>
  crates: { id: number; name: string; kind: string }[]
  sessions: { id: number; name: string; date: string | null }[]
  relations: Relation[]
}

export interface Tag {
  id: number
  name: string
  category: string
  color: string | null
  source: 'user' | 'rekordbox'
  count: number
  position: number
  hotkey: string | null
}

export interface Crate {
  id: number | string
  name: string
  kind: 'virtual' | 'dir' | 'artist' | 'folder' | 'playlist' | 'smart_rb' | 'session_folder' | 'session' | 'user' | 'smart'
  source?: string
  parent_id?: number | null
  hidden?: number
  date?: string | null
  count: number
  /** orden elegido en la pantalla de Bateas */
  home_position?: number | null
  /** solo cajas propias: nunca exportada · cambió después de exportarla · al día */
  export_state?: 'never' | 'stale' | 'done'
  query?: Filters
}

export interface Filters {
  q?: string
  tags?: number[]
  not_tags?: number[]
  bpm_min?: number
  bpm_max?: number
  energy_min?: number
  energy_max?: number
  keys?: string[]
  key_compat?: string
  rating_min?: number
  source?: string
  in_source?: string
}

export type AnalysisKind = 'music' | 'quality'

export interface AnalysisQueue {
  now: number | null
  now_kind: AnalysisKind | null
  ids: number[]
  quality_ids: number[]
}

export interface AnalysisProgress extends AnalysisQueue {
  job_id: string | null
  completed_count: number
  completed: { kind: AnalysisKind; id: number }[]
}

export interface Job {
  id: string
  kind: string
  label: string
  status: 'queued' | 'running' | 'done' | 'error'
  progress: number
  message: string
  result: Record<string, unknown>
}

export interface Recommendation {
  id: number
  score: number
  reasons: string[]
  /** motivos en frases cortas (historial, playlists compartidas, artista…) */
  why?: string[]
  learned: boolean
  track: Track
}

export interface StyleProfile {
  around_bpm: number | null
  pairs: number
  bpm_tolerance: number
  harmonic_ratio: number | null
  key_weight: number
}

export interface Universe {
  id: number
  name: string
  crate_ids: number[]
  count: number
}

export interface UniverseList {
  active: number | null
  items: Universe[]
  total: number
}

export interface EditorCrate {
  id: number
  name: string
  kind: 'folder' | 'playlist' | 'user'
  parent_id: number | null
  count: number
  bpm: number | null
}

export interface Grid {
  bpm: number | null
  duration: number | null
  downbeats: number[]
  approx: boolean
  /** grilla propia de un análisis anterior (o sin análisis): puede estar corrida y no sincroniza con otro tema */
  stale?: boolean
  intro_bars: number | null
  outro_bars: number | null
}

export interface KeyStatus {
  total: number
  missing: number
  missing_online: number
  /** de los que faltan, cuántos ya tenían un tono estimado con el detector anterior (se recalculan) */
  outdated?: number
  estimated: number
  accuracy: { sample: number; exact: number; compatible: number; date: string } | null
}

export interface FoundFolder { folder: string; count: number; analyzed: number; offline: number; pending_ids: number[] }
export interface DiscoverState {
  folders: FoundFolder[]
  ignored: string[]
  roots: string[]
  equipo?: string   // cómo se llama la carpeta personal ("Tu Mac", "Tu PC")
  copies: number
  samples: number
  last: { fecha: string; nuevos: number; movidos: number; copias: number; samples: number; archivos: number } | null
}

export interface Waveform {
  duration: number
  h: number[]
  low: number[]
  mid: number[]
  high: number[]
  downbeats?: number[]
}

/** Carpeta real del disco con música (p = ruta, n = nombre a mostrar, c = temas adentro). */
export interface FolderNode {
  p: string
  n: string
  c: number
  k?: FolderNode[]
  root?: boolean
  off?: boolean
}

export interface PassFit { key: string; key_ok: boolean; bpm_pct: number | null }

/** Tema que entra entre dos (puente) o en lugar de uno (reemplazo). */
export interface Suggestion {
  id: number
  score: number
  why: string[]
  fit: { from_prev?: PassFit; to_next?: PassFit }
  track: Track
}

export interface StatTrack { id: number; title: string | null; artist: string | null; bpm: number | null; key: string | null; count?: number; last?: string }

export interface SessionStats {
  years: number[]
  year: number | null
  universe: boolean
  summary: {
    sessions: number; tracks: number; plays: number; minutes: number | null; bpm: number | null
    peak_at: number | null; peak_minute: number | null; first: string | null; last: string | null
  }
  typical: { x: number; mid: number | null; lo: number | null; hi: number | null }[]
  curves: number
  months: { month: string; sessions: number; bpm: number | null }[]
  peak_tracks: StatTrack[]
  openers: StatTrack[]
  closers: StatTrack[]
  pairs: { a: StatTrack; b: StatTrack; count: number }[]
  forgotten: StatTrack[]
  sessions: { id: number; name: string; date: string | null; tracks: number; minutes: number; bpm: number | null; energy: number | null; peak: number | null }[]
}

export interface QualityItem {
  level: 'ok' | 'warn' | 'bad' | 'info'
  text: string
  short: string
  /** cuánto resta a la nota (negativo) */
  delta: number
  key: string
}

export interface QualityReport {
  score: number | null
  grade: 'excelente' | 'bien' | 'aceptable' | 'floja' | 'mala' | null
  label: string
  provisional: boolean
  items: QualityItem[]
  info: { codec?: string; ext?: string; kbps?: number | null; sample_rate?: number | null; bits?: number | null; channels?: number | null; vbr?: boolean }
  measure: {
    lufs?: number | null; lra?: number | null; true_peak_db?: number | null; cutoff_hz?: number; hf_extent?: number | null
    clip_runs_min?: number; corr_low?: number | null
  } | null
  updated: string | null
  outdated: boolean
}

export interface QualitySummary {
  total: number
  rated: number
  listened: number
  grades: Partial<Record<NonNullable<QualityReport['grade']>, number>>
  flags: { inflado: number; recodificado: number; cdj: number }
  /** universo activo, si hay: los números son de ese universo */
  universe: string | null
}

/** Plan de «Crear set» (GET /api/set/{crate}/plan): orden real de la caja y una transición por par de temas seguidos. */
export interface SetPlanItem {
  occ: number
  track_id: number
  title: string
  artist: string | null
  bpm: number | null
  key: string | null
  duration: number | null
  online: boolean
  /** disco externo del archivo que falta */
  disk?: string | null
  grid: 'rekordbox' | 'user' | 'analysis' | 'bpm' | 'none'
  bars: number
  intro_bars: number | null
  outro_bars: number | null
}

export interface SetPlanTransition {
  i: number
  a: number
  b: number
  source: 'saved' | 'auto' | 'skip'
  /** guardada: el JSON de la mezcla; automática: igual pero con `automation: null` (se arma con preset()); salteada: null */
  mix: Record<string, unknown> | null
  confidence: 'alta' | 'media' | 'baja' | null
  reasons: string[]
  warnings: string[]
  skip_reason: 'same_track' | 'offline' | 'no_grid' | null
}

export interface SetPlan {
  crate: { id: number; name: string; kind: string; editable: boolean }
  truncated: boolean
  items: SetPlanItem[]
  transitions: SetPlanTransition[]
}
