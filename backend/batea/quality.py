"""Puntuación de calidad: ¿este archivo va a sonar bien (y cargar) en el equipo de un club?

Dos pasos:
- `inspect`: la ficha técnica del archivo (formato, bitrate, Hz, bits, canales). Lee solo el encabezado,
  tarda milisegundos y alcanza para una nota provisional.
- `measure`: escucha el audio entero. Corte de agudos (MP3 inflados a WAV/FLAC o MP3 de 320 hechos
  de uno de 128), volumen (LUFS, EBU R128), pico real, saturación, fase de los graves y otros detalles.

`score` junta las dos cosas en una nota de 0 a 10 con los motivos. La investigación detrás de cada
umbral está en docs/calidad.md.
"""
from __future__ import annotations

import json
import math
import os
import stat
import struct
from pathlib import Path

import numpy as np

QUALITY_VERSION = 1
# Condición para el conteo en SQLite. La vigencia del archivo se comprueba al encolarlo.
PENDING_SQL = f"""COALESCE(json_extract(q.info, '$.invalid'), 0) = 0
                 AND (q.measure IS NULL OR q.full=0 OR q.ver IS NOT {QUALITY_VERSION})"""

BLOCK_SECONDS = 10
MAX_SECONDS = 20 * 60          # sesiones grabadas de horas: con 20 minutos alcanza y no se come la memoria
NFFT = 8192


# ---------------------------------------------------------------- ficha técnica

