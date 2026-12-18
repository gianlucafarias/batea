import { Pill, Stat, Stats } from './meta'
import { TagChip } from './TagChip'
import { ArtistLinks } from './Artist'
import { QualityCard } from './Quality'
import { AnalysisNotice } from './Analysis'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type TrackSource } from '../api'
import { nombreDisco } from '../rutas'
import { sourceLabel } from '../sources'
import { useApp, usePlayer } from '../store'
import type { Recommendation, Relation, Track, TrackDetail } from '../types'
import { cleanTitle, fmtBpm, fmtDate, fmtTime, keyColor, ROLE_CATEGORIES } from '../util'
import { EnergyEditor, KeyBadge, KeyText, Sleeve, Stars } from './bits'
import { groupTags } from './FilterBar'
import { IconBookmark, IconCheck, IconChevronDown, IconEye, IconEyeOff, IconFinder, IconLink, IconPencil, IconMix, IconPause, IconPlay, IconPlus, IconSearch, IconTag, IconThumbDown, IconThumbUp, IconX } from './icons'
import { LiveWaveform, useWaveform } from './Waveform'
import { GlyphSwap, HoverList } from '../lib/fluidHover'
import { Seg } from '../lib/Seg'
import '../mixpicker.css'
import { errorMostrarArchivo, mostrarEnGestor } from '../plataforma'


const REL_LABEL = { mix: 'Mezcla bien con', mashup: 'Mashup con', similar: 'Misma vibra que', history: 'Lo tocaste con', avoid: 'No va con' } as const

const REL_KINDS: { kind: Relation['kind']; label: string; hint: string }[] = [
  { kind: 'mix', label: 'Mezcla bien', hint: 'La transición funciona' },
  { kind: 'mashup', label: 'Mashup', hint: 'Se pueden tocar uno encima del otro' },
  { kind: 'similar', label: 'Misma vibra', hint: 'Intercambiables' },
  { kind: 'avoid', label: 'No van', hint: 'No sugerirlo más' },
]

function toTrack(d: TrackDetail): Track { return d }

function SourceDifferences({ sources, track }: { sources: TrackSource[]; track: TrackDetail }) {
  const tone = track.key?.trim().toUpperCase()
  const lines = sources.flatMap((source) => {
    const sourceTone = source.key_camelot?.trim().toUpperCase()
    const bpmDiffers = track.bpm && source.bpm && Math.abs(track.bpm - source.bpm) >= 0.5
    const toneDiffers = tone && sourceTone && tone !== sourceTone
    if (!bpmDiffers && !toneDiffers) return []
    return (
      <div key={source.source}>
        {source.label || sourceLabel(source.source)} dice{' '}
        <span className="num">
          {bpmDiffers ? `${fmtBpm(source.bpm)} BPM` : null}
          {bpmDiffers && toneDiffers ? ' y ' : null}
          {toneDiffers ? <KeyText k={sourceTone} /> : null}
        </span>
      </div>
    )
  })
  return lines.length ? <div className="track-source-diffs">{lines}</div> : null
}

/** Una sola línea gris debajo del título: artista · 144 BPM · 4A (en su color) · algo más. */
/** Por qué no se puede escuchar y qué hacer. */
function offlineHelp(path: string | null | undefined) {
  const disk = nombreDisco(path)
  return disk ? `${disk} no está conectado.` : 'No encuentro el archivo.'
}

const PROGRAM: Record<string, string> = { rekordbox: 'rekordbox', traktor: 'Traktor', serato: 'Serato' }

/** De dónde sale el BPM y el tono de este tema, en una línea: así se entiende por qué puede diferir de otro programa. */
function AnalysisOrigin({ d }: { d: TrackDetail }) {
  const prog = PROGRAM[d.source] ?? null
  const bpmFrom = d.analyzed === 'audio' ? 'Batea' : prog ?? 'Batea'
  let key: string
  if (!d.key) key = prog ? `${prog} no analizó el tono de este tema (actívalo en ${prog} o complétalo en Analizar e importar)` : 'sin tono todavía'
  else if (d.key_est) key = 'estimado por Batea (puede no coincidir con rekordbox)'
  else if (prog && d.analyzed !== 'audio') key = prog
  else key = 'Batea o la etiqueta del archivo'
  return <div className="origin faint">BPM: {bpmFrom} · Tono: {key}</div>
}

