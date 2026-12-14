"""Waveform de alta resolución (wave2): un archivo binario por tema, en uint8.

Por columna (150 por segundo, igual que el PWV5 de rekordbox) y por banda (graves / medios / agudos):
el PICO (máximo |x|) y el RMS. Más niveles de resolución más baja ya calculados (de 4 en 4).

Formato (little-endian). Las magnitudes se guardan en dB de escala completa, tapados en -54 dB:
  q = round(255 * clamp((20·log10(amplitud) + 54) / 54, 0, 1))      amplitud = 10 ** ((q / 255 * 54 - 54) / 20),  q=0 → silencio

  cabecera (16 bytes)   "BWV2" · versión u8 (=1) · flags u8 · bandas u8 (=3) · niveles u8 · duración f32 · piso_dB u16 (=54) · reservado u16
      flags: bit0 = salió del PWV5 de rekordbox · bit1 = el RMS NO es medido (es una copia del pico)
  tabla de niveles      por nivel: frecuencia de columnas f32 (Hz) · columnas u32 · desplazamiento u32 (desde el inicio del archivo)
  datos                 por nivel, por columna, 6 bytes: pico graves, medios, agudos · rms graves, medios, agudos

La columna i del nivel cubre [i / hz, (i + 1) / hz). Bandas: graves < 200 Hz, medios 200–2500 Hz, agudos > 2500 Hz
(los mismos cortes del análisis propio), con filtros Butterworth de 4º orden de fase cero (no corren los golpes).

Temas propios: pico y RMS reales del audio. Temas de rekordbox (PWV5: altura de 5 bits y 3 bits por banda, sin pico ni
RMS): pico_banda = altura · (bits_banda / 7), y el RMS es copia del pico (flags bit1).
"""
from __future__ import annotations

import struct

import numpy as np

MAGIC = b"BWV2"
VERSION = 1
HZ = 150.0
FACTOR = 4                 # cada nivel tiene 1/4 de las columnas del anterior
LEVELS = 4                 # 150 · 37,5 · 9,4 · 2,3 Hz
FLOOR_DB = 54
FLAG_REKORDBOX = 1
FLAG_RMS_COPIED = 2
_HEAD = struct.Struct("<4sBBBBfHH")
_LEVEL = struct.Struct("<fII")
BANDS = ((None, 200.0), (200.0, 2500.0), (2500.0, None))


def quantize(amp: np.ndarray) -> np.ndarray:
    db = 20.0 * np.log10(np.maximum(amp, 1e-9))
    return np.round(255.0 * np.clip((db + FLOOR_DB) / FLOOR_DB, 0.0, 1.0)).astype(np.uint8)


def dequantize(q: np.ndarray) -> np.ndarray:
    a = 10.0 ** ((q.astype(np.float32) / 255.0 * FLOOR_DB - FLOOR_DB) / 20.0)
    return np.where(q == 0, 0.0, a).astype(np.float32)


def _band_filters(sr: int):
    from scipy.signal import butter

    out = []
    for lo, hi in BANDS:
        if lo is None:
            out.append(butter(4, hi, btype="low", fs=sr, output="sos"))
        elif hi is None:
            out.append(butter(4, lo, btype="high", fs=sr, output="sos"))
        else:
            out.append(butter(4, [lo, hi], btype="band", fs=sr, output="sos"))
    return out


def from_audio(x: np.ndarray, sr: int) -> bytes:
    """Pico y RMS por banda del audio mono `x`. `sr` tiene que ser múltiplo de 150 (22050 y 44100 lo son)."""
    from scipy.signal import sosfiltfilt

    hop = int(round(sr / HZ))
    n = len(x) // hop + (1 if len(x) % hop else 0)
    if n < 2:
        raise ValueError("audio demasiado corto")
    peak = np.zeros((n, 3), dtype=np.float32)
    rms = np.zeros((n, 3), dtype=np.float32)
    filters = _band_filters(sr)
    cols_per_chunk = int(20 * HZ)                         # tandas de 20 s para no llenar la memoria
    pad = int(0.25 * sr)                                  # contexto a cada lado: el filtro de fase cero se asienta
    for c0 in range(0, n, cols_per_chunk):
        c1 = min(n, c0 + cols_per_chunk)
        a, b = c0 * hop, min(len(x), c1 * hop)
        seg = x[max(0, a - pad):min(len(x), b + pad)].astype(np.float64)
        lead = a - max(0, a - pad)
        for k, sos in enumerate(filters):
            y = sosfiltfilt(sos, seg)[lead:lead + (b - a)]
            m = len(y) // hop
            if m:
                cols = y[:m * hop].reshape(m, hop)
                peak[c0:c0 + m, k] = np.abs(cols).max(axis=1)
                rms[c0:c0 + m, k] = np.sqrt((cols * cols).mean(axis=1))
            if len(y) > m * hop:                          # la última columna, incompleta
                t = y[m * hop:]
                peak[c0 + m, k] = np.abs(t).max()
                rms[c0 + m, k] = np.sqrt((t * t).mean())
    return pack(peak, rms, len(x) / sr, 0)


