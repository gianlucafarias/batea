import type { SavedMix } from './components/mixlab/automation'
import { create } from 'zustand'
import { bp } from './lib/bufferPlayer'
import { api, audioUrl, isNotFound, type LibrarySource, type Status, type UpdateInfo } from './api'
import { crateSource, isActiveJob } from './sources'
import type { AnalysisQueue, Crate, Filters, FolderNode, Job, Tag, Track, UniverseList } from './types'
import { qualityEstimate } from './util'

export type SettingsTab = 'programs' | 'prefs' | 'agents' | 'about'

export type View = 'home' | 'crate' | 'map' | 'inbox' | 'tagger' | 'sessions'

export type AnalysisChoice = { music: boolean; quality: boolean }
type AnalysisContext = { musicDisabledReason?: string }
type AnalysisRequest = AnalysisContext & { musicCount: number; qualityCount: number }
type AnalysisPrompt = AnalysisRequest & { resolve: (choice: AnalysisChoice | null) => void }

interface Toast { id: number; text: string; tone?: 'ok' | 'error'; leaving?: boolean; action?: { label: string; run: () => void } }

interface State {
  /** false hasta que el motor contestó por primera vez: mientras tanto se muestra la pantalla de arranque */
  booted: boolean
  bootError: boolean
  /** presentación de bienvenida: 'first' = primera vez (con el progreso de la importación), 'replay' = verla de nuevo */
  welcome: null | 'first' | 'replay'
  setWelcome: (w: null | 'first' | 'replay') => void
  view: View
  crateId: string | null
  selectedId: number | null
  status: Status | null
  update: UpdateInfo | null
  tags: Tag[]
  crates: Crate[]
  virtualCrates: Crate[]
  folders: FolderNode[]
  jobs: Job[]
  toasts: Toast[]
  libraryVersion: number
  exportOpen: boolean
  cueEditorId: number | null
  /** sube cada vez que se guardan cues: las ondas vuelven a pedirlas */
  cueVersion: number
  bumpCues: () => void
  setCueEditor: (id: number | null) => void
  /** cajas que el diálogo de exportar trae marcadas al abrirse (si no, las de la vista actual) */
  exportPreset: string[] | null
  /** recorrido guiado sobre la app (primer uso o botón Ayuda) */
  tour: boolean
  setTour: (v: boolean) => void
  settings: SettingsTab | null
  setSettings: (v: SettingsTab | null) => void
  setSourcesOpen: (v: boolean) => void
  setAgentsOpen: (v: boolean) => void
  ask: { title: string; value: string; resolve: (v: string | null) => void } | null
  lastPatch: (Partial<Track> & { id: number }) | null
  universes: UniverseList | null
  universeEditor: { id: number | null } | null     // null = cerrado; id null = universo nuevo
  tagger: { tracks: Track[]; title: string; back: { view: View; crateId: string | null } } | null
  mix: { a: number; b: number; initial?: SavedMix; override?: boolean } | null
  /** batea (id) con la vista «Crear set» abierta */
  setView: number | null
  mixPicker: number | null                       // tema A para el que se está eligiendo con cuál probar la mezcla
  analysisQueue: AnalysisQueue
  analysisJobId: string | null
  editTrackId: number | null
  setEditTrack: (id: number | null) => void
  filterPreset: { crateId: string; filters: Filters; seq: number } | null
  goFiltered: (crateId: string, filters: Filters) => void
  /** lugares anteriores a los que se llegó con un atajo (artista, compatibles): para "Volver" */
  backStack: { view: View; crateId: string | null; filters: Filters }[]
  viewFilters: Filters
  goBack: () => void
  analyzePrompt: AnalysisPrompt | null
  askAnalyze: (request: AnalysisRequest) => Promise<AnalysisChoice | null>
  analyzeTracks: (musicIds: number[], qualityIds?: number[], context?: AnalysisContext) => Promise<void>
  /** escucha los temas para la puntuación de calidad (misma fila que el análisis) */
  listenQuality: (ids: number[], again?: boolean, emptyMessage?: string) => Promise<void>
  setUniverseEditor: (v: { id: number | null } | null) => void
  activateUniverse: (id: number | null) => Promise<void>
  openTagger: (tracks: Track[], title: string) => void
  closeTagger: () => void
  /** `override`: arranca de `initial` aunque el par tenga una mezcla guardada (ediciones del set sin fijar). */
  openMix: (a: number, b: number, initial?: SavedMix, override?: boolean) => void
  openSet: (crateId: number) => void
  closeSet: () => void
  closeMix: () => void
  openMixPicker: (a: number) => void
  closeMixPicker: () => void
  patchTrack: (p: Partial<Track> & { id: number }) => void

