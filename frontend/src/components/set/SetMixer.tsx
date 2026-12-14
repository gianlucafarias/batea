import { useEffect, useRef, type CSSProperties } from 'react'
import { KeyBadge } from '../bits'
import { Crossfader } from '../mixlab/Controls'
import { KILL, signed } from '../mixlab/model'
import { Pill, Stat } from '../meta'
import { cabinAt, keyRelation, mixValuesAt, type Cabin } from './setCabin'
import { STYLES } from './setModel'
import { fmtClock, type MixRow } from './setRows'
import type { SetTimeline } from './setTime'

const BANDS = [['Agudos', 2], ['Medios', 1], ['Graves', 0]] as const
const noChange = () => undefined
const noFader = () => 0.5
const angle = (db: number) => (db < 0 ? db / -KILL * 124 : db / 6 * 124)

/** Ganancia de cada canal según la ley del crossfader (la misma que usa el motor): solo para el vúmetro. */
function gains(x: number, blend: boolean): [number, number] {
  return blend ? [x >= 1 ? 0 : Math.cos(x * Math.PI / 2), Math.sin(x * Math.PI / 2)] : [Math.min(1, 2 * (1 - x)), Math.min(1, 2 * x)]
}

interface Props { tl: SetTimeline; cabin: Cabin; row: MixRow | null; edited: boolean; getTime: () => number }

/**
 * Mixer del medio, solo para mirar. Los EQ y el crossfader son los de «Probar mezcla» (DeckEQ y Crossfader) y se
 * mueven por cuadro con la automatización de la mezcla en curso, escribiendo directo en el DOM (sin re-render).
 */