def from_pwv5(height: np.ndarray, bands: np.ndarray) -> bytes:
    """`height` 0..1 (5 bits) y `bands` (n, 3) 0..1 (3 bits cada una) del PWV5 a 150 Hz."""
    peak = (height[:, None] * bands).astype(np.float32)
    return pack(peak, peak.copy(), len(height) / HZ, FLAG_REKORDBOX | FLAG_RMS_COPIED)


def _down(peak: np.ndarray, rms: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n = -(-len(peak) // FACTOR)
    pad = n * FACTOR - len(peak)
    p = np.pad(peak, ((0, pad), (0, 0))).reshape(n, FACTOR, 3).max(axis=1)
    sq = np.pad(rms * rms, ((0, pad), (0, 0))).reshape(n, FACTOR, 3)
    cnt = np.pad(np.ones(len(peak)), (0, pad)).reshape(n, FACTOR).sum(axis=1)[:, None]
    return p, np.sqrt(sq.sum(axis=1) / cnt)


def pack(peak: np.ndarray, rms: np.ndarray, duration: float, flags: int) -> bytes:
    """Arma el archivo con el nivel base (lineal, n×3 de pico y de rms) y los niveles de menor resolución."""
    levels = []
    p, r = peak, rms
    for i in range(LEVELS):
        levels.append(np.concatenate([quantize(p), quantize(r)], axis=1))     # (n, 6)
        if i + 1 < LEVELS:
            p, r = _down(p, r)
    return _assemble(levels, duration, flags)


def _assemble(levels: list[np.ndarray], duration: float, flags: int, first: int = 0) -> bytes:
    off = _HEAD.size + _LEVEL.size * len(levels)
    table, blobs = b"", []
    for i, lv in enumerate(levels):
        table += _LEVEL.pack(HZ / FACTOR ** (first + i), len(lv), off)
        raw = np.ascontiguousarray(lv, dtype=np.uint8).tobytes()
        blobs.append(raw)
        off += len(raw)
    return _HEAD.pack(MAGIC, VERSION, flags, 3, len(levels), float(duration), FLOOR_DB, 0) + table + b"".join(blobs)


def parse(buf: bytes) -> dict:
    """Inverso de pack (para tests y herramientas). Devuelve {duration, flags, levels: [{hz, data (n,6) uint8}]}."""
    magic, ver, flags, bands, nlev, dur, floor_db, _ = _HEAD.unpack_from(buf, 0)
    if magic != MAGIC or ver != VERSION or bands != 3:
        raise ValueError("no es un wave2 v1")
    levels = []
    for i in range(nlev):
        hz, n, off = _LEVEL.unpack_from(buf, _HEAD.size + _LEVEL.size * i)
        data = np.frombuffer(buf, dtype=np.uint8, count=n * 6, offset=off).reshape(n, 6)
        levels.append({"hz": hz, "data": data})
    return {"duration": dur, "flags": flags, "floor_db": floor_db, "levels": levels}


def single_level(buf: bytes, level: int) -> bytes:
    """El mismo formato, pero con un solo nivel (para `?level=`)."""
    w = parse(buf)
    if not 0 <= level < len(w["levels"]):
        raise ValueError("nivel inexistente")
    # la frecuencia de cada nivel sale de su posición: se conserva la real del archivo original
    lv = w["levels"][level]
    out = _assemble([lv["data"]], w["duration"], w["flags"])
    head = _HEAD.size
    return out[:head] + _LEVEL.pack(lv["hz"], len(lv["data"]), head + _LEVEL.size) + out[head + _LEVEL.size:]
