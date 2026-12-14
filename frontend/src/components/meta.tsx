import type { ReactNode } from 'react'

/** Un número fuerte y su unidad en texto normal: «688 temas». Con `label` queda apilado: el nombre arriba y el número abajo. */
export function Stat({ n, unit, label, title }: { n: ReactNode; unit?: string; label?: string; title?: string }) {
  return (
    <span className={`stat${label ? ' stack' : ''}`} title={title}>
      {label && <span className="stat-l">{label}</span>}
      <span className="stat-v"><b className="num">{n}</b>{unit && <span className="stat-u">{unit}</span>}</span>
    </span>
  )
}

/** Varias Stat en fila, separadas por un trazo fino (no por «·»). */
export const Stats = ({ children, className = '' }: { children: ReactNode; className?: string }) => <div className={`stats ${className}`}>{children}</div>

export type Tone = 'neutral' | 'ok' | 'warn' | 'bad' | 'info'

/** Etiqueta como las de la lista (mini-tags): relleno neutro; el color va solo en el texto y el ícono. */
export function Pill({ tone = 'neutral', icon, sm, title, children }: { tone?: Tone; icon?: ReactNode; sm?: boolean; title?: string; children?: ReactNode }) {
  return <span className={`pill ${tone}${sm ? ' sm' : ''}`} title={title}>{icon}{children != null && <span>{children}</span>}</span>
}

/** Ícono + nombre: de dónde es algo (Tu Mac, un disco, una fecha). */
export function Meta({ icon, children, title }: { icon?: ReactNode; children: ReactNode; title?: string }) {
  return <span className="mi" title={title}>{icon}<span className="ellipsis">{children}</span></span>
}

/** El dato de un encabezado: etiqueta neutra de 22 px con ícono, número en negrita y unidad. Es la única forma de poner datos junto a un título. */
export function Chip({ icon, n, unit, title, tone }: { icon: ReactNode; n?: ReactNode; unit?: string; title?: string; tone?: Tone }) {
  return <Pill icon={icon} tone={tone} title={title}>{n != null && <b className="num">{n}</b>}{unit ? `${n != null ? ' ' : ''}${unit}` : ''}</Pill>
}

/** Fila de Chip junto al título de una vista. */
export const HeadMeta = ({ children }: { children: ReactNode }) => <div className="hm">{children}</div>
