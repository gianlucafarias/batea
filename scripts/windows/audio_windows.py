"""Paso 1 de la etapa 3 de Windows: qué formatos suenan en Edge real y cuánto desfasa cada decodificador en los MP3.

Se corre en el job `audio-windows` de `.github/workflows/tests-windows.yml` (windows-latest, con Edge instalado).
No toca la app: solo arma archivos de ejemplo, los carga en Edge con Playwright y compara con FFmpeg y libsndfile.

    python scripts/windows/audio_windows.py --salida resultados

Dependencias (solo en CI, ver el workflow): numpy, soundfile, playwright, imageio-ffmpeg.
Con `--sin-edge` solo arma los archivos y mide con FFmpeg y libsndfile (sirve para ver el script sin un Windows).

Qué mide (plan en docs/windows-etapa3.md, secciones 1.2 y 2.3):
  1. Por formato: `canPlayType`, si el `<audio>` carga y avanza, y si `decodeAudioData` lo decodifica.
  2. Por clase de MP3 que distingue `backend/batea/timeline.py`: en qué muestra queda una ráfaga de ruido que está en la muestra 1,000 s
     del original, según FFmpeg, libsndfile y Edge. Todo en muestras nativas del archivo (positivo = más tarde que el original).
"""
from __future__ import annotations

import argparse
import base64
import http.server
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from batea import timeline  # noqa: E402  (solo biblioteca estándar: se usa para clasificar y comparar con los números de Mac)

DUR_S = 3.0                      # duración de cada archivo
BURST_S = 1.000                  # la ráfaga empieza en este instante del original
BURST_MS = 5.0                   # duración de la ráfaga
AMP = 0.5
WIN_PRE, WIN_POST = 4000, 8000   # ventana (en muestras) alrededor de la ráfaga que se compara

# La misma tabla de MIME que usa el backend (api.py, AUDIO_MIME): así el <audio> recibe lo mismo que en la app.
MIME = {".mp3": "audio/mpeg", ".flac": "audio/flac", ".wav": "audio/wav", ".aif": "audio/aiff", ".aiff": "audio/aiff",
        ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg"}


# ----------------------------------------------------------------------------------------------------- señal

def burst(sr: int) -> np.ndarray:
    """Ráfaga de ruido blanco (misma semilla siempre)."""
    n = int(round(BURST_MS / 1000 * sr))
    return (np.random.default_rng(1234).uniform(-1, 1, n) * AMP).astype(np.float32)


def signal(sr: int) -> np.ndarray:
    """Estéreo (n, 2): silencio con una ráfaga que empieza justo en la muestra `BURST_S * sr`."""
    x = np.zeros((int(DUR_S * sr), 2), np.float32)
    s0 = int(round(BURST_S * sr))
    b = burst(sr)
    x[s0:s0 + len(b), 0] = b
    x[s0:s0 + len(b), 1] = b
    return x


# ----------------------------------------------------------------------------------------------------- ffmpeg

def ffmpeg_exe() -> str:
    env = os.environ.get("FFMPEG")
    if env:
        return env
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def ffmpeg(*args: str) -> None:
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg {' '.join(args)}: {r.stderr.strip()[:400]}")


def ffmpeg_version() -> str:
    try:
        return subprocess.run([ffmpeg_exe(), "-version"], capture_output=True, text=True).stdout.splitlines()[0]
    except Exception as e:  # noqa: BLE001
        return f"no disponible ({e})"


def decode_ffmpeg(path: Path, sr: int) -> np.ndarray:
    """Todo el archivo decodificado por FFmpeg a float32 estéreo, a la tasa del archivo (sin resamplear)."""
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(path), "-f", "f32le", "-acodec", "pcm_f32le",
                        "-ac", "2", "-ar", str(sr), "-"], capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:300])
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2)


def decode_sndfile(path: Path) -> np.ndarray:
    x, _ = sf.read(str(path), dtype="float32", always_2d=True)
    return x


# ----------------------------------------------------------------------------------------------------- generar archivos

