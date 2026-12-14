/**
 * SetEngine: motor del set continuo (etapa 2). Clase sin React: un solo AudioContext para todo el set, 3 canales
 * (EQ de 3 bandas + nivel) que rotan por `index % 3`, master → limitador (AudioWorklet con lookahead, techo −1 dBFS)
 * → salida. Las curvas se compilan a eventos de AudioParam (setCurves.ts), no se evalúan por frame. El tiempo es el
 * «tiempo del set» de setTime.ts (segundos; compases del set = 240 / BPM).
 *
 * ── API para la interfaz ────────────────────────────────────────────────────────────────────────────────────────
 *   const engine = new SetEngine()                 // en el cliente, una por vista Set
 *   engine.load(buildTimeline({ items, transitions, grids, bpm }))   // setTime.ts; no suena nada ni descarga audio
 *   engine.play()                                  // LLAMAR DESDE UN GESTO (click/tecla): crea y reanuda el contexto
 *   engine.pause()
 *   engine.seek(setSeconds)                        // el último gana; cancela la preparación en curso; si sonaba, sigue sonando
 *   engine.getTime()                               // segundos del set ahora (barato; leer en requestAnimationFrame)
 *   engine.setBpm(S)                               // rehace la línea de tiempo (parada dura: se vuelve a estirar), mantiene el punto
 *   engine.updateTimeline(buildTimeline(...))      // tras editar mezclas: lo que ya suena queda fijo; lo futuro se reprograma.
 *                                                  //   updateTimeline(tl, true) = rearmar todo (cambió algo de lo que suena)
 *   engine.prefetch()                              // opcional: prepara los temas del punto actual sin dar Play
 *   const off = engine.on((s: EngineState) => …)   // cambios de estado (NO el tiempo); devuelve la baja
 *   engine.getState()   engine.timeline   engine.dispose()
 *
 *   EngineState = { status: 'idle'|'preparing'|'paused'|'playing'|'ended'|'error', preparing: {id, index, occ, trackId}|null,
 *                   ready: boolean (los temas del punto actual están listos), late: boolean (suena pero falta un tema que ya
 *                   debería estar), blocked: boolean (el sistema dejó el contexto suspendido), limiter: boolean,
 *                   bytes: number (audio en memoria), loaded: string[] (ids de apariciones listas), failed: Record<id,mensaje>,
 *                   message: string|null, ctxState }
 *   Los ids de aparición son `Appearance.id` (`${occ}:${trackId}`).
 *
 * ── Decisiones ───────────────────────────────────────────────────────────────────────────────────────────────────
 *  - Ventana de memoria: suenan ≤ 2 temas + 1 se prepara (el siguiente al último que suena). La preparación va de a uno
 *    (descargar → decodificar → cortar la región usada → estirar en un worker → soltar el original); prioridad al tema
 *    del punto donde se salta. Lo que queda fuera de la ventana se suelta. Tope duro de ~600 MB para los que no suenan.
 *  - Se reutiliza el buffer decodificado para factor 1. Con master tempo, WSOLA conserva el tono incluso para cambios
 *    chicos de velocidad.
 *  - El decodificado es sobre un OfflineAudioContext aparte (no hace falta el contexto ni el gesto para preparar).
 *  - Sin cancelAndHoldAtTime (Safari): al saltar/editar se calcula el valor del modelo en t0, cancelScheduledValues(now)
 *    + setValueAtTime(v0, now) + se reprograma el futuro (setCurves.scheduleParam).
 *  - Para exportar con OfflineAudioContext se reusan `createSetGraph`, `attachLimiter`, `armAppearance` (más abajo) y
 *    `compileStrip`/`scheduleParam`: el mismo grafo y la misma programación, con otro `ctxOf`.
 */
import { audioUrl } from '../../api'
import { appsAt, setToTrack, type Appearance, type SetTimeline, buildTimeline, currentApp, trackToSet } from './setTime'
import { compileStrip, scheduleParam } from './setCurves'
import { createLimiter } from './setLimiter'

export const STRIPS = 3
const LEAD = 0.08
const HARD_LIMIT_BYTES = 600 * 1024 * 1024
const REGION_PAD_BEFORE = 0.05
const REGION_PAD_AFTER = 0.25

