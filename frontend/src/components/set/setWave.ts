/** Waveforms y pools de pedidos para la vista del set. */
import { api } from '../../api'
import type { Waveform } from '../../types'
import type { Wave2 } from '../../lib/wave2'
import { bestSource, loadWave2, type WaveSource } from '../wave'

export interface Wave { w: Waveform; src: WaveSource }

export const makeWave = (w: Waveform, w2: Wave2 | null): Wave => ({ w, src: bestSource(w, w2) as WaveSource })

export const loadWave = async (id: number, cols: number): Promise<Wave | null> => {
  try {
    const [w, w2] = await Promise.all([api.waveform(id, cols), loadWave2(id)])
    return makeWave(w, w2)
  } catch { return null }
}

/** Corre `fn` sobre cada elemento con como mucho `n` pedidos a la vez; `stop()` corta el reparto. */
export async function pool<T>(items: T[], n: number, fn: (x: T) => Promise<void>, stop: () => boolean = () => false) {
  let i = 0
  const run = async () => { while (i < items.length && !stop()) await fn(items[i++]) }
  await Promise.all(Array.from({ length: Math.min(n, items.length) }, run))
}