  askText: (title: string, value?: string) => Promise<string | null>
  go: (v: View, crateId?: string | null) => void
  select: (id: number | null) => void
  loadMeta: () => Promise<void>
  refreshSources: () => Promise<void>
  updateSource: (source: LibrarySource) => void
  bump: () => void
  toast: (text: string, tone?: 'ok' | 'error', action?: { label: string; run: () => void }) => void
  setExportOpen: (v: boolean, preset?: string[]) => void
  trackJob: (job: Job) => void
}

const tracked = new Set<string>()
let sourceRevision = 0

async function fetchSources() {
  try { return (await api.sources()).sources } catch (error) {
    if (isNotFound(error)) return undefined
    throw error
  }
}

export const hasMusicWork = ({ analysisQueue }: State) =>
  analysisQueue.now_kind === 'music' || analysisQueue.ids.length > 0

const emptyQueue: AnalysisQueue = { now: null, now_kind: null, ids: [], quality_ids: [] }

/** Actualiza solo los temas que la fila confirma como terminados. */
async function syncQueue(jobId: string, after: number): Promise<number> {
  const next = await api.analyzeQueue(jobId, after).catch(() => null)
  if (!next || next.job_id !== jobId) return after
  const { now, now_kind, ids, quality_ids, completed, completed_count } = next
  useApp.setState({ analysisJobId: jobId, analysisQueue: { now, now_kind, ids, quality_ids } })
  for (const { id, kind } of completed) {
    const t = await api.track(id).catch(() => null)
    if (!t) continue
    const patch = useApp.getState().patchTrack
    if (kind === 'quality') {
      patch({ id, quality: t.quality, quality_full: t.quality_full, quality_pending: t.quality_pending })
    } else {
      const { title, artist, bpm, key, key_est, energy, energy_auto, energy_fine, intro_bars, outro_bars, breaks, duration, has_art, unanalyzed } = t
      patch({ id, title, artist, bpm, key, key_est, energy, energy_auto, energy_fine, intro_bars, outro_bars, breaks, duration, has_art, unanalyzed })
    }
  }
  return completed_count
}