function Meta({ artist, bpm, k, extra }: { artist?: string | null; bpm?: number | null; k?: string | null; extra?: string | null }) {
  const parts: React.ReactNode[] = []
  if (artist) parts.push(<span className="ellipsis">{artist}</span>)
  if (bpm) parts.push(<span className="num">{`${fmtBpm(bpm)} BPM`}</span>)
  if (k) parts.push(<b className="keytxt" style={{ color: `color-mix(in oklab, ${keyColor(k)} 76%, white)` }}><KeyText k={k} /></b>)
  if (extra) parts.push(<Pill sm>{extra}</Pill>)
  return <div className="meta tpm">{parts.map((p, i) => <span key={i} className="tpm-i">{p}</span>)}</div>
}

/** El motivo de una sugerencia en palabras simples (el motor lo manda pensado para la IA: "4B→4A relativa mayor/menor (tono estimado)"). */
export function plainReason(reasons: string[], why?: string[]): string | null {
  const phrases = [...(why ?? []).slice(0, 1)]
  const tone = keyPhrase(reasons)
  if (tone && !phrases.length) phrases.push(tone)
  if (phrases.length) return phrases.join(', ')
  return legacyReason(reasons)
}

function keyPhrase(reasons: string[]): string | null {
  const k = reasons.find((x) => x.includes('→'))
  if (!k) return null
  const est = k.includes('estimado') ? ' (estimado)' : ''
  if (k.includes('misma tonalidad')) return 'Mismo tono' + est
  if (k.includes('tonalidad vecina')) return 'Tono vecino' + est
  if (k.includes('relativa')) return 'Tono relativo' + est
  if (k.includes('salto de energía')) return 'Tono que levanta' + est
  if (k.includes('diagonal')) return 'Tono compatible' + est
  return null
}

function legacyReason(reasons: string[]): string | null {
  const find = (re: RegExp) => reasons.find((x) => re.test(x))
  const h = find(/^lo mezclaste/)
  if (h) return h.replace(/^l/, 'L')
  if (find(/^marcaste que mezclan bien/)) return 'Marcaste que mezclan bien'
  if (find(/^funciona como mashup/)) return 'Sirve para mashup'
  if (find(/^misma vibra/)) return 'Misma vibra'
  const k = find(/→/)
  if (k) {
    if (k.includes('misma tonalidad')) return 'Mismo tono'
    if (k.includes('tonalidad vecina')) return 'Tono vecino'
    if (k.includes('relativa')) return 'Tono relativo'
    if (k.includes('salto de energía')) return 'Tono que levanta'
    if (k.includes('diagonal')) return 'Tono compatible'
  }
  const e = find(/^energía/)
  if (e) return e.includes('+') ? 'Más energía' : 'Menos energía'
  const c = find(/^comparten: /)
  if (c) return 'Comparten ' + c.slice('comparten: '.length)
  return null
}

