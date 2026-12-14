import { paintWave, type WavePaint } from './render'

type Bitmap = HTMLCanvasElement | OffscreenCanvas

const WIDE_MAX = 7000        // px de dispositivo: más allá no se reserva margen

/**
 * La onda ya dibujada, guardada como imagen. Mientras el tramo visible caiga adentro (y no cambie el zoom, el alto ni
 * los datos), redibujar es copiar un rectángulo: el cabezal, las marcas y el tenue de lo que falta sonar se pintan
 * encima sin tocar la onda. Con `scroll` se dibuja un margen de medio ancho a cada lado, para que seguir al cabezal o
 * arrastrar la vista no recalcule la onda en cada cuadro.
 */
export class WaveLayer {
  private bmp: Bitmap | null = null
  private key = ''
  private b0 = 0           // tiempo del primer píxel de la imagen
  private bw = 0           // ancho de la imagen en píxeles de dispositivo
  /** Cuántas veces se calculó la onda (las mediciones de rendimiento lo cuentan). */
  paints = 0

  private covers(p: WavePaint, key: string): boolean {
    if (!this.bmp || key !== this.key) return false
    const dtDev = (p.t1 - p.t0) / (p.w * p.dpr)
    const x = (p.t0 - this.b0) / dtDev
    return x >= -1e-6 && x + p.w * p.dpr <= this.bw + 1e-6
  }

  /** Copia al ctx las columnas de [x0, x1] px css con la opacidad dada; si hace falta, antes calcula la onda. */
  blit(ctx: CanvasRenderingContext2D, p: WavePaint, scroll: boolean, x0 = 0, x1 = p.w, alpha = 1): void {
    const key = [p.src.id, p.h, p.dpr, p.half ?? '', p.smooth ?? '', p.top ?? '', p.range?.[0] ?? '', p.range?.[1] ?? '', ((p.t1 - p.t0) / p.w).toPrecision(9)].join('|')
    if (!this.covers(p, key)) this.render(p, key, scroll)
    if (!this.bmp || x1 <= x0) return
    const dtDev = (p.t1 - p.t0) / (p.w * p.dpr)
    const sx = Math.round((p.t0 - this.b0) / dtDev)
    const d0 = Math.round(x0 * p.dpr), d1 = Math.round(x1 * p.dpr)
    ctx.save()
    ctx.globalAlpha = alpha
    ctx.drawImage(this.bmp as CanvasImageSource, sx + d0, 0, d1 - d0, this.bmp.height, d0 / p.dpr, 0, (d1 - d0) / p.dpr, p.h)
    ctx.restore()
  }

  private render(p: WavePaint, key: string, scroll: boolean): void {
    const wide = scroll && p.w * p.dpr * 2 <= WIDE_MAX
    const span = p.t1 - p.t0
    const dtDev = span / (p.w * p.dpr)
    const pad = wide ? span * 0.5 : 0
    const b0 = Math.floor((p.t0 - pad) / dtDev) * dtDev           // alineado a píxeles de dispositivo
    const bw = Math.round((wide ? p.w * 2 : p.w) * p.dpr)
    const bh = Math.round(p.h * p.dpr)
    if (!this.bmp || this.bmp.width !== bw || this.bmp.height !== bh) {
      this.bmp = typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(bw, bh) : Object.assign(document.createElement('canvas'), { width: bw, height: bh })
    }
    const c = this.bmp.getContext('2d') as CanvasRenderingContext2D
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.clearRect(0, 0, bw, bh)
    c.setTransform(p.dpr, 0, 0, p.dpr, 0, 0)
    paintWave(c, { ...p, t0: b0, t1: b0 + bw * dtDev, w: bw / p.dpr })
    this.key = key; this.b0 = b0; this.bw = bw
    this.paints++
  }
}
