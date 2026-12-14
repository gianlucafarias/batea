import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from 'react'
import { api } from '../../api'
import { spring, usePresence } from '../../lib/motion'
import { playbackBlocked, useApp } from '../../store'
import type { Grid, SetPlan, SetPlanItem, Track } from '../../types'
import { cleanTitle, plural } from '../../util'
import type { SavedMix } from '../mixlab/automation'
import { barAt, clamp } from '../mixlab/model'
import { IconAlert, IconChart, IconList, IconMinus, IconPlus, IconX } from '../icons'
import { Pill } from '../meta'
import { SetChart } from '../SetChart'
import { Seg } from '../../lib/Seg'
import { AudioExportButton } from './AudioExportDialog'
import { exportName } from './audioExport'
import { SetDeck } from './SetDeck'
import { SetList, type ListActions } from './SetList'
import { SetMixer } from './SetMixer'
import { SetPicker, type PickerState } from './SetPicker'
import { SetStrip, type StripHandle } from './SetStrip'
import { SetTransport } from './SetTransport'
import { cabinAt, type Cabin } from './setCabin'
import { SetEngine, type EngineState } from './setEngine'
import { pairKey, without, notEnoughHelp } from './setModel'
import { buildRows, mixSeekTime, soloGaps, trackName, type MixRow } from './setRows'
import { buildTimeline, currentApp, defaultSetBpm, setToTrack, trackToSet, type GridInfo, type SetTimeline } from './setTime'
import { loadWave, pool, type Wave } from './setWave'
import './set.css'

/** Monta la vista «Crear set» (pantalla completa) cuando hay una batea abierta en el store. */
export function SetHost() {
  const id = useApp((s) => s.setView)
  const [shown, closing] = usePresence<number>(id, spring.slow.exit)
  if (shown === null) return null
  return <SetInner key={shown} crateId={shown} closing={closing} />
}

interface Confirm { title: string; body: string; ok: string; run: () => void }
interface UndoEntry { key: string; prev: SavedMix | undefined }
/** Punto al que volver tras recargar el plan: un tema (por aparición) y la posición dentro de él. */
interface Resume { occ: number; tt: number }
interface Built { plan: SetPlan; tl: SetTimeline }

const MAX_UNDO = 60
const BPM_MIN = 40, BPM_MAX = 220
const stored = (k: string, d: boolean) => { try { const v = localStorage.getItem(k); return v === null ? d : v === '1' } catch { return d } }
const store = (k: string, v: boolean) => { try { localStorage.setItem(k, v ? '1' : '0') } catch { /* sin almacenamiento */ } }
const fmtSetBpm = (v: number) => String(Math.round(v * 10) / 10).replace('.', ',')

/** Tema mínimo para el gráfico cuando la lista de la caja no trae uno de los temas del plan. */
const stubTrack = (it: SetPlanItem): Track => ({
  id: it.track_id, title: it.title, artist: it.artist, album: null, label: null, genre: null, remixer: null, bpm: it.bpm, key: it.key,
  duration: it.duration, rating: 0, energy: null, energy_user: null, energy_auto: null, intro_bars: it.intro_bars, outro_bars: it.outro_bars,
  breaks: null, date_added: null, play_count: 0, last_played: null, source: '', color: null, has_art: 0, year: null, filetype: null,
  bitrate: null, hidden: 0, tags: [], online: it.online,
})

