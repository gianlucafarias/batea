/** Texto de un campo numérico → número dentro de [min, max]; vacío o no numérico → undefined.
 *  Se aplica al terminar de escribir, no en cada tecla (si no, el «1» de «128» pasaría a 40). */
export function limitarRango(texto: string, min: number, max: number): number | undefined {
  if (texto.trim() === '') return undefined
  const n = Number(texto)
  if (!Number.isFinite(n)) return undefined
  return Math.max(min, Math.min(max, n))
}