export function SetMixer({ tl, cabin, row, edited, getTime }: Props) {
  const root = useRef<HTMLDivElement>(null)
  const k = cabin.mix
  const tlRef = useRef(tl)
  tlRef.current = tl

  useEffect(() => {
    const el = root.current
    if (!el) return
    el.querySelectorAll<HTMLElement>('[role="slider"]').forEach((n) => n.setAttribute('tabindex', '-1'))
    // filas Agudos, Medios, Graves de cada canal; `idx` lleva cada una a su lugar en [grave, medio, agudo]
    const rowsOf = (c: string) => [...el.querySelectorAll<HTMLElement>(`.vert.${c} .mx-knob`)]
    const numsOf = (c: string) => [...el.querySelectorAll<HTMLElement>(`.vert.${c} .mx-band-value .num`)]
    const knobs = [...rowsOf('a'), ...rowsOf('b')]
    const nums = [...numsOf('a'), ...numsOf('b')]
    const order = [2, 1, 0, 5, 4, 3]
    const fader = el.querySelector<HTMLElement>('.mx-fader')
    const segsA = [...el.querySelectorAll<HTMLElement>('.meter.a i')]
    const segsB = [...el.querySelectorAll<HTMLElement>('.meter.b i')]
    const bars = el.querySelector<HTMLElement>('.autoprog i')
    const barsText = el.querySelector<HTMLElement>('.sm-bars')
    const shown = knobs.map(() => NaN)
    let raf = 0
    let fx = NaN, la = NaN, lb = NaN
    const light = (segs: HTMLElement[], g: number) => {
      const n = Math.round(Math.min(1, Math.max(0, g)) * segs.length)
      segs.forEach((sg, i) => { sg.style.background = i >= n ? 'var(--surface-3)' : i < 8 ? 'var(--ok)' : i < 10 ? 'var(--warn)' : 'var(--danger)' })
    }
    const frame = () => {
      raf = requestAnimationFrame(frame)
      const t = getTime()
      const T = tlRef.current
      const live = cabinAt(T, t).mix
      const v = mixValuesAt(T, live, t)
      const all = [...v.a, ...v.b]
      order.forEach((src, i) => {
        const db = all[src]
        if (Math.abs(db - shown[i]) < 0.05) return
        shown[i] = db
        const kn = knobs[i]
        if (!kn) return
        const killed = db <= KILL + 0.01
        kn.style.setProperty('--angle', `${angle(db)}deg`)
        kn.classList.toggle('is-killed', killed)
        kn.setAttribute('aria-valuenow', String(Math.round(db)))
        if (nums[i]) nums[i].textContent = killed ? 'Kill' : `${signed(Math.round(db))} dB`
      })
      if (fader && v.x !== fx) { fx = v.x; fader.style.setProperty('--position', `${v.x * 100}%`) }
      const w = live == null ? undefined : T.mixes[live]
      const [ga, gb] = live == null ? [1, 0] : gains(v.x, w?.mix.style === 'blend')
      if (ga !== la) { la = ga; light(segsA, ga) }
      if (gb !== lb) { lb = gb; light(segsB, gb) }
      if (w) {
        const done = Math.min(w.mix.length, Math.max(0, (t - w.start) / T.barSec))
        if (bars) bars.style.width = `${done / w.mix.length * 100}%`
        const txt = `c. ${Math.min(w.mix.length, Math.floor(done) + 1)} / ${w.mix.length}`
        if (barsText && barsText.textContent !== txt) barsText.textContent = txt
      } else {
        if (bars) bars.style.width = '0%'
        const nx = T.mixes.find((m) => m.start > t)
        const txt = nx ? `próxima en ${fmtClock(nx.start - t)}` : 'sin más mezclas'
        if (barsText && barsText.textContent !== txt) barsText.textContent = txt
      }
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [getTime])

  const nextRow = row
  const rel = nextRow ? keyRelation(nextRow.A.key, nextRow.B.key) : null
  const style = row ? STYLES.find((s) => s.id === row.w.mix.style)?.label ?? 'Graves' : ''
  const origin = !row ? '' : edited ? 'Editada' : row.origin === 'saved' ? 'Guardada' : 'Automática'
  const inMix = k != null

  const eqCol = (c: 'a' | 'b') => (
    <div className={`vert ${c} deck${c.toUpperCase()}`}>
      <span className="chan">{c.toUpperCase()}</span>
      {BANDS.map(([label]) => (
        <div className="mx-eq-band" key={label}>
          <span className="mx-eq-label">{label}</span>
          <div className="mx-knob" style={{ '--angle': '0deg' } as CSSProperties}><span className="mx-knob-dial" /></div>
          <div className="mx-band-value"><span className="num">0 dB</span></div>
        </div>
      ))}
    </div>
  )
  const meter = (c: 'a' | 'b') => (
    <span className="meter-w" title={`Nivel del canal ${c.toUpperCase()} según el crossfader`}>
      <span className={`meter ${c}`}>{Array.from({ length: 12 }, (_, i) => <i key={i} />)}</span>
    </span>
  )
  return (
    <section className="mixer" ref={root} aria-label="Mixer (solo lectura)" data-live={inMix ? '' : undefined}>
      <div className="mxh">
        <div>
          <span className="eyebrow-u">{inMix && row ? `Mezcla ${row.k + 1} → ${row.k + 2}` : row ? `Próxima: mezcla ${row.k + 1} → ${row.k + 2}` : 'Sin mezclas'}</span>
          <h3>{row ? <>{row.w.mix.custom ? 'Curva editada' : style}<Stat n={row.w.mix.length} unit="compases" /></> : '—'}</h3>
        </div>
        {row && (
          <div className="mxkeys">
            <div style={{ display: 'grid', gap: 3, justifyItems: 'end' }}>
              <span><KeyBadge k={row.A.key} /><span className="arrow"> → </span><KeyBadge k={row.B.key} /></span>
              {rel && <Pill tone={rel.tone === 'ok' ? 'ok' : rel.tone === 'risky' ? 'warn' : rel.tone === 'clash' ? 'bad' : 'neutral'} title="Relación de tono entre los dos temas">{rel.word}</Pill>}
            </div>
          </div>
        )}
      </div>
      <div className="strips">
        {meter('a')}
        {eqCol('a')}
        {eqCol('b')}
        {meter('b')}
      </div>
      <div className="mixer-ro"><Crossfader value={0} auto held={false} onTouch={noFader} onChange={noChange} /></div>
      <div className="mixfoot">
        <div className="autolbl">
          <i className="led" aria-hidden />
          {row ? <><span>Automatización</span><b>{style}</b><Pill>{origin}</Pill></> : <span>Sin automatización</span>}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <div className="autoprog" style={{ flex: 1 }} aria-hidden><i /></div>
          <span className="sm-bars num muted" style={{ fontSize: 10.5 }} />
        </div>
      </div>
    </section>
  )
}