export type EngineStatus = 'idle' | 'preparing' | 'paused' | 'playing' | 'ended' | 'error'

export interface EngineState {
  status: EngineStatus
  preparing: { id: string; index: number; occ: number; trackId: number } | null
  ready: boolean
  late: boolean
  blocked: boolean
  limiter: boolean
  bytes: number
  loaded: string[]
  failed: Record<string, string>
  message: string | null
  ctxState: string
}

export interface EngineOptions {
  /** Frecuencia del contexto y del decodificado (44100 por defecto). */
  sampleRate?: number
  /** Crea el worker del estirado; por defecto el de Vite. Para pruebas fuera de Vite. */
  workerFactory?: () => Worker
  /** Trae los bytes del tema; por defecto /api/tracks/{id}/audio. */
  fetchAudio?: (trackId: number, signal: AbortSignal) => Promise<ArrayBuffer>
  /** Limitador del master (true por defecto). */
  limiter?: boolean
}

/** Un canal: EQ de 3 bandas + nivel (mismos filtros que createChannel de useMixAudio). */
export interface Strip {
  input: BiquadFilterNode
  bands: [BiquadFilterNode, BiquadFilterNode, BiquadFilterNode]
  level: GainNode
}

export interface SetGraph { master: GainNode; strips: Strip[]; limiter: AudioWorkletNode | null }

export function createStrip(ctx: BaseAudioContext, master: AudioNode): Strip {
  const low = ctx.createBiquadFilter()
  low.type = 'lowshelf'
  low.frequency.value = 120
  const mid = ctx.createBiquadFilter()
  mid.type = 'peaking'
  mid.frequency.value = 1000
  mid.Q.value = 0.7
  const high = ctx.createBiquadFilter()
  high.type = 'highshelf'
  high.frequency.value = 4000
  const level = ctx.createGain()
  level.gain.value = 0
  low.connect(mid)
  mid.connect(high)
  high.connect(level)
  level.connect(master)
  return { input: low, bands: [low, mid, high], level }
}

/** Grafo del set: 3 canales → master → destino (el limitador se intercala con `attachLimiter`). */
export function createSetGraph(ctx: BaseAudioContext, count = STRIPS): SetGraph {
  const master = ctx.createGain()
  master.connect(ctx.destination)
  return { master, strips: Array.from({ length: count }, () => createStrip(ctx, master)), limiter: null }
}

/** Intercala el limitador entre master y salida; devuelve false si el contexto no tiene AudioWorklet. */
export async function attachLimiter(ctx: BaseAudioContext, graph: SetGraph): Promise<boolean> {
  const node = await createLimiter(ctx)
  if (!node) return false
  graph.master.disconnect()
  graph.master.connect(node)
  node.connect(ctx.destination)
  graph.limiter = node
  return true
}

/** Región ya estirada (o el decodificado entero) de un tema, lista para sonar. */
export interface Prepared {
  trackId: number
  buffer: AudioBuffer
  /** Factor de estirado realmente aplicado (1 = sin estirar). */
  applied: number
  /** Segundo del tema original que corresponde al muestra 0 del buffer, y hasta dónde cubre. */
  base: number
  end: number
  bytes: number
}

export interface Voice { source: AudioBufferSourceNode; gain: GainNode; strip: number; ctxStart: number; ctxEnd: number }

/** Región del tema que hace falta para esta aparición, en segundos del tema. */
export function regionOf(app: Appearance) {
  if (app.labPlayback) return { from: 0, to: app.dur }
  return { from: Math.max(0, app.trackStart - REGION_PAD_BEFORE), to: Math.min(app.dur, app.trackEnd + REGION_PAD_AFTER) }
}

const covers = (p: Prepared, app: Appearance) => {
  const { from, to } = regionOf(app)
  return p.trackId === app.trackId && Math.abs(p.applied - app.stretch) < 1e-6 && p.base <= from + 1e-3 && p.end >= to - 1e-3
}

/**
 * Programa UNA aparición: sus eventos de canal (nivel + EQ) y su fuente de audio, desde el punto `from` del set.
 * `ctxOf` convierte segundos del set en segundos del contexto; sirve igual para un OfflineAudioContext.
 * Devuelve la voz o null si ya terminó / no hay nada que sonar.
 */
