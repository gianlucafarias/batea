import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'

/**
 * Recorrido del primer uso: resalta cada parte real de la pantalla y explica para qué sirve.
 * Cada paso apunta a un elemento con `data-tour="…"`; si no está a la vista (p. ej. la ficha de un
 * tema cerrada) el globo se muestra centrado. Se ve una vez; se vuelve a ver con Ayuda.
 */
interface Step { target?: string; title: string; body: string; openTrack?: boolean }

const STEPS: Step[] = [
  {
    title: 'Bienvenido a Batea',
    body: 'Arma sets con tu librería de rekordbox, Traktor o Serato: ordena tu música, mira qué va después y prueba la mezcla. Nunca la modifica.',
  },
  {
    target: 'nav-home',
    title: 'Bateas: tus cajas de discos',
    body: 'Tus playlists y carpetas, como cajas para revolver. También puedes crear las tuyas.',
  },
  {
    target: 'universe',
    title: 'Universo: tu estilo',
    body: 'Si tienes géneros que no mezclas (techno, cumbia…), elige un universo: todo Batea mira solo esa música.',
  },
  {
    target: 'nav-map',
    title: 'Mapa',
    body: 'Cada punto es un tema. Los que tocaste seguidos quedan cerca. Con la rueda Camelot buscas por tono.',
  },
  {
    target: 'nav-tagger',
    title: 'Etiquetar',
    body: 'Clasifica con el teclado: momento del set, vibra, voces. Más etiquetas, mejores sugerencias.',
  },
  {
    target: 'nav-inbox',
    title: 'Analizar e importar',
    body: 'Batea encuentra la música que no está en tu programa y calcula BPM, tono, energía, intro y outro, de a un tema por vez.',
  },
  {
    target: 'recs',
    openTrack: true,
    title: 'Qué va después',
    body: 'Cada tema tiene su ficha. Abajo, "Qué va después": temas que encajan por BPM y tono, cada uno con su porqué. Con 👍 y 👎 Batea aprende.',
  },
  {
    title: 'Probar mezcla',
    body: '"Probar mezcla" (o la tecla M): eliges el tema que entra, lo ubicas en la grilla y escuchas la transición.',
  },
  {
    target: 'settings',
    title: 'Ajustes',
    body: 'Qué programas lee Batea y cómo ver el tono: Camelot (8A), clásica (Am) u Open Key (1m).',
  },
  {
    target: 'export',
    title: 'Exportar',
    body: 'Lleva tus cajas a rekordbox, Traktor o Serato. El botón Ayuda repite este recorrido.',
  },
]

const DONE_KEY = 'batea.tour.v1'

export function tourSeen(): boolean {
  try { return localStorage.getItem(DONE_KEY) === '1' } catch { return true }
}

function markSeen() {
  try { localStorage.setItem(DONE_KEY, '1') } catch { /* sin almacenamiento */ }
}

interface Box { x: number; y: number; w: number; h: number }

function findTarget(step: Step): Box | null {
  if (!step.target) return null
  const el = document.querySelector<HTMLElement>(`[data-tour="${step.target}"]`)
  if (!el) return null
  const r = el.getBoundingClientRect()
  // solo la parte visible (una sección de la ficha puede seguir más abajo del reproductor)
  const player = document.querySelector('.player-slot')?.getBoundingClientRect()
  const bottomLimit = player && player.height ? player.top : window.innerHeight
  const top = Math.max(r.top, 0), bottom = Math.min(r.bottom, bottomLimit)
  if (r.width < 4 || bottom - top < 24) return null
  const pad = 6
  return { x: r.left - pad, y: top - pad, w: r.width + pad * 2, h: bottom - top + pad * 2 }
}

const CARD_W = 340

