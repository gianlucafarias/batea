import { Component, type ReactNode } from 'react'

interface Props {
  children: ReactNode
  /** con salida: la vista que falló se puede abandonar; sin salida (toda la app), solo queda recargar */
  onHome?: () => void
}

/** Si una vista falla al dibujarse, se avisa ahí en vez de dejar toda la ventana en negro. */
export class ViewBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    const { onHome } = this.props
    return (
      <div className="view-error" role="alert">
        <h3>{onHome ? 'No pude abrir esta vista' : 'Batea tuvo un problema'}</h3>
        <p className="muted">{onHome ? 'El resto de Batea sigue funcionando.' : 'Tu librería y tus datos no se tocaron.'}</p>
        <div>
          {onHome && <button className="btn" onClick={() => { this.setState({ failed: false }); onHome() }}>Volver a Bateas</button>}
          <button className="btn primary" onClick={() => (onHome ? this.setState({ failed: false }) : window.location.reload())}>
            {onHome ? 'Reintentar' : 'Recargar Batea'}
          </button>
        </div>
      </div>
    )
  }
}