export function armAppearance(
  ctx: BaseAudioContext, graph: SetGraph, tl: SetTimeline, app: Appearance, p: Prepared,
  from: number, ctxOf: (t: number) => number, now = ctx.currentTime,
  { stripIndex = app.index % STRIPS, offline = false } = {},
): Voice | null {
  const startMargin = offline ? 0 : 0.02
  if (app.setEnd <= from + (offline ? 0 : 0.01)) return null
  const strip = graph.strips[stripIndex]
  const ev = compileStrip(tl, app.index)
  scheduleParam(strip.level.gain, ev.level, from, now, ctxOf)
  for (let b = 0; b < 3; b++) scheduleParam(strip.bands[b].gain, ev.eq[b], from, now, ctxOf)

  const rate = Math.fround(app.speed / p.applied)
  // En el render, todos los tramos retoman la misma fase de lectura, incluida la
  // precisión float32 de playbackRate y la muestra donde arrancó el tema.
  const sr = p.buffer.sampleRate
  const first = Math.max(0, app.setStart)
  const firstFrame = Math.round(first * sr)
  let t = Math.max(offline ? firstFrame / sr : app.setStart, from)
  let c = ctxOf(t)
  if (c < now + startMargin) { t += now + startMargin - c; c = now + startMargin }
  if (t >= app.setEnd) return null
  let offset = (setToTrack(app, t) - p.base) / p.applied
  if (offline) {
    const firstOffset = Math.max(0, (setToTrack(app, first) - p.base) / p.applied) * sr
    const base = rate === 1 ? Math.round(firstOffset) : firstOffset
    offset = (base + (Math.round(t * sr) - firstFrame) * rate) / sr
  }
  offset = Math.max(0, offset)
  if (offset >= p.buffer.duration) return null
  const source = ctx.createBufferSource()
  source.buffer = p.buffer
  source.playbackRate.value = rate
  const gain = ctx.createGain()
  const fade = app.labPlayback || t > (offline ? firstFrame / sr : app.setStart) + 1e-6 ? 0.012 : 0.004
  gain.gain.setValueAtTime(0, c)
  gain.gain.linearRampToValueAtTime(1, c + fade)
  const stop = ctxOf(app.setEnd) + 0.03
  if (stop - 0.02 > c + fade) {
    gain.gain.setValueAtTime(1, stop - 0.02)
    gain.gain.linearRampToValueAtTime(0, stop - 0.005)
  }
  source.connect(gain).connect(strip.input)
  source.onended = () => { source.disconnect(); gain.disconnect() }
  source.start(c, offset)
  source.stop(stop)
  return { source, gain, strip: stripIndex, ctxStart: c, ctxEnd: stop }
}

interface Job { id: string; abort: AbortController }

const defaultWorker = () => new Worker(new URL('../mixlab/stretch.worker.ts', import.meta.url), { type: 'module' })
const defaultFetch = async (trackId: number, signal: AbortSignal) => {
  const r = await fetch(audioUrl(trackId), { signal })
  if (!r.ok) throw new Error('Audio no disponible')
  return r.arrayBuffer()
}

