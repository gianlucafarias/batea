/** Escala de tiempo: marcas con su etiqueta, con un paso "redondo" según el zoom. */
export function paintRuler(ctx: CanvasRenderingContext2D, w: number, h: number, t0: number, win: number): void {
  const want = win / 8
  const steps = [0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 30, 60, 120]
  const step = steps.find((s) => s >= want) ?? 120
  ctx.font = '10px ui-monospace, Menlo, monospace'
  ctx.textBaseline = 'alphabetic'
  for (let t = Math.ceil(t0 / step) * step; t <= t0 + win; t += step) {
    const x = Math.round(((t - t0) / win) * w)
    ctx.fillStyle = 'rgba(236,230,220,0.5)'
    ctx.fillRect(x, h - 7, 1, 7)
    const m = Math.floor(t / 60), s = t - m * 60
    const label = `${m}:${s.toFixed(step < 0.1 ? 3 : step < 1 ? 2 : 0).padStart(step < 0.1 ? 6 : step < 1 ? 5 : 2, '0')}`
    ctx.fillStyle = 'rgba(236,230,220,0.55)'
    ctx.fillText(label, x + 3, h - 9)
  }
}
