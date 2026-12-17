"""Paso 4 de la etapa 3 de Windows: matar Batea en medio de un análisis no deja procesos sueltos.

Se corre en el job `huerfanos-windows` de `.github/workflows/tests-windows.yml`.
Levanta el backend (`python -m batea.main --server`, sin empaquetar) contra una base y una carpeta de datos temporales
(`BATEA_HOME`, `BATEA_RB_DIR`: nada real), con unos audios generados, pide analizarlos, espera a que haya un proceso de
análisis trabajando, mata al proceso principal (como `taskkill /f`, sin dejarlo cerrar nada) y comprueba que ningún
proceso hijo siga vivo unos segundos después.

    python scripts/windows/huerfanos_windows.py --salida resultados-huerfanos

Dependencias: las del backend (`backend/requirements-windows.in`). Sale con 1 si queda algún proceso.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
SR = 22050
PISTAS = 6
SEGUNDOS = 150


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(base: str, ruta: str, cuerpo: dict | None = None, timeout: float = 10):
    req = urllib.request.Request(base + ruta, data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                 headers={"Content-Type": "application/json"}, method="POST" if cuerpo is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def generar(carpeta: Path) -> list[Path]:
    """Música sintética con pulso y acorde: lo bastante larga para que el análisis tarde unos segundos cada una."""
    rng = np.random.default_rng(1)
    t = np.arange(SR * SEGUNDOS) / SR
    archivos = []
    for i in range(PISTAS):
        bpm = 120 + 3 * i
        x = sum(np.sin(2 * np.pi * f * t) for f in (130.81, 164.81, 196.0, 261.63)) * (0.4 + 0.6 * (np.sin(2 * np.pi * bpm / 60 * t) > 0.5))
        x = (x / 6 + 0.02 * rng.standard_normal(len(t))).astype("float32")
        p = carpeta / f"prueba-{i + 1}.wav"
        sf.write(str(p), x, SR)
        archivos.append(p)
    return archivos


def cargar_base(archivos: list[Path]) -> None:
    """Base nueva (BATEA_HOME ya apunta a una carpeta temporal) con los temas como locales."""
    from batea import config, db, rutas
    if config.APP_DIR != Path(os.environ["BATEA_HOME"]):       # nunca la biblioteca real
        raise RuntimeError(f"BATEA_HOME no se aplicó: los datos irían a {config.APP_DIR}")
    db.init()
    with db.conn() as c:
        for i, p in enumerate(archivos, 1):
            c.execute("INSERT INTO tracks(id, path, title, source) VALUES (?, ?, ?, 'local')", (i, rutas.guardar(str(p)), p.stem))


def esperar(cond, seg: float, que: str, servidor: subprocess.Popen):
    t0 = time.time()
    while time.time() - t0 < seg:
        if servidor.poll() is not None:
            raise RuntimeError(f"el backend terminó con código {servidor.returncode} mientras esperaba: {que}")
        try:
            v = cond()
        except Exception:  # noqa: BLE001
            v = None
        if v:
            return v
        time.sleep(0.5)
    raise RuntimeError(f"no pasó en {seg:.0f} s: {que}")


def descendientes(pid: int) -> list[psutil.Process]:
    try:
        return psutil.Process(pid).children(recursive=True)
    except psutil.NoSuchProcess:
        return []


def sobrevivientes(hijos: list[tuple[int, float]], pid_padre: int) -> list[psutil.Process]:
    """Procesos que siguen vivos: los hijos que se vieron (mismo número y misma hora de inicio, por si el número se reutiliza)
    y cualquier proceso de multiprocessing que haya nacido de ese padre."""
    vivos: dict[int, psutil.Process] = {}
    for pid, inicio in hijos:
        try:
            p = psutil.Process(pid)
            if abs(p.create_time() - inicio) < 1 and p.status() != psutil.STATUS_ZOMBIE:
                vivos[pid] = p
        except psutil.NoSuchProcess:
            pass
    for p in psutil.process_iter(["pid", "cmdline"]):
        if f"parent_pid={pid_padre}" in " ".join(p.info["cmdline"] or []):
            vivos[p.pid] = p
    return list(vivos.values())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", default="resultados-huerfanos")
    args = ap.parse_args()
    salida = Path(args.salida)
    salida.mkdir(parents=True, exist_ok=True)

    tmp = Path(tempfile.mkdtemp(prefix="batea-huerfanos-"))
    puerto = puerto_libre()
    entorno = {"BATEA_HOME": str(tmp / "datos"), "BATEA_RB_DIR": str(tmp / "rekordbox"), "BATEA_EXPORT_DIR": str(tmp / "export"), "BATEA_PORT": str(puerto)}
    os.environ.update(entorno)
    sys.path.insert(0, str(BACKEND))
    (tmp / "rekordbox").mkdir()
    musica = tmp / "musica"
    musica.mkdir()
    archivos = generar(musica)
    cargar_base(archivos)

    log = (salida / "backend.log").open("w", encoding="utf-8")
    servidor = subprocess.Popen([sys.executable, "-m", "batea.main", "--server"], cwd=BACKEND, env={**os.environ, **entorno},
                                stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{puerto}"
    lineas: list[str] = []
    ok = False
    hijos: list[tuple[int, float]] = []
    try:
        esperar(lambda: http(base, "/api/status"), 180, "que el backend conteste", servidor)
        http(base, "/api/analyze/tracks", {"track_ids": list(range(1, PISTAS + 1))})
        esperar(lambda: [p for p in descendientes(servidor.pid) if p.is_running()], 240, "que arranque un proceso de análisis", servidor)
        ahora = esperar(lambda: http(base, "/api/analyze/queue").get("now"), 240, "que haya un tema en análisis", servidor)
        time.sleep(1)
        trabajos = [j for j in http(base, "/api/jobs") if j.get("status") == "running"]
        hijos = [(p.pid, p.create_time()) for p in descendientes(servidor.pid)]
        lineas.append(f"Analizando el tema {ahora}; trabajos corriendo: {[j.get('kind') for j in trabajos]}; procesos hijos antes de matar al padre: {[(p, psutil.Process(p).name()) for p, _ in hijos]}")
        if not trabajos or not hijos:
            raise RuntimeError("el análisis ya había terminado o no había procesos hijos: la prueba no vale (alargar los audios)")
        servidor.kill()
        servidor.wait(timeout=30)
        lineas.append(f"Proceso principal (pid {servidor.pid}) terminado con `kill`.")
        vivos = sobrevivientes(hijos, servidor.pid)
        t0 = time.time()
        while vivos and time.time() - t0 < 20:
            time.sleep(1)
            vivos = sobrevivientes(hijos, servidor.pid)
        espera = time.time() - t0
        if vivos:
            lineas.append(f"**FALLA**: {len(vivos)} proceso(s) siguen vivos {espera:.0f} s después: {[(p.pid, p.name(), p.cmdline()[-3:]) for p in vivos]}")
            for p in vivos:
                try:
                    p.kill()
                except psutil.NoSuchProcess:
                    pass
        else:
            ok = True
            lineas.append(f"Ningún proceso hijo sigue vivo (tardaron {espera:.0f} s en desaparecer).")
    except Exception as e:  # noqa: BLE001
        lineas.append(f"**FALLA**: {type(e).__name__}: {e}")
    finally:
        if servidor.poll() is None:
            servidor.kill()
        log.close()
        for p in descendientes(os.getpid()):
            p.kill()
        shutil.rmtree(tmp, ignore_errors=True)
    informe = "### Procesos de análisis al matar a Batea\n\n" + "\n\n".join(lineas) + "\n"
    (salida / "huerfanos.md").write_text(informe, encoding="utf-8")
    print(informe)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
