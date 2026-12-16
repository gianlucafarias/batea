import type { Crate, DiscoverState, FolderNode, EditorCrate, Filters, Grid, Job, KeyStatus, Recommendation, StyleProfile, Tag, Track, TrackDetail, UniverseList, Waveform } from './types'
import type { PassInfo } from './lib/setAnalysis'
import type { AnalysisProgress, QualityReport, QualitySummary, SessionStats, SetPlan, Suggestion } from './types'

/** Pedido que llegó desde afuera: un link batea:// o un aviso del MCP */
export interface OpenTarget { kind: 'tema' | 'caja' | 'carpeta' | 'artista' | 'refresh'; value?: string; play?: boolean }

export interface AgentInfo {
  id: string; name: string; note: string; file: string; installed: boolean
  status: 'on' | 'off' | 'stale' | 'missing'
}
export interface AgentList { agents: AgentInfo[]; manual: unknown; ready: boolean }

class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

export interface AudioExportStart {
  folder: string
  name: string
  format: 'wav' | 'aiff' | 'flac' | 'mp3'
  bits: 16 | 24
  rate: 44100 | 48000
  frames: number
  title: string
  artist?: string
  tracklist?: string
}
export interface AudioExportResult { path: string; tracklist: string | null }

const AUDIO_EXPORT = '/api/export/audio'

export type ExportTargetId = 'rekordbox' | 'traktor' | 'serato' | 'm3u'
export interface ExportTarget {
  id: ExportTargetId; label: string; available: boolean; reason: string | null
  format: 'XML' | 'NML' | 'M3U8'; carries: string[]; loses: string[]; how_to_load: string
}
export interface ExportResult {
  ok: boolean; target: ExportTargetId; path: string; files: string[]; tracks: number; missing: number; warnings: string[]
  /** cajas exportadas antes que se volvieron a escribir en el mismo archivo (rekordbox) */
  kept?: number
  /** con cues: temas que llevaron cues y cuántas no se pudieron llevar */
  cue_tracks?: number
  /** temas de rekordbox sin grilla exacta (todavía no se trajo su XML) */
  grid_missing?: number
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = j.detail || msg
    } catch { /* sin cuerpo */ }
    throw new ApiError(msg, res.status)
  }
  return res.json()
}

const get = <T,>(u: string) => req<T>('GET', u)
const post = <T,>(u: string, b?: unknown) => req<T>('POST', u, b ?? {})
const put = <T,>(u: string, b: unknown) => req<T>('PUT', u, b)
const patch = <T,>(u: string, b: unknown) => req<T>('PATCH', u, b)
const del = <T,>(u: string) => req<T>('DELETE', u)

export function filtersToQuery(f: Filters): string {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) {
    if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue
    p.set(k, Array.isArray(v) ? v.join(',') : String(v))
  }
  return p.toString()
}

export interface UpdateInfo {
  current: string
  latest: string | null
  min_version: string | null
  update_available: boolean
  must_update: boolean
  notes: string
  page: string
  download: string | null
  online: boolean | null
  /** cuándo se leyó por última vez la información de GitHub (segundos desde 1970), si alguna vez */
  checked_at?: number | null
  /** se puede bajar e instalar desde adentro (app empaquetada, en una carpeta con permiso) */
  can_install?: boolean
  install_blocked?: string | null
}

export interface UpdateState {
  state: 'idle' | 'downloading' | 'verifying' | 'staging' | 'ready' | 'error'
  progress: number
  message: string
  version: string | null
  error: string | null
  /** si falló o no se puede instalar solo: ofrecer la descarga a mano */
  manual: boolean
}

export interface BuildInfo { version: string; arch: string; fingerprint: string; built_at: string | null }

