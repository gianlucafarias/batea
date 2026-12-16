"""Orden, grillas y mezclas de un set armado desde una batea."""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

from fastapi import HTTPException

from . import analysis, anlz, automix, cues, discos, plataforma, rutas, timeline
from .api_helpers import real_path

MAX_ITEMS = 300


def ordered_tracks(c: sqlite3.Connection, crate_id: int) -> tuple[dict, list[sqlite3.Row], bool]:
    """Lee las apariciones en el orden de la batea, incluidos los temas ocultos."""
    crate = c.execute("SELECT id, name, kind FROM crates WHERE id=?", (crate_id,)).fetchone()
    if not crate:
        raise HTTPException(404, "No existe la batea")
    kind = crate["kind"]
    if kind == "session":
        order = "FROM session_plays cp JOIN tracks t ON t.id=cp.track_id WHERE cp.crate_id=? ORDER BY cp.position"
    elif kind == "playlist":
        order = ("FROM crate_tracks cp JOIN tracks t ON t.id=cp.track_id "
                 "LEFT JOIN crate_order co ON co.crate_id=cp.crate_id AND co.track_id=cp.track_id "
                 "WHERE cp.crate_id=? ORDER BY co.position IS NULL, co.position, cp.position, cp.track_id")
    elif kind == "user":
        order = ("FROM crate_tracks cp JOIN tracks t ON t.id=cp.track_id "
                 "WHERE cp.crate_id=? ORDER BY cp.position, cp.track_id")
    else:
        raise HTTPException(400, "Podés crear un set desde una caja propia, una playlist o una sesión")
    cols = "SELECT t.id, t.title, t.artist, t.bpm, t.key, t.duration, t.intro_bars, t.outro_bars, t.anlz_dir "
    rows = c.execute(f"{cols}{order} LIMIT ?", (crate_id, MAX_ITEMS + 1)).fetchall()
    if not rows and kind == "session":
        # sesión sin secuencia de reproducción: usa la lista de temas, como setinsights.session_sequence
        rows = c.execute(
            f"{cols}FROM crate_tracks cp JOIN tracks t ON t.id=cp.track_id WHERE cp.crate_id=? "
            "ORDER BY cp.position, cp.track_id LIMIT ?", (crate_id, MAX_ITEMS + 1)
        ).fetchall()
    return {**dict(crate), "editable": kind in ("user", "playlist")}, rows[:MAX_ITEMS], len(rows) > MAX_ITEMS


