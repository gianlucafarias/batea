import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { create } from 'zustand'
import { useFluidHover } from '../lib/fluidHover'
import { spring, usePresence } from '../lib/motion'

// ------------------------------------------------------------------ piezas
/** Devuelve el foco a donde estaba antes de abrir el menú, para que la acción elegida arranque desde ahí. */
const MenuFocus = createContext<() => void>(() => {})
const menuItems = (menu: Element) => [...menu.querySelectorAll<HTMLElement>(':scope > .cm-item:not(.off)')]
export function Item({ children, onClick, disabled, hint, danger, sub }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; hint?: string; danger?: boolean; sub?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const [left, setLeft] = useState(false)
  const restore = useContext(MenuFocus)
  const enterSub = useRef(false)   // el submenú se abrió con el teclado: el foco entra
  useLayoutEffect(() => {
    if (!open || !ref.current) return
    const r = ref.current.getBoundingClientRect()
    setLeft(r.right + 220 > window.innerWidth)
  }, [open])
  useEffect(() => {
    if (!open || !enterSub.current || !ref.current) return
    enterSub.current = false
    const menu = ref.current.querySelector(':scope > .cm-sub')
    if (menu) menuItems(menu)[0]?.focus()
  }, [open])
  return (
    <div ref={ref} data-fh={disabled ? undefined : ''} className={`cm-item${disabled ? ' off' : ''}${danger ? ' danger' : ''}${sub ? ' has-sub' : ''}`} title={hint}
      role="menuitem" tabIndex={-1} aria-disabled={disabled || undefined} aria-haspopup={sub ? 'menu' : undefined} aria-expanded={sub ? open : undefined}
      onMouseEnter={() => sub && setOpen(true)} onMouseLeave={() => sub && setOpen(false)}
      onKeyDown={(e) => {
        if (!sub) return
        if (e.target === ref.current && e.key === 'ArrowRight' && !disabled) { e.preventDefault(); e.stopPropagation(); enterSub.current = true; setOpen(true) }
        else if (e.target !== ref.current && (e.key === 'ArrowLeft' || e.key === 'Escape')) { e.preventDefault(); e.stopPropagation(); setOpen(false); ref.current?.focus() }
      }}
      onClick={(e) => {
        if (disabled || (e.target as Element).closest('.cm-item') !== ref.current) return
        if (sub) { enterSub.current = e.detail === 0; setOpen(true) } else if (onClick) { restore(); onClick() }
      }}>
      <span>{children}</span>
      {sub && <span className="cm-arrow">›</span>}
      {sub && open && !disabled && <SubMenu left={left}>{sub}</SubMenu>}
    </div>
  )
}
function SubMenu({ left, children }: { left: boolean; children: ReactNode }) {
  const fh = useFluidHover<HTMLDivElement>()
  return <div ref={fh.ref} role="menu" className={`cm cm-sub${left ? ' left' : ''}`}>{fh.highlight}{children}</div>
}
export const Sep = () => <div className="cm-sep" role="separator" />

// ------------------------------------------------------------------ envoltorio
/**
 * Caja flotante del menú: se coloca donde se hizo click sin salirse de la ventana, se cierra con click afuera,
 * Escape, scroll o al perder el foco, y se desvanece rápido con su último contenido.
 * Con el teclado: flechas para recorrer, Enter o Espacio para elegir, → y ← para los submenús, Escape o Tab para salir.
 */
