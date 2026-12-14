import type { ReactNode } from 'react'

/** Botón de mover con el glifo de rekordbox: flecha y trazos (más trazos, más milisegundos). */
export function Glyph({ dir, bars }: { dir: -1 | 1; bars: 1 | 2 | 3 }) {
  const w = 14 + 4 * bars
  const rect = (x: number) => <rect key={x} x={x} y="2" width="1.8" height="12" rx=".9" />
  const xs = Array.from({ length: bars }, (_, k) => (dir < 0 ? 10 + 4 * k : 1 + 4 * k))
  const a = dir < 0 ? 7 : 7 + 4 * bars
  const arrow = dir < 0 ? `M${a} 3L${a - 5.5} 8L${a} 13z` : `M${a} 3L${a + 5.5} 8L${a} 13z`
  return (
    <svg className="gl" width={w} height="16" viewBox={`0 0 ${w} 16`} fill="currentColor" aria-hidden>
      <path d={arrow} />{xs.map(rect)}
    </svg>
  )
}

const stroke = { fill: 'none', stroke: 'currentColor', strokeWidth: 2, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true } as const
const Svg = ({ size, children, sw }: { size: number; children: ReactNode; sw?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" {...stroke} strokeWidth={sw ?? 2}>{children}</svg>
)

export const IconZoomOut = () => <Svg size={17}><circle cx="10.5" cy="10.5" r="6.5" /><path d="M15.5 15.5L21 21M7.5 10.5h6" /></Svg>
export const IconZoomIn = () => <Svg size={17}><circle cx="10.5" cy="10.5" r="6.5" /><path d="M15.5 15.5L21 21M7.5 10.5h6M10.5 7.5v6" /></Svg>
export const IconMagnet = () => <Svg size={15} sw={2.2}><path d="M5 3v9a7 7 0 0 0 14 0V3h-4.5v9a2.5 2.5 0 0 1-5 0V3z" /><path d="M5 7h4.5M14.5 7H19" /></Svg>
export const IconUndo = () => <Svg size={14} sw={2.2}><path d="M4 9h11a5 5 0 0 1 0 10H9" /><path d="M8 5L4 9l4 4" /></Svg>
export const IconKeyboard = () => <Svg size={16} sw={1.8}><rect x="2.5" y="6" width="19" height="12" rx="2" /><path d="M6.5 10h.01M10 10h.01M14 10h.01M17.5 10h.01M7 14h10" /></Svg>
