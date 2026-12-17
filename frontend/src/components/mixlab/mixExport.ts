import type { SetPlanItem } from '../../types'
import { exportName, trackLabel, type AudioExportSource } from '../set/audioExport'
import { buildTimeline } from '../set/setTime'
import type { SavedMix } from './automation'
import { FLAT_TUNE, playbackRate, type Deck } from './model'

export function mixExportSource(
  A: Deck, B: Deck, mix: SavedMix, keylock: boolean, durations: [number | null, number | null],
): AudioExportSource {
  const tune = mix.tune ?? FLAT_TUNE
  const speedA = 1 + tune.tempoA / 100
  // igual que la mezcla en vivo (MixLab): con sync B sigue a A; sin sync vale su propio tempo, sobre el original de B
  const speedB = tune.sync ? speedA * playbackRate(A, B) : 1 + tune.tempoB / 100
  const barSec = A.bar / speedA
  const items: SetPlanItem[] = [A, B].map(({ t, g, db, dur }, occ) => ({
    occ, track_id: t.id, title: t.title ?? 'Sin título', artist: t.artist, bpm: g.bpm, key: t.key, duration: durations[occ] ?? dur,
    online: t.online, grid: g.approx ? 'analysis' : 'rekordbox', bars: db.length,
    intro_bars: t.intro_bars, outro_bars: t.outro_bars,
  }))
  const title = items.map(trackLabel).join(' → ')
  const timeline = buildTimeline({
    items,
    grids: {
      [A.t.id]: { downbeats: A.db, bpm: A.g.bpm, duration: A.dur },
      [B.t.id]: { downbeats: B.db, bpm: B.g.bpm, duration: B.dur },
    },
    transitions: [{
      i: 0, a: A.t.id, b: B.t.id, source: 'saved', mix: { ...mix }, confidence: null, reasons: [], warnings: [], skip_reason: null,
    }],
    bpm: 240 / barSec,
    playback: { barSec, tracks: { 0: { speed: speedA, vinyl: !keylock }, 1: { speed: speedB, vinyl: !keylock } } },
  })
  return { kind: 'mix', title, name: exportName(title), timeline }
}
