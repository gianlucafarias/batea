import { api, type AudioExportResult, type AudioExportStart } from '../../api'
import { cleanTitle } from '../../util'
import { armAppearance, attachLimiter, createSetGraph, prepareAppearance, type Prepared } from './setEngine'
import { limiterLatencyFrames } from './setLimiter'
import { currentApp, type SetTimeline } from './setTime'

const RENDER_SECONDS = 45
const PREROLL_SECONDS = 1.5
const BATCH_FRAMES = 65536
const QUANTUM = 128

export interface AudioExportSource {
  kind: 'set' | 'mix'
  title: string
  name: string
  timeline: SetTimeline
  defaultLimiter?: boolean
  syncNotice?: boolean
}

export type ExportSettings = Pick<AudioExportStart, 'name' | 'folder' | 'format' | 'bits' | 'rate' | 'artist'> & {
  limiter: boolean
}

export interface ExportProgress { percent: number; track: number; tracks: number }

export const audioFrames = (tl: SetTimeline, rate: number) => Math.round(tl.total * rate)

export function exportBytes(tl: SetTimeline, { format, bits, rate }: ExportSettings): number {
  return tl.total * (format === 'mp3' ? 40_000 : rate * 2 * bits / 8)
}

export function trackLabel({ artist, title }: { artist: string | null; title: string }): string {
  return [artist?.trim(), cleanTitle(title)].filter(Boolean).join(' – ').replace(/\s+/g, ' ')
}

export function exportName(title: string): string {
  const name = title.replace(/[/:]/g, ' ').replace(/\s+/g, ' ').trim()
  const encoder = new TextEncoder()
  let bytes = 0
  let result = ''
  for (const ch of name) {
    if (ch < ' ') continue
    bytes += encoder.encode(ch).length
    if (bytes > 250) break
    result += ch
  }
  return result.trim() || 'Batea'
}

function tracklist(tl: SetTimeline): string {
  return tl.apps.map((app) => {
    const seconds = Math.max(0, Math.floor(app.setStart))
    const mins = String(Math.floor(seconds / 60)).padStart(2, '0')
    const secs = String(seconds % 60).padStart(2, '0')
    return `${mins}:${secs} ${trackLabel(app.item)}\n`
  }).join('')
}

/** En cada tramo se calientan el EQ y el limitador antes del corte. Se conserva el WSOLA de los temas que siguen sonando. */
export async function renderAudio(
  tl: SetTimeline, rate: number, limiter: boolean, signal: AbortSignal,
  consume: (buffer: AudioBuffer, start: number, count: number, offset: number) => Promise<void>,
  segmentSeconds = RENDER_SECONDS,
) {
  const total = audioFrames(tl, rate)
  const step = Math.max(QUANTUM, Math.floor(segmentSeconds * rate / QUANTUM) * QUANTUM)
  const preroll = Math.ceil(PREROLL_SECONDS * rate / QUANTUM) * QUANTUM
  // Se descarta también la latencia fija del limitador y se renderiza el final completo.
  const latency = limiter ? limiterLatencyFrames(rate) : 0
  const decoder = new OfflineAudioContext(2, 1, rate)
  const prepared = new Map<string, Prepared>()
  for (let start = 0; start < total; start += step) {
    signal.throwIfAborted()
    const end = Math.min(start + step, total)
    const warm = Math.max(0, start - preroll)
    const from = warm / rate
    const apps = tl.apps.filter((a) => a.setStart < (end + latency) / rate && a.setEnd > from)
    const keep = new Set(apps.map((a) => a.id))
    for (const id of prepared.keys()) if (!keep.has(id)) prepared.delete(id)

    // Las apariciones del tramo pueden usar el mismo número de canal en vivo. Acá se programan juntas.
    const ctx = new OfflineAudioContext(2, end - warm + latency, rate)
    const graph = createSetGraph(ctx, apps.length)
    if (limiter && !await attachLimiter(ctx, graph)) {
      throw new Error('No pude activar el limitador. Podés reintentar con el limitador apagado.')
    }
    for (const [stripIndex, app] of apps.entries()) {
      let audio = prepared.get(app.id)
      if (!audio) {
        try {
          audio = await prepareAppearance(app, decoder, signal)
        } catch {
          signal.throwIfAborted()
          throw new Error(`No pude preparar “${trackLabel(app.item)}”.`)
        }
        prepared.set(app.id, audio)
      }
      armAppearance(ctx, graph, tl, app, audio, from, (t) => t - from, 0, { stripIndex, offline: true })
    }
    signal.throwIfAborted()
    const rendered = await ctx.startRendering()
    signal.throwIfAborted()
    await consume(rendered, start - warm + latency, end - start, start)
  }
}

async function writeBlock(
  job: string, buffer: AudioBuffer, start: number, count: number, offset: number,
  dither: boolean, signal: AbortSignal, onFrames: (offset: number) => void,
) {
  const left = buffer.getChannelData(0), right = buffer.getChannelData(1)
  for (let sent = 0; sent < count; sent += BATCH_FRAMES) {
    signal.throwIfAborted()
    const frames = Math.min(BATCH_FRAMES, count - sent)
    const pcm = new Float32Array(frames * 2)
    for (let i = 0; i < frames; i++) {
      const src = start + sent + i
      pcm[i * 2] = left[src]
      pcm[i * 2 + 1] = right[src]
    }
    if (dither) {
      for (let i = 0; i < pcm.length; i++) pcm[i] += (Math.random() - Math.random()) / 32768
    }
    await api.writeAudioExport(job, offset + sent, pcm)
    onFrames(offset + sent + frames)
  }
}

export async function exportAudio(
  source: AudioExportSource, settings: ExportSettings, signal: AbortSignal,
  onProgress: (progress: ExportProgress) => void,
): Promise<AudioExportResult & { job: string }> {
  const { timeline: tl, title } = source
  const { limiter, ...file } = settings
  const frames = audioFrames(tl, file.rate)
  signal.throwIfAborted()
  const { job } = await api.startAudioExport({
    ...file, frames, title, tracklist: source.kind === 'set' ? tracklist(tl) : undefined,
  })
  // Cerrar la vista web también cancela el archivo activo. El backend serializa el DELETE con la escritura.
  const abandon = () => { void fetch(`/api/export/audio/${job}`, { method: 'DELETE', keepalive: true }).catch(() => {}) }
  window.addEventListener('pagehide', abandon)
  try {
    const onFrames = (written: number) => onProgress({
      percent: Math.floor(written / frames * 100),
      track: (currentApp(tl, written / file.rate)?.index ?? 0) + 1,
      tracks: tl.apps.length,
    })
    await renderAudio(tl, file.rate, limiter, signal, (buffer, start, count, offset) =>
      writeBlock(job, buffer, start, count, offset, file.format !== 'mp3' && file.bits === 16, signal, onFrames))
    signal.throwIfAborted()
    return { ...await api.finishAudioExport(job), job }
  } catch (error) {
    try { await api.cancelAudioExport(job) }
    catch { throw new Error('No pude borrar la exportación incompleta.') }
    throw error
  } finally {
    window.removeEventListener('pagehide', abandon)
  }
}
