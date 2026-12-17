"""Línea de tiempo de Batea vs la de rekordbox, en los MP3.

La línea de tiempo de Batea es la que reproduce y dibuja la app: el audio que decodifica WebKit (AudioToolbox) en el navegador.
Todo tiempo que sale del backend (grilla propia, waveform, wave2, intro/outro, cues y grillas guardadas) está en esa línea:
`analysis._load` ajusta el audio que decodifica el backend (Essentia/ffmpeg) al de AudioToolbox con `decode_trim_samples`.

rekordbox NO descarta nada del archivo, así que su grilla, sus cues y su waveform (PWV5) llegan corridos hacia adelante.
`rb_offset_ms` es cuánto más tarde cae algo en la línea de rekordbox: t_rekordbox = t_batea + offset.

Offset medido contra el decodificador del backend (Essentia/ffmpeg, "viejo"), con el primer sonido de 27 temas (PWV5 de rekordbox):
  FLAC y WAV                      0 ms
  MP3 sin cuadro Xing/Info        0 ms
  MP3 con Info de Lavc/Lavf       +20 a +27 ms  → 1152 muestras = 26,1 ms
  MP3 con Info de LAME            +46 a +64 ms  → 1152 + 576 + 529 = 2257 muestras = 51,2 ms
Dentro de rekordbox la grilla (PQTZ) y el waveform (PWV5) comparten línea de tiempo (el PWV5 cae +5 ms del PQTZ en los 4 grupos).

Diferencia AudioToolbox contra el decodificador del backend (afconvert contra Essentia, correlación cruzada a la muestra en el medio
del tema; 2-3 archivos por clase; `lag` = lo que Essentia llega más tarde que AudioToolbox):
  FLAC, WAV, AIFF, M4A                          0 (M4A: -1 muestra)
  MP3 sin cuadro Xing/Info (44,1 y 48 kHz)      +529 muestras nativas = 12,0 ms (a 48 kHz: 486 a 44,1)
  MP3 Xing/Info sin tag de encoder              +529
  MP3 Info "Lame" (minúscula, LAME viejo)       +retardo + 529 = 1105 muestras = 25,1 ms (Essentia no lee el tag; AudioToolbox sí)
  MP3 Info de LAME (mayúscula), Lavc, Lavf, Xing/Lavc   0
  MP3 con cuadro VBRI                           sin muestras en la biblioteca: se supone 0
Por eso `rb_offset_ms` nuevo = offset viejo + lag: un MP3 sin tag pasa de 0 a +12,0 ms; LAME sigue en 51,2; "Lame" pasa de 26,1 a 51,2.

Punto único de conversión: `to_batea_s` / `to_rekordbox_s` (y `offset_ms` para leerlo, con caché en `tracks.rb_offset_ms`, calculado
sobre el archivo que de verdad suena: `api_helpers.real_path`). Si cambia la definición, sube OFFSET_VERSION (o OFFSET_VERSION_WINDOWS; db.init recalcula el caché).
Lo usan: cues.effective / xml_tempo / pqtz_segments / track_payload (rekordbox → Batea y de vuelta en el XML), setplan.track_grid,
anlz.shift_curves (waveform y wave2 de rekordbox).

WINDOWS: la línea de Batea es la de Edge/WebView2, que decodifica con FFmpeg igual que Essentia (medido en Edge real, 18 variantes de
MP3 a 44,1 y 48 kHz, 0 muestras de diferencia con FFmpeg: docs/windows-etapa3.md, «Medidas del paso 1»). Por eso en Windows vale el
offset «viejo» (definición 1: rekordbox contra FFmpeg, sin el término `_decoder_lag`) y el backend, que decodifica con libsndfile
(`decoder="librosa"`), recorta `(529 si no hay cuadro Xing/Info) - _decoder_lag(h)` (+1152 en VBRI, que libsndfile no descarta).
Ese recorte puede ser negativo (agregar ceros al principio). Se elige por llamada con `plataforma.ES_WINDOWS`; en Mac no cambia nada.
rekordbox de Windows y la latencia de salida solo se pueden ver en un PC real (A VERIFICAR, docs/windows.md).
"""
from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

from . import plataforma

_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}   # versión MPEG → tasas


OFFSET_VERSION = 2     # 1: contra el decodificador del backend; 2: contra AudioToolbox (WebKit)
OFFSET_VERSION_WINDOWS = 102   # contra Edge/WebView2 (= FFmpeg, la definición 1); distinto de Mac para que una base copiada se recalcule
_VBRI_FRAME = 1152     # cuadro VBRI que libsndfile (mpg123) decodifica como silencio y FFmpeg/Edge descartan (A VERIFICAR: archivo sintético)
_AT = 529              # retardo del decodificador que AudioToolbox descarta y ffmpeg/Essentia no (sin tag LAME)