export const useApp = create<State>((set, get) => ({
  booted: false,
  bootError: false,
  welcome: null,
  setWelcome: (welcome) => set({ welcome }),
  view: 'home',
  crateId: null,
  selectedId: null,
  status: null,
  update: null,
  tags: [],
  crates: [],
  virtualCrates: [],
  folders: [],
  jobs: [],
  toasts: [],
  libraryVersion: 0,
  exportOpen: false,
  cueEditorId: null,
  cueVersion: 0,
  bumpCues: () => set((s) => ({ cueVersion: s.cueVersion + 1 })),
  setCueEditor: (id) => set({ cueEditorId: id }),
  exportPreset: null,
  tour: false,
  setTour: (tour) => set({ tour }),
  settings: null,
  setSettings: (settings) => set({ settings }),
  setSourcesOpen: (v) => set({ settings: v ? 'programs' : null }),
  setAgentsOpen: (v) => set({ settings: v ? 'agents' : null }),
  ask: null,
  lastPatch: null,
  universes: null,
  universeEditor: null,
  tagger: null,
  mix: null,
  setView: null,
  mixPicker: null,
  analysisQueue: emptyQueue,
  analysisJobId: null,
  editTrackId: null,
  setEditTrack: (editTrackId) => set({ editTrackId }),
  filterPreset: null,
  goFiltered: (crateId, filters) => set((s) => ({
    view: 'crate', tagger: null, crateId,
    filterPreset: { crateId, filters, seq: (s.filterPreset?.seq ?? 0) + 1 },
    backStack: [...s.backStack, { view: s.view === 'tagger' ? 'home' : s.view, crateId: s.crateId, filters: s.view === 'crate' ? s.viewFilters : {} }].slice(-30),
  })),
  backStack: [],
  viewFilters: {},
  goBack: () => set((s) => {
    const prev = s.backStack[s.backStack.length - 1]
    if (!prev) return {}
    return {
      view: prev.view, crateId: prev.crateId, tagger: null, backStack: s.backStack.slice(0, -1),
      filterPreset: prev.view === 'crate' && prev.crateId ? { crateId: prev.crateId, filters: prev.filters, seq: (s.filterPreset?.seq ?? 0) + 1 } : null,
    }
  }),
  analyzePrompt: null,
  askAnalyze: (request) => new Promise((resolve) => {
    if (!request.musicCount && !request.qualityCount) {
      get().toast('Ya está todo analizado')
      resolve(null)
      return
    }
    if (get().analyzePrompt) { resolve(null); return }
    set({ analyzePrompt: { ...request, resolve: (choice) => { set({ analyzePrompt: null }); resolve(choice) } } })
  }),
  analyzeTracks: async (musicIds, qualityIds = musicIds, context) => {
    const music = [...new Set(musicIds)]
    const quality = [...new Set(qualityIds)]
    try {
      const qualityCount = quality.length ? (await api.qualityPending(quality)).count : 0
      const choice = await get().askAnalyze({ musicCount: music.length, qualityCount, ...context })
      if (!choice) return
      if (choice.music) {
        get().trackJob(await api.analyzeTracks(music, choice.quality ? quality : []))
      } else {
        // El diálogo ya confirmó la tanda, incluso si supera el límite de la escucha directa.
        const result = await api.qualityListen(quality, false, true)
        if ('count' in result) get().toast('No hay temas disponibles para analizar')
        else get().trackJob(result)
      }
    } catch (e) { get().toast((e as Error).message, 'error') }
  },
  listenQuality: async (ids, again = false, emptyMessage = 'No hay temas disponibles para analizar') => {
    try {
      let result = await api.qualityListen(ids, again)
      if ('count' in result && result.count > 0) {
        const count = result.count
        if (!window.confirm(`Vas a analizar ${count.toLocaleString('es-AR')} temas, ${qualityEstimate(count)}. ¿Seguir?`)) return
        result = await api.qualityListen(ids, again, true)
      }
      if ('count' in result) {
        get().bump()
        get().toast(emptyMessage)
      } else {
        get().trackJob(result)
      }
    } catch (e) { get().toast((e as Error).message, 'error') }
  },
  setUniverseEditor: (universeEditor) => set({ universeEditor }),
  activateUniverse: async (id) => {
    await api.activateUniverse(id)
    await get().loadMeta()
    set({ selectedId: null })
    if (get().view === 'crate' || get().view === 'tagger') set({ view: 'home', crateId: null, tagger: null })
    get().bump()
  },
  openTagger: (tracks, title) => {
    if (!tracks.length) { get().toast('No hay temas para etiquetar aquí', 'error'); return }
    const s = get()
    set({ tagger: { tracks, title, back: { view: s.view === 'tagger' ? 'home' : s.view, crateId: s.crateId } }, view: 'tagger', selectedId: null })
  },
  closeTagger: () => {
    const t = get().tagger
    set({ tagger: null, view: t?.back.view ?? 'home', crateId: t?.back.crateId ?? null })
    void get().loadMeta()
    get().bump()
  },
  openMix: (a, b, initial, override) => { try { localStorage.setItem('batea.mixlab.seen', '1') } catch { /* sin almacenamiento */ } usePlayer.getState().stop(); set({ mix: { a, b, initial, override }, mixPicker: null }) },
  openSet: (crateId) => { usePlayer.getState().stop(); set({ setView: crateId, mixPicker: null }) },
  closeSet: () => set({ setView: null }),
  closeMix: () => set({ mix: null }),
  openMixPicker: (a) => set({ mixPicker: a }),
  closeMixPicker: () => set({ mixPicker: null }),
  patchTrack: (p) => set({ lastPatch: { ...p } }),

  askText: (title, value = '') =>
    new Promise((resolve) => set({ ask: { title, value, resolve: (v) => { set({ ask: null }); resolve(v) } } })),
  go: (view, crateId = null) => set({ view, tagger: null, filterPreset: null, backStack: [], crateId: crateId ?? (view === 'crate' ? get().crateId : null) }),
  select: (selectedId) => set({ selectedId }),
  loadMeta: async () => {
    const revision = sourceRevision
    const [status, tags, crates, universes, folders, sources] = await Promise.all([
      api.status(), api.tags(), api.crates(), api.universes(), api.folders().catch(() => get().folders),
      get().status ? undefined : fetchSources().catch(() => undefined),
    ])
    const latestSources = revision === sourceRevision ? sources ?? status.sources ?? get().status?.sources : get().status?.sources
    const disabled = new Set(latestSources?.filter((source) => !source.enabled).map((source) => source.kind))
    const visibleCrates = disabled.size ? crates.crates.filter((crate) => !disabled.has(crateSource(crate) ?? '')) : crates.crates
    set({ status: { ...status, sources: latestSources }, tags, crates: visibleCrates, virtualCrates: crates.virtual, universes, folders })
  },
  refreshSources: async () => {
    const revision = sourceRevision
    const sources = await fetchSources()
    if (revision !== sourceRevision || !sources) return
    set((s) => ({ status: s.status && { ...s.status, sources } }))
  },
  updateSource: (source) => {
    sourceRevision++
    set((s) => {
      if (!s.status) return s
      const sources = s.status.sources ?? []
      return {
        status: {
          ...s.status,
          sources: sources.some((item) => item.kind === source.kind)
            ? sources.map((item) => item.kind === source.kind ? source : item)
            : [...sources, source],
        },
      }
    })
  },
  bump: () => set((s) => ({ libraryVersion: s.libraryVersion + 1 })),
  toast: (text, tone = 'ok', action) => {
    const id = Date.now() + Math.random()
    set((s) => ({ toasts: [...s.toasts, { id, text, tone, action }] }))
    // sale con su animación (120 ms, ver .toast.leaving) y después se quita; con botón, se queda más
    const stay = action ? 9000 : 4080
    setTimeout(() => set((s) => ({ toasts: s.toasts.map((t) => (t.id === id ? { ...t, leaving: true } : t)) })), stay)
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), stay + 120)
  },
  setExportOpen: (exportOpen, preset) => set({ exportOpen, exportPreset: exportOpen ? preset ?? null : null }),
  trackJob: (job) => {
    if (tracked.has(job.id)) return
    tracked.add(job.id)
    set((s) => ({ jobs: [job, ...s.jobs.filter((j) => j.id !== job.id)] }))
    let completed = 0
    const poll = async () => {
      const all = await api.jobs().catch(() => null)
      if (!all) { setTimeout(poll, 700); return }
      const j = all.find((x) => x.id === job.id)
      set({ jobs: all })
      if (j && isActiveJob(j)) {
        if (j.kind === 'analyze') completed = await syncQueue(j.id, completed)
        setTimeout(poll, 700)
      } else if (j) {
        if (get().analysisJobId === j.id) set({ analysisQueue: emptyQueue, analysisJobId: null })
        const quiet = (j.kind === 'discover' || j.kind === 'folder') && !Number(j.result?.nuevos) && !Number(j.result?.movidos)   // búsqueda sin novedades: no molestar
        if (j.status === 'done') {
          if (!quiet) get().toast(typeof j.result?.mensaje === 'string' ? j.result.mensaje : `${j.label}: listo`)
        } else get().toast(`${j.label}: ${j.message}`, 'error')
        await get().loadMeta().catch(() => undefined)
        get().bump()
      }
    }
    setTimeout(poll, 500)
  },
}))

