/** Picos por banda del audio decodificado: graves (< 150 Hz), medios y agudos (> 2,5 kHz), para dibujar golpes reales. */
export interface Bands {
  /** Bloques por segundo. */
  rate: number
  lo: Uint8Array
  mi: Uint8Array
  hi: Uint8Array
}

const SR = 22050           // con 22 kHz alcanza para los agudos (hasta ~11 kHz) y pesa la mitad
const BLOCK = 32           // ~1,45 ms por bloque

type Kind = 'lowpass' | 'highpass'
type Stage = [Kind, number]
const CHAINS: Record<'lo' | 'mi' | 'hi', Stage[]> = {
  lo: [['lowpass', 150], ['lowpass', 150]],
  mi: [['highpass', 150], ['highpass', 150], ['lowpass', 2500], ['lowpass', 2500]],
  hi: [['highpass', 2500], ['highpass', 2500]],
}

const SLICE = 1 << 17      // muestras por tramo de trabajo: el hilo principal respira entre uno y otro
const pause = () => new Promise<void>((r) => setTimeout(r, 0))

/** Biquad (RBJ, Q = 0,707) en forma directa transpuesta II: [b0, b1, b2, a1, a2], ya normalizados por a0. */
function coefs(kind: Kind, f: number): number[] {
  const w = 2 * Math.PI * f / SR, c = Math.cos(w), al = Math.sin(w) / (2 * 0.707), a0 = 1 + al
  const hp = kind === 'highpass'
  const b0 = (hp ? 1 + c : 1 - c) / 2
  return [b0 / a0, (hp ? -(1 + c) : 1 - c) / a0, b0 / a0, -2 * c / a0, (1 - al) / a0]
}

/** Mono a SR: promedio de los canales y de las muestras que caen en cada muestra nueva. */
async function toMono(buffer: AudioBuffer, dead: () => boolean): Promise<Float32Array | null> {
  const chans = Array.from({ length: buffer.numberOfChannels }, (_, c) => buffer.getChannelData(c))
  const ratio = buffer.sampleRate / SR
  const n = Math.max(1, Math.floor(buffer.length / ratio))
  const out = new Float32Array(n)
  for (let from = 0; from < n; from += SLICE) {
    for (let i = from, e = Math.min(n, from + SLICE); i < e; i++) {
      const a = Math.floor(i * ratio), b = Math.max(a + 1, Math.min(buffer.length, Math.floor((i + 1) * ratio)))
      let sum = 0
      for (const ch of chans) for (let j = a; j < b; j++) sum += ch[j]
      out[i] = sum / ((b - a) * chans.length)
    }
    await pause()
    if (dead()) return null
  }
  return out
}

/** Pasa `x` (copia) por la cadena de filtros y deja el pico de cada bloque, sostenido `hold` bloques hacia adelante. */
async function render(mono: Float32Array, chain: Stage[], hold: number, dead: () => boolean): Promise<Uint8Array | null> {
  const x = new Float32Array(mono)
  for (const [kind, f] of chain) {
    const [b0, b1, b2, a1, a2] = coefs(kind, f)
    let z1 = 0, z2 = 0
    for (let from = 0; from < x.length; from += SLICE) {
      for (let i = from, e = Math.min(x.length, from + SLICE); i < e; i++) {
        const v = x[i]
        const y = b0 * v + z1
        z1 = b1 * v - a1 * y + z2
        z2 = b2 * v - a2 * y
        x[i] = y
      }
      await pause()
      if (dead()) return null
    }
  }
  const n = Math.ceil(x.length / BLOCK), out = new Float32Array(n)
  for (let i = 0; i < n; i++) {
    let m = 0
    for (let j = i * BLOCK, e = Math.min(x.length, j + BLOCK); j < e; j++) { const v = Math.abs(x[j]); if (v > m) m = v }
    out[i] = m
  }
  // el pico se sostiene un ciclo de la banda hacia adelante (nunca hacia atrás): se ve la envolvente y el ataque queda en su sitio
  const held = new Float32Array(n)
  for (let i = 0; i < n; i++) { let m = 0; for (let j = Math.max(0, i - hold); j <= i; j++) if (out[j] > m) m = out[j]; held[i] = m }
  out.set(held)
  // cada banda a su propia escala (percentil 99,5): lo que importa es la forma de cada una
  const sample = Array.from(out.filter((_, i) => i % 7 === 0)).sort((a, b) => a - b)
  const top = Math.max(1e-4, sample[Math.floor(sample.length * 0.995)] ?? 1e-4)
  const bytes = new Uint8Array(n)
  for (let i = 0; i < n; i++) bytes[i] = Math.min(255, Math.round((out[i] / top) * 255))
  return bytes
}

/**
 * Filtra el audio y guarda el pico de cada bloque de cada banda. Los filtros son propios (a mano, por tramos): no se usa
 * ningún OfflineAudioContext, para que el cálculo no toque el audio que está sonando (en WebKit comparten sesión).
 */
export function buildBands(buffer: AudioBuffer, done: (bands: Bands) => void): () => void {
  let dead = false
  void (async () => {
    try {
      const mono = await toMono(buffer, () => dead)
      if (!mono) return
      const lo = await render(mono, CHAINS.lo, 8, () => dead)
      const mi = lo && await render(mono, CHAINS.mi, 3, () => dead)
      const hi = mi && await render(mono, CHAINS.hi, 1, () => dead)
      if (!dead && lo && mi && hi) done({ rate: SR / BLOCK, lo, mi, hi })
    } catch { /* sin filtros: la onda sigue con el reparto de la waveform */ }
  })()
  return () => { dead = true }
}