function cardPos(box: Box | null, cardH: number): { left: number; top: number } {
  const vw = window.innerWidth, vh = window.innerHeight, m = 16
  if (!box) return { left: (vw - CARD_W) / 2, top: Math.max(m, (vh - cardH) / 2) }
  const clampTop = (t: number) => Math.min(Math.max(m, t), vh - cardH - m)
  const clampLeft = (l: number) => Math.min(Math.max(m, l), vw - CARD_W - m)
  if (box.x + box.w + 14 + CARD_W < vw - m) return { left: box.x + box.w + 14, top: clampTop(box.y) }      // a la derecha
  if (box.x - 14 - CARD_W > m) return { left: box.x - 14 - CARD_W, top: clampTop(box.y) }                  // a la izquierda
  if (box.y + box.h + 14 + cardH < vh - m) return { left: clampLeft(box.x), top: box.y + box.h + 14 }       // abajo
  return { left: clampLeft(box.x), top: clampTop(box.y - cardH - 14) }                                     // arriba
}

export function Tour() {
  const { tour, setTour } = useApp()
  const [i, setI] = useState(0)
  const [box, setBox] = useState<Box | null>(null)
  const [cardH, setCardH] = useState(220)
  const step = STEPS[i]

  const opened = useRef(false)          // el recorrido abrió una ficha: se cierra al terminar
  const close = useCallback(() => {
    markSeen(); setTour(false); setI(0)
    if (opened.current) { useApp.getState().select(null); opened.current = false }
  }, [setTour])

  // pasos que muestran la ficha de un tema: si no hay ninguno abierto, se abre uno
  useEffect(() => {
    if (!tour || !step.openTrack || useApp.getState().selectedId != null) return
    let alive = true
    void (async () => {
      for (const crate of ['top', 'recent', 'all']) {
        const list = await api.tracks(crate).catch(() => [])
        if (!alive) return
        if (list.length) { opened.current = true; useApp.getState().select(list[0].id); return }
      }
    })()
    return () => { alive = false }
  }, [tour, step])

  // si el elemento está fuera de la vista (p. ej. abajo en la ficha), se lo trae
  useEffect(() => {
    if (!tour || !step.target) return
    const t = window.setTimeout(() => {
      document.querySelector(`[data-tour="${step.target}"]`)?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    }, 350)
    return () => window.clearTimeout(t)
  }, [tour, step])

  useLayoutEffect(() => {
    if (!tour) return
    const place = () => setBox(findTarget(step))
    place()
    window.addEventListener('resize', place)
    const iv = window.setInterval(place, 400)        // la ficha o el mapa pueden aparecer/moverse
    return () => { window.removeEventListener('resize', place); window.clearInterval(iv) }
  }, [tour, step])

  useEffect(() => {
    if (!tour) return
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.stopPropagation(); close() }
      if (e.key === 'ArrowRight' || e.key === 'Enter') { e.preventDefault(); if (i < STEPS.length - 1) setI(i + 1); else close() }
      if (e.key === 'ArrowLeft' && i > 0) setI(i - 1)
    }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [tour, i, close])

  if (!tour) return null
  const pos = cardPos(box, cardH)
  const last = i === STEPS.length - 1
  return (
    <div className="tour" role="dialog" aria-modal="true" aria-labelledby="tour-t">
      {box
        ? <div className="tour-hole" style={{ left: box.x, top: box.y, width: box.w, height: box.h }} />
        : <div className="tour-dim" />}
      <div className="tour-card" style={{ left: pos.left, top: pos.top, width: CARD_W }}
        ref={(el) => { if (el && Math.abs(el.offsetHeight - cardH) > 2) setCardH(el.offsetHeight) }}>
        <div className="tour-step num">{i + 1} de {STEPS.length}</div>
        <h3 id="tour-t">{step.title}</h3>
        <p>{step.body}</p>
        <div className="tour-actions">
          <button className="btn ghost sm" onClick={close}>{last ? 'Cerrar' : 'Saltear'}</button>
          <span style={{ flex: 1 }} />
          {i > 0 && <button className="btn sm" onClick={() => setI(i - 1)}>Atrás</button>}
          <button className="btn primary sm" autoFocus onClick={() => (last ? close() : setI(i + 1))}>{last ? 'Empezar' : 'Siguiente'}</button>
        </div>
        <div className="tour-dots" aria-hidden>{STEPS.map((_, k) => <i key={k} className={k === i ? 'on' : ''} />)}</div>
      </div>
    </div>
  )
}