function RelationPicker({ seed, onDone }: { seed: TrackDetail; onDone: () => void }) {
  const [q, setQ] = useState('')
  const [kind, setKind] = useState<Relation['kind']>('mix')
  const [results, setResults] = useState<Track[]>([])
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => { ref.current?.focus() }, [])
  useEffect(() => {
    setResults([])
    if (q.trim().length < 2) return
    let alive = true
    const t = setTimeout(() => {
      api.tracks('all', { q }).then((r) => { if (alive) setResults(r.filter((x) => x.id !== seed.id).slice(0, 12)) }).catch(() => {})
    }, 200)
    return () => { alive = false; clearTimeout(t) }
  }, [q, seed.id])
  return (
    <div className="card" style={{ padding: 12, gap: 10 }}>
      <Seg style={{ width: 'fit-content' }}>
        {REL_KINDS.map((k) => <button key={k.kind} title={k.hint} className={kind === k.kind ? 'on' : ''} onClick={() => setKind(k.kind)}>{k.label}</button>)}
      </Seg>
      <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
        <IconSearch size={14} style={{ position: 'absolute', left: 9, color: 'var(--faint)' }} />
        <input ref={ref} className="input" style={{ paddingLeft: 28, width: '100%' }} placeholder="Buscar el otro tema…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <HoverList className="rel-list">
        {results.map((t) => (
          <button key={t.id} data-fh className="rel" onClick={async () => { await api.relate(seed.id, t.id, kind); onDone() }}>
            <div className="thumb"><Sleeve id={t.id} title={t.title} trackKey={t.key} hasArt={t.has_art} size="s" px={34} /></div>
            <div style={{ minWidth: 0 }}>
              <div className="t ellipsis">{cleanTitle(t.title)}</div>
              <Meta artist={t.artist} bpm={t.bpm} k={t.key} />
            </div>
            <IconPlus size={14} />
          </button>
        ))}
        {q.length >= 2 && !results.length && <div className="faint" style={{ padding: 6 }}>Sin resultados</div>}
      </HoverList>
    </div>
  )
}