export interface CueDto {
  kind: 'memory' | 'hot' | 'loop'
  slot: number | null              // 0..7 = pad A..H
  start_ms: number
  end_ms: number | null
  name: string | null
  rgb: [number, number, number] | null
}
export interface CuesInfo {
  source: 'batea' | 'rekordbox-xml' | 'rekordbox' | 'none'
  cues: CueDto[]
  has_rekordbox: boolean
  from_rekordbox: boolean
  /** primer tramo de la grilla de rekordbox (o la de su archivo de análisis) */
  grid: { inizio: string; bpm: string; metro: string; battito: string }[]
  user_grid: { inizio: number; bpm: number; battito: number } | null
}

export interface CuesStatus {
  xml: { product: string | null; tracks: number; with_grid: number; with_cues: number; cues: number; path: string } | null
  mirror: { cues: number; tracks: number }
}
export interface CuesImport {
  product: string | null; tracks: number; with_grid: number; with_cues: number; not_found: number; cues: number
  mapping: { compared: number; unexpected: Record<string, number>; ok: boolean }
}

export interface Status {
  version?: BuildInfo
  tracks: number
  library_tracks: number
  universe: { id: number; name: string } | null
  inbox: number
  local: number
  rekordbox_found: boolean
  rekordbox_dir: string
  last_sync: string | null
  welcome_done: boolean
  autodiscover: boolean
  export_path: string
  jobs: Job[]
  sources?: LibrarySource[]
}

export interface LibrarySource {
  kind: string
  label: string
  short: string
  found: boolean
  enabled: boolean
  version: string | null
  detail: string | null
  app_running: boolean
  last_sync: string | null
  track_count: number | null
  locations: { path: string; version: string | null; volume: string | null; modified: number | string | null }[]
}

export type LiveApp = 'auto' | 'rekordbox' | 'serato' | 'traktor'
export interface LiveSettings { enabled: boolean; app: LiveApp }

export interface TraktorBroadcast {
  enabled: boolean
  port: number
  mount: string
  password: string
  connected: boolean
  last: { artist: string; title: string; at: number } | null
  error: string | null
}

export interface TrackSource {
  source: string
  label: string
  bpm: number | null
  key_camelot: string | null
  key_raw: string | null
  rating: number | null
  play_count: number | null
  cues_count: number | null
  date_added: string | null
  last_played: string | null
  synced_at: string | null
}

export interface SetupPlan {
  sources: string[]
  search: 'none' | 'all' | 'folder'
  path: string | null
}

interface SetupResult { jobs?: Job[]; sync?: Job; discover?: Job }