/** Decodifica a la frecuencia del contexto y prepara la región que usa la aparición. */
export async function prepareAppearance(
  app: Appearance, decoder: OfflineAudioContext, signal: AbortSignal,
  fetchAudio = defaultFetch, workerFactory = defaultWorker,
): Promise<Prepared> {
  const raw = await fetchAudio(app.trackId, signal)
  signal.throwIfAborted()
  let decoded: AudioBuffer | null = await new Promise<AudioBuffer>((ok, err) => {
    void decoder.decodeAudioData(raw, ok, err)?.catch(err)
  })
  signal.throwIfAborted()
  const applied = app.stretch
  if (applied === 1) {
    return { trackId: app.trackId, buffer: decoded, applied, base: 0, end: decoded.duration, bytes: decoded.length * decoded.numberOfChannels * 4 }
  }
  const sr = decoded.sampleRate
  const { from, to } = regionOf(app)
  const s0 = Math.min(decoded.length, Math.floor(from * sr))
  const s1 = app.labPlayback ? decoded.length : Math.min(decoded.length, Math.ceil(to * sr))
  if (s1 <= s0) throw new Error('La posición del tema queda fuera del audio.')
  const channels = Array.from({ length: decoded.numberOfChannels }, (_, i) => decoded!.getChannelData(i).slice(s0, s1))
  decoded = null
  const out = await new Promise<Float32Array<ArrayBuffer>[]>((resolve, reject) => {
    const worker = workerFactory()
    const close = () => { worker.terminate(); signal.removeEventListener('abort', cancel) }
    const cancel = () => { close(); reject(signal.reason) }
    signal.addEventListener('abort', cancel, { once: true })
    worker.onmessage = (e: MessageEvent<Float32Array<ArrayBuffer>[]>) => { close(); resolve(e.data) }
    worker.onerror = () => { close(); reject(new Error('No pude ajustar el tempo.')) }
    worker.postMessage({ channels, sampleRate: sr, rate: applied }, channels.map((c) => c.buffer))
  })
  signal.throwIfAborted()
  const buffer = new AudioBuffer({ numberOfChannels: out.length, length: out[0].length, sampleRate: sr })
  out.forEach((data, i) => buffer.copyToChannel(data, i))
  return { trackId: app.trackId, buffer, applied, base: s0 / sr, end: s1 / sr, bytes: buffer.length * out.length * 4 }
}

export class SetEngine {
  timeline: SetTimeline | null = null
  private opts: Required<Pick<EngineOptions, 'sampleRate' | 'limiter'>> & EngineOptions
  private ctx: AudioContext | null = null
  private graph: SetGraph | null = null
  private graphReady: Promise<void> | null = null
  private decoder: OfflineAudioContext | null = null
  private listeners = new Set<(s: EngineState) => void>()
  private prepared = new Map<string, Prepared>()
  private armed = new Map<string, Voice>()
  private failed: Record<string, string> = {}
  private job: Job | null = null
  private wantPlay = false
  private running = false
  private anchor: { set: number; ctx: number } | null = null
  private pausedAt = 0
  private gen = 0
  private status: EngineStatus = 'idle'
  private message: string | null = null
  private blocked = false
  private limiterOn = false
  private timer = 0
  private disposed = false
  private prefetching = false
  private last = ''

  constructor(options: EngineOptions = {}) {
    this.opts = { sampleRate: 44100, limiter: true, ...options }
  }

  // ── API pública ──────────────────────────────────────────────────────────────────────────────────────────────

  on(listener: (s: EngineState) => void): () => void {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }

  getState(): EngineState {
    const tl = this.timeline
    const t = this.getTime()
    const act = tl ? appsAt(tl, t) : []
    const ready = act.every((a) => this.prepared.has(a.id) || this.failed[a.id])
    let bytes = 0
    for (const p of new Set(this.prepared.values())) bytes += p.bytes
    const job = this.job && tl ? tl.apps.find((a) => a.id === this.job!.id) : null
    return {
      status: this.status,
      preparing: job ? { id: job.id, index: job.index, occ: job.occ, trackId: job.trackId } : null,
      ready, late: this.running && !ready, blocked: this.blocked, limiter: this.limiterOn, bytes,
      loaded: [...this.prepared.keys()], failed: { ...this.failed }, message: this.message,
      ctxState: this.ctx?.state ?? 'none',
    }
  }

  /** Segundos del set ahora. */
  getTime(): number {
    if (this.running && this.ctx && this.anchor) {
      const t = this.anchor.set + (this.ctx.currentTime - this.anchor.ctx)
      return Math.min(Math.max(t, this.anchor.set), this.timeline?.total ?? t)
    }
    return this.pausedAt
  }

  load(tl: SetTimeline) {
    this.reset()
    this.timeline = tl
    this.pausedAt = 0
    this.status = 'idle'
    this.emit()
  }

  play() {
    const tl = this.timeline
    if (!tl || !tl.apps.length || this.disposed) return
    // el contexto se crea y se reanuda ACÁ, de forma síncrona dentro del gesto del usuario
    let ctx: AudioContext
    try { ctx = this.ensureCtx() } catch { this.fail('Este sistema no tiene Web Audio.'); return }
    void ctx.resume().catch(() => { this.blocked = true; this.emit() })
    if (this.running) return
    if (this.pausedAt >= tl.total - 0.05) this.pausedAt = 0
    this.wantPlay = true
    this.blocked = false
    this.status = 'preparing'
    this.pump()
    void this.beginIfReady()
    this.emit()
  }

