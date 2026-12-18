import { useLayoutEffect, useRef, useState } from 'react'
import { useApp, type AnalysisChoice } from '../store'
import { ANALYSIS_SECONDS, analysisSummary } from '../util'

const LAST_CHOICE = 'batea.analyze.choice'

function readChoice(): AnalysisChoice {
  try {
    const saved = JSON.parse(localStorage.getItem(LAST_CHOICE) ?? 'null')
    if (typeof saved?.music === 'boolean' && typeof saved?.quality === 'boolean') return saved
  } catch { /* sin almacenamiento o preferencia inválida */ }
  return { music: true, quality: true }
}

const OPTIONS = [
  { kind: 'music', title: 'BPM, tono y estructura', detail: 'Tempo, tono, energía, intro y outro.' },
  { kind: 'quality', title: 'Calidad para el club', detail: 'MP3 inflados, volumen y si carga en el CDJ.' },
] as const

function AnalysisOptions({ musicCount, qualityCount, musicDisabledReason = 'Ya están analizados.', resolve }: {
  musicCount: number
  qualityCount: number
  musicDisabledReason?: string
  resolve: (choice: AnalysisChoice | null) => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const [choice, setChoice] = useState(readChoice)
  const counts = { music: musicCount, quality: qualityCount }
  const disabledReasons = { music: musicDisabledReason, quality: 'Ya tienen nota.' }
  const music = choice.music && musicCount > 0
  const quality = choice.quality && qualityCount > 0

  useLayoutEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])

  const confirm = () => {
    if (!music && !quality) return
    try { localStorage.setItem(LAST_CHOICE, JSON.stringify(choice)) } catch { /* sin almacenamiento */ }
    resolve({ music, quality })
  }

  return (
    <dialog ref={ref} className="modal analyze-dialog" aria-labelledby="analyze-title" aria-describedby="analyze-summary"
      onCancel={(e) => { e.preventDefault(); resolve(null) }}
      onKeyDown={(e) => e.stopPropagation()}>
      <h2 id="analyze-title">¿Qué quieres analizar?</h2>
      <form onSubmit={(e) => { e.preventDefault(); confirm() }}>
        <div className="analyze-options">
          {OPTIONS.map(({ kind, title, detail }) => (
            <label key={kind} className="analyze-option">
              <input type="checkbox" checked={choice[kind] && counts[kind] > 0} disabled={!counts[kind]}
                aria-labelledby={`analyze-${kind}-title`} aria-describedby={`analyze-${kind}-detail`}
                onChange={(e) => setChoice({ ...choice, [kind]: e.target.checked })} />
              <span id={`analyze-${kind}-title`} className="analyze-option-title">{title}</span>
              <span className="num analyze-option-time">~{Math.round(ANALYSIS_SECONDS[kind])} s por tema</span>
              <span id={`analyze-${kind}-detail`} className="analyze-option-detail">
                {counts[kind] ? detail : disabledReasons[kind]}
              </span>
            </label>
          ))}
        </div>
        <div id="analyze-summary" className="analyze-summary" aria-live="polite">
          {analysisSummary(music ? musicCount : 0, quality ? qualityCount : 0)}
        </div>
        <div className="analyze-actions">
          <button type="button" className="btn ghost" onClick={() => resolve(null)}>Cancelar</button>
          <button type="submit" className="btn primary" disabled={!music && !quality}>Analizar</button>
        </div>
      </form>
    </dialog>
  )
}

export function AnalyzeDialog() {
  const prompt = useApp((s) => s.analyzePrompt)
  return prompt && <AnalysisOptions {...prompt} />
}