/** `id`: el tema que se muestra (al cerrarse la ficha sigue siendo el último mientras sale; ver App.tsx). */
export function TrackPanel({ id: selectedId }: { id: number | null }) {
  const { select, tags, crates, patchTrack, toast, askText, loadMeta, go, crateId, openMix, openMixPicker, libraryVersion } = useApp()
  const { play, track: cur, playing } = usePlayer()
  const [d, setD] = useState<TrackDetail | null>(null)
  const [sourceAnalysis, setSourceAnalysis] = useState<{ id: number; sources: TrackSource[] } | null>(null)
  const [recs, setRecs] = useState<Recommendation[] | null>(null)
  const [picking, setPicking] = useState(false)
  const [recScope, setRecScope] = useState<'all' | 'crate'>('all')
  const [notes, setNotes] = useState('')
  const [editTags, setEditTags] = useState(false)
  const [allRecs, setAllRecs] = useState(false)
  const wave = useWaveform(selectedId)
  const grouped = useMemo(() => groupTags(tags), [tags])
  const crateIds = useMemo(() => new Set(crates.map((crate) => String(crate.id))), [crates])
  const userCrates = crates.filter((c) => c.kind === 'user')

  const load = useCallback(async () => {
    if (selectedId == null) return
    const det = await api.track(selectedId)
    setD(det); setNotes(det.notes ?? '')
  }, [selectedId])
  const loadRecs = useCallback(async () => {
    if (selectedId == null) return
    setRecs(null)
    const scope = recScope === 'crate' && crateId && crateId !== 'all' ? crateId : null
    const r = await api.recommendations(selectedId, scope)
    setRecs(r.items)
  }, [selectedId, recScope, crateId])

  useEffect(() => { setD(null); setPicking(false); setEditTags(false); setAllRecs(false); load().catch(() => select(null)) }, [load, select])
  useEffect(() => { if (libraryVersion) load().catch(() => {}) }, [libraryVersion]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { loadRecs().catch(() => setRecs([])) }, [loadRecs])
  useEffect(() => {
    if (selectedId == null) return
    let alive = true
    api.trackSources(selectedId)
      .then(({ sources }) => { if (alive) setSourceAnalysis({ id: selectedId, sources }) })
      .catch(() => { if (alive) setSourceAnalysis({ id: selectedId, sources: [] }) })
    return () => { alive = false }
  }, [selectedId, libraryVersion])
  // cuando termina de analizarse este tema, recargar la ficha
  const lastPatch = useApp((s) => s.lastPatch)
  useEffect(() => { if (lastPatch && lastPatch.id === selectedId && 'unanalyzed' in lastPatch) load().catch(() => {}) }, [lastPatch]) // eslint-disable-line react-hooks/exhaustive-deps

  if (selectedId == null) return null
  if (!d) return <aside className="tpanel"><div className="empty">Cargando…</div></aside>

  const isCur = cur?.id === d.id
  const visibleSessions = d.sessions.filter((session) => crateIds.has(String(session.id)))
  const update = async (body: Record<string, unknown>) => {
    const nd = await api.patchTrack(d.id, body)
    setD(nd)
    patchTrack({ id: nd.id, rating: nd.rating, energy: nd.energy, energy_user: nd.energy_user, hidden: nd.hidden })
  }
  const toggleTag = async (tagId: number) => {
    const on = !d.tags.includes(tagId)
    await api.assignTag([d.id], tagId, on)
    const nt = on ? [...d.tags, tagId] : d.tags.filter((x) => x !== tagId)
    setD({ ...d, tags: nt, tag_sources: { ...d.tag_sources, [tagId]: 'user' } })
    patchTrack({ id: d.id, tags: nt })
  }
  const relGroups = (['mix', 'mashup', 'similar', 'history', 'avoid'] as const).map((k) => [k, d.relations.filter((r) => r.kind === k)] as const).filter(([, l]) => l.length)

  return (
    <aside className="tpanel" key={d.id}>
      <div className="tpanel-head">
        <div style={{ display: 'flex', gap: 2, marginLeft: 'auto' }}>
          {d.online && <button className="btn ghost sm icon" title={mostrarEnGestor()} aria-label={mostrarEnGestor()} onClick={() => { api.reveal(d.id).catch(() => toast(errorMostrarArchivo(), 'error')) }}><IconFinder size={14} /></button>}
          <button className="btn ghost sm icon" title="Cerrar" aria-label="Cerrar" onClick={() => select(null)}><IconX size={15} /></button>
        </div>
      </div>
      <div className="tpanel-body">
        <div className={`hero${isCur ? ' out' : ''}${isCur && playing ? ' spin' : ''}`} style={{ ['--label' as string]: keyColor(d.key) }}>
          <div className="disc"><div className="vinyl"><span className="hole" /></div></div>
          <div className="hsleeve"><Sleeve id={d.id} title={d.title} artist={d.artist} trackKey={d.key} bpm={d.bpm} hasArt={d.has_art} online={d.online} size="l" px={200} /></div>
        </div>

        <div>
          <h2 className="t-title">{cleanTitle(d.title)}</h2>
          <div className="t-artist"><ArtistLinks artist={d.artist} fallback='Artista desconocido' /></div>
          {d.remixer ? <div className="t-artist">Remix de <ArtistLinks artist={d.remixer} /></div> : null}
          <div className="t-sub">
            {d.label && <Pill sm icon={<IconTag size={12} />} title="Sello">{d.label}</Pill>}{d.year ? <Pill sm>{d.year}</Pill> : null}{d.genre && <Pill sm>{d.genre}</Pill>}
            {d.filetype ? <Pill sm tone="info" title="Formato del archivo">{d.filetype.toUpperCase()}</Pill> : null}
          </div>
        </div>

        <div className="section">
          <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <button className="playbtn" disabled={!d.online} onClick={() => play(toTrack(d))} aria-label={isCur && playing ? 'Pausar' : 'Escuchar'}>
              <GlyphSwap on={isCur && playing} a={<IconPlay size={15} />} b={<IconPause size={15} />} />
            </button>
            <div className="wave" style={{ flex: 1 }}>
              <LiveWaveform track={toTrack(d)} data={wave} introBars={d.intro_bars} outroBars={d.outro_bars} />
            </div>
          </div>
          <div className="tp-actions">
            <button className="btn" title="Poner o editar las cues de este tema" onClick={() => useApp.getState().setCueEditor(d.id)}><IconBookmark size={15} /> Cues</button>
            <button className="btn mix" title="Probar mezcla (M)" aria-label="Probar mezcla" onClick={() => openMixPicker(d.id)}><IconMix size={13} /> <span className="lbl">Probar mezcla</span></button>
          </div>
          {!d.online && <div className="muted note">{offlineHelp(d.path)}</div>}
        </div>

        <AnalysisNotice t={d} online={!!d.online} />

        <div className="tp-facts">
          <div className="tp-main num"><b>{fmtBpm(d.bpm)}</b> BPM <KeyBadge k={d.key} est={!!d.key_est} /> <span>{fmtTime(d.duration)}</span></div>
          <Stats className="tiles tp-stats">
            <Stat label="Intro" n={d.intro_bars ?? '–'} unit="compases" />
            <Stat label="Outro" n={d.outro_bars ?? '–'} unit="compases" />
            <Stat label="Tocado" n={d.play_count ?? 0} unit={d.play_count === 1 ? 'vez' : 'veces'} />
          </Stats>
        </div>
        <AnalysisOrigin d={d} />
        {sourceAnalysis?.id === d.id && <SourceDifferences sources={sourceAnalysis.sources} track={d} />}
        <QualityCard trackId={d.id} online={!!d.online} />

        <div className="section rating">
          <div className="section-h"><span className="eyebrow">Puntaje</span><Stars big value={d.rating} onChange={(v) => update({ rating: v })} /></div>
          <EnergyEditor value={d.energy_user} auto={d.energy_auto} onChange={(v) => update(v == null ? { clear_energy: true } : { energy: v })} />
        </div>
        <div className="section">
          <div className="section-h">
            <span className="eyebrow">Etiquetas</span>
            <button className="btn ghost sm" onClick={() => setEditTags(!editTags)}>{editTags ? <><IconCheck size={14} /> Listo</> : <><IconPencil size={14} /> Editar</>}</button>
          </div>
          {!editTags && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              {tags.filter((t) => d.tags.includes(t.id)).map((t) => (
                <TagChip key={t.id} name={t.name} color={t.color} auto={d.tag_sources[t.id] === 'auto'}
                  title={d.tag_sources[t.id] === 'auto' ? 'Puesta por Batea' : undefined} />
              ))}
              {!d.tags.length && <span className="muted note">Sin etiquetas</span>}
            </div>
          )}
          {editTags && grouped.map(([cat, list]) => {
            const isRb = cat.startsWith('rekordbox')
            if (isRb && !list.some((t) => d.tags.includes(t.id))) return null
            return (
              <div key={cat} style={{ display: 'grid', gridTemplateColumns: '74px 1fr', gap: 8, alignItems: 'start' }}>
                <span className="muted note" style={{ paddingTop: 3 }}>{isRb ? cat.replace('rekordbox · ', 'rb: ') : cat}</span>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                  {list.filter((t) => !isRb || d.tags.includes(t.id)).map((t) => {
                    const on = d.tags.includes(t.id)
                    const auto = on && d.tag_sources[t.id] === 'auto'
                    return (
                      isRb
                        ? <TagChip key={t.id} name={t.name} color={t.color} title="Se edita en rekordbox" />
                        : <TagChip key={t.id} name={t.name} color={t.color} on={on} auto={auto} title={auto ? 'Puesta por Batea' : undefined} onClick={() => toggleTag(t.id)} />
                    )
                  })}
                  {!isRb && ROLE_CATEGORIES.includes(cat) && (
                    <button className="chip" style={{ borderStyle: 'dashed', color: 'var(--faint)' }} onClick={async () => {
                      const name = await askText(`Nueva etiqueta en “${cat}”`)
                      if (!name) return
                      const tg = await api.createTag(name, cat, list[0]?.color ?? undefined)
                      await loadMeta(); await api.assignTag([d.id], tg.id, true); load()
                    }} aria-label={`Nueva etiqueta en ${cat}`}><IconPlus size={11} /></button>
                  )}
                </div>
              </div>
            )
          })}
          {editTags && <button className="btn ghost sm" style={{ justifySelf: 'start' }} onClick={async () => {
            const cat = await askText('Nombre de la categoría nueva')
            if (!cat) return
            const name = await askText(`Primera etiqueta de “${cat}”`)
            if (!name) return
            const tg = await api.createTag(name, cat)
            await loadMeta(); await api.assignTag([d.id], tg.id, true); load()
          }}><IconPlus size={12} /> Categoría</button>}
        </div>

        <div className="section">
          <span className="eyebrow">Notas</span>
          <textarea className="input" rows={2} placeholder="Escribe algo…" value={notes}
            onChange={(e) => setNotes(e.target.value)} onBlur={() => notes !== (d.notes ?? '') && update({ notes })} />
        </div>

        <div className="section">
          <div className="section-h">
            <span className="eyebrow">Relaciones</span>
            <button className="btn ghost sm" onClick={() => setPicking(!picking)}>{picking ? 'Cancelar' : <><IconLink size={13} /> Relacionar</>}</button>
          </div>
          {picking && <RelationPicker seed={d} onDone={() => { setPicking(false); load(); loadRecs(); toast('Relación guardada') }} />}
          {!relGroups.length && !picking && <div className="faint" style={{ fontSize: 12 }}>Ninguna todavía</div>}
          {relGroups.map(([kind, list]) => (
            <HoverList key={kind} className="rel-list">
              <span className="rel-kind">{REL_LABEL[kind]}</span>
              {list.slice(0, kind === 'history' ? 6 : 20).map((r) => (
                <div key={r.id} data-fh className="rel" role="button" tabIndex={0} onClick={() => select(r.other_id)}>
                  <div className="thumb"><Sleeve id={r.other_id} title={r.title} trackKey={r.key} hasArt={r.has_art} size="s" px={34} /></div>
                  <div style={{ minWidth: 0 }}>
                    <div className="t ellipsis">{cleanTitle(r.title)}</div>
                    <Meta artist={r.artist} bpm={r.bpm} k={r.key}
                      extra={kind === 'history' ? `${r.direction === 'out' ? 'después' : 'antes'}, ${r.count} ${r.count === 1 ? 'vez' : 'veces'}` : null} />
                  </div>
                  <div className="acts">
                    <button className="btn ghost sm txt" title={r.mix ? 'Abrir la mezcla guardada' : 'Probar mezcla'} onClick={(e) => { e.stopPropagation(); if (r.mix) openMix(r.mix[0], r.mix[1]); else r.direction === 'in' && kind === 'history' ? openMix(r.other_id, d.id) : openMix(d.id, r.other_id) }}><IconMix size={13} /> Probar</button>
                    {r.kind !== 'history' && !String(r.source ?? '').startsWith('history') && <button className="btn ghost sm icon" title="Quitar" aria-label="Quitar" onClick={async (e) => { e.stopPropagation(); await api.unrelate(r.id); load(); loadRecs() }}><IconX size={13} /></button>}
                  </div>
                </div>
              ))}
            </HoverList>
          ))}
        </div>

        <div className="section" data-tour="recs">
          <div className="section-h">
            <span className="eyebrow" title="Encajan por BPM, tono y tu estilo">Qué va después</span>
            {crateId && crateId !== 'all' && (
              <Seg>
                <button className={recScope === 'all' ? 'on' : ''} onClick={() => setRecScope('all')}>Todo</button>
                <button className={recScope === 'crate' ? 'on' : ''} onClick={() => setRecScope('crate')}>Esta caja</button>
              </Seg>
            )}
          </div>
          {recs === null && <div className="faint">Buscando…</div>}
          <HoverList className="rel-list">
            {recs?.slice(0, allRecs ? 30 : 6).map((r) => {
              const why = plainReason(r.reasons, r.why)
              return (
              <div key={r.id} data-fh className="rel" role="button" tabIndex={0} onClick={() => select(r.id)} title={`Por qué: ${r.reasons.join(' · ')}`}>
                <div className="thumb"><Sleeve id={r.id} title={r.track.title} trackKey={r.track.key} hasArt={r.track.has_art} size="s" px={34} /></div>
                <div style={{ minWidth: 0 }}>
                  <div className="t ellipsis">{cleanTitle(r.track.title)}</div>
                  <Meta bpm={r.track.bpm} k={r.track.key} extra={why} />
                </div>
                <div>
                  <div className="acts">
                    {r.track.online && <button className="btn ghost sm icon" title="Escuchar" aria-label="Escuchar" onClick={(e) => { e.stopPropagation(); play(r.track, { follow: false }) }}><IconPlay size={11} /></button>}
                    <button className="btn ghost sm txt" title="Probar mezcla" onClick={(e) => { e.stopPropagation(); openMix(d.id, r.id) }}><IconMix size={13} /> Probar</button>
                    <button className="btn ghost sm icon" title="Mezclan bien" aria-label="Mezclan bien" onClick={async (e) => { e.stopPropagation(); await api.feedback(d.id, r.id, true); toast('Anotado'); load(); loadRecs() }}><IconThumbUp size={13} /></button>
                    <button className="btn ghost sm icon" title="No van" aria-label="No van" onClick={async (e) => { e.stopPropagation(); await api.feedback(d.id, r.id, false); setRecs((x) => x?.filter((y) => y.id !== r.id) ?? null); load() }}><IconThumbDown size={13} /></button>
                  </div>
                </div>
              </div>
              )
            })}
          </HoverList>
          {recs && recs.length > 6 && !allRecs && <button className="btn ghost sm rec-more" style={{ justifySelf: 'start' }} onClick={() => setAllRecs(true)}><IconChevronDown size={14} /> Ver más</button>}
        </div>

        <div className="section">
          <span className="eyebrow">Cajas</span>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
            {d.crates.filter((c) => crateIds.has(String(c.id))).map((c) => (
              <span key={c.id} className="chip" role="button" onClick={() => go('crate', String(c.id))} style={{ cursor: 'pointer' }}>
                {c.name}
                {c.kind === 'user' && <button aria-label={`Quitar de ${c.name}`} onClick={async (e) => { e.stopPropagation(); await api.removeFromCrate(c.id, d.id); load(); loadMeta() }}><IconX size={10} /></button>}
              </span>
            ))}
            <select aria-label="Agregar a una caja" className="input" style={{ height: 24, fontSize: 11.5, width: 'auto' }} value="" onChange={async (e) => {
              const v = e.target.value
              if (!v) return
              let id: number | string = v
              if (v === '__new') {
                const name = await askText('Nombre de la caja nueva')
                if (!name) return
                id = (await api.createCrate(name)).id
              }
              await api.addToCrate(id, [d.id]); await loadMeta(); load(); toast('Agregado a la caja')
            }}>
              <option value="">Agregar a una caja</option>
              {userCrates.filter((c) => !d.crates.some((x) => x.id === c.id)).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              <option value="__new">Nueva caja…</option>
            </select>
          </div>
        </div>

        {visibleSessions.length > 0 && (
          <div className="section">
            <span className="eyebrow">Lo tocaste en</span>
            <div style={{ display: 'grid', gap: 2 }}>
              {visibleSessions.map((s) => (
                <button key={s.id} className="tree-row" onClick={() => go('crate', String(s.id))}>
                  <span className="num muted" style={{ width: 72 }}>{fmtDate(s.date)}</span><span className="ellipsis">{s.name}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <button className="btn ghost sm" style={{ justifySelf: 'start' }} onClick={() => update({ hidden: !d.hidden })}>
          {d.hidden ? <><IconEye size={14} /> Volver a mostrar</> : <><IconEyeOff size={14} /> Ocultar de Batea</>}
        </button>
      </div>
    </aside>
  )
}