  pause() {
    if (!this.wantPlay && !this.running) return
    this.pausedAt = this.getTime()
    this.stopAll()
    this.running = false
    this.anchor = null
    this.wantPlay = false
    this.stopTimer()
    this.status = 'paused'
    this.gen++
    this.pump()
    this.emit()
  }

  /** Salta a `t` (segundos del set). Si sonaba, sigue sonando cuando esté listo. El último llamado gana. */
  seek(t: number) {
    const tl = this.timeline
    if (!tl) return
    this.gen++
    this.abortJob()
    this.stopAll()
    this.running = false
    this.anchor = null
    this.pausedAt = Math.min(Math.max(t, 0), tl.total)
    this.failed = {}
    if (this.wantPlay) {
      this.status = 'preparing'
      this.pump()
      void this.beginIfReady()
    } else {
      this.status = this.status === 'idle' ? 'idle' : 'paused'
      this.pump()
    }
    this.emit()
  }

  /** Enciende o apaga el limitador del master en caliente (sin cortar el audio). Antes del primer Play solo recuerda la elección. */
  setLimiter(on: boolean) {
    this.opts.limiter = on
    const ctx = this.ctx, g = this.graph
    if (!ctx || !g) return
    void (async () => {
      await this.graphReady
      if (this.disposed) return
      if (on) {
        if (g.limiter) { g.master.disconnect(); g.master.connect(g.limiter); this.limiterOn = true }
        else this.limiterOn = await attachLimiter(ctx, g)
      } else if (g.limiter) {
        g.master.disconnect()
        g.master.connect(ctx.destination)
        this.limiterOn = false
      }
      this.emit()
    })()
  }

  /** Prepara los temas del punto actual sin dar Play (usa memoria y CPU: llamar a pedido). */
  prefetch() {
    this.pump(true)
  }

  setBpm(bpm: number) {
    const tl = this.timeline
    if (!tl || bpm === tl.bpm) return
    this.updateTimeline(buildTimeline({ ...tl.input, bpm }), true)
  }

  /**
   * Línea de tiempo nueva tras editar. El punto de escucha queda anclado al tema (y compás) que suena. Blando (por
   * defecto): lo que ya empezó a sonar queda como estaba hasta pausar o saltar; lo futuro se reprograma.
   * Duro (`hard`): se rearma todo desde el punto (cambió el BPM o algo de lo que suena).
   */
  updateTimeline(next: SetTimeline, hard = false) {
    const old = this.timeline
    if (!old) { this.load(next); return }
    const t = this.getTime()
    const act = appsAt(old, t)
    const primary = act[act.length - 1] ?? currentApp(old, t)
    const tt = primary ? setToTrack(primary, t) : null
    let tNew = t
    const np = primary ? next.apps.find((a) => a.id === primary.id) : undefined
    if (np && tt !== null) tNew = trackToSet(np, tt)
    tNew = Math.min(Math.max(tNew, 0), next.total)
    this.timeline = next
    if (hard) {
      this.prepared.clear()
      this.seek(tNew)
      return
    }
    const now = this.ctx?.currentTime ?? 0
    if (this.running && this.ctx) this.anchor = { set: tNew, ctx: now }
    else this.pausedAt = tNew
    for (const [id, v] of [...this.armed]) if (v.ctxStart > now + 0.005) this.disarm(id)
    for (const [id, p] of [...this.prepared]) {
      const app = next.apps.find((a) => a.id === id)
      if (!app || !covers(p, app)) this.prepared.delete(id)
    }
    this.pump()
    this.tryArm()
    this.emit()
  }

  /** Frena y suelta los buffers de reproducción mientras se renderiza el export. */
  releaseAudio() {
    this.prefetching = false
    this.pause()
    this.abortJob()
    this.prepared.clear()
    this.decoder = null
    this.emit()
  }

  dispose() {
    this.disposed = true
    this.reset()
    this.listeners.clear()
    const ctx = this.ctx
    this.ctx = null
    this.graph = null
    void ctx?.close().catch(() => {})
  }

