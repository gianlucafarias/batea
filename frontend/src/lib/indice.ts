/** Mueve el índice activo de una lista `largo` filas, sin salirse de [0, largo - 1]. Lista vacía: 0. */
export function moverIndice(actual: number, delta: number, largo: number): number {
  if (largo <= 0) return 0
  return Math.max(0, Math.min(actual + delta, largo - 1))
}
