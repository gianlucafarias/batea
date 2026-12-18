import { SessionsStats } from './components/SessionsStats'
import { ViewBoundary } from './components/ViewBoundary'
import { dialogOpen } from './lib/useDialog'
import { SettingsDialog } from './components/Settings'
import { useCallback, useEffect, useState } from 'react'
import { CrateView } from './components/CrateView'
import { Home } from './components/Home'
import { Inbox } from './components/Inbox'
import { MapScreen } from './components/MapScreen'
import { MixLab } from './components/MixLab'
import { SetHost } from './components/set/SetView'
import { MixPickerHost } from './components/MixPicker'
import { AnalyzeDialog } from './components/AnalyzeDialog'
import { Tagger } from './components/Tagger'
import { UniverseEditor } from './components/Universe'
import { ExportDialog, Player, PromptModal, Toasts } from './components/Overlays'
import { CueEditor } from './components/CueEditor'
import { PopMenu } from './components/ContextMenu'
import { EditTrackDialog, TrackMenu } from './components/TrackMenu'
import { Sidebar } from './components/Sidebar'
import { TrackPanel } from './components/TrackPanel'
import { Splash, Welcome } from './components/Welcome'
import { UpdateScreen } from './components/Update'
import { Tour, tourSeen } from './components/Tour'
import { api } from './api'
import { drainLinks } from './links'
import { isActiveJob } from './sources'
import { useApp, usePlayer } from './store'
import { spring, usePresence } from './lib/motion'
import { esAtajoVolver } from './plataforma'

// el mapa 3D trae three.js (pesado): se carga recién cuando se abre

