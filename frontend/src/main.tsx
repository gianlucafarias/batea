import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/archivo/wdth.css'
import '@fontsource-variable/jetbrains-mono'
import '@fontsource/permanent-marker'
import './styles.css'
import App from './App'
import { ViewBoundary } from './components/ViewBoundary'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ViewBoundary>
      <App />
    </ViewBoundary>
  </StrictMode>,
)