export function MenuShell<T extends { x: number; y: number }>({ live, close, children }: {
  live: T | null
  close: () => void
  children: (menu: T) => ReactNode
}) {
  const [menu, closing] = usePresence(live, spring.fast.exit)
  const ref = useRef<HTMLDivElement | null>(null)
  const { ref: hoverRef, highlight } = useFluidHover<HTMLDivElement>()
  const setRef = useCallback((el: HTMLDivElement | null) => { ref.current = el; hoverRef(el) }, [hoverRef])
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null)
  const opener = useRef<HTMLElement | null>(null)
  const restore = useCallback(() => {
    const active = document.activeElement
    if (!ref.current || (active !== document.body && !ref.current.contains(active))) return
    if (opener.current?.isConnected) opener.current.focus({ preventScroll: true })
    else (active as HTMLElement | null)?.blur()
  }, [])

  useEffect(() => {
    if (!live) return
    const down = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) close() }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
    const wheel = () => close()
    window.addEventListener('mousedown', down)
    window.addEventListener('keydown', key)
    window.addEventListener('wheel', wheel, { passive: true })
    window.addEventListener('blur', close)
    return () => {
      window.removeEventListener('mousedown', down); window.removeEventListener('keydown', key)
      window.removeEventListener('wheel', wheel); window.removeEventListener('blur', close)
    }
  }, [live, close])

  // que no se salga de la ventana (al cerrarse queda donde estaba)
  useLayoutEffect(() => {
    if (!live) return
    if (!ref.current) { setPos(null); return }
    const r = ref.current.getBoundingClientRect()
    setPos({ x: Math.min(live.x, window.innerWidth - r.width - 8), y: Math.min(live.y, window.innerHeight - r.height - 8) })
  }, [live])

  // al abrir, el foco entra al menú (al primer renglón si se abrió con el teclado); al cerrar vuelve a donde estaba
  const shown = !!live && !!pos
  useEffect(() => {
    const node = ref.current
    if (!shown || !node) return
    const active = document.activeElement instanceof HTMLElement && !node.contains(document.activeElement) ? document.activeElement : null
    opener.current = active && active !== document.body ? active : null
    const keyboard = !!opener.current?.matches(':focus-visible')
    const first = keyboard ? menuItems(node)[0] : undefined
    ;(first ?? node).focus({ preventScroll: true })
    return restore
  }, [shown, restore])

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return
    e.stopPropagation()   // mientras el menú tiene el foco, los atajos de atrás no se disparan
    const target = e.target as HTMLElement
    const list = menuItems(target.closest('.cm') ?? e.currentTarget)
    const at = list.indexOf(target)
    const step = (i: number) => list[(i + list.length) % list.length]?.focus()
    if (e.key === 'ArrowDown') step(at + 1)
    else if (e.key === 'ArrowUp') step(at < 0 ? -1 : at - 1)
    else if (e.key === 'Home') step(0)
    else if (e.key === 'End') step(-1)
    else if (e.key === 'Enter' || e.key === ' ') { if (at >= 0) target.click() }
    else if (e.key === 'Escape' || e.key === 'Tab') { restore(); close() }
    else return
    e.preventDefault()
  }

  if (!menu) return null
  return (
    <div ref={setRef} className={`cm${closing ? ' closing' : ''}`} style={{ left: pos?.x ?? menu.x, top: pos?.y ?? menu.y, visibility: pos ? 'visible' : 'hidden' }}
      role="menu" tabIndex={-1} onKeyDown={onKeyDown} onContextMenu={(e) => e.preventDefault()}>
      {highlight}
      <MenuFocus.Provider value={restore}>{children(menu)}</MenuFocus.Provider>
    </div>
  )
}

// ------------------------------------------------------------------ menú genérico
interface PopState {
  menu: { x: number; y: number; head: string; items: (close: () => void) => ReactNode } | null
  open: (m: NonNullable<PopState['menu']>) => void
  close: () => void
}
const usePop = create<PopState>((set) => ({ menu: null, open: (menu) => set({ menu }), close: () => set({ menu: null }) }))

/** Click derecho con un menú armado por quien llama: `items` recibe `close` para cerrarlo antes de actuar. */
export function openContextMenu(e: { clientX: number; clientY: number; preventDefault: () => void; stopPropagation: () => void },
  head: string, items: (close: () => void) => ReactNode) {
  e.preventDefault()
  e.stopPropagation()
  usePop.getState().open({ x: e.clientX, y: e.clientY, head, items })
}

export function PopMenu() {
  const { menu, close } = usePop()
  return <MenuShell live={menu} close={close}>{(m) => (
    <>
      <div className="cm-head ellipsis">{m.head}</div>
      {m.items(close)}
    </>
  )}</MenuShell>
}
