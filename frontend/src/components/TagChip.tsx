import type { ReactNode } from 'react'

/**
 * La etiqueta de un tema: un solo diseño en toda la app (el de Etiquetar).
 * Con `onClick` es un botón que se puede prender y apagar (`on`); sin `onClick` solo muestra la etiqueta que el tema ya tiene:
 * mismo aspecto, pero sin hover ni cursor de mano ni nada que parezca un interruptor.
 * `hotkey` pone la letra de atajo (Etiquetar); sin ella va un punto del color de la etiqueta.
 */
export function TagChip({ name, color, on, auto, hotkey, count, title, disabled, rebinding, excluded, muted, onClick, children }: {
  name: ReactNode; color?: string | null; on?: boolean; auto?: boolean; hotkey?: string | null | false; count?: ReactNode
  title?: string; disabled?: boolean; rebinding?: boolean; excluded?: boolean; muted?: boolean; onClick?: (e: React.MouseEvent<HTMLButtonElement>) => void; children?: ReactNode
}) {
  const style = { ['--c' as string]: color ?? undefined }
  const body = (
    <>
      {hotkey === false || hotkey === undefined
        ? <i className="tc-dot" aria-hidden />
        : <kbd className={hotkey ? '' : 'none'}>{hotkey || '·'}</kbd>}
      <span className="tc-name">{name}</span>
      {count != null && <span className="tc-n num">{count}</span>}
      {children}
    </>
  )
  if (!onClick) return <span className={`tagchip ro${auto ? ' auto' : ''}`} style={style} title={title}>{body}</span>
  return (
    <button type="button" className={`tagchip tog${on ? ' on' : ''}${auto ? ' auto' : ''}${rebinding ? ' rebinding' : ''}${excluded ? ' excl' : ''}${muted ? ' dim' : ''}`} style={style} title={title}
      aria-pressed={on} disabled={disabled} onClick={onClick}>{body}</button>
  )
}