  // ── contexto y grafo ─────────────────────────────────────────────────────────────────────────────────────────

  private ensureCtx(): AudioContext {
    if (this.ctx) return this.ctx
    const Ctx = window.AudioContext || (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    let ctx: AudioContext
    try { ctx = new Ctx({ latencyHint: 'playback', sampleRate: this.opts.sampleRate }) } catch { ctx = new Ctx({ latencyHint: 'playback' }) }
    this.ctx = ctx
    const graph = createSetGraph(ctx)
    this.graph = graph
    this.graphReady = this.opts.limiter
      ? attachLimiter(ctx, graph).then((ok) => { this.limiterOn = ok }).catch(() => { this.limiterOn = false })
      : Promise.resolve()
    return ctx
  }

  private getDecoder(): OfflineAudioContext {
    return this.decoder ??= new OfflineAudioContext(2, 1, this.opts.sampleRate)
  }

  // ── ventana y preparación ────────────────────────────────────────────────────────────────────────────────────

  /** Apariciones que hacen falta cerca de `t`, por prioridad: las que suenan y la que sigue. */
  private wanted(t: number): Appearance[] {
    const tl = this.timeline
    if (!tl) return []
    const list = appsAt(tl, t)
    const next = list.length ? tl.apps[list[list.length - 1].index + 1] : tl.apps.find((a) => a.setStart > t)
    if (next) list.push(next)
    return list
  }

  private reusable(app: Appearance): Prepared | null {
    const own = this.prepared.get(app.id)
    if (own && covers(own, app)) return own
    for (const p of this.prepared.values()) if (covers(p, app)) return p
    return null
  }

  private pump(force = false) {
    const tl = this.timeline
    if (!tl || this.disposed) return
    if (force) this.prefetching = true
    const mayStart = this.wantPlay || this.running || this.prefetching
    const t = this.getTime()
    const want = this.wanted(t)
    const keep = new Set(want.map((a) => a.id))
    const now = this.ctx?.currentTime ?? 0
    for (const [id, v] of this.armed) if (v.ctxEnd > now && v.ctxStart <= now) keep.add(id)
    for (const id of [...this.armed.keys()]) if (!keep.has(id)) { const v = this.armed.get(id)!; if (v.ctxStart > now) this.disarm(id) }
    for (const id of [...this.prepared.keys()]) if (!keep.has(id)) this.prepared.delete(id)
    if (this.job && !keep.has(this.job.id)) this.abortJob()
    if (!this.job && mayStart) {
      let bytes = 0
      for (const p of new Set(this.prepared.values())) bytes += p.bytes
      for (const [i, app] of want.entries()) {
        if (this.failed[app.id]) continue
        const hit = this.reusable(app)
        if (hit) { this.prepared.set(app.id, hit); continue }
        // los que no suenan todavía respetan el tope de memoria; el del punto actual siempre se prepara
        const est = (app.trackEnd - app.trackStart) * this.opts.sampleRate * 8
        if (i > 0 && bytes + est > HARD_LIMIT_BYTES) continue
        this.startJob(app)
        break
      }
    }
    this.emit()
  }

  private startJob(app: Appearance) {
    const job: Job = { id: app.id, abort: new AbortController() }
    this.job = job
    prepareAppearance(app, this.getDecoder(), job.abort.signal, this.opts.fetchAudio, this.opts.workerFactory).then((p) => {
      if (this.job !== job || this.disposed) return
      this.job = null
      this.prepared.set(app.id, p)
      this.afterChange()
    }).catch((e: unknown) => {
      if (this.job !== job || this.disposed) return
      this.job = null
      if (!job.abort.signal.aborted) {
        this.failed[app.id] = e instanceof Error ? e.message : 'No pude preparar el tema'
        this.message = `No pude preparar “${app.item.title}”.`
      }
      this.afterChange()
    })
  }

  private afterChange() {
    this.pump()
    this.tryArm()
    void this.beginIfReady()
    this.emit()
  }

  private abortJob() {
    const job = this.job
    this.job = null
    if (!job) return
    job.abort.abort()
  }

  // ── reproducción ─────────────────────────────────────────────────────────────────────────────────────────────

  /** Arranca cuando los temas del punto actual están listos (o fallaron). */
  private async beginIfReady() {
    const tl = this.timeline, ctx = this.ctx
    if (!tl || !ctx || !this.wantPlay || this.running || this.disposed) return
    const gen = this.gen
    const t = this.pausedAt
    const act = appsAt(tl, t)
    if (!act.every((a) => this.prepared.has(a.id) || this.failed[a.id])) return
    await this.graphReady
    if (gen !== this.gen || !this.wantPlay || this.running || this.disposed) return
    this.running = true
    this.anchor = { set: t, ctx: ctx.currentTime + LEAD }
    this.status = 'playing'
    this.message = null
    this.tryArm()
    this.startTimer()
    window.setTimeout(() => { if (this.running && ctx.state === 'suspended') { this.blocked = true; this.emit() } }, 700)
    this.emit()
  }

  private tryArm() {
    const tl = this.timeline, ctx = this.ctx, graph = this.graph, anchor = this.anchor
    if (!tl || !ctx || !graph || !anchor || !this.running) return
    const t = this.getTime()
    const now = ctx.currentTime
    const ctxOf = (s: number) => anchor.ctx + (s - anchor.set)
    for (const app of this.wanted(t)) {
      if (this.armed.has(app.id)) continue
      const p = this.prepared.get(app.id)
      if (!p) continue
      // el canal tiene que estar libre: el tema que lo usó antes (index − 3) ya tiene que haber terminado
      const busy = [...this.armed.entries()].some(([id, v]) => id !== app.id && v.strip === app.index % STRIPS && v.ctxEnd > now)
      if (busy) continue
      const v = armAppearance(ctx, graph, tl, app, p, Math.max(t, anchor.set), ctxOf, now)
      if (v) this.armed.set(app.id, v)
    }
  }

  private disarm(id: string) {
    const v = this.armed.get(id)
    this.armed.delete(id)
    const ctx = this.ctx
    if (!v || !ctx) return
    const now = ctx.currentTime
    try {
      v.gain.gain.cancelScheduledValues(now)
      v.gain.gain.setTargetAtTime(0, now, 0.004)
      v.source.stop(now + 0.03)
    } catch { /* la fuente ya terminó */ }
  }

  private stopAll() {
    for (const id of [...this.armed.keys()]) this.disarm(id)
    const g = this.graph, ctx = this.ctx
    if (!g || !ctx) return
    const now = ctx.currentTime
    for (const s of g.strips) {
      s.level.gain.cancelScheduledValues(now)
      s.level.gain.setTargetAtTime(0, now, 0.004)
      for (const b of s.bands) b.gain.cancelScheduledValues(now)
    }
  }

  private startTimer() {
    this.stopTimer()
    this.timer = window.setInterval(() => this.tick(), 150)
  }

  private stopTimer() {
    window.clearInterval(this.timer)
    this.timer = 0
  }

  private tick() {
    const tl = this.timeline, ctx = this.ctx
    if (!tl || !ctx || !this.running) return
    const t = this.getTime()
    if (t >= tl.total - 0.01) {
      this.stopAll()
      this.running = false
      this.anchor = null
      this.wantPlay = false
      this.pausedAt = tl.total
      this.status = 'ended'
      this.stopTimer()
      this.emit()
      return
    }
    for (const [id, v] of this.armed) if (v.ctxEnd + 1 < ctx.currentTime) this.armed.delete(id)
    this.pump()
    this.tryArm()
  }

  // ── estado ───────────────────────────────────────────────────────────────────────────────────────────────────

  private fail(message: string) {
    this.status = 'error'
    this.message = message
    this.emit()
  }

  private reset() {
    this.gen++
    this.abortJob()
    this.stopAll()
    this.stopTimer()
    this.prepared.clear()
    this.armed.clear()
    this.failed = {}
    this.running = false
    this.wantPlay = false
    this.prefetching = false
    this.anchor = null
    this.message = null
  }

  private emit() {
    if (this.disposed) return
    const s = this.getState()
    const key = [s.status, s.preparing?.id, s.ready, s.late, s.blocked, s.limiter, Math.round(s.bytes / 1e6), s.loaded.join(','), Object.keys(s.failed).join(','), s.message, s.ctxState].join('|')
    if (key === this.last) return
    this.last = key
    for (const l of this.listeners) l(s)
  }
}
