import type { RGB } from '../../lib/cues'

export { rgba } from '../../lib/cues'

/** Colores de la onda. Salen de las variables CSS de la app; los valores de acá solo valen si la variable no existe. */
export interface Palette { text: RGB; accent: RGB; cool: RGB; ink: string; played: string }

/** Colores de las bandas, como los de rekordbox y los CDJ: graves azul, medios ámbar, agudos casi blancos. */
export const BANDS: { lo: RGB; mi: RGB; hi: RGB } = { lo: [36, 100, 255], mi: [240, 160, 48], hi: [244, 244, 244] }

const FALLBACK = { text: [244, 243, 240], accent: [255, 90, 31], cool: [125, 211, 252], ink: '#101010' } as const

function parse(value: string, fallback: RGB): RGB {
  const v = value.trim()
  const hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(v)
  if (hex) {
    const h = hex[1].length === 3 ? hex[1].replace(/./g, (c) => c + c) : hex[1]
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)]
  }
  const rgb = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/.exec(v)
  return rgb ? [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])] : fallback
}

let cached: Palette | null = null

/** La paleta actual (se lee una vez de :root). `text` = medios, `accent` = graves, `cool` (--mx-b) = agudos. */
export function palette(): Palette {
  if (cached) return cached
  if (typeof document === 'undefined') return { ...FALLBACK, text: [...FALLBACK.text], accent: [...FALLBACK.accent], cool: [...FALLBACK.cool], played: '#fff' } as Palette
  const css = getComputedStyle(document.documentElement)
  cached = {
    text: parse(css.getPropertyValue('--text'), [...FALLBACK.text]),
    accent: parse(css.getPropertyValue('--accent'), [...FALLBACK.accent]),
    cool: parse(css.getPropertyValue('--mx-b'), [...FALLBACK.cool]),
    ink: css.getPropertyValue('--bg').trim() || FALLBACK.ink,
    played: '#fff',
  }
  return cached
}