def make_pcm_formats(d: Path) -> dict[str, dict]:
    """WAV 16/24/float, AIFF 16/24, FLAC y OGG con libsndfile; AAC en .m4a con FFmpeg. Devuelve {nombre: info}."""
    sr = 44100
    x = signal(sr)
    out: dict[str, dict] = {}

    def add(name, fname, **kw):
        out[name] = {"archivo": fname, "sr": sr, "grupo": "formato", **kw}

    sf.write(str(d / "wav16.wav"), x, sr, format="WAV", subtype="PCM_16");        add("WAV 16 bit", "wav16.wav")
    sf.write(str(d / "wav24.wav"), x, sr, format="WAV", subtype="PCM_24");        add("WAV 24 bit", "wav24.wav")
    sf.write(str(d / "wavfloat.wav"), x, sr, format="WAV", subtype="FLOAT");      add("WAV float 32", "wavfloat.wav")
    sf.write(str(d / "aiff16.aiff"), x, sr, format="AIFF", subtype="PCM_16");     add("AIFF 16 bit", "aiff16.aiff")
    sf.write(str(d / "aiff24.aif"), x, sr, format="AIFF", subtype="PCM_24");      add("AIFF 24 bit", "aiff24.aif")
    sf.write(str(d / "flac16.flac"), x, sr, format="FLAC", subtype="PCM_16");     add("FLAC 16 bit", "flac16.flac")
    sf.write(str(d / "vorbis.ogg"), x, sr, format="OGG", subtype="VORBIS");       add("OGG Vorbis", "vorbis.ogg")
    try:
        src = d / "_fuente_aac.wav"
        sf.write(str(src), x, sr, format="WAV", subtype="PCM_16")
        ffmpeg("-i", str(src), "-c:a", "aac", "-b:a", "192k", str(d / "aac.m4a"))
        src.unlink()
        add("AAC (.m4a)", "aac.m4a")
    except Exception as e:  # noqa: BLE001
        out["AAC (.m4a)"] = {"archivo": "aac.m4a", "sr": sr, "grupo": "formato", "error_generar": str(e)}
    return out


def locate(data: bytes) -> tuple[int, int, int] | None:
    """(posición del primer cuadro, posición del tag Xing/Info, posición del campo de encoder) igual que `timeline._mp3_header`."""
    pos = 0
    if data[:3] == b"ID3":
        pos = 10 + ((data[6] & 127) << 21 | (data[7] & 127) << 14 | (data[8] & 127) << 7 | (data[9] & 127))
    i = pos
    while i + 4 < len(data) and i < pos + 4096 and not (data[i] == 0xFF and data[i + 1] & 0xE0 == 0xE0):
        i += 1
    ver, rate_idx = (data[i + 1] >> 3) & 3, (data[i + 2] >> 2) & 3
    mono = (data[i + 3] >> 6) == 3
    side = (17 if mono else 32) if ver == 3 else (9 if mono else 17)
    at = i + 4 + side
    if data[at:at + 4] not in (b"Xing", b"Info"):
        return None
    flags = struct.unpack(">I", data[at + 4:at + 8])[0]
    p = at + 8 + 4 * bool(flags & 1) + 4 * bool(flags & 2) + 100 * bool(flags & 4) + 4 * bool(flags & 8)
    return i, at, p


def classify(path: Path) -> dict:
    """Clase del MP3 según timeline.py: (tasa, muestras por cuadro, tipo, encoder, retardo) y el retardo de decodificador de Mac."""
    h = timeline._mp3_header(timeline._head(path))
    if not h:
        return {"clase_detectada": "no se entiende"}
    sr, frame, kind, enc, delay = h
    return {"tipo": kind or "sin cuadro", "encoder": enc.strip("\0") or "(vacío)", "retardo_tag": delay,
            "lag_essentia_mac": timeline._decoder_lag(h), "lag_libsndfile_mac": timeline._AT if kind == "" else 0}


def patch_encoder(src: Path, dst: Path, tag: bytes) -> None:
    """Copia `src` cambiando el campo de encoder del cuadro Xing/Info (4 bytes, o los 9 en cero si `tag` está vacío)."""
    data = bytearray(src.read_bytes())
    loc = locate(bytes(data))
    if not loc:
        raise RuntimeError(f"{src.name} no tiene cuadro Xing/Info para parchear")
    p = loc[2]
    if tag:
        data[p:p + 4] = tag
    else:
        data[p:p + 9] = bytes(9)
    dst.write_bytes(bytes(data))