export const useAudioExport = create<{ running: boolean }>(() => ({ running: false }))

export function playbackBlocked(): boolean {
  if (!useAudioExport.getState().running) return false
  useApp.getState().toast('Espera a que termine la exportación para reproducir.')
  return true
}

// ------------------------------------------------------------------ reproductor
interface PlayerState {
  track: Track | null
  playing: boolean
  time: number
  duration: number
  volume: number
  error: string | null
  /** 'html' = <audio>; 'buffer' = tema decodificado en memoria (posición exacta, para MP3) */
  engine: 'html' | 'buffer'
  /** esperando que se prepare el audio para saltar a una posición exacta */
  preparing: boolean
  /** `follow: false` = no cambiar la ficha que está abierta (por ejemplo, al escuchar una sugerencia). */
  play: (t: Track, opts?: { follow?: boolean }) => void
  playFrom: (t: Track, seconds: number) => void
  stop: () => void
  toggle: () => void
  seek: (seconds: number) => void
  setVolume: (v: number) => void
}

const audio = typeof Audio !== 'undefined' ? new Audio() : (null as unknown as HTMLAudioElement)
if (audio) audio.preload = 'auto'

/** Posición real del audio ahora mismo. `time` del store solo se actualiza unas 4 veces por segundo: para dibujar el cabezal sale de acá. */
export function audioClock(): number {
  if (!audio) return 0
  const p = usePlayer.getState()
  if (p.preparing) return p.time                       // esperando el audio exacto: el cabezal ya marca a dónde se va a saltar
  if (p.engine === 'buffer') return bp.position()
  return audio.readyState > 0 ? audio.currentTime : p.time
}

