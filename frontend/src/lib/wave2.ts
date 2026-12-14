/** Waveform de alta resolución (backend/batea/wave2.py), parser del binario de GET /api/tracks/{id}/wave2.
 *
 * Cada nivel tiene `count` columnas a `hz` columnas por segundo (la columna i cubre [i/hz, (i+1)/hz)).
 * Por columna hay 6 bytes en `data`: pico de graves, medios, agudos y después RMS de graves, medios, agudos.
 * Los bytes son dB de escala completa con piso en -54 dB: amplitud = 10 ** ((q / 255 * 54 - 54) / 20), q = 0 → silencio.
 * `level` 0 = 150 Hz; cada nivel siguiente tiene 4 veces menos columnas (37,5 · 9,4 · 2,3 Hz).
 */
export interface Wave2Level { hz: number; count: number; data: Uint8Array }
export interface Wave2 {
  duration: number
  /** Salió del PWV5 de rekordbox (solo hay altura y color de 3 bits, no pico ni RMS reales). */
  rekordbox: boolean
  /** El RMS no es medido: es copia del pico. */
  rmsCopied: boolean
  floorDb: number
  levels: Wave2Level[]
}

export const WAVE2_BANDS = 3
export const WAVE2_STRIDE = 6

export function parseWave2(buf: ArrayBuffer): Wave2 {
  const v = new DataView(buf)
  if (buf.byteLength < 16 || String.fromCharCode(v.getUint8(0), v.getUint8(1), v.getUint8(2), v.getUint8(3)) !== 'BWV2' || v.getUint8(4) !== 1 || v.getUint8(6) !== WAVE2_BANDS) {
    throw new Error('wave2 inválido')
  }
  const flags = v.getUint8(5)
  const n = v.getUint8(7)
  const levels: Wave2Level[] = []
  for (let i = 0; i < n; i++) {
    const at = 16 + 12 * i
    const count = v.getUint32(at + 4, true)
    const offset = v.getUint32(at + 8, true)
    levels.push({ hz: v.getFloat32(at, true), count, data: new Uint8Array(buf, offset, count * WAVE2_STRIDE) })
  }
  return { duration: v.getFloat32(8, true), rekordbox: (flags & 1) !== 0, rmsCopied: (flags & 2) !== 0, floorDb: v.getUint16(12, true), levels }
}

/** Amplitud lineal 0..1 de un byte de wave2. */
export function wave2Amp(q: number, floorDb = 54): number {
  return q === 0 ? 0 : 10 ** ((q / 255 * floorDb - floorDb) / 20)
}