def _mp3_header(head: bytes) -> tuple[int, int, str, str, int] | None:
    """(tasa, muestras por cuadro, tipo de cuadro, encoder, retardo) con los primeros bytes de un MP3 (ID3 + primer cuadro).
    Tipo: "" (sin cuadro Xing/Info), "xing", "vbri". Encoder: los 4 bytes del tag (o ""). None si no se entiende."""
    pos = 0
    if head[:3] == b"ID3" and len(head) >= 10:
        pos = 10 + ((head[6] & 127) << 21 | (head[7] & 127) << 14 | (head[8] & 127) << 7 | (head[9] & 127))
    i = pos
    while i + 4 < len(head) and i < pos + 4096 and not (head[i] == 0xFF and head[i + 1] & 0xE0 == 0xE0):
        i += 1
    if i + 40 > len(head) or head[i] != 0xFF:
        return None
    ver, layer, rate_idx = (head[i + 1] >> 3) & 3, (head[i + 1] >> 1) & 3, (head[i + 2] >> 2) & 3
    if ver == 1 or layer != 1 or rate_idx == 3:
        return None
    sr = _RATES[ver][rate_idx]
    frame = 1152 if ver == 3 else 576
    mono = (head[i + 3] >> 6) == 3
    side = (17 if mono else 32) if ver == 3 else (9 if mono else 17)
    at = i + 4 + side
    if head[i + 4 + 32:i + 4 + 36] == b"VBRI":                # cuadro de Fraunhofer: se descarta igual, sin retardo conocido
        return sr, frame, "vbri", "", 0
    if head[at:at + 4] not in (b"Xing", b"Info"):
        return sr, frame, "", "", 0
    flags = struct.unpack(">I", head[at + 4:at + 8])[0]
    p = at + 8 + 4 * bool(flags & 1) + 4 * bool(flags & 2) + 100 * bool(flags & 4) + 4 * bool(flags & 8)
    enc = head[p:p + 4].decode("latin1") if len(head) >= p + 24 else ""
    delay = int.from_bytes(head[p + 21:p + 24], "big") >> 12 if enc.lower() == "lame" else 0   # 12 bits altos: retardo del encoder
    return sr, frame, "xing", enc, delay


def _decoder_lag(h: tuple[int, int, str, str, int]) -> int:
    """Muestras nativas que Essentia (ffmpeg) llega más tarde que AudioToolbox (medido, ver arriba)."""
    _, _, kind, enc, delay = h
    if kind == "vbri":
        return 0
    if kind == "":
        return _AT
    if enc == "LAME" or enc in ("Lavc", "Lavf"):
        return 0
    if enc.lower() == "lame":
        return delay + _AT
    return _AT


def offset_version() -> int:
    """Definición de rb_offset_ms de esta plataforma (la guarda `tracks.rb_offset_ver` y `meta.rb_offset_ver`)."""
    return OFFSET_VERSION_WINDOWS if plataforma.ES_WINDOWS else OFFSET_VERSION


def _trim_windows(h: tuple[int, int, str, str, int], decoder: str) -> int:
    """Muestras nativas que hay que sacar (negativo: agregar ceros) del principio de lo que decodifica el backend en Windows
    para llevarlo a la línea de Edge. Essentia/FFmpeg ya está en esa línea; libsndfile (mpg123) no (medido contra Edge)."""
    if decoder != "librosa":
        return 0
    kind = h[2]
    return (_AT if kind == "" else 0) - _decoder_lag(h) + (_VBRI_FRAME if kind == "vbri" else 0)


def recortar(audio, n: int):
    """Saca `n` muestras del principio o, si `n` es negativo, agrega `-n` ceros. Es lo que `analysis._load` hace con el recorte."""
    if n >= 0:
        return audio[n:]
    import numpy as np

    return np.concatenate([np.zeros(-n, dtype=audio.dtype), audio])


def mp3_lag_ms(head: bytes) -> float:
    """Cuánto más tarde llega el audio del backend (Essentia) que el de AudioToolbox, en ms, para el MP3 con esos primeros bytes."""
    h = _mp3_header(head)
    return _decoder_lag(h) / h[0] * 1000 if h else 0.0


def decode_trim_samples(path: str, sr_out: int = 44100, decoder: str = "essentia") -> int:
    """Muestras (a `sr_out`) que hay que sacar del principio de lo que decodifica el backend para que quede en la línea de
    AudioToolbox (en Windows, en la de Edge; ahí puede ser negativo: agregar ceros, ver `recortar`). Solo MP3; lo demás es 0.
    `decoder`: "essentia" o "librosa" (soundfile/mpg123: coincide con AudioToolbox salvo en los MP3 sin ningún cuadro Xing/Info,
    donde también llega 529 muestras tarde)."""
    p = Path(path)
    if p.suffix.lower() != ".mp3":
        return 0
    try:
        h = _mp3_header(_head(p))
    except OSError:
        return 0
    if not h:
        return 0
    if plataforma.ES_WINDOWS:
        lag = _trim_windows(h, decoder)
    else:
        lag = _decoder_lag(h) if decoder == "essentia" else (_AT if h[2] == "" else 0)
    return int(round(lag * sr_out / h[0]))