/** Los MP3 se reproducen desde un buffer cuando hay que saltar de posición (ver lib/bufferPlayer.ts). */
const RISKY = new Set(['mp3', 'mpeg', 'mp2'])
const isRisky = (t: Track | null) => !!t && RISKY.has((t.filetype ?? '').toLowerCase())

/** Con el detalle abierto, al poner play a otro tema el detalle pasa a mostrar ese tema. */
function followPanel(id: number) {
  const app = useApp.getState()
  if (app.selectedId != null && app.selectedId !== id && app.view !== 'tagger') app.select(id)
}

export const usePlayer = create<PlayerState>((set, get) => {
  let prepTimer = 0
  let ticker = 0
  let pending: number | null = null                       // a dónde saltar cuando el buffer esté listo
  const html = () => get().engine === 'html'
  const startTicker = () => {
    window.clearInterval(ticker)
    ticker = window.setInterval(() => { if (get().engine === 'buffer' && bp.isPlaying()) set({ time: bp.position() }) }, 200)
  }
  const stopTicker = () => window.clearInterval(ticker)
  const toBuffer = (at: number, playIt: boolean) => {      // pasar del <audio> al buffer, en la posición exacta
    set({ engine: 'buffer', preparing: false, duration: bp.duration(), time: at })
    audio.pause()
    if (playIt) { bp.start(at, get().volume); set({ playing: true }); startTicker() }
    else { bp.setPos(at); set({ playing: false }) }
  }
  const resetEngine = () => { window.clearTimeout(prepTimer); stopTicker(); bp.release(); pending = null; set({ engine: 'html', preparing: false }) }

  if (audio) {
    audio.addEventListener('timeupdate', () => { if (html() && !get().preparing) set({ time: audio.currentTime }) })
    audio.addEventListener('seeked', () => { if (html() && !get().preparing) set({ time: audio.currentTime }) })
    audio.addEventListener('durationchange', () => { if (html()) set({ duration: audio.duration || 0 }) })
    audio.addEventListener('play', () => { if (html()) set({ playing: true, error: null }) })
    audio.addEventListener('pause', () => { if (html() && !get().preparing) set({ playing: false }) })
    audio.addEventListener('ended', () => { if (html()) set({ playing: false }) })
    audio.addEventListener('error', () => set({ playing: false, error: 'No se pudo reproducir este archivo' }))
  }
  bp.onEnded(() => { stopTicker(); set({ playing: false, time: bp.duration() }) })

  return {
    track: null,
    playing: false,
    time: 0,
    duration: 0,
    volume: 0.9,
    error: null,
    engine: 'html',
    preparing: false,
    play: (t, opts) => {
      if (playbackBlocked()) return
      bp.unlock()
      if (!t.online) {
        useApp.getState().toast('El archivo no está disponible: ¿está conectado el disco?', 'error')
        return
      }
      if (get().track?.id === t.id) { get().toggle(); return }
      resetEngine()
      set({ track: t, time: 0, duration: t.duration || 0, error: null })
      if (opts?.follow !== false) followPanel(t.id)
      audio.src = audioUrl(t.id)
      audio.volume = get().volume
      // en techno, arrancar donde entra el groove ayuda a escuchar rápido
      void audio.play().catch(() => set({ error: 'No se pudo reproducir este archivo' }))
      // si se escucha un rato, se va preparando el buffer para que un salto de posición sea exacto
      if (isRisky(t)) prepTimer = window.setTimeout(() => { if (get().track?.id === t.id && html()) void bp.load(t.id) }, 1500)
    },
    playFrom: (t, seconds) => {
      if (playbackBlocked()) return
      bp.unlock()
      if (!t.online) return
      resetEngine()
      audio.pause()
      set({ track: t, time: seconds, duration: t.duration || 0, error: null })
      followPanel(t.id)
      audio.volume = get().volume
      if (isRisky(t)) {                                    // MP3: se arranca desde el buffer, en el punto exacto
        set({ engine: 'buffer', preparing: true, playing: false })
        void bp.load(t.id).then((ok) => {
          if (get().track?.id !== t.id || !get().preparing || useAudioExport.getState().running) return
          if (ok) { set({ preparing: false, duration: bp.duration() }); bp.start(pending ?? seconds, get().volume); set({ playing: true, time: pending ?? seconds }); startTicker(); pending = null }
          else {                                           // no se pudo decodificar: se reproduce como siempre
            set({ engine: 'html', preparing: false })
            audio.src = audioUrl(t.id)
            const start = () => { audio.removeEventListener('loadedmetadata', start); if (useAudioExport.getState().running) return; try { audio.currentTime = Math.max(0, seconds) } catch { /* sin seek */ } void audio.play().catch(() => set({ error: 'No se pudo reproducir este archivo' })) }
            audio.addEventListener('loadedmetadata', start); audio.load()
          }
        })
        return
      }
      audio.src = audioUrl(t.id)
      const start = () => {
        audio.removeEventListener('loadedmetadata', start)
        if (useAudioExport.getState().running) return
        try { audio.currentTime = Math.max(0, seconds) } catch { /* sin seek */ }
        void audio.play().catch(() => set({ error: 'No se pudo reproducir este archivo' }))
      }
      audio.addEventListener('loadedmetadata', start)
      audio.load()
    },
    stop: () => {
      if (useAudioExport.getState().running && get().preparing) { pending = null; set({ preparing: false }) }
      if (get().engine === 'buffer') { if (bp.isPlaying()) { const p = bp.pause(); stopTicker(); set({ playing: false, time: p }) } return }
      if (audio && !audio.paused) audio.pause()
    },
    toggle: () => {
      if (playbackBlocked()) return
      if (!get().track || get().preparing) return
      bp.unlock()
      if (get().engine === 'buffer') {
        if (bp.isPlaying()) { const p = bp.pause(); stopTicker(); set({ playing: false, time: p }) }
        else { bp.start(bp.position(), get().volume); set({ playing: true }); startTicker() }
        return
      }
      if (audio.paused) void audio.play()
      else audio.pause()
    },
    seek: (s) => {
      if (playbackBlocked()) return
      const tr = get().track
      if (!tr) return
      bp.unlock()
      const to = Math.max(0, s)
      if (get().engine === 'buffer') {
        if (get().preparing) { pending = to; set({ time: to }); return }
        if (bp.isPlaying()) bp.start(to, get().volume); else bp.setPos(to)
        set({ time: to })
        return
      }
      if (!isRisky(tr)) { audio.currentTime = to; return }
      const was = !audio.paused
      if (bp.ready(tr.id)) { toBuffer(to, was); return }
      // MP3 todavía sin preparar: se espera al buffer para saltar a la posición exacta (un instante, solo la primera vez)
      pending = to
      set({ preparing: true, time: to })
      audio.pause()
      void bp.load(tr.id).then((ok) => {
        if (get().track?.id !== tr.id || !get().preparing) return
        const at = pending ?? to
        pending = null
        if (ok) toBuffer(at, was)
        else { set({ preparing: false }); audio.currentTime = at; if (was) void audio.play() }   // sin buffer: como siempre
      })
    },
    setVolume: (v) => {
      audio.volume = v
      bp.setVolume(v)
      set({ volume: v })
    },
  }
})

// Acceso desde la consola y las pruebas automáticas (window.__batea.useApp.getState()…)
;(window as unknown as Record<string, unknown>).__batea = { useApp, usePlayer, audio, audioClock }
