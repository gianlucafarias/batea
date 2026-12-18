/** Palabras que cambian según el sistema: en Windows la interfaz no nombra la Mac.
 *  Las funciones son puras y reciben la plataforma, así los tests cubren las dos. */

export type Plataforma = 'mac' | 'windows'

/** WebView2 (Windows) trae "Windows" en el user agent; en la Mac no. */
export function detectar(userAgent: string): Plataforma {
  return /Windows/i.test(userAgent) ? 'windows' : 'mac'
}

export const PLATAFORMA: Plataforma = detectar(typeof navigator === 'undefined' ? '' : navigator.userAgent)

/** "Mac" o "PC": para frases como `esta ${equipo(p)}` o `en la ${equipo(p)}`. */
export function equipo(p: Plataforma = PLATAFORMA): string {
  return p === 'windows' ? 'PC' : 'Mac'
}

/** "Mostrar en Finder" / "Mostrar en el Explorador" */
export function mostrarEnGestor(p: Plataforma = PLATAFORMA): string {
  return p === 'windows' ? 'Mostrar en el Explorador' : 'Mostrar en Finder'
}

export function errorMostrarArchivo(p: Plataforma = PLATAFORMA): string {
  return p === 'windows' ? 'No pude mostrar el archivo en el Explorador.' : 'No pude mostrar el archivo en Finder.'
}

export function errorMostrarCarpeta(p: Plataforma = PLATAFORMA): string {
  return p === 'windows' ? 'No pude mostrar la carpeta en el Explorador.' : 'No pude mostrar la carpeta en Finder.'
}

/** Dónde queda el registro del motor (lo que lee el que arma el reporte si Batea no abre). */
export function rutaLog(p: Plataforma = PLATAFORMA): string {
  return p === 'windows' ? '%LOCALAPPDATA%\\Batea\\Logs\\Batea.log' : '~/Library/Logs/Batea.log'
}

/** Etiquetas de atajos (las que se ven en pantalla). */
export function atajo(accion: 'guardar' | 'deshacer' | 'volver', p: Plataforma = PLATAFORMA): string {
  if (p === 'windows') return { guardar: 'Ctrl+S', deshacer: 'Ctrl+Z', volver: 'Alt+←' }[accion]
  return { guardar: '⌘S', deshacer: '⌘Z', volver: '⌘[' }[accion]
}

/** ¿Es el atajo de "Volver"? Mac: ⌘[ · Windows: Alt+←. */
export function esAtajoVolver(e: { metaKey: boolean; altKey: boolean; key: string }, p: Plataforma = PLATAFORMA): boolean {
  return p === 'windows' ? e.altKey && e.key === 'ArrowLeft' : e.metaKey && e.key === '['
}

/** Solo macOS pide permiso para leer carpetas y discos. */
export function pideAutorizacion(p: Plataforma = PLATAFORMA): boolean {
  return p === 'mac'
}

/** Opción «Toda la Mac y los discos»: título y detalle. */
export function buscarEnTodo(p: Plataforma = PLATAFORMA): { titulo: string; detalle: string } {
  return p === 'windows'
    ? { titulo: 'Toda la PC y los discos', detalle: 'Batea solo lee.' }
    : { titulo: 'Toda la Mac y los discos', detalle: 'macOS te va a pedir permiso. Batea solo lee.' }
}