function SetInner({ crateId, closing }: { crateId: number; closing: boolean }) {
  const closeSet = useApp((s) => s.closeSet)
  const openMix = useApp((s) => s.openMix)
  const toast = useApp((s) => s.toast)
  const labOpen = useApp((s) => s.mix)

  const [plan, setPlan] = useState<SetPlan | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [grids, setGrids] = useState<Record<number, GridInfo> | null>(null)
  const [gridsOf, setGridsOf] = useState<SetPlan | null>(null)
  const [gridProg, setGridProg] = useState({ done: 0, total: 0 })
  const [bpm, setBpm] = useState<number | null>(null)
  const [bpmText, setBpmText] = useState('')
  const [edits, setEdits] = useState<Record<string, SavedMix>>({})
  const [fixed] = useState<Set<string>>(() => new Set())
  const [undo, setUndo] = useState<UndoEntry[]>([])
  const [confirm, setConfirm] = useState<Confirm | null>(null)
  const [help, setHelp] = useState(false)
  const [solo, setSoloState] = useState(() => stored('batea.set.solo', false))
  const [limiter, setLimiterState] = useState(() => stored('batea.set.limiter', true))
  const [engine, setEngine] = useState<SetEngine | null>(null)
  const [eng, setEng] = useState<EngineState | null>(null)
  const [cabin, setCabin] = useState<Cabin>({ mix: null, left: 0, right: 1 })
  const [mode, setMode] = useState<'list' | 'chart'>('list')
  const [picker, setPicker] = useState<PickerState | null>(null)
  const [editing, setEditing] = useState(false)
  const [tracks, setTracks] = useState<Map<number, Track>>(() => new Map())
  const [wavesVer, setWavesVer] = useState(0)
  const [lowWaves] = useState(() => new Map<number, Wave>())
  const [fullWaves] = useState(() => new Map<number, Wave>())

  const engineRef = useRef<SetEngine | null>(null)
  const resumeAt = useRef(0)
  /** Tema y posición donde seguir al volver del laboratorio o de editar la lista (los tiempos cambian, el tema no). */
  const resume = useRef<Resume | null>(null)
  const hardNext = useRef(false)
  const requestId = useRef(0)
  const bpmTimer = useRef(0)
  const labCheck = useRef<{ key: string; before: string | null } | null>(null)
  const stripRef = useRef<StripHandle>(null)
  const builtRef = useRef<Built | null>(null)

  const load = useCallback(async (): Promise<SetPlan | null> => {
    const id = ++requestId.current
    try {
      const p = await api.setPlan(crateId)
      if (id !== requestId.current) return null
      setPlan(p)
      setError(null)
      return p
    } catch (e) {
      if (id === requestId.current) setError((e as Error).message)
      return null
    }
  }, [crateId])
  useEffect(() => {
    const counter = requestId
    void load()
    return () => { counter.current++ }
  }, [load])

  // datos de los temas (carátula, energía) en el orden de la caja
  useEffect(() => {
    if (!plan) return
    let alive = true
    api.tracks(crateId).then((list) => { if (alive) setTracks(new Map(list.map((t) => [t.id, t]))) }).catch(() => { /* sin datos extra: la lista sigue */ })
    return () => { alive = false }
  }, [plan, crateId])

  // grillas de todos los temas que suenan (hacen falta para el tiempo del set); las ya leídas no se piden de nuevo
  const gridCache = useRef(new Map<number, GridInfo>())
  useEffect(() => {
    if (!plan) return
    let alive = true
    const ids = [...new Set(plan.items.filter((i) => i.online && i.grid !== 'none').map((i) => i.track_id))].filter((id) => !gridCache.current.has(id))
    const finish = () => { if (alive) { setGrids(Object.fromEntries(gridCache.current)); setGridsOf(plan) } }
    if (!ids.length) { finish(); return }
    let done = 0
    setGridProg({ done: 0, total: ids.length })
    void pool(ids, 8, async (id) => {
      try { const g: Grid = await api.grid(id); gridCache.current.set(id, { downbeats: g.downbeats, bpm: g.bpm, duration: g.duration }) } catch { /* sin grilla: el tema se saltea */ }
      done++
      if (alive && (done % 8 === 0 || done === ids.length)) setGridProg({ done, total: ids.length })
    }, () => !alive).then(finish)
    return () => { alive = false }
  }, [plan])

  useEffect(() => {
    if (plan && grids && bpm === null) {
      const b = defaultSetBpm(plan.items, grids)
      setBpm(b)
      setBpmText(fmtSetBpm(b))
    }
  }, [plan, grids, bpm])
  const defaultBpm = useMemo(() => plan && grids ? defaultSetBpm(plan.items, grids) : null, [plan, grids])

  // el plan y su línea de tiempo van juntos: tras recargar (editar, guardar una mezcla) se sigue viendo lo anterior hasta que las grillas nuevas llegan
  const fresh = useMemo<Built | null>(() => {
    if (!plan || !grids || bpm === null || gridsOf !== plan) return null
    const transitions = plan.transitions.map((t) => {
      const e = edits[pairKey(t.a, t.b)]
      return e && t.source !== 'skip' ? { ...t, mix: e as unknown as Record<string, unknown> } : t
    })
    const tl = buildTimeline({ items: plan.items, transitions, grids, bpm, mixFor: (A, B) => edits[pairKey(A.trackId, B.trackId)] ?? null })
    return { plan, tl }
  }, [plan, grids, gridsOf, bpm, edits])
  if (fresh) builtRef.current = fresh
  const built = fresh ?? builtRef.current
  const tl = built?.tl ?? null
  const viewPlan = built?.plan ?? null
  const rows = useMemo(() => built ? buildRows(built.tl, built.plan) : [], [built])
  const editedKeys = useMemo(() => new Set(Object.keys(edits).filter((k) => !fixed.has(k))), [edits, fixed])
  // la mezcla que suena o, si no hay, la próxima (mezcla k = apps[k] → apps[k+1])
  const curRow: MixRow | undefined = rows[cabin.mix ?? cabin.left]

  // ---- motor: uno por vista; se suelta mientras el laboratorio está abierto (decodifica sus propios temas)
  useEffect(() => {
    if (labOpen) return
    const e = new SetEngine({ limiter: stored('batea.set.limiter', true) })
    engineRef.current = e
    setEngine(e)
    setEng(e.getState())
    const off = e.on(setEng)
    return () => {
      off()
      if (e.timeline) {
        const t = e.getTime()
        resumeAt.current = t
        const a = currentApp(e.timeline, t)
        if (a) resume.current = { occ: a.occ, tt: setToTrack(a, t) }
      }
      e.dispose()
      if (engineRef.current === e) engineRef.current = null
      setEngine(null)
    }
  }, [labOpen])

  useEffect(() => {
    if (!engine || !tl) return
    const point = () => {
      const r = resume.current
      resume.current = null
      const a = r ? tl.apps.find((x) => x.occ === r.occ) : undefined
      return a && r ? clamp(trackToSet(a, r.tt), a.setStart, a.setEnd - 0.01) : null
    }
    if (!engine.timeline) {
      engine.load(tl)
      const t = point()
      if (t !== null) engine.seek(t)
      else if (resumeAt.current > 0) engine.seek(Math.min(resumeAt.current, tl.total))
      return
    }
    if (engine.timeline === tl) return
    // lo que suena queda fijo; cambiar el BPM (o la lista) rearma todo desde el mismo punto del tema
    const hard = hardNext.current || tl.bpm !== engine.timeline.bpm
    hardNext.current = false
    engine.updateTimeline(tl, hard)
    const t = point()
    if (t !== null) engine.seek(t)
  }, [engine, tl])

  useEffect(() => { engine?.setLimiter(limiter) }, [engine, limiter])

  const getTime = useCallback(() => engineRef.current?.getTime() ?? resumeAt.current, [])
  const intent = eng?.status === 'playing' || eng?.status === 'preparing'

  // ---- waveforms: baja resolución de todos los temas (línea del set)
  useEffect(() => {
    if (!tl) return
    let alive = true
    let timer = 0
    const bump = () => { if (!timer) timer = window.setTimeout(() => { timer = 0; if (alive) setWavesVer((v) => v + 1) }, 250) }
    const ids = [...new Set(tl.apps.map((a) => a.trackId))].filter((id) => !lowWaves.has(id))
    void pool(ids, 4, async (id) => {
      const w = await loadWave(id, 400)
      if (w && alive) { lowWaves.set(id, w); bump() }
    }, () => !alive)
    return () => { alive = false; window.clearTimeout(timer) }
  }, [tl, lowWaves])

  // overview de los dos decks: más columnas, solo para los temas que se ven en la cabina
  useEffect(() => {
    if (!tl) return
    let alive = true
    const want = [tl.apps[cabin.left], cabin.right != null ? tl.apps[cabin.right] : undefined].filter((a): a is NonNullable<typeof a> => !!a).map((a) => a.trackId)
    for (const id of [...fullWaves.keys()]) if (!want.includes(id)) fullWaves.delete(id)
    void pool(want, 2, async (id) => {
      if (fullWaves.has(id)) return
      const w = await loadWave(id, 1000)
      if (w && alive) { fullWaves.set(id, w); setWavesVer((v) => v + 1) }
    }, () => !alive)
    return () => { alive = false }
  }, [tl, cabin.left, cabin.right, fullWaves])

  // ---- saltos
  const seek = useCallback((t: number) => {
    const e = engineRef.current
    if (e?.timeline) e.seek(clamp(t, 0, e.timeline.total))
  }, [])
  const stepMix = (dir: -1 | 1) => {
    if (!tl || !rows.length) return
    const t = getTime()
    const targets = rows.map((r) => mixSeekTime(tl, r.w))
    let k = -1
    if (dir > 0) k = targets.findIndex((x) => x > t + 0.5)
    else for (let i = targets.length - 1; i >= 0; i--) if (targets[i] < t - 2) { k = i; break }
    if (k < 0) { if (dir < 0) seek(0); else seek(tl.total - 4 * tl.barSec); return }
    seek(targets[k])
  }
  const seekBars = (n: number) => { if (tl) seek(getTime() + n * tl.barSec) }
  const togglePlay = () => {
    const e = engineRef.current
    if (!e) return
    if (intent) e.pause()
    else if (!playbackBlocked()) e.play()
  }

  // qué hay en cada deck (se mira 8 veces por segundo; solo renderiza cuando cambia), y «Solo las mezclas»
  const latest = useRef({ solo, tl })
  latest.current = { solo, tl }
  useEffect(() => {
    if (!engine || !tl) return
    let last = engine.getTime()
    const id = window.setInterval(() => {
      const L = latest.current
      const t = engine.getTime()
      const c = cabinAt(tl, t)
      setCabin((p) => p.mix === c.mix && p.left === c.left && p.right === c.right ? p : c)
      if (L.solo && engine.getState().status === 'playing') {
        // solo cuando el cabezal cruza el borde sonando (un clic adentro de un tramo salteado se respeta)
        const g = soloGaps(tl).find((x) => last < x.from && t >= x.from && t - last < 1.5)
        if (g) { engine.seek(g.to); last = g.to; return }
      }
      last = t
    }, 120)
    return () => window.clearInterval(id)
  }, [engine, tl])
  useEffect(() => {
    if (tl) setCabin(cabinAt(tl, getTime()))
  }, [tl, getTime])

  // ---- BPM del set
  const queueBpm = (v: number, now = false) => {
    const value = clamp(Math.round(v * 10) / 10, BPM_MIN, BPM_MAX)
    setBpmText(fmtSetBpm(value))
    window.clearTimeout(bpmTimer.current)
    if (now) setBpm(value)
    else bpmTimer.current = window.setTimeout(() => setBpm(value), 450)
  }
  useEffect(() => () => window.clearTimeout(bpmTimer.current), [])
  const commitBpm = () => {
    const v = parseFloat(bpmText.replace(',', '.'))
    if (!Number.isFinite(v) || v <= 0) { setBpmText(fmtSetBpm(bpm ?? 120)); return }
    queueBpm(v, true)
  }

  // ---- «Que entre acá» (tecla M): la edición queda en esta vista hasta guardarla en «Probar mezcla»
  const applyEdit = (r: MixRow, fn: (m: SavedMix) => SavedMix) => {
    const m = r.w.mix
    const next = fn(m)
    if (next === m) return
    setUndo((u) => [...u.slice(-(MAX_UNDO - 1)), { key: r.key, prev: edits[r.key] }])
    setEdits((e) => ({ ...e, [r.key]: next }))
    const e = engineRef.current
    if (e && (e.getState().status === 'playing' || e.getState().status === 'preparing')) {
      const t = e.getTime()
      if (t >= r.appA.setStart && t < r.appB.setEnd) toast('Se aplica al volver a pasar: lo que ya está sonando no cambia.')
    }
  }

  const doUndo = () => {
    const last = undo[undo.length - 1]
    if (!last) { toast('No hay nada para deshacer'); return }
    setUndo((u) => u.slice(0, -1))
    setEdits((e) => last.prev ? { ...e, [last.key]: last.prev } : without(e, last.key))
    toast('Deshice el último cambio')
  }

  /** «Que entre acá»: B entra en el compás de A más cercano al cabezal (con Mayús, en el próximo cambio de frase de 8). */
  const entryHere = (phrase: boolean) => {
    const e = engineRef.current
    const r = curRow
    if (!e || !r) return
    const t = e.getTime(), A = r.appA
    if (t < A.setStart || t >= A.setEnd) { toast(`Poné el cabezal sobre el tema A de la mezcla ${r.k + 1} para marcar dónde entra B`); return }
    const tt = setToTrack(A, t)
    const i = barAt(A.db, tt)
    const len = (A.db[i + 1] ?? A.db[i] + (A.db[i] - (A.db[i - 1] ?? A.db[i] - 2))) - A.db[i]
    const at = i + (tt - A.db[i]) / (len || 2)
    const bar = clamp(phrase ? Math.ceil(at / 8 - 1e-9) * 8 : Math.round(at), 0, Math.max(0, A.db.length - 1))
    applyEdit(r, (m) => m.mixBar === bar ? m : { ...m, mixBar: bar })
    toast(`B entra en el compás ${bar + 1} de A`)
  }

  /** Abre la mezcla en «Probar mezcla». Al guardar, el set se recarga y sigue desde el mismo punto del mismo tema. */
  const editMix = (r: MixRow | undefined) => {
    if (!r) return
    // el laboratorio decodifica sus propios temas: el set se frena y suelta su audio (el motor se rearma al volver)
    engineRef.current?.pause()
    const e = engineRef.current
    if (e?.timeline) {
      resumeAt.current = e.getTime()
      const a = currentApp(e.timeline, resumeAt.current)
      if (a) resume.current = { occ: a.occ, tt: setToTrack(a, resumeAt.current) }
    }
    const edited = editedKeys.has(r.key)
    labCheck.current = { key: r.key, before: r.direct?.source === 'saved' ? JSON.stringify(r.direct.mix) : null }
    // con una guardada y ediciones sin fijar, el laboratorio arranca de las ediciones (y sigue sabiendo cuál es la guardada)
    openMix(r.a, r.b, r.origin !== 'saved' || edited ? r.w.mix : undefined, r.origin === 'saved' && edited)
  }

  // al cerrar el laboratorio se vuelve a pedir el plan: puede haber una mezcla nueva guardada
  const wasLab = useRef(false)
  useEffect(() => {
    if (labOpen) { wasLab.current = true; return }
    if (!wasLab.current) return
    wasLab.current = false
    const check = labCheck.current
    labCheck.current = null
    void load().then((p) => {
      if (!p || !check) return
      const t = p.transitions.find((x) => pairKey(x.a, x.b) === check.key)
      // si en el laboratorio se guardó otra mezcla, las ediciones sin fijar de este par ya no valen
      if (t?.source === 'saved' && JSON.stringify(t.mix) !== check.before) {
        setEdits((e) => without(e, check.key))
        setUndo((u) => u.filter((x) => x.key !== check.key))
      }
    })
  }, [labOpen, load])

  // ---- editar la lista (solo cajas propias): por posición en el plan, no por id de tema
  const ids = useMemo(() => viewPlan?.items.map((i) => i.track_id) ?? [], [viewPlan])
  const canEdit = !!viewPlan && viewPlan.crate.kind === 'user' && !viewPlan.truncated
  const lockReason = !viewPlan ? null
    : viewPlan.truncated ? `Se muestran solo los primeros ${viewPlan.items.length} temas: acá no se puede editar.`
      : viewPlan.crate.kind === 'user' ? null
        : viewPlan.crate.kind === 'playlist' ? 'Esta playlist viene de rekordbox y no se edita en Batea.' : 'Esta sesión no se edita: es lo que ya tocaste.'

  /** Recarga el plan tras editar y deja el cabezal en el mismo tema (o en el que ocupa su lugar). */
  const afterEdit = async (point: Resume | null) => {
    useApp.getState().bump()
    hardNext.current = true
    resume.current = point
    if (!(await load())) toast('Se guardó, pero no pude actualizar el set', 'error')
  }
  const here = (): { occ: number; tt: number } | null => {
    const e = engineRef.current
    if (!e?.timeline) return null
    const t = e.getTime()
    const a = currentApp(e.timeline, t)
    return a ? { occ: a.occ, tt: setToTrack(a, t) } : null
  }
  /** El tema que suena conserva su posición; los renglones de después se corren `shift`. */
  const shifted = (from: number, shift: number): Resume | null => {
    const h = here()
    if (!h) return null
    return { occ: h.occ >= from ? h.occ + shift : h.occ, tt: h.tt }
  }
  /** Mete un tema en la posición `index` de la caja y recarga el set. */
  const insertTrack = async (index: number, trackId: number) => {
    const p = viewPlan
    if (!p || editing) return
    setEditing(true)
    try {
      const order = p.items.map((i) => i.track_id)
      order.splice(index, 0, trackId)
      await api.addToCrate(p.crate.id, [trackId])
      await api.reorderCrate(p.crate.id, order)
      toast(`Agregado como tema ${index + 1}`)
      await afterEdit(shifted(index, 1))
    } catch (e) { toast((e as Error).message, 'error') }
    setEditing(false)
  }
  /** Cambia el tema de la posición `index` por otro y recarga el set. */
  const replaceTrack = async (index: number, trackId: number) => {
    const p = viewPlan
    if (!p || editing) return
    setEditing(true)
    try {
      const old = p.items[index]
      const h = here()
      const order = p.items.map((i) => i.track_id)
      order[index] = trackId
      await api.addToCrate(p.crate.id, [trackId])
      await api.removeFromCrate(p.crate.id, old.track_id)
      await api.reorderCrate(p.crate.id, order)
      toast(`Cambiado: sale ${cleanTitle(old.title) || 'el tema'}`)
      // si sonaba el tema cambiado, sigue desde el comienzo del que entró
      await afterEdit(h && h.occ === old.occ ? { occ: old.occ, tt: 0 } : h)
    } catch (e) { toast((e as Error).message, 'error') }
    setEditing(false)
  }
  const pick = (trackId: number) => {
    const st = picker
    if (!st) return
    setPicker(null)
    if (st.mode === 'insert') void insertTrack(st.pos + 1, trackId)
    else void replaceTrack(st.pos, trackId)
  }
  const removeAt = (pos: number) => {
    const p = viewPlan
    if (!p) return
    const it = p.items[pos]
    setConfirm({
      title: 'Quitar del set', body: `«${trackName(it)}» sale de la caja «${p.crate.name}». Después lo podés volver a agregar.`, ok: 'Quitar',
      run: () => void (async () => {
        setEditing(true)
        try {
          const h = here()
          await api.removeFromCrate(p.crate.id, it.track_id)
          toast('Quité el tema del set')
          // si sonaba, sigue en el tema que ocupa su lugar (mismo número de posición); si era uno de antes, se corre uno
          await afterEdit(h && h.occ === it.occ ? { occ: it.occ, tt: 0 } : h && h.occ > it.occ ? { occ: h.occ - 1, tt: h.tt } : h)
        } catch (e) { toast((e as Error).message, 'error') }
        setEditing(false)
      })(),
    })
  }
  const duplicate = async () => {
    if (!viewPlan) return
    try {
      const { id } = await api.duplicateCrate(viewPlan.crate.id)
      useApp.getState().bump()
      toast('Copia creada en tus cajas')
      useApp.getState().openSet(id)
    } catch (e) { toast((e as Error).message, 'error') }
  }
  const openInCrate = (pos: number) => {
    const p = viewPlan
    if (!p) return
    const it = p.items[pos]
    engineRef.current?.pause()
    closeSet()
    const st = useApp.getState()
    st.go('crate', String(p.crate.id))
    st.select(it.track_id)
  }

  const close = () => {
    engineRef.current?.pause()
    closeSet()
  }

  const setSolo = (on: boolean) => { setSoloState(on); store('batea.set.solo', on) }
  const setLimiter = (on: boolean) => { setLimiterState(on); store('batea.set.limiter', on) }
  const toggleHelp = (e: MouseEvent<HTMLButtonElement>) => { e.stopPropagation(); setHelp((h) => !h) }

  const listActions: ListActions = {
    seek, mix: editMix, replace: (pos) => setPicker({ mode: 'replace', pos }), insertAfter: (pos) => setPicker({ mode: 'insert', pos }),
    remove: removeAt, open: openInCrate, add: () => viewPlan && setPicker({ mode: 'insert', pos: viewPlan.items.length - 1 }), duplicate: () => void duplicate(),
  }

  // teclas: siempre la última versión de las acciones, sin re-suscribir
  const K = useRef({ togglePlay, seekBars, stepMix, seek, doUndo, entryHere, editMix, curRow, close, confirm, setConfirm, help, setHelp, tl, picker })
  K.current = { togglePlay, seekBars, stepMix, seek, doUndo, entryHere, editMix, curRow, close, confirm, setConfirm, help, setHelp, tl, picker }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const st = useApp.getState()
      if (e.target instanceof Element && e.target.closest('.audio-export')) return
      if (closing || st.mix) return                                  // el laboratorio abierto encima maneja su teclado
      const L = K.current
      if (L.picker) return                                           // el selector de temas maneja su teclado (Esc lo cierra)
      if (e.key === 'Escape') {
        if (st.analyzePrompt || st.mixPicker != null) return        // el aviso o el selector abierto encima se cierran primero
        if (document.querySelector('.cm:not(.closing)')) return     // un menú abierto se cierra solo
        e.preventDefault()
        e.stopPropagation()
        if (L.confirm) L.setConfirm(null)
        else if (L.help) L.setHelp(false)
        else L.close()
        return
      }
      const target = e.target instanceof HTMLElement ? e.target : null
      if (target?.closest('input, textarea, select, [contenteditable="true"]') || L.confirm || st.mixPicker != null || st.analyzePrompt) return
      if (e.metaKey || e.ctrlKey) {
        if (e.key.toLowerCase() === 'z' && !e.shiftKey && !e.altKey) { e.preventDefault(); e.stopPropagation(); L.doUndo() }
        return
      }
      if (e.altKey) return
      const onButton = !!target?.closest('button')
      const onSlider = !!target?.closest('[role="slider"], [role="spinbutton"]')
      if (e.code === 'Space') {
        if (onButton || onSlider) return
        L.togglePlay()
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        if (onSlider) return
        L.seekBars((e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 16 : 4))
      } else if (e.key === ',' || e.key === '.') {
        L.stepMix(e.key === ',' ? -1 : 1)
      } else if (e.key === 'Home') {
        L.seek(0)
      } else if (e.key === 'End') {
        if (L.tl) L.seek(L.tl.total - 4 * L.tl.barSec)
      } else if (e.key.toLowerCase() === 'm') {
        if (e.repeat) return
        L.entryHere(e.shiftKey)
      } else if (e.key === 'Enter') {
        if (onButton || e.repeat) return
        L.editMix(L.curRow)
      } else if (e.key === '-' || e.key === '+' || e.key === '=') {
        stripRef.current?.zoomBy(e.key === '-' ? 1.6 : 1 / 1.6)
      } else if (e.key === '?') {
        L.setHelp(!L.help)
      } else return
      e.preventDefault()
      e.stopPropagation()
    }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [closing])

  // el menú de atajos se cierra al tocar afuera
  useEffect(() => {
    if (!help) return
    const out = (e: globalThis.PointerEvent) => { if (!(e.target as Element).closest('.set-help')) setHelp(false) }
    window.addEventListener('pointerdown', out)
    return () => window.removeEventListener('pointerdown', out)
  }, [help])

  // ---- vista
  const skippedText = useMemo(() => {
    if (!tl || !viewPlan) return ''
    const label = { offline: 'sin archivo', same_track: 'repetido seguido', no_grid: 'sin grilla' } as const
    return tl.skipped.map((s) => `${viewPlan.items.find((i) => i.occ === s.occ)?.title ?? 'Tema'} (${label[s.reason]})`).join('\n')
  }, [tl, viewPlan])
  const firstWarn = (from: number) => {
    if (!tl || !tl.stretched.length) return
    const next = tl.apps.filter((a) => a.stretchWarn).find((a) => a.setStart > from + 1) ?? tl.apps.find((a) => a.stretchWarn)
    if (next) seek(Math.max(0, next.setStart - 4 * tl.barSec))
  }

  // gráfico: una casilla por renglón del plan; el cabezal sigue al tema que suena
  const chartTracks = useMemo(() => viewPlan?.items.map((it) => tracks.get(it.track_id) ?? stubTrack(it)) ?? [], [viewPlan, tracks])
  const posOf = useMemo(() => new Map((viewPlan?.items ?? []).map((it, i) => [it.occ, i])), [viewPlan])
  const playPos = useCallback((): number | null => {
    const L = latest.current.tl
    if (!L) return null
    const t = getTime()
    const a = currentApp(L, t)
    const i = a ? posOf.get(a.occ) : undefined
    if (!a || i === undefined) return null
    return i + clamp((t - a.setStart) / Math.max(1e-6, a.setEnd - a.setStart), 0, 1)
  }, [getTime, posOf])
  const chartSeek = (index: number, frac: number) => {
    const it = viewPlan?.items[index]
    const a = it ? tl?.apps.find((x) => x.occ === it.occ) : undefined
    if (!a) { toast('Ese tema no suena en el set (sin archivo, sin grilla o repetido)'); return }
    seek(a.setStart + frac * (a.setEnd - a.setStart))
  }

  const ready = !!(viewPlan && tl)
  const L = ready ? tl.apps[cabin.left] : undefined
  const R = ready && cabin.right != null ? tl.apps[cabin.right] : undefined
  const waveOf = (id: number) => fullWaves.get(id) ?? lowWaves.get(id)
  return (
    <div className={`set-view${closing ? ' closing' : ''}`} role="dialog" aria-modal="true" aria-label="Crear set">
      <header className="set-head">
        <div className="set-title">
          <span className="set-eyebrow">Crear set</span>
          <h2 className="ellipsis">{viewPlan?.crate.name ?? plan?.crate.name ?? 'Armando el set…'}</h2>
        </div>
        <div className="grow" />
        {ready && (
          <Seg role="group">
            <button className={mode === 'list' ? 'on' : ''} aria-pressed={mode === 'list'} onClick={() => setMode('list')}><IconList size={14} /> Lista</button>
            <button className={mode === 'chart' ? 'on' : ''} aria-pressed={mode === 'chart'} onClick={() => setMode('chart')}
              title="Energía, BPM y tono de todo el set"><IconChart size={14} /> Gráfico</button>
          </Seg>
        )}
        {ready && bpm !== null && (
          <div className="set-bpm" role="group" aria-label="BPM del set" title="Todos los temas se llevan a este tempo sin cambiar su tono">
            <span className="set-eyebrow">BPM del set</span>
            <button className="btn sm icon" aria-label="Bajar 0,5 BPM" onClick={() => queueBpm((parseFloat(bpmText.replace(',', '.')) || bpm) - 0.5)}><IconMinus size={14} /></button>
            <input className="num" inputMode="decimal" aria-label="BPM del set" value={bpmText} spellCheck={false}
              onChange={(e) => setBpmText(e.target.value)} onBlur={commitBpm}
              onKeyDown={(e) => { if (e.key === 'Enter') { e.currentTarget.blur() } else if (e.key === 'Escape') { setBpmText(fmtSetBpm(bpm)); e.currentTarget.blur(); e.stopPropagation() } }} />
            <button className="btn sm icon" aria-label="Subir 0,5 BPM" onClick={() => queueBpm((parseFloat(bpmText.replace(',', '.')) || bpm) + 0.5)}><IconPlus size={14} /></button>
            {defaultBpm !== null && Math.abs(defaultBpm - bpm) > 0.05 &&
              <button className="btn ghost sm" onClick={() => queueBpm(defaultBpm, true)} title="Vuelve a la mediana de los BPM del set">Usar {fmtSetBpm(defaultBpm)}</button>}
          </div>
        )}
        {viewPlan && tl && <AudioExportButton
          disabled={!tl.apps.length || viewPlan.truncated || built !== fresh}
          title={viewPlan.truncated ? 'La caja es más larga que el set que se pudo cargar.' : undefined}
          onStart={() => engineRef.current?.releaseAudio()}
          source={() => ({
            kind: 'set', title: viewPlan.crate.name, timeline: tl, defaultLimiter: limiter,
            name: exportName(`${viewPlan.crate.name} ${new Date().toLocaleDateString('sv-SE')}`),
          })}
        />}
        <button className="btn ghost icon" onClick={close} aria-label="Cerrar" title="Cerrar (Esc)"><IconX size={16} /></button>
      </header>

      {error && !plan ? (
        <div className="set-state">
          <IconAlert size={18} />
          <p>No pude armar el set: {error}</p>
          <div className="set-state-actions">
            <button className="btn" onClick={() => void load()}>Reintentar</button>
            <button className="btn ghost" onClick={close}>Cerrar</button>
          </div>
        </div>
      ) : !plan ? (
        <div className="set-state"><p className="muted">Armando el set…</p></div>
      ) : plan.items.length < 2 && !tl ? (
        <div className="set-state">
          <p>{plan.items.length === 0 ? 'Esta caja está vacía.' : 'Esta caja tiene un solo tema.'}</p>
          <div className="set-state-actions"><button className="btn" onClick={close}>Volver a la caja</button></div>
        </div>
      ) : !tl || !viewPlan ? (
        <div className="set-state">
          <p className="muted">Leyendo compases… {gridProg.total > 0 && <span className="num">{gridProg.done} de {gridProg.total}</span>}</p>
        </div>
      ) : tl.apps.length < 2 ? (
        <div className="set-state">
          <p>{notEnoughHelp(plan.items)}</p>
          <div className="set-state-actions">
            <button className="btn" onClick={() => void load()}>Reintentar</button>
            <button className="btn ghost" onClick={close}>Volver a la caja</button>
          </div>
        </div>
      ) : (<>
        <div className="set-top">
          <SetStrip ref={stripRef} tl={tl} waves={lowWaves} wavesVer={wavesVer} getTime={getTime} playing={intent} onSeek={seek} />
          <div className="set-top-foot">
            {tl.stretched.length > 0 && (
              <button className="set-flag warn" onClick={() => firstWarn(getTime())}
                title={`Su BPM propio está a más de 5 BPM del set (${fmtSetBpm(tl.bpm)}): suenan muy estirados. Tocá para ir al siguiente.`}>
                <Pill tone="warn" icon={<IconAlert size={12} />}>{plural(tl.stretched.length, 'tema muy estirado', 'temas muy estirados')}</Pill>
              </button>
            )}
            {tl.skipped.length > 0 && <span className="set-flag" title={skippedText}><Pill>{plural(tl.skipped.length, 'tema no suena', 'temas no suenan')}</Pill></span>}
            {viewPlan.truncated && <span className="set-flag"><Pill tone="warn">Se muestran los primeros {viewPlan.items.length} temas de la caja</Pill></span>}
            {error && <span className="set-flag"><Pill tone="bad">No pude actualizar: {error}</Pill></span>}
          </div>
        </div>

        <div className="set-cabin">
          {L ? <SetDeck key={L.id} side="left" role={cabin.mix != null ? 'sale' : 'suena'} app={L} tl={tl} track={tracks.get(L.trackId)} wave={waveOf(L.trackId)} getTime={getTime} onSeek={seek} />
            : <div className="set-deck left empty" />}
          <SetMixer tl={tl} cabin={cabin} row={curRow ?? null} edited={!!curRow && editedKeys.has(curRow.key)} getTime={getTime} />
          {R ? <SetDeck key={R.id} side="right" role={cabin.mix != null ? 'entra' : 'siguiente'} app={R} tl={tl} track={tracks.get(R.trackId)} wave={waveOf(R.trackId)} getTime={getTime} onSeek={seek} />
            : <div className="set-deck right empty"><span className="muted">Es el último tema del set</span></div>}
        </div>

        <div className="set-body">
          {mode === 'list'
            ? <SetList plan={viewPlan} tl={tl} rows={rows} tracks={tracks} cabin={cabin} edited={editedKeys} canEdit={canEdit} lockReason={lockReason} busy={editing} act={listActions} />
            : <SetChart tracks={chartTracks} orderNote={null} session={viewPlan.crate.kind === 'session'}
              onInsert={canEdit ? insertTrack : undefined} onReplace={canEdit ? replaceTrack : undefined}
              onDuplicate={!canEdit && !viewPlan.truncated ? () => void duplicate() : undefined}
              playPos={playPos} onSeek={chartSeek} />}
        </div>

        <SetTransport tl={tl} getTime={getTime} state={eng} intent={intent} onToggle={togglePlay}
          solo={solo} setSolo={setSolo} limiter={limiter} setLimiter={setLimiter} help={help} toggleHelp={toggleHelp} />
      </>)}

      {picker && viewPlan && (
        <SetPicker state={picker} ids={ids} titles={viewPlan.items.map((i) => i.title)} onPick={pick} onClose={() => setPicker(null)} />
      )}

      {confirm && (
        <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && setConfirm(null)}>
          <div className="modal set-confirm" role="alertdialog" aria-modal="true" aria-label={confirm.title}>
            <h2>{confirm.title}</h2>
            <p className="muted">{confirm.body}</p>
            <div className="set-confirm-actions">
              <button className="btn ghost" onClick={() => setConfirm(null)}>Cancelar</button>
              <button className="btn primary" autoFocus onClick={() => { const run = confirm.run; setConfirm(null); run() }}>{confirm.ok}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
