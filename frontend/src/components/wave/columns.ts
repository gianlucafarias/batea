/** Decimación y suavizado de columnas de onda. Funciones puras (sin DOM): las prueba tests/wave-columns.test.mjs. */

const clamp = (v: number, a: number, b: number) => (v < a ? a : v > b ? b : v)

/**
 * Valor de una serie en el tramo [a, b) medido en columnas (la columna i cubre [i, i+1)).
 * Con 1 columna o más por tramo: el máximo de las que toca (el tramo nunca estira una columna).
 * Con menos de 1 columna: interpolación coseno entre los centros de las dos vecinas, para que no haya escalones.
 */
export function sampleSpan(arr: ArrayLike<number>, a: number, b: number): number {
  const n = arr.length
  if (!n) return 0
  if (b - a >= 1) {
    const i0 = clamp(Math.floor(a), 0, n - 1), i1 = clamp(Math.ceil(b) - 1, i0, n - 1)
    let m = 0
    for (let i = i0; i <= i1; i++) if (arr[i] > m) m = arr[i]
    return m
  }
  const c = (a + b) / 2 - 0.5
  const i = Math.floor(c), f = c - i
  const v0 = arr[clamp(i, 0, n - 1)], v1 = arr[clamp(i + 1, 0, n - 1)]
  return v0 + (v1 - v0) * (0.5 - 0.5 * Math.cos(Math.PI * f))
}

/** Máximo móvil de radio `r` (ventana 2r+1). */
export function runMax(a: Float32Array, r: number): Float32Array {
  if (r <= 0) return a
  const out = new Float32Array(a.length)
  for (let i = 0; i < a.length; i++) {
    let m = 0
    for (let j = Math.max(0, i - r), e = Math.min(a.length - 1, i + r); j <= e; j++) if (a[j] > m) m = a[j]
    out[i] = m
  }
  return out
}

/** Promedio móvil de radio `k`, con acumulado (costo constante por columna). */
export function boxBlur(a: Float32Array, k: number): Float32Array {
  if (k <= 0) return a
  const n = a.length
  const acc = new Float64Array(n + 1)
  for (let i = 0; i < n; i++) acc[i + 1] = acc[i] + a[i]
  const out = new Float32Array(n)
  for (let i = 0; i < n; i++) {
    const lo = Math.max(0, i - k), hi = Math.min(n - 1, i + k)
    out[i] = (acc[hi + 1] - acc[lo]) / (hi - lo + 1)
  }
  return out
}

/** Radio (en columnas) del máximo móvil de ~10 ms. Con menos de 0,4 ms por columna se deja la forma real de la muestra. */
export function smoothRadius(secPerColumn: number): number {
  if (secPerColumn < 0.0004) return 0
  return Math.min(12, Math.round(0.010 / secPerColumn))
}

/** Máximo móvil de ~10 ms y desenfoque: el borde de la onda sin escalones ni dientes de sierra. */
export function smoothEnvelope(a: Float32Array, secPerColumn: number): Float32Array {
  const r = smoothRadius(secPerColumn)
  return r > 0 ? boxBlur(runMax(a, r), Math.max(1, Math.ceil(r / 2))) : a
}