def _wav_format(path: str) -> dict:
    """Valida los chunks del WAV y lee el formato sin tocar las muestras."""
    try:
        with open(path, "rb") as fh:
            size = os.fstat(fh.fileno()).st_size
            head = fh.read(12)
            if len(head) != 12 or head[8:] != b"WAVE" or head[:4] not in (b"RIFF", b"RF64"):
                return {}
            rf64 = head[:4] == b"RF64"
            end = size if rf64 else struct.unpack("<I", head[4:8])[0] + 8
            if end > size:
                return {}
            data_size = None
            fmt = None
            for _ in range(64):
                if fh.tell() + 8 > end:
                    break
                ch = fh.read(8)
                if len(ch) != 8:
                    break
                cid, length = struct.unpack("<4sI", ch)
                offset = fh.tell()
                if rf64 and cid == b"data" and length == 0xFFFFFFFF:
                    if data_size is None:
                        return {}
                    length = data_size
                if offset + length > end:
                    return {}
                if rf64 and cid == b"ds64":
                    body = fh.read(min(length, 28))
                    if len(body) != 28:
                        return {}
                    riff_size, data_size = struct.unpack_from("<QQ", body)
                    end = riff_size + 8
                    if not offset + length <= end <= size:
                        return {}
                elif cid == b"fmt ":
                    body = fh.read(min(length, 40))
                    if len(body) < 16:
                        return {}
                    tag, channels, sr, _, align, bits = struct.unpack_from("<HHIIHH", body)
                    extensible = tag == 0xFFFE
                    if extensible:
                        if len(body) < 40 or struct.unpack_from("<H", body, 16)[0] < 22:
                            return {}
                        tag = struct.unpack_from("<H", body, 24)[0]
                    if not (tag and channels and sr and align):
                        return {}
                    if tag in (1, 3) and (not bits or align != channels * ((bits + 7) // 8)):
                        return {}
                    fmt = {"extensible": extensible, "float": tag == 3, "pcm": tag in (1, 3),
                           "rf64": rf64, "channels": channels, "sample_rate": sr, "bits": bits or None}
                elif cid == b"data":
                    if not fmt or not length or (fmt["pcm"] and length % align):
                        return {}
                    if fmt["pcm"]:
                        fmt["duration"] = length / align / sr
                    return fmt
                fh.seek(offset + length + (length & 1))
    except OSError:
        pass
    return {}


def inspect(path: str) -> dict:
    """Ficha técnica sin decodificar el audio."""
    from mutagen import File as MFile

    ext = Path(path).suffix.lower().lstrip(".")
    out: dict = {"ext": ext, "size": None}
    snapshot = _stat(path)
    if snapshot is None:
        return {**out, "missing": True}
    out["size"] = snapshot[0]
    if not out["size"]:
        return {**out, "invalid": True}
    try:
        f = MFile(path)
    except Exception:  # noqa: BLE001
        f = None
    info = getattr(f, "info", None)
    kind = type(f).__name__ if f is not None else ""
    codec = {
        "MP3": "mp3", "EasyMP3": "mp3", "FLAC": "flac", "WAVE": "wav", "AIFF": "aiff",
        "OggVorbis": "vorbis", "OggOpus": "opus", "ASF": "wma", "MonkeysAudio": "ape",
        "WavPack": "wavpack", "OggFLAC": "flac-ogg",
    }.get(kind)
    if kind in ("MP4", "EasyMP4") and info is not None:
        c = str(getattr(info, "codec", "") or "")
        codec = "alac" if c.startswith("alac") else ("aac" if c.startswith("mp4a") else (c or "mp4"))
    if codec is None:
        codec = {"mp3": "mp3", "flac": "flac", "wav": "wav", "aif": "aiff", "aiff": "aiff", "m4a": "aac", "ogg": "vorbis"}.get(ext, ext)
    out["codec"] = codec
    if codec == "wav":
        fmt = _wav_format(path)
        if not fmt:
            return {**out, "invalid": True}
    else:
        fmt = {}
    try:
        if info is not None:
            duration = float(getattr(info, "length", 0) or 0)
            if not math.isfinite(duration):
                return {**out, "invalid": True}
            out["duration"] = duration if duration > 0 else None
            br = getattr(info, "bitrate", 0) or 0
            out["kbps"] = int(round(br / 1000)) if br else None
            out["sample_rate"] = int(getattr(info, "sample_rate", 0) or 0) or None
            out["bits"] = int(getattr(info, "bits_per_sample", 0) or 0) or None
            out["channels"] = int(getattr(info, "channels", 0) or 0) or None
            if codec == "mp3":
                mode = getattr(info, "bitrate_mode", None)
                out["vbr"] = bool(mode is not None and getattr(mode, "name", "") in ("VBR", "ABR"))
                enc = getattr(info, "encoder_info", "") or ""
                out["encoder"] = str(enc) or None
    except (TypeError, ValueError, OverflowError):
        return {**out, "invalid": True}
    out.update(fmt)
    if not fmt and not out.get("duration"):
        return {**out, "invalid": True}
    if codec in ("wav", "aiff", "flac", "alac", "wavpack", "ape") and out.get("duration") and out.get("size") and not out.get("kbps"):
        out["kbps"] = int(out["size"] * 8 / out["duration"] / 1000)
    return out


# ---------------------------------------------------------------- lectura del audio

def _blocks(path: str):
    """(frecuencia de muestreo, generador de bloques float32 [n, canales]) a la resolución original."""
    import soundfile as sf

    try:
        snd = sf.SoundFile(path)
    except Exception:  # noqa: BLE001  (m4a y otros que libsndfile no lee)
        snd = None
    if snd is not None:
        sr = snd.samplerate
        bs = int(sr * BLOCK_SECONDS)
        limit = int(sr * MAX_SECONDS)

        def gen():
            read = 0
            with snd:
                while read < limit:
                    b = snd.read(min(bs, limit - read), dtype="float32", always_2d=True)
                    if not len(b):
                        break
                    read += len(b)
                    yield b
        return sr, gen()

    y, sr = _load_whole(path)
    bs = int(sr * BLOCK_SECONDS)

    def gen2():
        for i in range(0, len(y), bs):
            yield y[i: i + bs]
    return sr, gen2()


def _load_whole(path: str) -> tuple[np.ndarray, int]:
    try:
        import essentia

        essentia.log.infoActive = False
        essentia.log.warningActive = False
        import essentia.standard as es

        y, sr, *_ = es.AudioLoader(filename=path)()
        y = np.asarray(y, dtype=np.float32)
        return y[: int(sr * MAX_SECONDS)], int(sr)
    except ImportError:
        pass
    import librosa

    y, sr = librosa.load(path, sr=None, mono=False, duration=MAX_SECONDS)
    y = np.atleast_2d(y).T.astype(np.float32)
    return y, int(sr)


# ---------------------------------------------------------------- medición

def _k_weighting(sr: int) -> np.ndarray:
    """Filtro K de ITU-R BS.1770-4 (estante de agudos + pasaaltos) como dos secciones de segundo orden."""
    f0, g, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = np.tan(np.pi * f0 / sr)
    vh = 10 ** (g / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    shelf = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0,
             1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    f0, q = 38.13547087602444, 0.5003270373238773
    k = np.tan(np.pi * f0 / sr)
    a0 = 1 + k / q + k * k
    hp = [1.0, -2.0, 1.0, 1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    return np.array([shelf, hp])


def _runs_at_least(mask: np.ndarray, n: int) -> int:
    """Cantidad de tramos de al menos n muestras seguidas en True."""
    if not mask.any():
        return 0
    d = np.diff(np.concatenate([[0], mask.view(np.int8), [0]]))
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    return int(((ends - starts) >= n).sum())


def _gated_loudness(ms: np.ndarray, rel_gate: float) -> float | None:
    """Loudness con compuerta absoluta (-70) y relativa (BS.1770 / EBU Tech 3342)."""
    with np.errstate(divide="ignore"):
        lk = -0.691 + 10 * np.log10(ms)
    ms = ms[lk > -70]
    if not len(ms):
        return None
    rel = -0.691 + 10 * np.log10(ms.mean()) + rel_gate
    with np.errstate(divide="ignore"):
        keep = ms[(-0.691 + 10 * np.log10(ms)) > rel]
    return float(-0.691 + 10 * np.log10(keep.mean())) if len(keep) else None


def measure(path: str) -> dict:
    """Escucha el archivo entero (hasta 20 min). Corre en el proceso de análisis."""
    from scipy import signal

    sr, blocks = _blocks(path)
    seg = int(round(sr * 0.1))                          # 100 ms: base de los bloques de loudness
    kw = _k_weighting(sr)
    lp = signal.butter(4, 120, "lowpass", fs=sr, output="sos")
    zk = zl = None
    win = np.hanning(NFFT).astype(np.float32)
    spec = np.zeros(NFFT // 2 + 1)
    spec_n = 0
    seg_ms: list[np.ndarray] = []
    rest = None
    tail = None
    tp = 0.0
    sp = 0.0
    clip_runs = over = 0
    n_total = 0
    sums = np.zeros(6)          # LL, RR, LR (todo) y LL, RR, LR (graves)
    side = mid = 0.0
    dc = None
    ch = 1

    for b in blocks:
        if not np.isfinite(b).all():
            raise ValueError("el audio contiene muestras no finitas")
        ch = b.shape[1]
        if ch > 2:
            b = b[:, :2]
            ch = 2
        n_total += len(b)
        if dc is None:
            dc = np.zeros(ch)
        dc += b.sum(axis=0, dtype=np.float64)
        a = np.abs(b)
        sp = max(sp, float(a.max()))
        over += int((a > 1.0001).sum())
        for c in range(ch):
            clip_runs += _runs_at_least(a[:, c] >= 0.9995, 3)

        # pico real: x4 con contexto de 32 muestras a cada lado para no inventar picos en los bordes
        x = b if tail is None else np.concatenate([tail, b])
        if len(x) > 96:
            up = signal.resample_poly(x, 4, 1, axis=0)
            core = up[128: len(up) - 128]
            if len(core):
                tp = max(tp, float(np.abs(core).max()))
        tail = x[-64:]

        # loudness: filtro K y energía media cada 100 ms
        if zk is None:
            zk = np.zeros((kw.shape[0], 2, ch))
            zl = np.zeros((lp.shape[0], 2, ch))
        k, zk = signal.sosfilt(kw, b, axis=0, zi=zk)
        if rest is not None:
            k = np.concatenate([rest, k])
        m = len(k) // seg
        if m:
            seg_ms.append((k[: m * seg].astype(np.float64) ** 2).reshape(m, seg, ch).mean(axis=1).sum(axis=1))
        rest = k[m * seg:]

        # estéreo y fase de los graves (los sistemas de club suelen sumar los graves en mono)
        if ch == 2:
            l, r = b[:, 0].astype(np.float64), b[:, 1].astype(np.float64)
            sums[:3] += (l @ l, r @ r, l @ r)
            g, zl = signal.sosfilt(lp, b, axis=0, zi=zl)
            gl, gr = g[:, 0].astype(np.float64), g[:, 1].astype(np.float64)
            sums[3:] += (gl @ gl, gr @ gr, gl @ gr)
            d = l - r
            side += d @ d
            mid += (l + r) @ (l + r)

        # espectro promedio del centro, solo en partes con sonido
        mono = b.mean(axis=1)
        nf = len(mono) // NFFT
        if nf:
            fr = mono[: nf * NFFT].reshape(nf, NFFT)
            loud = np.sqrt((fr ** 2).mean(axis=1)) > 10 ** (-40 / 20)
            if loud.any():
                p = np.abs(np.fft.rfft(fr[loud] * win, axis=1)) ** 2
                spec += p.sum(axis=0)
                spec_n += int(loud.sum())

    if not n_total:
        raise ValueError("no se pudo leer el audio")
    mins = n_total / sr / 60
    ms = np.concatenate(seg_ms) if seg_ms else np.zeros(0)
    lufs = lra = None
    if len(ms) >= 4:
        blk = np.convolve(ms, np.ones(4) / 4, mode="valid")        # 400 ms con 75 % de solapamiento
        lufs = _gated_loudness(blk, -10.0)
        if len(ms) >= 30:
            st = np.convolve(ms, np.ones(30) / 30, mode="valid")[::10]   # 3 s cada 1 s
            with np.errstate(divide="ignore"):
                lst = -0.691 + 10 * np.log10(st)
            lst = lst[lst > -70]
            if len(lst):
                rel = -0.691 + 10 * np.log10((10 ** ((lst + 0.691) / 10)).mean()) - 20
                lst = lst[lst > rel]
                if len(lst) > 1:
                    lra = float(np.percentile(lst, 95) - np.percentile(lst, 10))

    def corr(ll, rr, lr):
        return float(lr / np.sqrt(ll * rr)) if ll > 0 and rr > 0 else None

    stereo = {}
    if ch == 2:
        stereo = {
            "corr": corr(*sums[:3]),
            "corr_low": corr(*sums[3:]),
            "side_ratio": float(side / mid) if mid > 0 else None,      # 0 = mono (L = R)
            "balance_db": float(10 * np.log10(sums[0] / sums[1])) if sums[0] > 0 and sums[1] > 0 else None,
        }

    cut = cutoff(spec / max(spec_n, 1), sr) if spec_n >= 8 else {}
    db = lambda v: round(float(20 * np.log10(v)), 2) if v > 0 else None  # noqa: E731
    result = {
        "sr_decoded": sr,
        "channels_decoded": ch,
        "seconds": round(n_total / sr, 3),
        "silent": sp == 0.0,
        "lufs": round(lufs, 2) if lufs is not None else None,
        "lra": round(lra, 2) if lra is not None else None,
        "true_peak_db": db(tp),
        "sample_peak_db": db(sp),
        "clip_runs_min": round(clip_runs / mins, 2),
        "over_min": round(over / mins, 2),
        "dc": round(float(np.abs(dc / n_total).max()), 5) if dc is not None else None,
        **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in stereo.items()},
        **cut,
    }
    if any(isinstance(v, (float, np.floating)) and not math.isfinite(v) for v in result.values()):
        raise ValueError("la medición contiene valores no finitos")
    return result


# ---------------------------------------------------------------- corte de agudos

def cutoff(power: np.ndarray, sr: int) -> dict:
    """Busca la 'pared' de agudos que deja un codificador con pérdida.

    Los MP3/AAC cortan todo arriba de una frecuencia que depende del bitrate (LAME: 128 kbps → 17 kHz,
    192 → 18,6, 256 → 19,7, 320 → 20,5). La música real se va apagando de a poco; el codificador corta
    de golpe: ≥ 20 dB en menos de 1 kHz y nada después. Si el archivo es WAV/FLAC y tiene esa pared, viene
    de un archivo con pérdida."""
    freqs = np.fft.rfftfreq(NFFT, 1 / sr)
    with np.errstate(divide="ignore"):
        lvl = 10 * np.log10(power + 1e-20)
    step = freqs[1]
    smooth = int(max(1, round(150 / step)))
    lvl = np.convolve(lvl, np.ones(smooth) / smooth, mode="same")
    nyq = sr / 2
    top = min(nyq - 200, 23000)
    ref = float(np.median(lvl[(freqs >= 2000) & (freqs <= 8000)]))
    out: dict = {}
    # contenido real: la frecuencia más alta que todavía está a menos de 60 dB del cuerpo del tema
    alive = freqs[(lvl > ref - 60) & (freqs <= top)]
    out["hf_extent"] = int(alive.max()) if len(alive) else None
    best_f, best_drop = None, 0.0
    for f in np.arange(10000, top - 300, 50.0):
        below = float(np.median(lvl[(freqs >= f - 700) & (freqs < f - 200)]))
        after = float(np.median(lvl[(freqs > f + 200) & (freqs <= min(top, f + 700))]))
        rest = float(np.median(lvl[(freqs > f + 200) & (freqs <= top)]))
        drop = below - after
        # pared = cae mucho en 1 kHz y no se recupera después (la caída natural es de pocos dB por kHz)
        if drop > best_drop and below - rest >= 22 and below > ref - 50:
            best_f, best_drop = float(f), drop
    if best_f is not None and best_drop >= 22:
        ext = out["hf_extent"] or 0
        # pared floja y con sonido arriba: puede ser un filtro del master o un efecto, no se acusa al archivo
        if best_drop >= 30 or ext <= best_f + 1000:
            out.update(cutoff_hz=int(best_f), cliff_db=round(best_drop, 1))
        else:
            out.update(weak_cutoff_hz=int(best_f), cliff_db=round(best_drop, 1))
    return out


# Corte de agudos → bitrate de origen aproximado. Tabla de LAME (lame.c, optimum_bandwidth) corregida con lo medido
# en archivos reales: 128 kbps corta entre 15,7 y 17 kHz (los de YouTube/AAC, más abajo), 192 entre 18,6 y 19, 256 en 19,5-19,7, 320 en 20,2-20,5.
# Arriba de 20,8 kHz la pared suele ser el filtro de un cambio de frecuencia de muestreo (48 → 44,1 kHz), no un MP3.
CUTOFF_TIERS = [(20800, None), (19850, 320), (19300, 256), (18300, 192), (17300, 160), (15500, 128),
                (14500, 112), (11000, 80), (0, 64)]


def kbps_from_cutoff(hz: int | None) -> int | None:
    if not hz:
        return None
    for lo, kb in CUTOFF_TIERS:
        if hz >= lo:
            return kb
    return 64


# ---------------------------------------------------------------- puntuación

SCORE_VERSION = 2              # subirlo cuando cambian las reglas: se recalculan las notas guardadas (sin reescuchar)

LOSSLESS = {"wav", "aiff", "flac", "alac", "wavpack", "ape"}
CDJ_FORMATS = {"mp3", "aac", "wav", "aiff", "flac", "alac"}
NAMES = {"mp3": "MP3", "aac": "AAC", "wav": "WAV", "aiff": "AIFF", "flac": "FLAC", "alac": "ALAC", "vorbis": "OGG",
         "opus": "Opus", "wma": "WMA", "ape": "APE", "wavpack": "WavPack"}

# MP3 de este bitrate → nota de fidelidad. 320 casi no se distingue de un WAV en un club; 192 se empieza a notar
# en equipos grandes; 128 se nota (agudos ásperos, platillos "lavados").
MP3_CURVE = [(32, 1.0), (64, 2.5), (80, 3.2), (96, 4.0), (112, 4.8), (128, 5.5), (160, 6.2), (192, 7.0),
             (224, 7.8), (256, 8.3), (320, 8.8)]
AAC_FACTOR = 1.25              # AAC rinde más por kbps: AAC 256 ≈ MP3 320, AAC 128 ≈ MP3 160

GRADES = [(9.0, "excelente", "Lista para el club"), (7.5, "bien", "Bien"), (6.0, "aceptable", "Aceptable"),
          (4.0, "floja", "Floja"), (0.0, "mala", "Mala")]


def _mp3_base(kbps: float) -> float:
    xs, ys = zip(*MP3_CURVE)
    return float(np.interp(kbps, xs, ys))


def _khz(hz: float) -> str:
    return f"{hz / 1000:.1f}".replace(".", ",").replace(",0", "")


def _num(v: float, d: int = 1) -> str:
    return f"{v:.{d}f}".replace(".", ",").replace("-", "−")


def grade(value: float) -> tuple[str, str]:
    for lo, key, label in GRADES:
        if value >= lo:
            return key, label
    return GRADES[-1][1], GRADES[-1][2]


def score(info: dict, meas: dict | None = None) -> dict | None:
    """Nota 0-10 + motivos. `meas` None = solo la ficha técnica (nota provisional)."""
    if (not info or info.get("missing") or info.get("invalid") or info.get("size") == 0
            or ("size" in info and not (info.get("duration") or info.get("sample_rate")))):
        return None
    items: list[dict] = []
    cap = 10.0

    def add(level: str, text: str, delta: float = 0.0, key: str = "", *, short: str):
        items.append({"level": level, "text": text, "delta": round(delta, 2), "key": key, "short": short})

    if meas:
        seconds = meas.get("seconds")
        if seconds is not None and seconds >= MAX_SECONDS and (info.get("duration") or 0) > seconds:
            add("info", "Se midieron los primeros 20 minutos", key="partial", short="Medición parcial")
        # Las mediciones anteriores también guardaban el pico nulo para el silencio.
        if meas.get("silent") or ("sample_peak_db" in meas and meas["sample_peak_db"] is None):
            add("info", "No pude evaluar la calidad: el audio medido está en silencio.", key="silent", short="Audio en silencio")
            return {"score": None, "grade": None, "label": "Sin nota", "provisional": False, "items": items}

    codec = info.get("codec") or info.get("ext") or "?"
    name = NAMES.get(codec, codec.upper())
    sr, bits, kbps = info.get("sample_rate"), info.get("bits"), info.get("kbps")
    cut = meas.get("cutoff_hz") if meas else None
    cut_kbps = kbps_from_cutoff(cut)

    # 1. fidelidad: de dónde viene el sonido
    if codec in LOSSLESS:
        base = 10.0
        if cut_kbps:
            base = _mp3_base(cut_kbps)
            if cut_kbps >= 320:
                add("warn", f"Probablemente viene de un MP3 de 320: los agudos se cortan de golpe en {_khz(cut)} kHz. "
                            f"Suena como un buen MP3, no como un {name} original.", key="inflado", short="Parece un MP3 inflado")
            else:
                add("bad", f"{name} inflado: los agudos se cortan en {_khz(cut)} kHz, como en un MP3 de ~{cut_kbps} kbps. "
                           f"Pesa como un {name} pero suena como ese MP3.", key="inflado", short="Parece un MP3 inflado")
        else:
            depth = f" de {bits} bits" if bits else ""
            add("ok", f"{name}{depth} sin pérdida" + (": los agudos llegan completos" if meas else ""), key="fuente",
                short="Formato sin pérdida")
    else:
        eff = float(kbps) if kbps else None
        recoded = False
        if cut_kbps and eff and cut_kbps < eff * 0.8 and (codec == "mp3" or cut_kbps <= 128):
            recoded = True
            add("bad", f"Dice {kbps} kbps pero los agudos se cortan en {_khz(cut)} kHz: en realidad es un archivo de "
                       f"~{cut_kbps} kbps recodificado. La calidad perdida no vuelve.", key="recodificado",
                short=f"Parece un ~{cut_kbps} kbps recodificado")
            eff = float(cut_kbps)
        if eff is None:
            eff = float(cut_kbps) if cut_kbps else 192.0
            if not cut_kbps:
                add("info", "No pude leer el bitrate del archivo.", key="bitrate", short="Bitrate desconocido")
        equiv = eff if codec == "mp3" or recoded else min(320.0, eff * AAC_FACTOR)
        base = _mp3_base(equiv)
        if not recoded and kbps:
            bitrate = f"{name} {'~' if info.get('vbr') else ''}{kbps} kbps"
            if info.get("vbr"):
                name = f"{name} variable de ~"
            if equiv >= 300:
                add("ok", f"{name} {kbps} kbps: en un club casi no se distingue de un WAV.", key="bitrate", short=bitrate)
            elif equiv >= 240:
                add("ok", f"{name} {kbps} kbps: bien, apenas por debajo de un 320.", key="bitrate", short=bitrate)
            elif equiv >= 180:
                add("warn", f"{name} {kbps} kbps: en un equipo grande se puede notar en los platillos y los agudos.", key="bitrate", short=bitrate)
            else:
                add("bad", f"{name} {kbps} kbps: en un equipo de club se nota (agudos ásperos, menos definición).", key="bitrate", short=bitrate)

    # 2. frecuencia de muestreo y bits
    if sr and sr < 44100:
        cap = min(cap, 4.0 if sr >= 32000 else 2.5)
        add("bad", f"Muestreado a {_khz(sr)} kHz: por debajo del estándar (44,1 kHz), le faltan agudos.", key="hz",
            short="Muestreo bajo")
    elif meas is None and sr in (44100, 48000):
        add("ok", f"Muestreo estándar: {_khz(sr)} kHz.", key="hz", short="Muestreo estándar")
    if bits and bits <= 8:
        cap = min(cap, 3.0)
        add("bad", f"Audio de {bits} bits: mucho ruido de fondo.", key="bits", short=f"Solo {bits} bits")

    # 3. ¿carga en un CDJ?  (tabla de formatos de los manuales de Pioneer DJ / AlphaTheta, en docs/calidad.md)
    if codec not in CDJ_FORMATS:
        cap = min(cap, 3.0)
        add("bad", f"Los CDJ no leen {name}: convertilo a AIFF o WAV (o MP3 320) antes del gig.", key="cdj", short="No carga en CDJ")
    if codec == "wav" and info.get("float"):
        cap = min(cap, 4.0)
        add("bad", "WAV de 32 bits flotante: los CDJ no lo cargan. Exportalo a 24 o 16 bits.", key="cdj", short="No carga en CDJ")
    elif codec in LOSSLESS and bits and bits > 24:
        cap = min(cap, 4.0)
        add("bad", f"Audio de {bits} bits: los CDJ leen hasta 24 bits.", key="cdj", short="No carga en CDJ")
    if sr and sr > 96000:
        cap = min(cap, 4.0)
        add("bad", f"A {_khz(sr)} kHz no carga en ningún CDJ (el máximo es 96 kHz).", key="cdj", short="No carga en CDJ")
    elif sr and sr > 48000:
        add("warn", f"A {_khz(sr)} kHz solo carga en CDJ-3000 y CDJ-2000NXS2. En CDJ-2000NXS, XDJ-1000 y casi todos "
                    "los XDJ no. Y no suena mejor que a 44,1.", -0.3, "cdj_hz", short="No carga en CDJ viejos · a 44,1 kHz sí")
    if codec == "flac":
        add("warn", "FLAC no carga en CDJ-2000NXS, CDJ-900NXS ni XDJ-1000 (los NXS2 y 3000 sí). Si el club tiene "
                    "equipos viejos, llevalo en AIFF o WAV.", -0.1, "cdj_flac", short="No carga en CDJ viejos · en AIFF o WAV sí")
    elif codec == "alac":
        add("warn", "ALAC solo carga en CDJ-3000, CDJ-2000NXS2 y XDJ-1000MK2. Más seguro en AIFF o WAV.", -0.2, "cdj_flac",
            short="No carga en CDJ viejos · en AIFF o WAV sí")
    if codec == "wav" and info.get("extensible") and not info.get("float"):
        add("warn", "WAV con encabezado WAVE_EXTENSIBLE: algunos CDJ con firmware viejo no lo cargan. Si te pasa, "
                    "reexportalo como WAV común o AIFF.", -0.2, "cdj_ext", short="Puede no cargar en CDJ viejos · en AIFF sí")

    # 4. lo que se escucha
    if meas:
        lufs = meas.get("lufs")
        if lufs is not None:
            if lufs < -14:
                add("bad", f"Muy bajo: {_num(lufs)} LUFS. El techno actual anda entre −9 y −6: vas a tener que subirle "
                           "mucho la ganancia y se nota al mezclar.", -0.6, "lufs", short="Volumen bajo")
            elif lufs < -11.5:
                add("warn", f"Algo bajo: {_num(lufs)} LUFS. Subile la ganancia (trim) al mezclarlo.", -0.25, "lufs", short="Volumen bajo")
            elif lufs > -5:
                add("warn", f"Muy fuerte: {_num(lufs)} LUFS. Master muy aplastado: cansa y satura el mixer con facilidad.", -0.3, "lufs", short="Muy fuerte")
            else:
                short = "Volumen dentro del rango de club" if -9 <= lufs <= -6 else "Volumen adecuado"
                add("ok", f"Volumen de club: {_num(lufs)} LUFS.", key="lufs", short=short)
        clips = meas.get("clip_runs_min") or 0
        if clips >= 3000:
            add("bad", "Muy saturado: el audio toca el techo (0 dB) miles de veces por minuto. En un equipo grande se oye áspero.", -1.0, "clip",
                short="Saturado")
        elif clips >= 600:
            add("warn", "Saturado: el audio toca el techo (0 dB) cientos de veces por minuto.", -0.6, "clip",
                short="Saturado")
        elif clips >= 100:
            add("warn", "Algo de saturación: el audio toca el techo (0 dB) en los golpes más fuertes.", -0.3, "clip",
                short="Saturado")
        tp = meas.get("true_peak_db")
        if tp is not None and tp > 3:
            add("warn", f"Picos reales de +{_num(tp)} dB: puede distorsionar en reproductores o mixers sin margen.", -0.2, "tp", short="Pico muy alto")
        cl = meas.get("corr_low")
        if cl is not None:
            if cl < 0:
                add("bad", "Graves en contrafase: en un club (casi todos suman los graves en mono) el bombo y el bajo se cancelan.", -1.5, "fase",
                    short="Graves en contrafase")
            elif cl < 0.5:
                add("warn", "Graves muy abiertos en estéreo: en los subs de un club pueden perder fuerza.", -0.5, "fase",
                    short="Graves muy abiertos")
            elif cl >= 0.5:
                add("ok", "Graves en fase.", key="fase", short="Graves en fase")
        side = meas.get("side_ratio")
        if side is not None and side < 1e-4:
            add("info", "Es mono (los dos canales son iguales). No es un problema en un club.", key="mono", short="Audio mono")
        bal = meas.get("balance_db")
        if bal is not None and abs(bal) > 3 and (side is None or side >= 1e-4):
            lado = "izquierdo" if bal > 0 else "derecho"
            add("warn", f"El canal {lado} suena {_num(abs(bal))} dB más fuerte que el otro.", -0.3, "balance",
                short="Un canal suena más fuerte")
        dc = meas.get("dc")
        if dc is not None and dc > 0.02:
            add("warn", "Tiene corrimiento de continua (DC): le come margen al master.", -0.2, "dc", short="Señal desplazada (DC)")
    else:
        add("info", "Todavía no lo analicé: la nota sale solo de la ficha del archivo y puede bajar.",
            key="provisional", short="Sin analizar")

    total = base + sum(i["delta"] for i in items)
    value = round(max(0.0, min(cap, total)), 1)
    g, label = grade(value)
    order = {"bad": 0, "warn": 1, "ok": 2, "info": 3}
    items.sort(key=lambda i: order.get(i["level"], 9))
    return {"score": value, "grade": g, "label": label, "provisional": meas is None, "items": items}


# ---------------------------------------------------------------- guardado

def check_file(path: str) -> dict:
    """Lee la ficha y, si el encabezado es válido, mide el audio en el proceso de análisis."""
    snapshot = _stat(path)
    info = inspect(path)
    if snapshot is None or info.get("missing"):
        raise ValueError("no se pudo leer el encabezado de audio")
    return {"info": info, "measure": None if info.get("invalid") else measure(path), "stat": snapshot}


def _stat(path: str) -> tuple[int, float] | None:
    try:
        st = os.stat(path)
        if stat.S_ISREG(st.st_mode):
            return st.st_size, st.st_mtime
    except (OSError, ValueError):
        pass
    return None


def save(c, tid: int, path: str, info: dict, meas: dict | None, *, expected: tuple[int, float]) -> dict | None:
    # JSON estricto antes de puntuar o guardar el resultado.
    info_json = json.dumps(info, allow_nan=False)
    measure_json = json.dumps(meas, allow_nan=False) if meas is not None else None
    s = score(info, meas)
    if not c.in_transaction:
        c.execute("BEGIN IMMEDIATE")
    if _stat(path) != expected:
        raise ValueError("el archivo cambió mientras se leía")
    c.execute(
        """INSERT INTO track_quality(track_id, path, size, mtime, info, measure, ver, score, full, updated)
           VALUES (?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
           ON CONFLICT(track_id) DO UPDATE SET path=excluded.path, size=excluded.size, mtime=excluded.mtime,
             info=excluded.info, measure=excluded.measure, ver=excluded.ver, score=excluded.score,
             full=excluded.full, updated=CURRENT_TIMESTAMP
           WHERE excluded.full=1 OR track_quality.full=0
             OR track_quality.path IS NOT excluded.path OR track_quality.size IS NOT excluded.size
             OR track_quality.mtime IS NOT excluded.mtime""",
        (tid, path, *expected, info_json, measure_json, QUALITY_VERSION if meas is not None else None,
         s["score"] if s else None, int(meas is not None)),
    )
    return s


def _fresh(row, path: str, snapshot: tuple[int, float] | None) -> bool:
    return row["path"] == path and snapshot == (row["size"], row["mtime"])


def get(c, tid: int, path: str | None) -> dict | None:
    """Nota del tema. Si el archivo cambió, vuelve a leer la ficha."""
    row = c.execute("SELECT * FROM track_quality WHERE track_id=?", (tid,)).fetchone()
    if path:
        snapshot = _stat(path)
        if snapshot is None:
            return None
        if row is None or not _fresh(row, path, snapshot):
            info = inspect(path)
            if info.get("missing"):
                return None
            try:
                save(c, tid, path, info, None, expected=snapshot)
            except ValueError:
                return None
            row = c.execute("SELECT * FROM track_quality WHERE track_id=?", (tid,)).fetchone()
    if row is None:
        return None
    info = json.loads(row["info"])
    meas = json.loads(row["measure"]) if row["measure"] else None
    try:
        json.dumps((info, meas), allow_nan=False)
    except ValueError:
        return None
    s = score(info, meas)
    if s is None:
        return None
    if s["score"] != row["score"]:
        c.execute("UPDATE track_quality SET score=? WHERE track_id=? AND info=? AND measure IS ?",
                  (s["score"], tid, row["info"], row["measure"]))
    return {**s, "info": info, "measure": meas, "updated": row["updated"], "outdated": bool(meas) and row["ver"] != QUALITY_VERSION}


def needs_listen(c, tid: int, path: str, *, again: bool = False) -> bool:
    snapshot = _stat(path)
    if snapshot is None:
        return False
    row = c.execute(
        """SELECT q.path, q.size, q.mtime, json_extract(q.info, '$.invalid') AS invalid,
                  q.measure IS NULL OR q.full=0 OR q.ver IS NOT ? AS pending
           FROM track_quality q WHERE q.track_id=?""", (QUALITY_VERSION, tid),
    ).fetchone()
    if row is None or not _fresh(row, path, snapshot):
        return True
    return not row["invalid"] and (again or bool(row["pending"]))


def rescore_all(c) -> int:
    """Recalcula las notas guardadas con las reglas actuales (sin volver a escuchar nada)."""
    import json

    rows = c.execute("SELECT track_id, info, measure FROM track_quality").fetchall()
    upd = []
    for r in rows:
        s = score(json.loads(r["info"]), json.loads(r["measure"]) if r["measure"] else None)
        upd.append((s["score"] if s else None, r["track_id"]))
    c.executemany("UPDATE track_quality SET score=? WHERE track_id=?", upd)
    return len(upd)
