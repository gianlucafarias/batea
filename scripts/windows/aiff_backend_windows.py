"""Paso 2 de la etapa 3 de Windows: Edge real carga un AIFF por la ruta real del backend (`/api/tracks/{id}/audio`).

Se corre en el job `audio-windows` de `.github/workflows/tests-windows.yml`, después de `audio_windows.py`.
Arma una carpeta temporal con dos AIFF (16 y 24 bit) y una base de Batea nueva con esas dos pistas (`BATEA_HOME` temporal:
no toca ninguna biblioteca real), levanta uvicorn con `batea.api:app` y comprueba:
  1. por HTTP: 200, `audio/wav`, WAV válido con las mismas muestras que el AIFF, y un `Range` exacto;
  2. en Edge: el `<audio>` carga y suena, salta de posición (`Range`), y `decodeAudioData` entrega las mismas muestras en el mismo lugar.

    python scripts/windows/aiff_backend_windows.py --salida resultados-audio

Dependencias: las del backend (`backend/requirements-windows.in`) y playwright. Sale con 1 si algo falla.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import audio_windows as aw  # noqa: E402  (la señal de prueba, la ráfaga y el JS que mide en Edge)
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

SR = 44100
PISTAS = {1: ("aiff16.aiff", "PCM_16"), 2: ("aiff24.aif", "PCM_24")}
SEEK_JS = """
async ({url}) => {
  const timeout = (ms, v) => new Promise(res => setTimeout(() => res(v), ms));
  const a = new Audio(); a.muted = true; a.preload = 'auto';
  const o = {};
  const once = (ev) => new Promise(res => a.addEventListener(ev, () => res(true), {once: true}));
  const ev = (name, ms) => Promise.race([once(name), timeout(ms, false)]);
  a.src = url;
  o.metadata = await ev('loadedmetadata', 10000);
  if (!o.metadata) { o.error = a.error ? 'MediaError ' + a.error.code + ' ' + a.error.message : 'sin loadedmetadata'; return o; }
  o.duration = a.duration;
  a.currentTime = 2.0;
  o.seeked = await ev('seeked', 10000);
  o.after_seek = a.currentTime;
  try { await a.play(); } catch (e) { o.error = 'play() ' + e.name + ': ' + e.message; return o; }
  const t0 = Date.now();
  while (a.currentTime < 2.15 && Date.now() - t0 < 8000) await timeout(50, 0);
  o.reached = a.currentTime;
  o.plays = a.currentTime >= 2.15;
  return o;
}
"""


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str, rango: str | None = None, timeout: float = 60) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, headers={"Range": rango} if rango else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def preparar(tmp: Path) -> dict[int, dict]:
    """Escribe los AIFF y devuelve {id: {archivo, subtipo, muestras}} con las muestras tal como las lee soundfile."""
    musica = tmp / "musica"
    musica.mkdir()
    x = aw.signal(SR)
    pistas = {}
    for tid, (nombre, subtipo) in PISTAS.items():
        p = musica / nombre
        sf.write(str(p), x, SR, format="AIFF", subtype=subtipo)
        pistas[tid] = {"archivo": p, "subtipo": subtipo, "muestras": sf.read(str(p), dtype="float32", always_2d=True)[0]}
    return pistas


def cargar_base(pistas: dict[int, dict]) -> None:
    """Base nueva (BATEA_HOME ya apunta a una carpeta temporal) con las pistas."""
    from batea import config, db, rutas
    if config.APP_DIR != Path(os.environ["BATEA_HOME"]):       # nunca la biblioteca real
        raise RuntimeError(f"BATEA_HOME no se aplicó: los datos irían a {config.APP_DIR}")
    db.init()
    with db.conn() as c:
        for tid, p in pistas.items():
            c.execute("INSERT INTO tracks(id, path) VALUES (?, ?)", (tid, rutas.guardar(str(p["archivo"]))))


def esperar(base: str, proc: subprocess.Popen, seg: int = 180) -> None:
    t0 = time.time()
    while time.time() - t0 < seg:
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn terminó con código {proc.returncode} antes de contestar")
        try:
            if get(base + "/api/status", timeout=3)[0] == 200:
                return
        except Exception:  # noqa: BLE001
            time.sleep(1)
    raise RuntimeError(f"el backend no contestó en {seg} s")


def probar_http(base: str, pistas: dict[int, dict], out: list[tuple[str, bool, str]]) -> None:
    for tid, p in pistas.items():
        n = p["subtipo"]
        t0 = time.time()
        st, h, body = get(f"{base}/api/tracks/{tid}/audio")
        primera = time.time() - t0
        out.append((f"{n}: GET 200, audio/wav", st == 200 and h.get("content-type", "").startswith("audio/wav"), f"{st} {h.get('content-type')} ({len(body)} bytes, {primera:.2f} s la primera vez)"))
        out.append((f"{n}: cabecera RIFF/WAVE", body[:4] == b"RIFF" and body[8:12] == b"WAVE", repr(body[:12])))
        try:
            with sf.SoundFile(io.BytesIO(body)) as r:
                sub, frames, rate = r.subtype, r.frames, r.samplerate
                y = r.read(dtype="float32", always_2d=True)
            ok = sub == p["subtipo"] and frames == len(p["muestras"]) and rate == SR and np.array_equal(y, p["muestras"])
            out.append((f"{n}: WAV con las mismas muestras", ok, f"{sub}, {frames} cuadros, {rate} Hz"))
        except Exception as e:  # noqa: BLE001
            out.append((f"{n}: WAV con las mismas muestras", False, f"no se pudo leer: {e}"))
        st, h, parte = get(f"{base}/api/tracks/{tid}/audio", "bytes=1000-1999")
        out.append((f"{n}: Range 1000-1999", st == 206 and parte == body[1000:2000] and h.get("content-range") == f"bytes 1000-1999/{len(body)}",
                    f"{st} {h.get('content-range')}"))
        t0 = time.time()
        get(f"{base}/api/tracks/{tid}/audio")
        out.append((f"{n}: segunda vez desde la caché", True, f"{time.time() - t0:.2f} s"))


def probar_edge(base: str, pistas: dict[int, dict], out: list[tuple[str, bool, str]]) -> dict:
    from playwright.sync_api import sync_playwright
    res: dict = {}
    with sync_playwright() as pw:
        br = pw.chromium.launch(channel="msedge", headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        page = br.new_page()
        page.goto(base + "/api/status")      # mismo origen que el audio: sin CORS
        res["edge"] = br.version
        s0 = int(round(aw.BURST_S * SR))
        for tid, p in pistas.items():
            n, url = p["subtipo"], f"{base}/api/tracks/{tid}/audio"
            try:
                r = page.evaluate(aw.JS, {"url": url, "mime": "audio/wav", "sr": SR, "s0": s0, "pre": aw.WIN_PRE, "post": aw.WIN_POST})
                s = page.evaluate(SEEK_JS, {"url": url})
            except Exception as e:  # noqa: BLE001
                out.append((f"Edge {n}: se pudo evaluar", False, str(e)[:300]))
                continue
            a, off, ctx = r.get("audio", {}), r.get("offline", {}), r.get("context", {})
            out.append((f"Edge {n}: `<audio>` carga y suena", bool(a.get("loaded") and a.get("plays")), json.dumps(a)))
            out.append((f"Edge {n}: salta a 2,0 s y sigue sonando (Range)", bool(s.get("seeked") and abs(s.get("after_seek", 0) - 2.0) < 0.1 and s.get("plays")), json.dumps(s)))
            out.append((f"Edge {n}: `decodeAudioData` (Offline)", bool(off.get("ok") and off.get("length") == len(p["muestras"])), f"{off.get('length')} muestras" if off.get("ok") else str(off.get("error"))))
            out.append((f"Edge {n}: `decodeAudioData` (AudioContext)", bool(ctx.get("ok")), "ok" if ctx.get("ok") else str(ctx.get("error"))))
            if off.get("ok"):
                lag = aw.lag_samples(np.frombuffer(base64.b64decode(off["win"]), np.float32), SR)
                # el WAV es exacto: la ráfaga tiene que caer en la muestra del original
                out.append((f"Edge {n}: ráfaga en la misma muestra que el original", lag["corr"] == 0, f"desfase {lag['corr']} muestras, pico {lag['pico']}"))
            res[n] = {"audio": a, "seek": s}
        br.close()
    return res


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", default="resultados-audio")
    ap.add_argument("--sin-edge", action="store_true", help="solo las pruebas por HTTP")
    args = ap.parse_args()
    salida = Path(args.salida)
    salida.mkdir(parents=True, exist_ok=True)

    tmp = Path(tempfile.mkdtemp(prefix="batea-aiff-"))
    env = {**os.environ, "BATEA_HOME": str(tmp / "home"), "BATEA_RB_DIR": str(tmp / "rb"), "BATEA_EXPORT_DIR": str(tmp / "export"),
           "BATEA_AUTODISCOVER": "0", "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT / "backend"), os.environ.get("PYTHONPATH")]))}
    os.environ.update({k: env[k] for k in ("BATEA_HOME", "BATEA_RB_DIR", "BATEA_EXPORT_DIR", "BATEA_AUTODISCOVER")})
    sys.path.insert(0, str(ROOT / "backend"))
    out: list[tuple[str, bool, str]] = []
    meta: dict = {}
    proc = None
    log = salida / "uvicorn.log"
    try:
        pistas = preparar(tmp)
        cargar_base(pistas)
        port = puerto_libre()
        base = f"http://127.0.0.1:{port}"
        with log.open("wb") as lf:
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "batea.api:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                                    env=env, stdout=lf, stderr=subprocess.STDOUT, cwd=str(ROOT / "backend"))
            esperar(base, proc)
            probar_http(base, pistas, out)
            if not args.sin_edge:
                meta = probar_edge(base, pistas, out)
            cache = sorted(p.name for p in (tmp / "home" / "cache" / "audio-win").glob("*"))
            out.append(("caché: un WAV por pista y ningún .part", len(cache) == len(pistas) and all(c.endswith(".wav") for c in cache), ", ".join(cache)))
    except Exception as e:  # noqa: BLE001
        out.append(("la prueba corrió completa", False, f"{type(e).__name__}: {e}"))
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(15)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    L = ["# AIFF por la ruta real del backend (Edge)", ""]
    if meta.get("edge"):
        L += [f"Edge `{meta['edge']}`; backend uvicorn con `BATEA_HOME` temporal y una base nueva con dos pistas AIFF (16 y 24 bit).", ""]
    L += ["| Comprobación | Resultado | Detalle |", "|---|---|---|"]
    for nombre, ok, det in out:
        L.append(f"| {nombre} | {'sí' if ok else '**NO**'} | {det.replace('|', '/')} |")
    (salida / "aiff-backend.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    falla = [n for n, ok, _ in out if not ok]
    if falla:
        print("\nFALLÓ:", *falla, sep="\n  - ")
        if log.exists():
            print("\n--- uvicorn.log (final) ---\n" + log.read_text(encoding="utf-8", errors="replace")[-3000:])
    return 1 if falla else 0


if __name__ == "__main__":
    sys.exit(main())