export default function App() {
  const { view, loadMeta, selectedId, trackJob, booted, bootError, welcome, update } = useApp()
  // la ficha entra deslizándose al abrirse y sale (más corto) al cerrarse; cambiar de tema no la vuelve a animar
  const [panelId, panelClosing] = usePresence(view !== 'tagger' ? selectedId : null, spring.slow.exit)

  // Arranque: hasta que el motor contesta se ve la pantalla de arranque (no la app vacía). Si es la primera vez
  // (la librería está vacía y la presentación nunca se vio) se muestra la bienvenida mientras se importa.
  const boot = useCallback(() => {
    useApp.setState({ bootError: false })
    // Antes de abrir nada se mira si esta versión todavía sirve (si no hay conexión, se sigue con lo último que se supo)
    api.update().catch(() => null)
      .then((u) => {
        useApp.setState({ update: u })
        if (u?.must_update) return null
        return loadMeta()
      })
      .then(async (skipped) => {
        if (skipped === null) return
        const st = useApp.getState().status
        // primera vez: se le pregunta qué traer (nada se importa ni se busca antes de que lo confirme)
        useApp.setState({ booted: true, welcome: st && !st.welcome_done && st.library_tracks === 0 ? 'first' : null })
        for (const j of st?.jobs ?? []) if (isActiveJob(j)) trackJob(j)
      })
      .catch(() => useApp.setState({ bootError: true }))
  }, [loadMeta, trackJob])
  useEffect(() => { boot() }, [boot])

  // recorrido guiado: una sola vez, al entrar a la app (después de la bienvenida, si la hubo)
  useEffect(() => {
    if (!booted || welcome || update?.must_update || tourSeen()) return
    const t = window.setTimeout(() => useApp.getState().setTour(true), 900)
    return () => window.clearTimeout(t)
  }, [booted, welcome, update?.must_update])

  // Arrastrar archivos o carpetas a la ventana: la app nativa recibe las rutas y Batea los trae
  const [dragging, setDragging] = useState(false)
  useEffect(() => {
    let depth = 0
    const isFiles = (e: DragEvent) => !!e.dataTransfer && [...e.dataTransfer.types].includes('Files')
    const enter = (e: DragEvent) => { if (isFiles(e)) { depth++; setDragging(true) } }
    const leave = (e: DragEvent) => { if (isFiles(e)) { depth = Math.max(0, depth - 1); if (!depth) setDragging(false) } }
    const over = (e: DragEvent) => { if (isFiles(e)) e.preventDefault() }
    const drop = (e: DragEvent) => {
      if (!isFiles(e)) return
      e.preventDefault(); depth = 0; setDragging(false)
      if (!window.pywebview) { useApp.getState().toast('Arrastrar archivos funciona dentro de la app de Batea', 'error'); return }
      // el motor ya empezó a traerlos: lo seguimos enseguida
      setTimeout(async () => { for (const j of await api.jobs()) if (isActiveJob(j)) useApp.getState().trackJob(j) }, 700)
      useApp.getState().go('inbox')
    }
    window.addEventListener('dragenter', enter); window.addEventListener('dragleave', leave)
    window.addEventListener('dragover', over); window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('dragenter', enter); window.removeEventListener('dragleave', leave)
      window.removeEventListener('dragover', over); window.removeEventListener('drop', drop)
    }
  }, [])

  // Batea también arranca trabajos sola (buscar música al abrir o al conectar un disco): seguirlos acá
  useEffect(() => {
    const iv = window.setInterval(async () => {
      try {
        for (const j of await api.jobs()) if (isActiveJob(j)) useApp.getState().trackJob(j)
      } catch { /* el motor puede estar reiniciando */ }
      void drainLinks()
      // Windows: un disco cambió de letra y Batea arregló sus rutas (el motor lo devuelve una sola vez)
      api.avisoDiscos().then((r) => { if (r.aviso) useApp.getState().toast(r.aviso.texto) }).catch(() => {})
    }, 4000)
    return () => window.clearInterval(iv)
  }, [])

  // Links batea:// desde otras apps (Claude, Codex, T3…): la ventana nativa avisa al instante; si no, al volver a la ventana
  useEffect(() => {
    const w = window as unknown as { __bateaOpen?: () => void }
    w.__bateaOpen = () => { void drainLinks() }
    void drainLinks()
    window.addEventListener('focus', w.__bateaOpen)
    return () => { window.removeEventListener('focus', w.__bateaOpen!); delete w.__bateaOpen }
  }, [])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
      const st = useApp.getState()
      if (st.mix || st.setView != null || st.mixPicker != null || st.analyzePrompt || dialogOpen()) return
      if (e.key.toLowerCase() === 'm' && !e.metaKey && !e.ctrlKey && !e.altKey && !e.repeat && st.view !== 'tagger' && st.selectedId != null) {
        e.preventDefault()
        st.openMixPicker(st.selectedId)
        return
      }
      const button = e.target instanceof Element && e.target.closest('button, [role="button"]')
      if (e.code === 'Space' && !e.defaultPrevented && !button) {
        e.preventDefault()
        usePlayer.getState().toggle()
      }
      if (e.key === 'Escape') useApp.getState().select(null)
      if (esAtajoVolver(e)) { e.preventDefault(); useApp.getState().goBack() }
    }
    // botón "atrás" del mouse
    const onMouseUp = (e: MouseEvent) => { if (e.button === 3) { e.preventDefault(); useApp.getState().goBack() } }
    // Un botón clickeado con el mouse no se queda con el foco: si no, Espacio o Enter lo volverían a apretar
    const onClick = (e: MouseEvent) => {
      const el = document.activeElement as HTMLElement | null
      if (e.detail > 0 && el?.tagName === 'BUTTON') el.blur()
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('click', onClick)
    window.addEventListener('mouseup', onMouseUp)
    return () => { window.removeEventListener('keydown', onKey); window.removeEventListener('click', onClick); window.removeEventListener('mouseup', onMouseUp) }
  }, [])

  if (update?.must_update) return <UpdateScreen info={update} />
  if (!booted) return <Splash error={bootError} onRetry={boot} />
  if (welcome) return <><Welcome mode={welcome} /><Toasts /></>

  return (
    <div className="app">
      <Sidebar />
      <main className="main" data-tour="tracks">
        <ViewBoundary key={view} onHome={() => useApp.getState().go('home')}>
        {view === 'home' && <Home />}
        {view === 'crate' && <CrateView />}
        {view === 'map' && <MapScreen />}
        {view === 'inbox' && <Inbox />}
        {view === 'tagger' && <Tagger />}
        {view === 'sessions' && <SessionsStats />}
        </ViewBoundary>
      </main>
      <div className="panel-slot">
        {panelId != null && <div className={`tpanel-anim${panelClosing ? ' closing' : ''}`}>
          <ViewBoundary key={panelId} onHome={() => { useApp.getState().select(null); useApp.getState().go('home') }}><TrackPanel id={panelId} /></ViewBoundary>
        </div>}
      </div>
      <div className="player-slot"><Player /></div>
      <ExportDialog />
      <SettingsDialog />
      <UniverseEditor />
      <SetHost />
      <MixLab />
      <MixPickerHost />
      <PromptModal />
      <AnalyzeDialog />
      <TrackMenu />
      <PopMenu />
      <CueEditor />
      <EditTrackDialog />
      <Tour />
      <Toasts />
      {dragging && <div className="drop-ov"><div><h2>Suelta para traer a Batea</h2><div className="muted">Temas sueltos o carpetas enteras.</div></div></div>}
    </div>
  )
}