export const api = {
  status: () => get<Status>('/api/status'),
  update: (force = false) => get<UpdateInfo>(`/api/update${force ? '?force=true' : ''}`),
  updateState: () => get<UpdateState>('/api/update/state'),
  updateInstall: () => post<UpdateState>('/api/update/install'),
  updateRestart: () => post<{ restarting: boolean }>('/api/update/restart'),
  openUpdate: () => post<{ opened: string }>('/api/update/open'),
  jobs: () => get<Job[]>('/api/jobs'),
  welcomeDone: () => post('/api/welcome/done'),
  setup: (plan: SetupPlan) => post<SetupResult>('/api/setup', plan),
  setupLegacy: ({ sources, search, path }: SetupPlan) =>
    post<SetupResult>('/api/setup', { rekordbox: sources.includes('rekordbox'), search, path }),
  sources: () => get<{ sources: LibrarySource[] }>('/api/sources'),
  liveSettings: () => get<LiveSettings>('/api/live/settings'),
  setLiveSettings: (patch: Partial<LiveSettings>) => post<LiveSettings>('/api/live/settings', patch),
  traktorBroadcast: () => get<TraktorBroadcast>('/api/live/traktor-broadcast'),
  setTraktorBroadcast: (enabled: boolean, port?: number) =>
    post<TraktorBroadcast>('/api/live/traktor-broadcast', { enabled, port }),
  syncSource: (kind: string) => post<Job>(`/api/sources/${encodeURIComponent(kind)}/sync`),
  syncAllSources: () => post<{ jobs: Job[] }>('/api/sources/sync-all'),
  setSourceEnabled: (kind: string, enabled: boolean) =>
    post<{ ok: boolean; kind: string; enabled: boolean }>(`/api/sources/${encodeURIComponent(kind)}/enabled`, { enabled }),
  setSourceLocation: (kind: string, path: string) =>
    post<LibrarySource>(`/api/sources/${encodeURIComponent(kind)}/location`, { path }),
  setAutodiscover: (enabled: boolean) => post<{ autodiscover: boolean }>('/api/autodiscover', { enabled }),
  cancelJob: (id: string) => post(`/api/jobs/${id}/cancel`),
  sync: () => post<Job>('/api/sync/rekordbox'),

  crates: () => get<{ virtual: Crate[]; crates: Crate[] }>('/api/crates'),
  // [id, title, artist, key, bpm, has_art]
  previews: () => get<Record<string, [number, string | null, string | null, string | null, number | null, number][]>>('/api/crates/previews'),
  createCrate: (name: string, opts: { query?: Filters; track_ids?: number[]; parent_id?: number } = {}) =>
    post<{ id: number }>('/api/crates', { name, ...opts }),
  createFolder: (name: string) => post<{ id: number }>('/api/crates', { name, kind: 'folder' }),
  patchCrate: (id: number | string, b: { name?: string; hidden?: boolean; query?: Filters; parent_id?: number | null }) => patch(`/api/crates/${id}`, b),
  duplicateCrate: (id: number | string) => post<{ id: number }>(`/api/crates/${id}/duplicate`),
  orderCrates: (ids: number[]) => put('/api/crate-order', { ids }),
  deleteCrate: (id: number | string) => del(`/api/crates/${id}`),
  addToCrate: (id: number | string, track_ids: number[]) => post(`/api/crates/${id}/tracks`, { track_ids }),
  removeFromCrate: (id: number | string, tid: number) => del(`/api/crates/${id}/tracks/${tid}`),

  tracks: (crate: string | number | null, f: Filters = {}) =>
    get<Track[]>(`/api/tracks?${filtersToQuery({ ...(crate != null ? { crate: String(crate) } : {}), ...f } as Filters)}`),
  track: (id: number) => get<TrackDetail>(`/api/tracks/${id}`),
  trackSources: (id: number) => get<{ sources: TrackSource[] }>(`/api/tracks/${id}/sources`),
  openPending: () => get<OpenTarget[]>('/api/open/pending'),
  agents: () => get<AgentList>('/api/agents'),
  setAgent: (id: string, connected: boolean) => post<AgentList>(`/api/agents/${id}`, { connected }),
  testAgents: () => post<{ ok: boolean; message: string }>('/api/agents-test'),
  patchTrack: (id: number, b: Record<string, unknown>) => patch<TrackDetail>(`/api/tracks/${id}`, b),
  waveform: (id: number, cols?: number) => get<Waveform>(`/api/tracks/${id}/waveform${cols ? `?cols=${cols}` : ''}`),
  /** Waveform de alta resolución en binario (ver lib/wave2.ts). 404 (isNotFound) si el tema es anterior al wave2: usar `waveform`. */
  wave2: async (id: number, level?: number): Promise<ArrayBuffer> => {
    const res = await fetch(`/api/tracks/${id}/wave2${level === undefined ? '' : `?level=${level}`}`)
    if (!res.ok) {
      const data = await res.json().catch(() => null)
      throw new ApiError(data?.detail ?? res.statusText, res.status)
    }
    return res.arrayBuffer()
  },
  grid: (id: number) => get<Grid>(`/api/tracks/${id}/grid`),
  batch: (track_ids: number[], b: Record<string, unknown>) => post('/api/tracks/batch', { track_ids, ...b }),
  recommendations: (id: number, crate?: string | number | null) =>
    get<{ items: Recommendation[]; profile: StyleProfile }>(`/api/tracks/${id}/recommendations?limit=16${crate ? `&crate=${crate}` : ''}`),
  reveal: (id: number) => post(`/api/tracks/${id}/reveal`),

  tags: () => get<Tag[]>('/api/tags'),
  createTag: (name: string, category: string, color?: string) => post<Tag>('/api/tags', { name, category, color }),
  deleteTag: (id: number) => del(`/api/tags/${id}`),
  setHotkey: (id: number, hotkey: string) => patch(`/api/tags/${id}`, { hotkey }),
  assignTag: (track_ids: number[], tag_id: number, on: boolean) => post('/api/tags/assign', { track_ids, tag_id, on }),

  relate: (a: number, b: number, kind: string, note?: string) => post('/api/relations', { a, b, kind, note }),
  unrelate: (id: number) => del(`/api/relations/${id}`),
  setSuggest: (prev: number | null, next: number | null, exclude: number[]) =>
    post<{ items: Suggestion[] }>('/api/set/suggest', { prev, next, exclude }),
  sessionPlays: (id: number | string) => get<{ ids: number[] }>(`/api/sessions/${id}/plays`),
  sessionStats: (year: number | null, allMusic: boolean) =>
    get<SessionStats>(`/api/sessions/stats?${year ? `year=${year}&` : ''}all_music=${allMusic}`),
  setTransitions: (ids: number[]) => post<{ transitions: PassInfo[] }>('/api/set/transitions', { ids }),
  mixSettings: (a: number, b: number) => get<{ saved: Record<string, unknown> | null }>(`/api/mixes/${a}/${b}`),
  saveMixSettings: (a: number, b: number, settings: Record<string, unknown>) => put(`/api/mixes/${a}/${b}`, { settings }),
  deleteMixSettings: (a: number, b: number) => del<{ ok: boolean; deleted: boolean }>(`/api/mixes/${a}/${b}`),
  setPlan: (crateId: number) => get<SetPlan>(`/api/set/${crateId}/plan`),
  reorderCrate: (id: number, trackIds: number[]) => put(`/api/crates/${id}/order`, { track_ids: trackIds }),
  feedback: (seed: number, other: number, good: boolean) => post('/api/feedback', { seed, other, good }),

  map: (crate?: string | number | null) =>
    get<{ points: MapPoint[]; edges: [number, number, string, number][] }>(`/api/map${crate ? `?crate=${crate}` : ''}`),

  universes: () => get<UniverseList>('/api/universes'),
  universeEditor: () => get<EditorCrate[]>('/api/universes/editor'),
  universeCount: (crate_ids: number[]) => post<{ count: number }>('/api/universes/count', { crate_ids }),
  createUniverse: (name: string, crate_ids: number[]) => post<UniverseList>('/api/universes', { name, crate_ids }),
  patchUniverse: (id: number, b: { name?: string; crate_ids?: number[] }) => patch<UniverseList>(`/api/universes/${id}`, b),
  deleteUniverse: (id: number) => del<UniverseList>(`/api/universes/${id}`),
  activateUniverse: (id: number | null) => post<UniverseList>('/api/universes/activate', { id }),

  keyStatus: () => get<KeyStatus>('/api/keys/status'),
  keyFill: () => post<Job>('/api/keys/fill'),
  discover: (paths?: string[]) => post<Job>('/api/discover', paths ? { paths } : {}),
  discoverState: () => get<DiscoverState>('/api/discover'),
  avisoDiscos: () => get<{ aviso: { texto: string } | null }>('/api/discos/aviso'),
  ignoreFolder: (folder: string) => post<{ quitados: number; ocultos: number }>('/api/discover/ignore', { folder }),
  analyzeTracks: (track_ids: number[], quality_track_ids: number[]) => post<Job>('/api/analyze/tracks', { track_ids, quality_track_ids }),
  analyzeQueue: (jobId: string, after: number) => get<AnalysisProgress>(`/api/analyze/queue?job_id=${jobId}&after=${after}`),
  trackQuality: (id: number) => get<{ online: boolean; quality: QualityReport | null }>(`/api/tracks/${id}/quality`),
  qualityPending: (track_ids: number[]) => post<{ count: number }>('/api/quality/pending', { track_ids }),
  qualityListen: (track_ids: number[], again = false, confirmed = false) =>
    post<Job | { count: number }>('/api/quality/listen', { track_ids, again, confirmed }),
  qualityScan: () => post<Job>('/api/quality/scan', {}),
  qualitySummary: () => get<QualitySummary>('/api/quality/summary'),
  /** Re-análisis de a poco (onda de alta resolución y grilla): cuántos temas esperan y si corre uno. */
  gradual: () => get<{ pending: number; online: number; version: number; running: Job | null; paused: boolean }>('/api/analyze/gradual'),
  gradualStart: () => post<Job>('/api/analyze/gradual/start'),
  gradualPause: () => post('/api/analyze/gradual/pause'),
  gradualResume: () => post('/api/analyze/gradual/resume'),
  gradualStop: () => post('/api/analyze/gradual/stop'),
  analyzeOutdated: () => get<{ count: number; online: number; track_ids: number[]; version: number }>('/api/analyze/outdated'),
  folders: () => get<FolderNode[]>('/api/folders'),
  refreshFolder: (folder: string) => post<Job>('/api/folders/refresh', { folder }),
  revealFolder: (folder: string) => post<{ ok: boolean }>('/api/discover/reveal', { folder }),
  unignoreFolder: (folder: string) => post<Job>('/api/discover/unignore', { folder }),

  startAudioExport: (body: AudioExportStart) => post<{ job: string }>(AUDIO_EXPORT, body),
  writeAudioExport: async (job: string, offset: number, pcm: Float32Array<ArrayBuffer>) => {
    const res = await fetch(`${AUDIO_EXPORT}/${job}/chunk?offset=${offset}`, {
      method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: pcm.buffer,
    })
    const data = await res.json().catch(() => null)
    if (!res.ok) throw new ApiError(data?.detail ?? 'No pude escribir el audio.', res.status)
  },
  finishAudioExport: (job: string) => post<AudioExportResult>(`${AUDIO_EXPORT}/${job}/finish`),
  cancelAudioExport: (job: string) => del(`${AUDIO_EXPORT}/${job}`),
  revealAudioExport: (job: string) => post(`${AUDIO_EXPORT}/${job}/reveal`),

  exportRb: (crate_ids: (number | string)[], tags_in_comment: boolean) =>
    post<{ path: string; tracks: number; playlists: number }>('/api/export/rekordbox', { crate_ids, tags_in_comment }),
  exportTargets: () => get<{ targets: ExportTarget[] }>('/api/export/targets'),
  exportTo: (target: ExportTargetId, crate_ids: (number | string)[], tags_in_comment: boolean, keep_previous = true, with_cues = false) =>
    post<ExportResult>('/api/export', { target, crate_ids, tags_in_comment, keep_previous, with_cues }),
  cues: (id: number) => get<CuesInfo>(`/api/tracks/${id}/cues`),
  saveCues: (id: number, cues: CueDto[]) => put(`/api/tracks/${id}/cues`, { cues }),
  saveGrid: (id: number, g: { inizio: number; bpm: number; battito: number }) => put(`/api/tracks/${id}/grid`, g),
  resetGrid: (id: number) => del(`/api/tracks/${id}/grid`),
  resetCues: (id: number) => del(`/api/tracks/${id}/cues`),
  refreshCues: () => post('/api/cues/refresh'),
  cuesStatus: () => get<CuesStatus>('/api/cues/status'),
  importCuesXml: (path: string) => post<CuesImport>('/api/cues/import-xml', { path }),
  revealExport: (path?: string) => post('/api/reveal-export', path ? { path } : undefined),
}

// id, bpm, energy, key, rating, title, artist, plays, online, tags
export type MapPoint = [number, number, number | null, string | null, number, string | null, string | null, number, number, number[]]

export const audioUrl = (id: number) => `/api/tracks/${id}/audio`
export const artUrl = (id: number, size: 's' | 'm' | 'l' = 'm') => `/api/tracks/${id}/artwork?size=${size}`

declare global {
  interface Window {
    pywebview?: { api: { pick_folder: () => Promise<string | null>; pick_file?: () => Promise<string | null> } }
  }
}