def _cached_waveform(tid: int) -> dict:
    try:
        wave = json.loads(analysis.waveform_cache(tid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return wave if isinstance(wave, dict) else {}


def _low_by_bar(wave: dict, downbeats: list[float], duration: float | None) -> list[float | None]:
    """Promedia la proporción de graves de las columnas cacheadas que caen en cada compás."""
    low = wave.get("low")
    wave_duration = wave.get("duration")
    if not low or not wave_duration:
        return []
    seconds_per_column = wave_duration / len(low)
    values = []
    for start, end in zip(downbeats, downbeats[1:] + [duration or wave_duration]):
        first = max(0, math.ceil(start / seconds_per_column - 0.5))
        stop = math.ceil(end / seconds_per_column - 0.5)
        stop = min(stop, len(low))
        columns = low[first:stop] if stop > first else []
        values.append(sum(columns) / (255 * len(columns)) if columns else None)
    return values


def _stale_grid(c: sqlite3.Connection, tid: int, source: str) -> bool:
    """La grilla propia es de un análisis anterior a ANALYSIS_VERSION (fase corrida hasta decenas de ms y BPM entero que se va
    separando del audio) o ni siquiera hubo análisis (grilla regular desde 0 con el BPM de la ficha): dos temas así no quedan
    sincronizados al mezclar. La grilla de rekordbox o la corregida a mano no entran."""
    if source == "bpm":
        return True
    if source != "analysis":
        return False
    r = c.execute("SELECT analysis_ver, anlz_dir FROM tracks WHERE id=?", (tid,)).fetchone()
    return bool(r) and not r[1] and (r[0] or 1) < analysis.ANALYSIS_VERSION        # con anlz_dir la onda viene de rekordbox


def track_grid(c: sqlite3.Connection, row: sqlite3.Row, *, with_low: bool = False) -> tuple[dict, str, list[float | None]]:
    """Calcula la respuesta de /grid y devuelve aparte su origen y, si se pidieron, los graves."""
    tid, bpm, duration = row["id"], row["bpm"], row["duration"]
    mine = cues.user_grid(c, tid)
    wave = None
    if mine and duration:
        bpm = mine["bpm"]
        downbeats = cues.grid_downbeats(mine, duration)
        source = "user"
    else:
        downbeats = []
        if row["anlz_dir"]:
            dat = anlz._read(Path(row["anlz_dir"]) / "ANLZ0000.DAT")
            bg = anlz.read_beatgrid(dat) if dat else None
            if bg and len(bg[1]) >= 4:
                off = (timeline.offset_ms(c, tid) or 0.0) / 1000.0           # la grilla de rekordbox está en su línea de tiempo
                downbeats = [round(float(x) - off, 4) for x in bg[1]]
        source = "rekordbox"
        if not downbeats:
            wave = _cached_waveform(tid)
            downbeats = wave.get("downbeats") or []
            source = "analysis"
        if not downbeats and bpm and duration:
            bar = 240.0 / bpm
            downbeats = [round(i * bar, 4) for i in range(int(duration / bar))]
            source = "bpm"
    response = {"bpm": bpm, "duration": duration, "downbeats": downbeats, "approx": source not in ("user", "rekordbox"),
                "stale": _stale_grid(c, tid, source),
                "intro_bars": row["intro_bars"], "outro_bars": row["outro_bars"]}
    if source == "user":
        response["user"] = True
    lows = []
    if with_low and downbeats and source != "bpm":
        if wave is None:
            wave = _cached_waveform(tid)
        lows = _low_by_bar(wave, downbeats, duration)
    return response, source if downbeats else "none", lows


def _transition(c: sqlite3.Connection, i: int, a: dict, b: dict, inputs: dict[int, automix.MixTrack]) -> dict:
    aid, bid = a["track_id"], b["track_id"]
    result = {"i": i, "a": aid, "b": bid, "source": "skip", "mix": None, "confidence": None,
              "reasons": [], "warnings": [], "skip_reason": None}
    if aid == bid:
        return {**result, "skip_reason": "same_track"}
    if not a["online"] or not b["online"]:
        return {**result, "skip_reason": "offline"}
    if "none" in (a["grid"], b["grid"]):
        return {**result, "skip_reason": "no_grid"}

    saved = c.execute("SELECT data FROM mix_settings WHERE a=? AND b=?", (aid, bid)).fetchone()
    if saved:
        try:
            mix = json.loads(saved["data"])
        except ValueError:
            pass
        else:
            return {**result, "source": "saved", "mix": mix}

    if a["bars"] < automix.MIN_LENGTH:
        return {**result, "skip_reason": "no_grid", "warnings": [f"Grilla de salida corta ({a['bars']} c)"]}
    avoid = c.execute(
        "SELECT 1 FROM relations WHERE a=? AND b=? AND kind='avoid' AND source NOT LIKE 'history%' LIMIT 1",
        (min(aid, bid), max(aid, bid))
    ).fetchone()
    return {**result, "source": "auto", **automix.plan_mix(inputs[aid], inputs[bid], avoid=bool(avoid))}


def _disk_of(c: sqlite3.Connection, tid: int) -> str | None:
    """Nombre del disco externo donde estaba el archivo (sin exponer la ruta), o None si era de la Mac.
    Windows: `Etiqueta (D:)` (el disco del sistema no cuenta como externo); una ruta sin letra se lee como en macOS."""
    r = c.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()
    if plataforma.ES_WINDOWS:
        raiz, _ = rutas.partir_raiz((r[0] if r else None) or "")
        if len(raiz) == 2 and raiz[1] == ":":
            return None if discos.es_sistema(raiz) else discos.nombre(raiz)
    parts = (r[0] or "").split("/") if r else []
    return parts[2] if len(parts) > 3 and parts[1] == "Volumes" else None


def plan(c: sqlite3.Connection, crate_id: int) -> dict:
    crate, rows, truncated = ordered_tracks(c, crate_id)
    by_id: dict[int, dict] = {}
    inputs: dict[int, automix.MixTrack] = {}
    items = []
    for occ, row in enumerate(rows):
        tid = row["id"]
        if tid not in by_id:
            online = real_path(c, tid) is not None
            grid, source, lows = track_grid(c, row, with_low=online)
            marks = cues.effective(c, tid)[1] if online and source != "none" else []
            by_id[tid] = {
                "track_id": tid, "title": row["title"], "artist": row["artist"], "bpm": grid["bpm"],
                "key": row["key"], "duration": grid["duration"], "online": online, "disk": None if online else _disk_of(c, tid), "grid": source,
                "bars": len(grid["downbeats"]), "intro_bars": row["intro_bars"], "outro_bars": row["outro_bars"],
            }
            inputs[tid] = automix.MixTrack(
                grid["downbeats"], source, grid["bpm"], row["key"], row["intro_bars"], row["outro_bars"], marks, lows
            )
        items.append({"occ": occ, **by_id[tid]})

    transitions = [_transition(c, i, a, b, inputs) for i, (a, b) in enumerate(zip(items, items[1:]))]
    return {"crate": crate, "truncated": truncated, "items": items, "transitions": transitions}
