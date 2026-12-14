import { useCallback, useRef, type RefObject } from 'react'

/**
 * Teclado de los diálogos propios: al abrir, el foco entra; Tab no se escapa a lo de atrás; al cerrar vuelve a donde
 * estaba. No usa <dialog>.showModal() porque su capa superior taparía los avisos y los menús de Batea.
 *
 * Devuelve el `ref` para la caja del diálogo. El campo que deba arrancar enfocado se marca con `data-autofocus`.
 */
const stack: HTMLElement[] = []

export const dialogOpen = () => stack.length > 0

const FOCUSABLE = 'button, [href], input, select, textarea, summary, [tabindex]:not([tabindex="-1"])'

function tabbables(node: HTMLElement) {
  return [...node.querySelectorAll<HTMLElement>(FOCUSABLE)]
    .filter((el) => !el.matches(':disabled') && !el.closest('[inert]') && el.getClientRects().length > 0)
}

export function useDialog<T extends HTMLElement = HTMLDivElement>(onEscape?: () => void, outer?: RefObject<T | null>) {
  const escape = useRef(onEscape)
  escape.current = onEscape

  return useCallback((node: T | null) => {
    if (outer) outer.current = node
    if (!node) return
    const opener = document.activeElement instanceof HTMLElement && !node.contains(document.activeElement) ? document.activeElement : null
    if (!node.hasAttribute('tabindex')) node.tabIndex = -1
    stack.push(node)
    const first = node.querySelector<HTMLElement>('[data-autofocus]')
    if (first) first.focus({ preventScroll: true })
    else if (!node.contains(document.activeElement)) node.focus({ preventScroll: true })

    const key = (e: KeyboardEvent) => {
      if (stack[stack.length - 1] !== node || e.defaultPrevented) return
      const target = e.target instanceof Element ? e.target : null
      // un <dialog> nativo o un menú abiertos encima manejan su propio teclado
      const native = target?.closest('dialog[open]')
      if ((native && native !== node) || target?.closest('.cm')) return
      if (e.key === 'Escape' && escape.current) {
        e.preventDefault()
        e.stopPropagation()
        escape.current()
        return
      }
      if (e.key !== 'Tab') return
      const list = tabbables(node)
      if (!list.length) { e.preventDefault(); node.focus(); return }
      const at = list.indexOf(document.activeElement as HTMLElement)
      const outside = !node.contains(document.activeElement)
      if (e.shiftKey && (at === 0 || outside || document.activeElement === node)) { e.preventDefault(); list[list.length - 1].focus() }
      else if (!e.shiftKey && (at === list.length - 1 || outside)) { e.preventDefault(); list[0].focus() }
    }
    document.addEventListener('keydown', key)

    return () => {
      document.removeEventListener('keydown', key)
      stack.splice(stack.lastIndexOf(node), 1)
      if (outer) outer.current = null
      const lost = document.activeElement === document.body || document.activeElement === null || node.contains(document.activeElement)
      if (lost && opener?.isConnected) opener.focus({ preventScroll: true })
    }
  }, [outer])
}