def mp3_offset_ms(head: bytes) -> float:
    """rb_offset_ms de un MP3 (línea de AudioToolbox; en Windows, la de Edge), mirando solo los primeros bytes del archivo (ID3 + primer cuadro)."""
    h = _mp3_header(head)
    if not h:
        return 0.0
    sr, frame, kind, enc, delay = h
    samples = frame if kind in ("xing", "vbri") else 0          # rekordbox no descarta el cuadro; el backend sí
    if enc == "LAME":
        samples += delay + _AT                                   # ffmpeg además descarta el retardo del encoder y el del decodificador
    if plataforma.ES_WINDOWS:
        return samples / sr * 1000                               # Edge = FFmpeg: la definición 1, sin el término del decodificador
    return (samples + _decoder_lag(h)) / sr * 1000


def _head(p: Path) -> bytes:
    with open(p, "rb") as f:
        head = f.read(16)
        size = 0
        if head[:3] == b"ID3":
            size = 10 + ((head[6] & 127) << 21 | (head[7] & 127) << 14 | (head[8] & 127) << 7 | (head[9] & 127))
        f.seek(0)
        return f.read(min(size, 4 << 20) + 4200)


def compute_offset_ms(path: str) -> float | None:
    """None si el archivo no está (no se puede saber); 0 para todo lo que no sea MP3."""
    p = Path(path)
    try:
        if p.suffix.lower() != ".mp3":
            return 0.0 if p.exists() else None
        return mp3_offset_ms(_head(p))
    except OSError:
        return None


def _drop_rb_wave2(c: sqlite3.Connection, tid: int) -> None:
    """El wave2 que salió del PWV5 de rekordbox (tema sin análisis propio) se hizo con otro desfase: se rehace al pedirlo."""
    r = c.execute("SELECT anlz_dir, analysis_ver FROM tracks WHERE id=?", (tid,)).fetchone()
    if r and r[0] and r[1] is None:
        try:
            from .analysis import wave2_cache
            wave2_cache(tid).unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass


def offset_ms(c: sqlite3.Connection, tid: int) -> float | None:
    """rb_offset_ms del tema (cacheado). None = todavía no se puede saber (archivo desconectado): los llamadores usan 0.
    Se calcula sobre el archivo que de verdad suena (la ruta guardada o, si no está, la copia que encontró la búsqueda).
    Un valor guardado con otra definición (rb_offset_ver distinto de offset_version()) se recalcula en cuanto el archivo está
    disponible; mientras tanto se devuelve ese valor (la mejor estimación que dejó la migración)."""
    from .api_helpers import real_path

    r = c.execute("SELECT rb_offset_ms, rb_offset_ver FROM tracks WHERE id=?", (tid,)).fetchone()
    if not r:
        return 0.0
    if r[0] is not None and r[1] == offset_version():
        return float(r[0])
    path = real_path(c, tid)
    off = compute_offset_ms(path) if path else None
    if off is None:
        return None if r[0] is None else float(r[0])
    c.execute("UPDATE tracks SET rb_offset_ms=?, rb_offset_ver=? WHERE id=?", (off, offset_version(), tid))
    if r[0] is not None and abs(off - r[0]) > 1e-9:
        _drop_rb_wave2(c, tid)
    return off


def migrate_offsets(c: sqlite3.Connection) -> int:
    """Pasa los rb_offset_ms guardados con la definición vieja (contra el decodificador del backend) a la de AudioToolbox.
    Con el archivo a mano se recalcula y se marca con offset_version(); sin él (disco desconectado) se deja la mejor estimación
    (un MP3 que tenía 0 era uno sin ningún cuadro Xing/Info: +529 muestras; lo demás, el valor viejo) SIN marcar, y `offset_ms`
    lo recalcula cuando el archivo aparezca. Devuelve cuántos valores cambió."""
    n = 0
    for tid, off, path, ver in list(c.execute(
            "SELECT id, rb_offset_ms, path, rb_offset_ver FROM tracks WHERE rb_offset_ms IS NOT NULL")):
        if ver == offset_version():
            continue
        new = None
        try:
            from .api_helpers import real_path
            real = real_path(c, tid)
            new = compute_offset_ms(real) if real else None
        except Exception:  # noqa: BLE001
            new = None
        fresh = new is not None
        if new is None:
            mac_viejo = not plataforma.ES_WINDOWS and off == 0.0 and str(path or "").lower().endswith(".mp3")   # solo la migración 1→2 de Mac
            new = _AT / 44100 * 1000 if mac_viejo else off
        c.execute("UPDATE tracks SET rb_offset_ms=?, rb_offset_ver=? WHERE id=?", (new, offset_version() if fresh else None, tid))
        if abs(new - off) > 1e-9:
            n += 1
            _drop_rb_wave2(c, tid)
    return n


def to_batea_s(t: float, off_ms: float | None) -> float:
    return t - (off_ms or 0.0) / 1000.0


def to_rekordbox_s(t: float, off_ms: float | None) -> float:
    return t + (off_ms or 0.0) / 1000.0
