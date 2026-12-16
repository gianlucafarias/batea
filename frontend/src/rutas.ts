/** Rutas de archivos en pantalla. Entiende las de macOS (`/Volumes/X/...`, `/Users/x/...`) y las de Windows (`D:/...`, `C:/Users/x/...`).
 *  Las que manda el motor siempre llevan `/`; solo el selector de carpetas de Windows devuelve `D:\...`. */

const CASA_MAC = /^\/Users\/[^/]+/
const CASA_WIN = /^[A-Za-z]:\/Users\/[^/]+/
const DISCO_WIN = /^[A-Za-z]:(?:\/|$)/
const ES_WIN = /^(?:[A-Za-z]:|\\\\)/    // `D:\x`, `D:/x` o `\\servidor\recurso`

/** ¿Es una carpeta del usuario? (`/Users/x/...` en macOS, `C:/Users/x/...` en Windows) */
export function esCasa(ruta: string): boolean {
  return CASA_MAC.test(ruta) || CASA_WIN.test(ruta)
}

/** ¿Está en un disco aparte? (`/Volumes/X/...` en macOS, `D:/...` en Windows) */
export function esDisco(ruta: string | null | undefined): boolean {
  return !!ruta && (ruta.startsWith('/Volumes/') || DISCO_WIN.test(ruta))
}

/** Nombre del disco donde está la ruta: `/Volumes/MUSICA/x` → "MUSICA", `D:/x` → "D:". null si no es de un disco aparte. */
export function nombreDisco(ruta: string | null | undefined): string | null {
  if (!ruta) return null
  if (ruta.startsWith('/Volumes/')) return ruta.split('/')[2]
  return DISCO_WIN.test(ruta) ? ruta.slice(0, 2) : null
}

/** "/Volumes/MUSICA/Techno/2024" → ["MUSICA", "Techno", "2024"]; "/Users/x/Downloads" → ["Tu Mac", "Downloads"] (`equipo` es el nombre de la carpeta personal).
 *  Windows: "D:/Música/Techno" → ["D:", "Música", "Techno"]; "C:/Users/x/Downloads" → ["Tu PC", "Downloads"]. */
export function partes(carpeta: string, equipo = 'Tu Mac'): string[] {
  if (carpeta.startsWith('/Volumes/')) return carpeta.slice(9).split('/')
  const casa = carpeta.match(CASA_MAC) ?? carpeta.match(CASA_WIN)
  if (casa) return [equipo, ...carpeta.slice(casa[0].length).split('/').filter(Boolean)]
  if (DISCO_WIN.test(carpeta)) return [carpeta.slice(0, 2), ...carpeta.slice(2).split('/').filter(Boolean)]
  return carpeta.split('/').filter(Boolean)
}

/** Carpeta principal: la primera carpeta dentro de tu usuario o del disco (Downloads, Music, Mis temas…). */
export function topOf(carpeta: string): string {
  const m = carpeta.match(/^(\/Volumes\/[^/]+|\/Users\/[^/]+)(\/[^/]+)?/) ?? carpeta.match(/^([A-Za-z]:\/Users\/[^/]+|[A-Za-z]:(?=\/[^/]))(\/[^/]+)?/)
  return m ? m[0] : carpeta
}

/** Último nombre de una ruta del motor: "/Volumes/X/Sets" → "Sets"; si no hay, la ruta entera. */
export function nombreCarpeta(ruta: string): string {
  return ruta.split('/').pop() || ruta
}

/** Último nombre de la ruta que devuelve el selector de carpetas (Windows: `D:\Música\Sets`). */
export function nombreElegida(ruta: string): string | undefined {
  return ruta.split(ES_WIN.test(ruta) ? /[\\/]/ : '/').filter(Boolean).pop()
}

/** La ruta de un link `batea://carpeta/...` como la guarda el motor (Windows: `D:\x` → `D:/x`). */
export function rutaDeLink(ruta: string): string {
  return ES_WIN.test(ruta) ? ruta.replace(/\\/g, '/') : ruta
}
