"""Análisis propio de audio para temas que todavía no pasaron por rekordbox.

BPM, tonalidad (Camelot), curvas de volumen/bandas -> mismos rasgos que con ANLZ
(energía, intro, outro, breaks) y waveform. Corre en procesos aparte.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import config, db, discos, features, jobs, keys, plataforma, quality, tempo
from .anlz import Curves
from .jobs import Job

SR = 22050
HOP = 512

# Perfiles de Krumhansl-Kessler
_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def waveform_cache(track_id: int) -> Path:
    d = config.CACHE_DIR / "waveforms"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{track_id}.json"


def wave2_cache(track_id: int) -> Path:
    d = config.CACHE_DIR / "waveforms"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{track_id}.wv2"


def _detect_key(y: np.ndarray) -> str | None:
    import librosa

    chroma = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=HOP * 4, bins_per_octave=36)
    prof = chroma.mean(axis=1)
    if not np.isfinite(prof).all() or prof.sum() == 0:
        return None
    best, best_r = None, -2.0
    for pc in range(12):
        for minor, tmpl in ((False, _MAJ), (True, _MIN)):
            r = np.corrcoef(prof, np.roll(tmpl, pc))[0, 1]
            if r > best_r:
                best_r, best = r, (pc, minor)
    return keys.camelot_from_pitch(*best) if best else None


def read_tags(path: str) -> dict:
    """Metadatos y carátula embebida con mutagen."""
    from mutagen import File as MFile

    out: dict = {}
    try:
        f = MFile(path, easy=False)
    except Exception:  # noqa: BLE001
        return out
    if f is None:
        return out
    tags = f.tags or {}

    def first(*names):
        for n in names:
            try:  # los tags Vorbis (FLAC/OGG) rechazan claves de otros formatos con ValueError
                v = tags.get(n) if hasattr(tags, "get") else None
            except (ValueError, KeyError):
                v = None
            if v is None:
                continue
            v = v.text[0] if hasattr(v, "text") else (v[0] if isinstance(v, list) else v)
            v = str(v).strip()
            if v:
                return v
        return None

    out["title"] = first("TIT2", "title", "\xa9nam", "TITLE")
    out["artist"] = first("TPE1", "artist", "\xa9ART", "ARTIST")
    out["album"] = first("TALB", "album", "\xa9alb", "ALBUM")
    out["genre"] = first("TCON", "genre", "\xa9gen", "GENRE")
    out["label"] = first("TPUB", "organization", "label", "LABEL")
    out["remixer"] = first("TPE4", "remixer", "REMIXER")
    out["key_tag"] = first("TKEY", "initialkey", "INITIALKEY", "----:com.apple.iTunes:initialkey")
    out["bpm_tag"] = first("TBPM", "bpm", "BPM", "tmpo")
    out["year"] = first("TDRC", "date", "\xa9day", "DATE")
    if f.info is not None:
        out["duration"] = float(getattr(f.info, "length", 0) or 0)
        out["bitrate"] = int((getattr(f.info, "bitrate", 0) or 0) / 1000) or None

    pic = None
    if hasattr(tags, "getall"):
        apics = tags.getall("APIC")
        pic = apics[0].data if apics else None
    elif "covr" in tags:
        pic = bytes(tags["covr"][0])
    if pic is None and hasattr(f, "pictures") and f.pictures:
        pic = f.pictures[0].data
    if pic:
        h = hashlib.md5(path.encode()).hexdigest()
        dst = config.ARTWORK_CACHE / f"{h}.jpg"
        try:
            dst.write_bytes(pic)
            out["artwork_file"] = str(dst)
        except OSError:
            pass
    return out


# Fase de la grilla: la línea va en el INICIO del ataque del bombo (es lo que hace rekordbox con un bombo limpio: en "Demo Track 2" su
# grilla cae a +0,2 ms del inicio medido así). La versión anterior (v3) afinaba con el pico del flujo de graves < 300 Hz más una
# constante (-12,5 ms), que solo cae en el inicio si el cuerpo grave pico ~12 ms después del ataque; un bombo con "clic" antes del
# cuerpo (muy común en house/techno) quedaba ~15 ms tarde (medido en un tema real: el clic arranca 15 ms antes de la línea).
# Ahora: con la fase gruesa, se promedia la envolvente de energía (30 Hz a 4 kHz, a ~0,1 ms) alrededor de todos los beats y, sobre ese
# perfil, el inicio del ataque es donde cruza la línea de base + ONSET_FRAC del pico. Se repite una vez centrado en el inicio hallado.
FINE_SR = 8820            # el audio crudo se baja a esta tasa
FINE_BAND = (30.0, 4000.0)  # banda del perfil de ataque (Hz): sin sub-grave ni hi-hats
FINE_PRE = 0.080          # ventana del perfil alrededor del beat grueso (s, a cada lado)
FINE_SMOOTH = 0.0015      # suavizado del perfil (s)
TEMPO_BLOCK = 64          # beats por bloque al afinar el tempo (16 compases)
TEMPO_CLAMP = 0.003       # el período afinado no se aleja más de esto (relativo) del grueso
PROFILE_BEATS = 160       # beats con golpe que entran al promedio (~77 s a 124 BPM)
ONSET_FRAC = 0.20         # el ataque empieza donde el perfil sube este tramo de (pico - base)
KICK_FLIP = 1.65            # el contratiempo tiene que atacar 1,65 veces más de golpe que el beat elegido para corregir media corchea
OLD_TO_RB = -0.030        # fase gruesa (STFT) -> cerca del golpe; también la fase si no hay audio crudo o no hay un ataque claro


def _low_signal(audio: np.ndarray, sr: int) -> np.ndarray:
    """El audio crudo bajado a FINE_SR y pasado por un filtro de graves (< 300 Hz) de fase cero (para `_attack_sharpness`)."""
    from math import gcd

    from scipy.signal import butter, resample_poly, sosfiltfilt

    g = gcd(FINE_SR, sr)
    x = resample_poly(audio.astype(np.float32), FINE_SR // g, sr // g) if sr != FINE_SR else audio.astype(np.float32)
    return sosfiltfilt(butter(4, 300.0, btype="low", fs=FINE_SR, output="sos"), x.astype(np.float64))


def _attack_sharpness(x: np.ndarray, phase: float, period: float, dur: float) -> float:
    """Qué tan rápido sube el graves en los beats de `phase`: la mayor subida en 10 ms / el pico de los 70 ms siguientes, sobre la
    envolvente de potencia suavizada a 12 ms (mediana de los beats). Un bombo llega a su pico en pocos ms; un bajo de contratiempo
    tiene el ataque blando y sostenido."""
    w = np.hanning(int(0.012 * FINE_SR))
    env = np.sqrt(np.maximum(np.convolve(x * x, w / w.sum(), mode="same"), 0.0))
    k = int(0.010 * FINE_SR)
    t = phase + period * np.arange(0, int((dur - phase) / period) - 1)
    out = []
    for b in t[(t > 0.1) & (t < dur - 0.3)]:
        i = int(b * FINE_SR)
        seg = env[i - int(0.02 * FINE_SR):i + int(0.07 * FINE_SR)]
        if len(seg) > k + 1:
            out.append((seg[k:] - seg[:-k]).max() / (seg.max() + 1e-9))
    return float(np.median(out)) if len(out) >= 8 else 0.0


def _band_signal(audio: np.ndarray, sr: int) -> np.ndarray:
    """El audio crudo bajado a FINE_SR y limitado a FINE_BAND, con filtro de fase cero (no corre el ataque)."""
    from math import gcd

    from scipy.signal import butter, resample_poly, sosfiltfilt

    g = gcd(FINE_SR, sr)
    x = resample_poly(audio.astype(np.float32), FINE_SR // g, sr // g) if sr != FINE_SR else audio.astype(np.float32)
    return sosfiltfilt(butter(2, FINE_BAND, btype="band", fs=FINE_SR, output="sos"), x.astype(np.float64))


def attack_profile(e: np.ndarray, center: float, period: float, dur: float) -> tuple[np.ndarray, float] | None:
    """Perfil de energía promedio de los beats de fase `center` (`e` = señal^2 a FINE_SR): (curva suavizada, segundos por muestra)
    en una ventana de ±FINE_PRE alrededor del beat; None si hay pocos beats."""
    W = int(FINE_PRE * FINE_SR)
    t = center + period * np.arange(0, int((dur - center) / period) - 1)
    idx = np.round(t[(t > FINE_PRE + 0.05) & (t < dur - FINE_PRE - 0.05)] * FINE_SR).astype(int)
    idx = idx[idx + W < len(e)]
    if len(idx) < 8:
        return None
    # solo los primeros PROFILE_BEATS beats con golpe (no el silencio de una intro ni un quiebre): el tempo tiene ~0,01 BPM de error y
    # promediar todo el tema (4-7 minutos) correría el perfil; así la línea queda bien pegada al principio, donde el DJ la mira primero
    en = np.array([e[i:i + W // 2].sum() for i in idx])
    return _profile(e, idx[en >= 0.5 * np.median(en)][:PROFILE_BEATS])


def _profile(e: np.ndarray, idx: np.ndarray) -> tuple[np.ndarray, float] | None:
    """Promedio de la energía `e` en ±FINE_PRE alrededor de las muestras `idx`, suavizado; None si hay pocos golpes."""
    if len(idx) < 8:
        return None
    W = int(FINE_PRE * FINE_SR)
    acc = np.zeros(2 * W)
    for i in idx:
        acc += e[i - W:i + W]
    k = max(3, int(FINE_SMOOTH * FINE_SR))
    return np.sqrt(np.convolve(acc / len(idx), np.ones(k) / k, mode="same")), 1.0 / FINE_SR


def attack_onset(prof: np.ndarray, dt: float) -> float | None:
    """Segundos (respecto del centro de la ventana) donde empieza el ataque: la subida principal cruza base + ONSET_FRAC·(pico - base).
    La base es el 10º percentil del tramo anterior al pico (la parte callada, no el cuerpo del bombo anterior)."""
    j = int(np.argmax(prof))
    W = len(prof) // 2
    if j < 0.02 * FINE_SR:                       # el pico queda pegado al borde izquierdo: no hay subida que medir
        return None
    base = float(np.percentile(prof[:j], 10))
    if prof[j] <= 1.5 * base:                    # sin contraste: no es un golpe
        return None
    thr = base + ONSET_FRAC * (prof[j] - base)
    below = np.nonzero(prof[:j + 1] < thr)[0]    # último punto por debajo del umbral antes del pico
    if len(below) == 0:
        return None
    i = int(below[-1])
    frac = (thr - prof[i]) / max(prof[i + 1] - prof[i], 1e-12)
    return (i + frac - W) * dt


def _block_onsets(e: np.ndarray, phase: float, period: float, dur: float) -> tuple[np.ndarray, np.ndarray]:
    """Para cada bloque de TEMPO_BLOCK beats (solapados a la mitad): (índice de beat medio, tiempo medido del ataque). Salta los bloques
    sin un golpe claro (quiebres, intros)."""
    W = int(FINE_PRE * FINE_SR)
    nb = int((dur - phase) / period) - 1
    ns, ts = [], []
    for b0 in range(0, nb - TEMPO_BLOCK + 1, TEMPO_BLOCK // 2):
        n = np.arange(b0, b0 + TEMPO_BLOCK)
        t = phase + period * n
        ok = (t > FINE_PRE + 0.05) & (t < dur - FINE_PRE - 0.05)
        idx = np.round(t[ok] * FINE_SR).astype(int)
        fits = idx + W < len(e)
        n, t, idx = n[ok][fits], t[ok][fits], idx[fits]
        if len(idx) < TEMPO_BLOCK // 2:
            continue
        en = np.array([e[i:i + W // 2].sum() for i in idx])
        keep = en >= 0.5 * np.median(en)
        if keep.sum() < TEMPO_BLOCK // 4:
            continue
        r = _profile(e, idx[keep])
        off = attack_onset(*r) if r else None
        if off is None or abs(off) > 0.04:
            continue
        ns.append(float(n[keep].mean()))
        ts.append(float(t[keep].mean() + off))
    return np.array(ns), np.array(ts)


def refine_tempo(e: np.ndarray, phase: float, period: float, dur: float) -> tuple[float, float]:
    """Afina el tempo con todo el tema: el inicio del ataque se mide por bloques de beats y se ajusta una recta (Theil-Sen, robusta a
    los bloques que midieron mal) tiempo ~ período·beat + fase. El período se limita a ±TEMPO_CLAMP del grueso y el BPM se redondea a
    0,01 (lo que guarda rekordbox); la fase se vuelve a ajustar para ese período (mediana). Con pocos bloques: (phase, period) sin cambio."""
    from scipy.stats import theilslopes

    P, ph = period, phase
    for _ in range(2):                                  # la segunda pasada mide con el período ya afinado (menos corrimiento dentro del bloque)
        n, t = _block_onsets(e, ph, P, dur)
        if len(n) < 4 or n[-1] - n[0] < 3 * TEMPO_BLOCK:
            return phase, period
        slope = float(theilslopes(t, n)[0])
        P = float(np.clip(slope, period * (1 - TEMPO_CLAMP), period * (1 + TEMPO_CLAMP)))
        P = 60.0 / round(60.0 / P, 2)
        ph = float(np.median(t - P * n))
    return ph, P


def _fine_phase(audio: np.ndarray, sr: int, phase: float, period: float, dur: float) -> tuple[float, float] | None:
    """(fase, período) de la grilla = inicio del ataque del bombo, a ~0,1 ms, partiendo de la fase gruesa `phase` (que debe caer a menos
    de ~FINE_PRE del ataque); None si no hay un ataque claro. El período solo cambia si el tema alcanza para medirlo (`refine_tempo`)."""
    x = _band_signal(audio, sr)
    e = x * x
    for _ in range(2):                           # la segunda pasada centra el ataque en la ventana
        r = attack_profile(e, phase, period, dur)
        if r is None:
            return None
        off = attack_onset(*r)
        if off is None:
            return None
        phase += off
    return refine_tempo(e, phase, period, dur)


def _fit_grid(*args, **kw) -> tuple[np.ndarray, np.ndarray]:
    """`_fit_grid_bpm` sin el BPM afinado."""
    return _fit_grid_bpm(*args, **kw)[:2]


def _fit_grid_bpm(onset: np.ndarray, lo: np.ndarray, bpm: float, dur: float,
                  audio: np.ndarray | None = None, sr: int = 44100) -> tuple[np.ndarray, np.ndarray, float]:
    """Grilla de tempo fijo (como la de rekordbox): fase por la envolvente de ataques,
    y el "1" del compás por el primer golpe con bombo.

    La fase gruesa sale del flujo STFT (cuadros de 23 ms). Con `audio` crudo se afina a ~1 ms hasta el inicio del ataque del bombo
    (ver arriba); sin audio, o si no hay un ataque claro, se usa la fase gruesa corrida OLD_TO_RB.
    El "1" del compás es el primer beat con bombo fuerte; no se verifica la estructura de compases (en techno de
    4 a negras todos los beats se parecen y no hay una señal barata y confiable)."""
    period = 60.0 / bpm
    fps = SR / HOP
    # la fase se busca con los ataques de graves (el bombo): la envolvente general
    # suele preferir el hi-hat del contratiempo y deja la grilla corrida medio beat
    flux = np.maximum(0.0, np.diff(lo, prepend=lo[:1]))
    if flux.max() > 0:
        onset = flux
    n = len(onset)
    best_phi, best = 0.0, -1.0
    for phi in np.arange(0, period, 0.004):
        idx = ((phi + np.arange(0, dur - phi, period)) * fps).astype(int)
        idx = idx[idx < n]
        v = float(onset[idx].mean()) if len(idx) else 0.0
        if v > best:
            best, best_phi = v, float(phi)
    fine = None
    if audio is not None and len(audio):
        x = _low_signal(audio, sr)
        # ¿Trabó en el bajo de contratiempo? Solo se da vuelta si el contratiempo ataca claramente más de golpe (>1,65 veces): en los 49 temas
        # de calibración el peor cociente fue 0,70 (no se dispara con música real); los 4 casos que rekordbox pone a media corchea
        # no se separan con ninguna medida de ataque, tonos o hi-hats, y en 2 de ellos el propio waveform de rekordbox muestra los golpes de graves en NUESTRA fase.
        here = best_phi + OLD_TO_RB                     # donde cae el golpe (la fase STFT llega ~30 ms tarde)
        if _attack_sharpness(x, here, period, dur) * KICK_FLIP < _attack_sharpness(x, here + period / 2, period, dur):
            best_phi += period / 2
        fine = _fine_phase(audio, sr, best_phi + OLD_TO_RB, period, dur)
    if fine is not None:
        best_phi, period = fine
        bpm = round(60.0 / period, 2)
    else:
        best_phi += OLD_TO_RB
    while best_phi < -0.03:                     # un golpe en 0 s puede quedar apenas antes; si no, vuelve al primer período
        best_phi += period
    while best_phi >= period - 0.03:
        best_phi -= period
    beats = best_phi + np.arange(0, max(dur - best_phi, period), period)
    idx = np.clip((np.maximum(beats, 0) * fps).astype(int), 0, len(lo) - 1)
    lo_b = np.array([lo[max(0, i - 2): i + 3].max() for i in idx])
    strong = np.sort(lo_b)[len(lo_b) // 2:]
    thr = 0.5 * float(np.median(strong)) if len(strong) else 0.0
    first = int(np.argmax(lo_b >= thr)) if thr > 0 and (lo_b >= thr).any() else 0
    return beats, beats[first % 4::4], bpm


def _key_version() -> int:
    from .keyfill import current_version

    return current_version()


ANALYSIS_VERSION = 5   # 5: todo tiempo del análisis en la línea de AudioToolbox/WebKit (timeline.py)
# 4: la grilla va en el inicio del ataque del bombo (antes ~15 ms tarde con bombos de clic)
# 3: fase de la grilla afinada con el audio crudo (~1 ms, antes ~11 ms tarde) + wave2 de alta resolución
# 2: BPM con RhythmExtractor2013 / peine de graves (antes: tempo de librosa, fallaba en temas duros)
# Solo lo anterior a esta versión se ofrece como "reanalizar" (BPM poco confiable). Subir ANALYSIS_VERSION NO encola ni ofrece
# nada nuevo: los temas de la 2 se reanalizan cuando el DJ los analiza, o a pedido con `start_gradual` (nunca solo).
OUTDATED_BELOW = 2


def _load(path: str) -> tuple[np.ndarray, np.ndarray | None]:
    """(audio a 22050 Hz para curvas y grilla, audio a 44100 Hz para Essentia o None).

    Los dos arrancan donde arranca el audio que reproduce WebKit (AudioToolbox), no donde el decodificador del backend: se saca del
    principio lo que `timeline.decode_trim_samples` mide por archivo (MP3 sin cuadro Xing/Info: 529 muestras, 12 ms; en Windows el recorte
    puede ser negativo y se agregan ceros, ver `timeline.recortar`). Así toda la
    línea de tiempo derivada (grilla, waveform, wave2, intro/outro) coincide con lo que se ve y se oye en la app."""
    import librosa

    from . import timeline

    try:
        import essentia

        essentia.log.infoActive = False
        essentia.log.warningActive = False
        import essentia.standard as es

        a44 = es.MonoLoader(filename=path, sampleRate=44100)()
        if len(a44):
            a44 = timeline.recortar(a44, timeline.decode_trim_samples(path, 44100, "essentia"))
            return librosa.resample(a44, orig_sr=44100, target_sr=SR, res_type="soxr_hq"), a44
    except ImportError:
        pass
    except Exception:  # noqa: BLE001  (formato que Essentia no lee: probamos con librosa)
        pass
    y, _ = librosa.load(path, sr=SR, mono=True)
    return timeline.recortar(y, timeline.decode_trim_samples(path, SR, "librosa")), None


def analyze_file(path: str) -> dict:
    """Corre en un proceso aparte. Devuelve todo serializable."""
    import librosa

    meta = read_tags(path)
    y, a44 = _load(path)
    if len(y) < SR * 5:
        raise ValueError("archivo demasiado corto")
    dur = len(y) / SR

    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=SR, n_fft=2048)
    lo = np.sqrt((S[freqs < 200] ** 2).sum(axis=0))
    onset = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP, aggregate=np.median)

    bpm = tempo.estimate(y, SR, lo, onset, HOP, a44)
    try:  # si el archivo trae BPM (Beatport, etc.) y coincide, confiamos en él
        tag_bpm = tempo.fold(float(str(meta.get("bpm_tag") or "0").replace(",", ".")))
        if tag_bpm and bpm and abs(tag_bpm - bpm) < 0.25:   # los tags suelen venir redondeados: solo para afinar
            bpm = tag_bpm
    except ValueError:
        pass

    tag_key = keys.to_camelot(meta.get("key_tag"))
    try:
        from .keyfill import detect_key_audio, detect_key_file

        detected_key = (detect_key_audio(a44) if a44 is not None else detect_key_file(path))[0]
    except Exception:  # noqa: BLE001
        detected_key = _detect_key(y)

    # Curvas de volumen y bandas
    mi = np.sqrt((S[(freqs >= 200) & (freqs < 2500)] ** 2).sum(axis=0))
    hi = np.sqrt((S[freqs >= 2500] ** 2).sum(axis=0))
    tot = lo + mi + hi + 1e-9
    bands = np.clip(np.stack([lo, mi, hi], axis=1) / tot[:, None] * 1.6, 0, 1).astype(np.float32)
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=HOP)[0]
    n = min(len(rms), len(bands))
    db_ = 20 * np.log10(rms[:n] + 1e-9)
    height = np.clip((db_ + 36) / 33, 0, 1).astype(np.float32)
    rate = SR / HOP

    beats, downbeats, bpm = _fit_grid_bpm(onset, lo, bpm, dur, a44 if a44 is not None else y, 44100 if a44 is not None else SR)
    curves = Curves(rate, height, bands[:n], beats, downbeats if len(downbeats) >= 8 else None)
    f = features.compute(curves, bpm)
    wave = features.waveform(curves)
    wave["downbeats"] = [round(float(x), 3) for x in downbeats]
    from . import wave2

    wv2 = wave2.from_audio(a44, 44100) if a44 is not None else wave2.from_audio(y, SR)
    del S, y, a44
    return {
        "path": path,
        "meta": meta,
        "duration": dur,
        "bpm": round(bpm, 2),
        "key": tag_key or detected_key,
        "key_source": "tag" if tag_key else ("batea" if detected_key else None),
        "key_detected": detected_key,
        "key_ver": _key_version() if (not tag_key and detected_key) else None,
        "features": f.__dict__ if f else None,
        "waveform": wave,
        "wave2": wv2,
    }


def low_priority() -> None:
    """Corre en cada proceso de análisis: cede la CPU a todo lo demás."""
    plataforma.bajar_prioridad()


# La fila y el elemento en curso se modifican bajo la misma condición.
Item = tuple[str, str, "int | None"]
_queue: dict[tuple[str, str], Item] = {}
_qlock = threading.Condition()
_current: Job | None = None
_now: Item | None = None
_progress_job_id: str | None = None
_completed: list[tuple[str, int]] = []


def queued(job_id: str | None = None, after: int = 0) -> tuple:
    with _qlock:
        items = [] if _current and _current.cancelled else list(_queue.values())
        offset = after if job_id == _progress_job_id else 0
        return _now, items, _progress_job_id, len(_completed), _completed[offset:]


def enqueue(paths: list[str], kind: str = "music", ids: list[int] | None = None, *,
            quality_after: list[tuple[int, str]] | None = None) -> Job:
    global _current, _progress_job_id
    items = [(kind, p, ids[i] if ids is not None else None) for i, p in enumerate(paths)]

    with _qlock:
        # Lo que llega después de cancelar pertenece a otro trabajo.
        while _current is not None and _current.cancelled:
            _qlock.wait()

        running = _now[:2] if _now else None
        for item in items:
            if item[:2] != running:
                _queue.setdefault(item[:2], item)
        for tid, path in quality_after or ():
            key = ("quality", path)
            if key != running:
                # Si ya estaba en espera, pasa detrás del análisis musical de esta tanda.
                _queue[key] = _queue.pop(key, ("quality", path, tid))

        if _current is None:
            # Esta fila maneja su propio trabajo. Un trabajo anterior puede estar cerrando.
            _current = jobs.start("analyze", "Análisis de audio", _drain, reuse_running=False)
            _progress_job_id = _current.id
            _completed.clear()
        return _current


def _release_queue(job: Job) -> None:
    global _current, _now
    if _current is job:
        _current, _now = None, None
        _queue.clear()
        _qlock.notify_all()


def _drain(job: Job) -> dict:
    global _now
    from . import rbsync

    errors: list[str] = []
    music_done = False
    ok = done = 0
    try:
        with jobs.heavy_work(job) as ready:
            if ready:
                with ProcessPoolExecutor(max_workers=1, initializer=low_priority) as pool:
                    while True:
                        with _qlock:
                            if job.cancelled or not _queue:
                                _release_queue(job)
                                break
                            key = next(iter(_queue))
                            kind, path, tid = _now = _queue.pop(key)
                            total = done + 1 + len(_queue)
                        verb = "Escuchando la calidad" if kind == "quality" else "Analizando"
                        job.update(0.02 + 0.96 * done / total, f"{verb} {done + 1}/{total} · {Path(path).name}")
                        try:
                            if kind == "quality":
                                res = pool.submit(quality.check_file, path).result()
                                with db.conn() as c:
                                    if tid is None:
                                        tid = _local_id(c, path)
                                    if tid is None:
                                        raise ValueError("el tema no está en la biblioteca")
                                    quality.save(c, tid, path, res["info"], res["measure"], expected=res["stat"])
                            else:
                                res = pool.submit(analyze_file, path).result()
                                with db.conn() as c:
                                    existing_id = _local_id(c, path)
                                tid = _store(res, existing_id)
                                music_done = True
                            if kind == "quality" and res["info"].get("invalid"):
                                errors.append(f"{Path(path).name}: no se pudo leer el encabezado de audio")
                            else:
                                ok += 1
                            with _qlock:
                                _completed.append((kind, tid))
                        except Exception as e:  # noqa: BLE001
                            errors.append(f"{Path(path).name}: {e}")
                            if kind == "music":
                                with db.conn() as c:
                                    c.execute("UPDATE tracks SET analyzed='error' WHERE path=? AND source='local'", (path,))
                        finally:
                            with _qlock:
                                _now = None
                        done += 1

            if music_done:
                with db.conn() as c:
                    rbsync.recompute_energy(c)
    finally:
        with _qlock:
            _release_queue(job)
    msg = f"{ok} {'tema listo' if ok == 1 else 'temas listos'}" + (f" · {len(errors)} no se pudieron leer" if errors else "")
    if job.cancelled:
        msg = f"Cancelado · {msg}"
    return {"analizados": ok, "errores": len(errors), "detalle_errores": errors[:20],
            "mensaje": msg}


# ---------------------------------------------------------------- re-análisis "de a poco" (solo a pedido)
GRADUAL_REST = 3.0           # segundos de descanso entre un tema y el siguiente
_gradual_paused = threading.Event()


def gradual_pending(c) -> list[tuple[int, str]]:
    """Temas propios analizados con una versión anterior a ANALYSIS_VERSION (sin wave2 ni la fase afinada)."""
    return [(r[0], r[1]) for r in c.execute(
        "SELECT id, path FROM tracks WHERE source='local' AND analyzed='audio' AND hidden=0 AND path IS NOT NULL "
        "AND COALESCE(analysis_ver, 1) < ? ORDER BY id", (ANALYSIS_VERSION,))]


def gradual_status() -> dict:
    with db.conn() as c:
        pending = gradual_pending(c)
    job = jobs.running("reanalyze")
    return {"pending": len(pending), "online": sum(1 for _, p in pending if os.path.exists(p)), "version": ANALYSIS_VERSION,
            "running": job.__dict__ if job else None, "paused": bool(job and _gradual_paused.is_set())}


def start_gradual(limit: int | None = None) -> Job:
    """Re-analiza los temas viejos de a UNO por la misma fila de análisis (1 worker, nice 15), con descanso entre uno y
    otro. Solo arranca si alguien lo pide; si ya hay uno corriendo, devuelve ese."""
    _gradual_paused.clear()
    return jobs.start("reanalyze", "Re-análisis de a poco", lambda job: _gradual(job, limit))


def _gradual(job: Job, limit: int | None) -> dict:
    import time

    with db.conn() as c:
        todo = [(t, p) for t, p in gradual_pending(c) if os.path.exists(p)]
    if limit:
        todo = todo[:limit]
    total, ok = len(todo), 0
    for i, (tid, path) in enumerate(todo):
        while _gradual_paused.is_set() and not job.cancelled:
            job.result = {"done": i, "total": total}
            job.update(message="En pausa")
            time.sleep(0.5)
        while not job.cancelled and _current is not None:          # el DJ está analizando algo: no se mete en el medio
            job.result = {"done": i, "total": total}
            job.update(message="Esperando la fila de análisis")
            time.sleep(1.0)
        if job.cancelled:
            break
        with db.conn() as c:                                        # pudo haberse analizado mientras esperaba
            row = c.execute("SELECT COALESCE(analysis_ver, 1) FROM tracks WHERE id=?", (tid,)).fetchone()
        if not row or row[0] >= ANALYSIS_VERSION:
            continue
        job.result = {"done": i + 1, "total": total, "current": Path(path).name}
        job.update(i / max(total, 1), "Re-analizando")
        q = enqueue([path], ids=[tid])
        while q.status == "running":
            if job.cancelled:
                jobs.cancel(q.id)
            time.sleep(0.5)
        ok += q.status == "done" and not q.result.get("errores")
        for _ in range(int(GRADUAL_REST * 2)):
            if job.cancelled:
                break
            time.sleep(0.5)
    msg = f"{ok} de {total} temas re-analizados." + (" Lo detuviste." if job.cancelled else "")
    return {"reanalizados": ok, "total": total, "mensaje": msg}


def _local_id(c, path: str) -> int | None:
    row = c.execute("SELECT id FROM tracks WHERE path=? AND source='local'", (path,)).fetchone()
    return row[0] if row else None


def _store(res: dict, existing_id: int | None) -> int:
    from . import rbsync

    m = res["meta"]
    title = m.get("title") or Path(res["path"]).stem
    year = None
    if m.get("year"):
        try:
            year = int(str(m["year"])[:4])
        except ValueError:
            pass
    row = dict(
        path=discos.guardar(res["path"]), title=title, artist=m.get("artist"), album=m.get("album"), genre=m.get("genre"),
        label=m.get("label"), remixer=m.get("remixer"), bpm=float(res["bpm"]) if res["bpm"] else None, key=res["key"],
        key_source=res.get("key_source"), key_ver=res.get("key_ver"),
        key_raw=m.get("key_tag") or res.get("key_detected"), duration=float(res["duration"]) if res["duration"] else None, year=year,
        bitrate=m.get("bitrate"), filetype=Path(res["path"]).suffix.lower().lstrip("."),
        artwork=m.get("artwork_file"), analysis_ver=ANALYSIS_VERSION,
    )
    from .discover import file_date as _file_date  # import diferido: evita ciclos
    with db.conn() as c:
        if existing_id:
            mu = c.execute("SELECT meta_user FROM tracks WHERE id=?", (existing_id,)).fetchone()
            if mu and mu[0]:   # datos editados a mano: el análisis no los pisa
                for k in ("title", "artist", "album", "genre", "label", "remixer", "year"):
                    row.pop(k, None)
            else:              # sin etiqueta en el archivo se conserva lo que ya había (p. ej. artista y título sacados del nombre)
                for k in ("title", "artist", "album", "genre", "label", "remixer"):
                    if not m.get(k):
                        row.pop(k, None)
                if year is None:
                    row.pop("year", None)
            c.execute(f"UPDATE tracks SET {', '.join(f'{k}=?' for k in row)} WHERE id=?", [*row.values(), existing_id])
            tid, first = existing_id, False
        else:
            cur = c.execute(
                f"INSERT INTO tracks({', '.join(row)}, source, date_added) VALUES ({', '.join('?' * len(row))}, 'local', ?)",
                [*row.values(), _file_date(res["path"])],
            )
            tid, first = cur.lastrowid, True
        if res["features"]:
            f = features.Features(**res["features"])
            # el título del tag suele omitir "(Acapella)", "(Extended Mix)"… que sí está en el nombre del archivo
            rbsync.store_features(c, tid, f, "audio", first, f"{title} {Path(res['path']).stem}", rbsync._tag_id_map(c))
        else:
            c.execute("UPDATE tracks SET analyzed='audio' WHERE id=?", (tid,))
    waveform_cache(tid).write_text(json.dumps(res["waveform"]), encoding="utf-8")
    if res.get("wave2"):
        dst = wave2_cache(tid)
        tmp = dst.with_suffix(".tmp")
        tmp.write_bytes(res["wave2"])
        plataforma.reemplazar(tmp, dst)                      # un lector nunca ve el archivo a medias
    return tid