def make_vbri(src: Path, dst: Path) -> None:
    """Antepone un cuadro VBRI sintético (tag 'VBRI' en el byte 36 del cuadro, como pide timeline.py) a un MP3 sin cuadro Xing/Info."""
    data = src.read_bytes()
    loc = locate(data)
    if loc:
        raise RuntimeError("la fuente ya tiene cuadro Xing/Info")
    pos = 0
    if data[:3] == b"ID3":
        pos = 10 + ((data[6] & 127) << 21 | (data[7] & 127) << 14 | (data[8] & 127) << 7 | (data[9] & 127))
    i = pos
    while not (data[i] == 0xFF and data[i + 1] & 0xE0 == 0xE0):
        i += 1
    br_tab = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
    sr = (44100, 48000, 32000)[(data[i + 2] >> 2) & 3]
    length = 144 * br_tab[data[i + 2] >> 4] * 1000 // sr + ((data[i + 2] >> 1) & 1)
    n_frames = (len(data) - i) // length
    frame = bytearray(length)
    frame[:4] = data[i:i + 4]
    frame[4 + 32:4 + 32 + 4] = b"VBRI"
    frame[40:62] = struct.pack(">HHHIIHHHH", 1, 0, 0, len(data) - i, n_frames, 0, 1, 2, 1)   # versión, retardo, calidad, bytes, cuadros, TOC vacío
    dst.write_bytes(data[:i] + bytes(frame) + data[i:])


def make_mp3_classes(d: Path, sr: int) -> dict[str, dict]:
    """Un MP3 por clase de `timeline._decoder_lag`. Si una no se puede armar, queda con `error_generar`."""
    x = signal(sr)
    out: dict[str, dict] = {}
    src = d / f"_fuente_{sr}.wav"
    sf.write(str(src), x, sr, format="WAV", subtype="PCM_16")
    tag = f"{sr // 1000}k"

    def put(nombre: str, descripcion: str, fn):
        fname = f"mp3_{nombre}_{tag}.mp3"
        info = {"archivo": fname, "sr": sr, "grupo": "mp3", "clase": nombre, "descripcion": descripcion}
        try:
            fn(d / fname)
            info.update(classify(d / fname))
        except Exception as e:  # noqa: BLE001
            info["error_generar"] = str(e)
        out[f"MP3 {nombre} {sr / 1000:g} kHz"] = info
        return info

    cbr = ["-c:a", "libmp3lame", "-b:a", "192k"]
    put("sin_cuadro", "FFmpeg/LAME, CBR 192, sin cuadro Xing/Info (write_xing 0)", lambda p: ffmpeg("-i", str(src), *cbr, "-write_xing", "0", str(p)))
    put("cbr_info_ffmpeg", "FFmpeg/LAME, CBR 192, con cuadro Info (el tag que escribe FFmpeg)", lambda p: ffmpeg("-i", str(src), *cbr, str(p)))
    put("vbr_xing_ffmpeg", "FFmpeg/LAME, VBR q2, con cuadro Xing", lambda p: ffmpeg("-i", str(src), "-c:a", "libmp3lame", "-q:a", "2", str(p)))
    base = d / f"mp3_cbr_info_ffmpeg_{tag}.mp3"
    put("info_sin_encoder", "Info con el campo de encoder en cero (base: cbr_info_ffmpeg)", lambda p: patch_encoder(base, p, b""))
    put("Lavc", "Info con encoder «Lavc» (base: cbr_info_ffmpeg)", lambda p: patch_encoder(base, p, b"Lavc"))
    put("Lavf", "Info con encoder «Lavf» (base: cbr_info_ffmpeg)", lambda p: patch_encoder(base, p, b"Lavf"))

    # LAME de verdad: el que trae libsndfile (escribe su propio cuadro Info con tag LAME). Si no lo hace, se parchea el de FFmpeg.
    def lame(p: Path) -> None:
        try:
            sf.write(str(p), x, sr, format="MP3", subtype="MPEG_LAYER_III")
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"libsndfile no escribe MP3: {e}")
        if not locate(p.read_bytes()):
            raise RuntimeError("libsndfile no escribió cuadro Info")
    lame_file = d / f"mp3_LAME_libsndfile_{tag}.mp3"
    if "error_generar" in put("LAME_libsndfile", "libsndfile/LAME, su propio cuadro Info con tag LAME", lame):
        put("LAME_parcheado", "Info con encoder «LAME» (parche sobre cbr_info_ffmpeg; el retardo del tag es el de FFmpeg)",
            lambda p: patch_encoder(base, p, b"LAME"))
        lame_file = d / f"mp3_LAME_parcheado_{tag}.mp3"
    put("Lame_minuscula", "Info con encoder «Lame» en minúscula (parche sobre el LAME de arriba)", lambda p: patch_encoder(lame_file, p, b"Lame"))
    sin = d / f"mp3_sin_cuadro_{tag}.mp3"
    put("VBRI_sintetico", "cuadro VBRI armado a mano antes del primer cuadro (base: sin_cuadro)", lambda p: make_vbri(sin, p))
    src.unlink()
    return out


