"""Reglas de mezcla automática para una pasada de A a B."""
from __future__ import annotations

import math
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass

from . import keys

ENTRY_NAMES = {"in", "mix in", "entra", "empeza", "start", "inicio"}
EXIT_NAMES = {"out", "mix out", "cambiar", "cambio", "hasta aca", "salida", "sacalo"}
MIN_LENGTH = 16
PHRASE = 8
BPM_TOLERANCE = 0.04
LOW_LIMIT = 0.25
SHORT_OUTRO = 8           # en techno una salida de 8 compases es normal; solo avisa por debajo
CLASH_SCORE = 0.5         # puntaje de keys.compatibility por debajo del cual el tono choca (+2 y diagonal solo arriesgan)

KEY_REASONS = {"misma tonalidad": "mismo tono", "tonalidad vecina": "tonos vecinos", "relativa mayor/menor": "tonos relativos"}


@dataclass
class MixTrack:
    downbeats: list[float]
    grid: str
    bpm: float | None
    key: str | None
    intro_bars: int | None
    outro_bars: int | None
    cues: list[dict]
    low_by_bar: list[float | None]


def _named_bar(track: MixTrack, names: set[str]) -> int | None:
    for cue in track.cues:
        name = unicodedata.normalize("NFKD", (cue.get("name") or "").casefold())
        name = "".join(ch for ch in name if not unicodedata.combining(ch))
        if " ".join(name.split()) not in names:
            continue
        downbeats = track.downbeats
        seconds = cue["start_ms"] / 1000
        bar = bisect_left(downbeats, seconds)
        if bar and (bar == len(downbeats) or seconds - downbeats[bar - 1] <= downbeats[bar] - seconds):
            bar -= 1
        return bar
    return None


def _bpm_delta(a: float | None, b: float | None) -> float | None:
    if not a or not b or a < 0 or b < 0:
        return None
    ratio = b / a
    return min(abs(ratio - 1), abs(ratio / 2 - 1), abs(ratio * 2 - 1))


def _few_lows(track: MixTrack, start: int, end: int) -> bool:
    lows = track.low_by_bar[start:end]
    return bool(lows) and len(lows) == end - start and all(low is not None and low <= LOW_LIMIT for low in lows)


def plan_mix(a: MixTrack, b: MixTrack, *, avoid: bool = False) -> dict:
    """Propone una mezcla. A tiene al menos 16 compases y las cues están ordenadas por tiempo."""
    reasons: list[str] = []
    warnings: list[str] = []
    start_bar = _named_bar(b, ENTRY_NAMES)
    exit_bar = _named_bar(a, EXIT_NAMES)
    if exit_bar is not None:
        reasons.append("cue de salida")
    if start_bar is not None:
        reasons.append("cue de entrada")
    if a.outro_bars is not None:
        reasons.append(f"outro de {a.outro_bars} c")
        if a.outro_bars < SHORT_OUTRO:
            warnings.append(f"Outro corto ({a.outro_bars} c)")
    if b.intro_bars is not None:
        reasons.append(f"intro de {b.intro_bars} c")

    bars = len(a.downbeats)
    missing_structure = a.outro_bars is None or b.intro_bars is None
    available = min(a.outro_bars or 0, b.intro_bars or 0, bars)
    length = next(n for n in (64, 32, MIN_LENGTH) if n <= max(available, MIN_LENGTH))
    key_score, key_reason = keys.compatibility(keys.to_camelot(a.key), keys.to_camelot(b.key))
    key_clash = bool(key_reason) and key_score < CLASH_SCORE
    if key_clash:
        length = MIN_LENGTH
        warnings.append("Tonos chocan")
    elif key_reason in KEY_REASONS:
        reasons.append(KEY_REASONS[key_reason])

    if exit_bar is None:
        exit_bar = bars - (a.outro_bars if a.outro_bars is not None else length)
    mix_bar = max(0, min(exit_bar, bars - length)) // PHRASE * PHRASE
    start_bar = min(start_bar or 0, max(0, len(b.downbeats) - length))

    delta = _bpm_delta(a.bpm, b.bpm)
    bpm_jump = delta is not None and delta > BPM_TOLERANCE and not math.isclose(delta, BPM_TOLERANCE)
    grids = {a.grid, b.grid}
    approximate = not grids <= {"user", "rekordbox"}
    cut_grid = bool(grids & {"bpm", "none"})
    if bpm_jump:
        pct = f"{round(delta * 100, 2):g}".replace(".", ",")
        warnings.append(f"Revisar: salto de BPM de {pct} %")
    if approximate:
        warnings.append("Revisar: grilla aproximada" if cut_grid else "Grilla aproximada")
    if avoid:
        warnings.append("Marcaste este par para evitar")

    style = "bass"
    if cut_grid or bpm_jump:
        style = "cut"
    elif _few_lows(a, mix_bar, mix_bar + length) and _few_lows(b, start_bar, start_bar + min(length, b.intro_bars or length)):
        style = "blend"

    confidence = "media"
    if approximate or missing_structure or bpm_jump:
        confidence = "baja"
    elif available >= MIN_LENGTH and delta is not None and not key_clash:
        confidence = "alta"
    return {
        "mix": {"v": 1, "mixBar": mix_bar, "startBar": start_bar, "nudge": 0,
                "style": style, "length": length, "custom": False, "automation": None},
        "confidence": confidence,
        "reasons": reasons,
        "warnings": warnings,
    }
