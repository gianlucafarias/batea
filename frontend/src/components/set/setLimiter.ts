/**
 * Limitador del master del set: AudioWorklet con lookahead, el MISMO código en vivo y fuera de línea
 * (OfflineAudioContext). El margen fijo de 3 dB absorbe la mayor parte de los picos de dos temas al sumarse.
 *
 * El detector interpola a 4× para estimar picos entre muestras. `need = ceiling / pico` si pasa el techo. El mínimo
 * de `need` en una ventana de L muestras se promedia con una caja de L muestras para suavizar el ataque. La salida
 * se retrasa L−1 muestras más las que necesita el interpolador. La recuperación es exponencial (~120 ms).
 */
export const LIMITER_NAME = 'batea-limiter'
export const LIMITER_CEILING_DB = -1
export const LIMITER_LOOKAHEAD = 0.005
export const LIMITER_RELEASE = 0.12
export const LIMITER_HEADROOM_DB = -3
const PEAK_TAPS = 16
const PEAK_DELAY = PEAK_TAPS / 2

export function limiterLatencyFrames(rate: number): number {
  return Math.max(2, Math.round(LIMITER_LOOKAHEAD * rate)) - 1 + PEAK_DELAY
}

export const LIMITER_CODE = `
class BateaLimiter extends AudioWorkletProcessor {
  constructor(options) {
    super()
    const o = (options && options.processorOptions) || {}
    this.ceil = Math.pow(10, (o.ceilingDb ?? ${LIMITER_CEILING_DB}) / 20)
    this.trim = Math.pow(10, (o.headroomDb ?? ${LIMITER_HEADROOM_DB}) / 20)
    this.L = Math.max(2, Math.round((o.lookahead ?? ${LIMITER_LOOKAHEAD}) * sampleRate))
    this.rel = 1 - Math.exp(-1 / ((o.release ?? ${LIMITER_RELEASE}) * sampleRate))
    const L = this.L
    const taps = ${PEAK_TAPS}, half = ${PEAK_DELAY}
    this.delayLength = L + half
    this.channels = []
    // Sinc con ventana coseno. Se evalúa solo en las tres fases fraccionarias.
    this.phases = [0.25, 0.5, 0.75].map(phase => {
      const coeffs = Float64Array.from({ length: taps }, (_, k) => {
        const x = k - (half - 1) - phase
        return Math.sin(Math.PI * x) / (Math.PI * x) * (0.5 + 0.5 * Math.cos(Math.PI * x / half))
      })
      const sum = coeffs.reduce((a, b) => a + b, 0)
      return coeffs.map(v => v / sum)
    })
    this.pos = 0
    this.hold = new Float32Array(L).fill(1)
    this.dqIdx = new Float64Array(L + 1)
    this.dqVal = new Float32Array(L + 1)
    this.dqHead = 0
    this.dqLen = 0
    this.n = 0
    this.sum = L
    this.prev = 1
  }
  process(inputs, outputs) {
    const inp = inputs[0], out = outputs[0]
    const chans = Math.min(inp.length, out.length)
    if (!chans) return true
    const L = this.L, size = L + 1
    const taps = ${PEAK_TAPS}, half = ${PEAK_DELAY}
    while (this.channels.length < chans) this.channels.push({
      line: new Float32Array(this.delayLength), history: new Float32Array(2 * taps), prevPeak: 0,
    })
    const frames = inp[0].length
    for (let i = 0; i < frames; i++) {
      const n = this.n
      const pos = this.pos
      const read = (pos + 1) % this.delayLength
      const h = n % taps
      let peak = 0
      for (let c = 0; c < chans; c++) {
        const channel = this.channels[c], hist = channel.history
        channel.line[pos] = hist[h] = hist[h + taps] = inp[c][i] * this.trim
        let between = 0
        for (const coeffs of this.phases) {
          let v = 0
          for (let k = 0; k < taps; k++) v += coeffs[k] * hist[h + 1 + k]
          between = Math.max(between, Math.abs(v))
        }
        // Cada pico interpolado condiciona ambas muestras entre las que cae.
        peak = Math.max(peak, Math.abs(hist[h + half]), between, channel.prevPeak)
        channel.prevPeak = between
      }
      const need = peak > this.ceil ? this.ceil / peak : 1
      // mínimo deslizante de las últimas L muestras (cola monótona)
      while (this.dqLen && this.dqVal[(this.dqHead + this.dqLen - 1) % size] >= need) this.dqLen--
      const tail = (this.dqHead + this.dqLen) % size
      this.dqIdx[tail] = n
      this.dqVal[tail] = need
      this.dqLen++
      while (this.dqIdx[this.dqHead] <= n - L) { this.dqHead = (this.dqHead + 1) % size; this.dqLen-- }
      const hold = this.dqVal[this.dqHead]
      // caja de L muestras sobre el mínimo
      const slot = n % L
      this.sum += hold - this.hold[slot]
      this.hold[slot] = hold
      const g = this.sum / L
      const gain = g < this.prev ? g : this.prev + (g - this.prev) * this.rel
      this.prev = gain
      for (let c = 0; c < chans; c++) out[c][i] = this.channels[c].line[read] * gain
      this.pos = read
      this.n = n + 1
    }
    return true
  }
}
registerProcessor('${LIMITER_NAME}', BateaLimiter)
`

/** Carga el limitador en `ctx` y devuelve el nodo, o null si el contexto no soporta AudioWorklet. */
export async function createLimiter(ctx: BaseAudioContext): Promise<AudioWorkletNode | null> {
  if (!ctx.audioWorklet || typeof AudioWorkletNode === 'undefined') return null
  const url = URL.createObjectURL(new Blob([LIMITER_CODE], { type: 'application/javascript' }))
  try {
    await ctx.audioWorklet.addModule(url)
    return new AudioWorkletNode(ctx, LIMITER_NAME, {
      numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [2],
      processorOptions: { ceilingDb: LIMITER_CEILING_DB, lookahead: LIMITER_LOOKAHEAD, release: LIMITER_RELEASE },
    })
  } catch {
    return null
  } finally {
    URL.revokeObjectURL(url)
  }
}