# ----------------------------------------------------------------------------------------------------- medir

def window(x: np.ndarray, s0: int) -> np.ndarray:
    """Canal 0 entre s0 - WIN_PRE y s0 + WIN_POST (con ceros si el archivo termina antes)."""
    a, b = s0 - WIN_PRE, s0 + WIN_POST
    w = np.zeros(b - a, np.float32)
    seg = np.asarray(x[max(a, 0):b], np.float32)
    if seg.ndim == 2:
        seg = seg[:, 0]
    w[:len(seg)] = seg
    return w


def lag_samples(w: np.ndarray, sr: int) -> dict:
    """Dónde cayó la ráfaga respecto de su lugar original, en muestras nativas (positivo = más tarde).
    `corr`: máximo de la correlación con la ráfaga original (preciso a la muestra). `umbral`: primer cruce del 50 % del pico."""
    ref = burst(sr)
    c = np.correlate(w.astype(np.float64), ref.astype(np.float64), "valid")
    corr = int(np.argmax(c)) - WIN_PRE
    peak = float(np.max(np.abs(w)))
    umbral = int(np.argmax(np.abs(w) >= 0.5 * peak)) - WIN_PRE if peak > 1e-4 else None
    return {"corr": corr, "umbral": umbral, "pico": round(peak, 4)}


def ms(n: int | float | None, sr: int) -> str:
    return "—" if n is None else f"{n:+d} ({n / sr * 1000:+.2f} ms)"


# ----------------------------------------------------------------------------------------------------- Edge

JS = """
async ({url, mime, sr, s0, pre, post}) => {
  const r = {canPlayType: document.createElement('audio').canPlayType(mime)};
  const timeout = (ms, v) => new Promise(res => setTimeout(() => res(v), ms));
  // 1) <audio>: carga y avanza?
  r.audio = await Promise.race([new Promise(res => {
    const a = new Audio(); a.muted = true; a.preload = 'auto';
    const o = {loaded: false, plays: false};
    a.addEventListener('loadedmetadata', () => { o.loaded = true; o.duration = a.duration; });
    a.addEventListener('error', () => { o.error = 'MediaError ' + (a.error && a.error.code) + ' ' + ((a.error && a.error.message) || ''); res(o); });
    a.addEventListener('timeupdate', () => { if (a.currentTime > 0.3) { o.plays = true; o.currentTime = a.currentTime; res(o); } });
    a.src = url;
    a.play().catch(e => { o.error = 'play() ' + e.name + ': ' + e.message; res(o); });
  }), timeout(10000, {loaded: false, plays: false, error: 'sin respuesta en 10 s'})]);
  // 2) decodeAudioData en un OfflineAudioContext a la tasa del archivo (no necesita placa de sonido)
  let buf;
  try { buf = await (await fetch(url)).arrayBuffer(); } catch (e) { r.fetch_error = String(e); return r; }
  const win = (ab) => { const c = ab.getChannelData(0); const w = new Float32Array(pre + post); const a = s0 - pre;
    for (let i = 0; i < w.length; i++) { const k = a + i; w[i] = (k >= 0 && k < c.length) ? c[k] : 0; }
    const u8 = new Uint8Array(w.buffer); let s = ''; for (let i = 0; i < u8.length; i += 8192) s += String.fromCharCode.apply(null, u8.subarray(i, i + 8192)); return btoa(s); };
  try {
    const ctx = new OfflineAudioContext(2, 1, sr);
    const ab = await Promise.race([ctx.decodeAudioData(buf.slice(0)), timeout(20000, Promise.reject(new Error('sin respuesta en 20 s')))]);
    r.offline = {ok: true, channels: ab.numberOfChannels, sampleRate: ab.sampleRate, length: ab.length, win: win(ab)};
  } catch (e) { r.offline = {ok: false, error: e.name + ': ' + e.message}; }
  // 3) decodeAudioData en un AudioContext de verdad (puede no existir sin dispositivo de audio)
  try {
    const ctx = new AudioContext({sampleRate: sr});
    const ab = await Promise.race([ctx.decodeAudioData(buf.slice(0)), timeout(20000, Promise.reject(new Error('sin respuesta en 20 s')))]);
    r.context = {ok: true, sampleRate: ab.sampleRate, length: ab.length, state: ctx.state, same_win: win(ab) === (r.offline && r.offline.win)};
    ctx.close();
  } catch (e) { r.context = {ok: false, error: e.name + ': ' + e.message}; }
  return r;
}
"""


class Handler(http.server.BaseHTTPRequestHandler):
    """Sirve la carpeta de muestras como lo hace Batea (MIME por extensión, Accept-Ranges), para que el <audio> pueda saltar."""
    root: Path

    def log_message(self, *a):  # silencio
        pass

    def do_GET(self):  # noqa: N802
        if self.path in ("/", "/index.html"):
            body = b"<!doctype html><title>audio-windows</title>"
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return
        p = self.root / self.path.lstrip("/").split("?")[0]
        if not p.is_file():
            self.send_error(404); return
        data = p.read_bytes()
        start, end, code = 0, len(data) - 1, 200
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else max(len(data) - int(b), 0)
            end = min(int(b), len(data) - 1) if a and b else len(data) - 1
            code = 206
        chunk = data[start:end + 1]
        self.send_response(code)
        self.send_header("Content-Type", MIME.get(p.suffix.lower(), "application/octet-stream"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(chunk)))
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass


def probe_edge(files: dict[str, dict], d: Path) -> dict:
    """Carga cada archivo en Edge real. Devuelve {nombre: resultado}, más `_edge` con la versión."""
    from playwright.sync_api import sync_playwright

    Handler.root = d
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    res: dict = {}
    with sync_playwright() as pw:
        br = pw.chromium.launch(channel="msedge", headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        page = br.new_page()
        page.goto(base + "/")
        res["_edge"] = {"version": br.version, "userAgent": page.evaluate("navigator.userAgent")}
        for name, info in files.items():
            if "error_generar" in info:
                continue
            f = info["archivo"]
            s0 = int(round(BURST_S * info["sr"]))
            try:
                r = page.evaluate(JS, {"url": f"{base}/{f}", "mime": MIME.get(Path(f).suffix.lower(), ""), "sr": info["sr"],
                                       "s0": s0, "pre": WIN_PRE, "post": WIN_POST})
            except Exception as e:  # noqa: BLE001
                r = {"error_playwright": str(e)[:300]}
            res[name] = r
        br.close()
    srv.shutdown()
    return res


# ----------------------------------------------------------------------------------------------------- informe

def si_no(v) -> str:
    return "sí" if v else "no"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")   # la consola de Windows usa cp1252 y no tiene el signo «−» de las tablas
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", default="resultados-audio", help="carpeta de salida (tablas, JSON y archivos de muestra)")
    ap.add_argument("--sin-edge", action="store_true", help="no abrir Edge (solo FFmpeg y libsndfile)")
    args = ap.parse_args()
    out = Path(args.salida)
    d = out / "muestras"
    shutil.rmtree(out, ignore_errors=True)
    d.mkdir(parents=True)

    files: dict[str, dict] = {}
    files.update(make_pcm_formats(d))
    for sr in (44100, 48000):
        files.update(make_mp3_classes(d, sr))
    for n, i in files.items():
        print(f"[generar] {n}: {i.get('archivo')} {'ERROR ' + i['error_generar'] if 'error_generar' in i else ''}", flush=True)

    edge = {} if args.sin_edge else probe_edge(files, d)
    meta = {"os": platform.platform(), "python": sys.version.split()[0], "ffmpeg": ffmpeg_version(), "libsndfile": sf.__libsndfile_version__,
            "edge": edge.pop("_edge", None), "muestras_por_archivo": int(DUR_S * 44100), "rafaga_en_s": BURST_S, "rafaga_ms": BURST_MS}

    rows_fmt, rows_off = [], []
    for name, info in files.items():
        if "error_generar" in info:
            continue
        sr, path, s0 = info["sr"], d / info["archivo"], int(round(BURST_S * info["sr"]))
        e = edge.get(name, {})
        lag: dict[str, dict | None] = {}
        for k, fn in (("ffmpeg", lambda: decode_ffmpeg(path, sr)), ("libsndfile", lambda: decode_sndfile(path))):
            try:
                lag[k] = lag_samples(window(fn(), s0), sr)
            except Exception as ex:  # noqa: BLE001
                lag[k] = {"error": str(ex)[:200]}
        if e.get("offline", {}).get("ok"):
            lag["edge"] = lag_samples(np.frombuffer(base64.b64decode(e["offline"]["win"]), np.float32), sr)
        info["edge"], info["lag"] = e, lag
        if e.get("offline"):
            e["offline"].pop("win", None)
    for name, info in files.items():
        if "error_generar" in info:
            continue
        sr = info["sr"]
        e = info.get("edge", {})
        a, off, ctx = e.get("audio", {}), e.get("offline", {}), e.get("context", {})
        dur = off.get("length")
        rows_fmt.append((name, e.get("canPlayType", "?") or "''", si_no(a.get("loaded")) if a else "?", si_no(a.get("plays")) if a else "?",
                         si_no(ctx.get("ok")) if ctx else "?", si_no(off.get("ok")) if off else "?",
                         "—" if dur is None else f"{dur} ({(dur - int(DUR_S * sr)) / sr * 1000:+.1f} ms)",
                         (a.get("error") or off.get("error") or ctx.get("error") or "")[:90]))
        lg = info["lag"]
        g = lambda k: lg.get(k) if lg.get(k) and "corr" in lg[k] else None  # noqa: E731
        f_, s_, e_ = g("ffmpeg"), g("libsndfile"), g("edge")
        rows_off.append((name, info, f_, s_, e_))

    L: list[str] = ["# audio-windows: formatos en Edge y desfases de decodificación", ""]
    L.append(f"- Windows: `{meta['os']}`, Python {meta['python']}")
    L.append(f"- Edge: `{(meta['edge'] or {}).get('version', 'no se abrió')}` — `{(meta['edge'] or {}).get('userAgent', '')}`")
    L.append(f"- FFmpeg: `{meta['ffmpeg']}`; libsndfile `{meta['libsndfile']}`")
    L.append("")
    L.append("## 1. Formatos: ¿suenan en `<audio>` y se decodifican en Edge?")
    L.append("")
    L.append("`<audio>` carga = llegó `loadedmetadata`; suena = `currentTime` pasó de 0,3 s (silenciado, sin dispositivo de audio). "
             "Decodifica = `decodeAudioData` sobre `AudioContext` y sobre `OfflineAudioContext`. Duración = muestras decodificadas (diferencia con las 132300 originales).")
    L.append("")
    L.append("| Formato | canPlayType | `<audio>` carga | `<audio>` suena | decode `AudioContext` | decode `Offline` | muestras decodificadas | error |")
    L.append("|---|---|---|---|---|---|---|---|")
    for r in rows_fmt:
        L.append("| " + " | ".join(str(c) for c in r) + " |")
    L.append("")
    for n, i in files.items():
        if "error_generar" in i:
            L.append(f"- **No se pudo generar** {n}: {i['error_generar']}")
    L.append("")
    L.append("## 2. Desfases de los MP3 (muestras nativas; positivo = la ráfaga cae más tarde que en el original)")
    L.append("")
    L.append("La ráfaga de ruido (5 ms) está en la muestra 1,000 s del original. Valor = correlación con la ráfaga original (precisa a la muestra). "
             "`lag Mac` = lo que `timeline._decoder_lag` dice que FFmpeg/Essentia llega más tarde que AudioToolbox (medido en Mac). "
             "Si Edge decodifica igual que FFmpeg, `Edge − FFmpeg` es 0 en todas las filas. "
             "`recorte libsndfile→Edge` = muestras que hay que sacar del principio de lo que decodifica libsndfile (el backend en Windows) para llevarlo a la línea de Edge; negativo = agregar ceros.")
    L.append("")
    L.append("| Clase | tipo / encoder / retardo del tag | FFmpeg | libsndfile | Edge | Edge − FFmpeg | Edge − libsndfile | recorte libsndfile→Edge | lag Mac |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    summary = []
    for name, info, f_, s_, e_ in rows_off:
        if info["grupo"] != "mp3":
            continue
        sr = info["sr"]
        c = lambda a: None if a is None else a["corr"]  # noqa: E731
        df = None if e_ is None or f_ is None else c(e_) - c(f_)
        ds = None if e_ is None or s_ is None else c(e_) - c(s_)
        L.append(f"| {name} | {info.get('tipo', '?')} / {info.get('encoder', '?')} / {info.get('retardo_tag', '?')} | {ms(c(f_), sr)} | {ms(c(s_), sr)} | "
                 f"{ms(c(e_), sr)} | {ms(df, sr)} | {ms(ds, sr)} | {ms(None if ds is None else -ds, sr)} | {info.get('lag_essentia_mac', '?')} |")
        summary.append({"clase": name, "sr": sr, "tipo": info.get("tipo"), "encoder": info.get("encoder"), "retardo_tag": info.get("retardo_tag"),
                        "ffmpeg": c(f_), "libsndfile": c(s_), "edge": c(e_), "edge_menos_ffmpeg": df, "edge_menos_libsndfile": ds, "recorte_libsndfile_a_edge": None if ds is None else -ds,
                        "lag_essentia_mac": info.get("lag_essentia_mac"), "lag_libsndfile_mac": info.get("lag_libsndfile_mac")})
    L.append("")
    L.append("Mismos números con el primer cruce del 50 % del pico (menos preciso, por el ruido de la ráfaga):")
    L.append("")
    L.append("| Clase | FFmpeg | libsndfile | Edge |")
    L.append("|---|---|---|---|")
    for name, info, f_, s_, e_ in rows_off:
        if info["grupo"] == "mp3":
            u = lambda a: None if a is None else a["umbral"]  # noqa: E731
            L.append(f"| {name} | {ms(u(f_), info['sr'])} | {ms(u(s_), info['sr'])} | {ms(u(e_), info['sr'])} |")
    L.append("")
    L.append("## 3. Desfases de los demás formatos (44,1 kHz)")
    L.append("")
    L.append("| Formato | FFmpeg | libsndfile | Edge |")
    L.append("|---|---|---|---|")
    for name, info, f_, s_, e_ in rows_off:
        if info["grupo"] == "formato":
            c = lambda a: None if a is None else a["corr"]  # noqa: E731
            L.append(f"| {name} | {ms(c(f_), info['sr'])} | {ms(c(s_), info['sr'])} | {ms(c(e_), info['sr'])} |")
    L.append("")
    L.append("ALAC y M4A sin pérdida no se prueban: en Windows quedan sin soporte por decisión del usuario.")
    L.append("")

    (out / "resumen.md").write_text("\n".join(L), encoding="utf-8")
    (out / "resultados.json").write_text(json.dumps({"meta": meta, "mp3": summary, "archivos": files}, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    print("\n".join(L))
    # Falla solo si no se midió nada (infraestructura); un formato que no suena es un resultado, no un error.
    return 0 if summary or any(i["grupo"] == "formato" for _, i, *_ in rows_off) else 1


if __name__ == "__main__":
    sys.exit(main())
