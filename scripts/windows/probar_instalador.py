"""Paso 5 de la etapa 3 de Windows: prueba el instalador de Batea como lo haría una persona, pero sin ventanas.

Lo usa `.github/workflows/build-windows.yml`, un subcomando por paso. Solo para Windows. Corre con el Python del build
(trae psutil) y no toca nada fuera de la carpeta de instalación, el registro de `batea://` y las carpetas temporales que se le pasan.

    python probar_instalador.py abierta     --instalador X.exe             # con Batea abierta, el instalador no instala
    python probar_instalador.py instalar    --instalador X.exe             # instala en silencio (por usuario, sin administrador)
    python probar_instalador.py servidor    --datos T\\datos --puerto 8799  # el exe instalado sirve la API y la interfaz
    python probar_instalador.py registro                                   # la clave batea:// apunta al exe instalado
    python probar_instalador.py desinstalar --datos T\\datos                # quita el programa y la clave, deja los datos

Sale con 1 y dice qué falló.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import winreg
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from batea import arranque_win  # noqa: E402  (el mismo nombre de mutex que usa la app)

DESTINO = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Batea"
CLAVE_LINKS = r"Software\Classes\batea"
LOGS = Path(os.environ["LOCALAPPDATA"]) / "Batea" / "Logs"
DATOS_USUARIO = Path(os.environ["APPDATA"]) / "Batea"
BANDERAS = ["/VERYSILENT", "/CURRENTUSER", "/SUPPRESSMSGBOXES", "/NORESTART"]


def fallar(msg: str) -> None:
    print(f"✗ {msg}")
    sys.exit(1)


def ok(msg: str) -> None:
    print(f"  ok  {msg}")


def clave_links() -> str | None:
    """El comando registrado para batea:// (o None si la clave no existe)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLAVE_LINKS + r"\shell\open\command") as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def hay_clave() -> bool:
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLAVE_LINKS))
        return True
    except OSError:
        return False


def mostrar_log(ruta: Path) -> None:
    if ruta.is_file():
        print(f"--- {ruta.name} ---")
        print(ruta.read_text(encoding="utf-8", errors="replace")[-6000:])


# ------------------------------------------------------------------ abierta
def cmd_abierta(a) -> None:
    """Mientras Batea está abierta (mutex de arranque_win), el instalador no puede seguir y no instala nada."""
    if DESTINO.exists():
        fallar(f"{DESTINO} ya existe antes de empezar")
    if arranque_win.ya_abierta():
        fallar("el mutex de Batea ya existía")          # lo crea esta misma llamada; el proceso lo conserva hasta el final
    p = subprocess.Popen([a.instalador, *BANDERAS])
    try:
        codigo = p.wait(timeout=180)
    except subprocess.TimeoutExpired:
        p.kill()
        fallar("con Batea abierta el instalador se quedó esperando en vez de cancelarse")
    if codigo == 0:
        fallar("con Batea abierta el instalador terminó bien: tendría que haber pedido cerrarla")
    if DESTINO.exists():
        fallar("con Batea abierta el instalador copió archivos")
    ok(f"con Batea abierta el instalador se detiene (código {codigo}) y no instala nada")


# ------------------------------------------------------------------ instalar
def cmd_instalar(a) -> None:
    log = Path(os.environ.get("RUNNER_TEMP", os.environ["TEMP"])) / "instalador.log"
    codigo = subprocess.call([a.instalador, *BANDERAS, f"/LOG={log}"])
    if codigo != 0:
        mostrar_log(log)
        fallar(f"el instalador salió con código {codigo}")
    for ruta in (DESTINO / "Batea.exe", DESTINO / "_internal", DESTINO / "unins000.exe"):
        if not ruta.exists():
            mostrar_log(log)
            fallar(f"falta {ruta}")
    ok(f"instalado en {DESTINO}")
    comando = clave_links()
    if comando is None:
        fallar("falta la clave batea:// después de instalar")
    ok("clave batea:// creada")
    menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Batea.lnk"
    if not menu.is_file():
        fallar(f"falta el acceso directo del menú Inicio ({menu})")
    ok("acceso directo en el menú Inicio")
    escritorio = Path(os.environ["USERPROFILE"]) / "Desktop" / "Batea.lnk"
    if escritorio.exists():
        fallar("el acceso directo del escritorio no tendría que crearse sin pedirlo")
    ok("sin acceso directo en el escritorio (viene desmarcado)")


# ------------------------------------------------------------------ servidor
def esperar_http(url: str, segundos: float, proceso: subprocess.Popen) -> bytes:
    hasta = time.time() + segundos
    ultimo = None
    while time.time() < hasta:
        if proceso.poll() is not None:
            fallar(f"Batea.exe --server terminó con código {proceso.returncode} antes de contestar {url}")
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if r.status == 200:
                    return r.read()
        except (urllib.error.URLError, OSError) as e:
            ultimo = e
        time.sleep(1)
    fallar(f"{url} no contestó en {segundos:.0f} s ({ultimo})")


def procesos_de_batea() -> list[psutil.Process]:
    """Todo proceso que corra un exe de la carpeta instalada."""
    out = []
    for p in psutil.process_iter(["exe"]):
        exe = p.info["exe"]
        if exe and Path(exe).is_relative_to(DESTINO):
            out.append(p)
    return out


def cmd_servidor(a) -> None:
    datos = Path(a.datos)
    (datos / "rb").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "BATEA_HOME": str(datos), "BATEA_RB_DIR": str(datos / "rb"), "BATEA_PORT": str(a.puerto)}
    exe = DESTINO / "Batea.exe"
    # Sin tocar la salida estándar: un exe sin consola (--windowed) abierto con doble clic no tiene ninguna, y entonces escribe a Batea.log.
    # (Con DEVNULL el exe recibe «NUL», que Windows da por una terminal, y no escribe el registro.)
    p = subprocess.Popen([str(exe), "--server"], env=env)
    base = f"http://127.0.0.1:{a.puerto}"
    try:
        estado = json.loads(esperar_http(base + "/api/status", 120, p))
        ok(f"GET /api/status contesta ({len(estado)} campos)")
        html = esperar_http(base + "/", 30, p).decode("utf-8", "replace")
        if "<html" not in html.lower() or "assets/" not in html:
            fallar("GET / no devuelve la interfaz compilada")
        ok("GET / sirve la interfaz")
        # El mismo comando que registra el instalador para batea://, con la app abierta: tiene que llegar a Batea.
        r = subprocess.run([str(exe), "--run-module", "batea.links", "batea://caja/inbox"], env=env, timeout=60)
        if r.returncode != 0:
            fallar(f"`Batea.exe --run-module batea.links batea://caja/inbox` salió con código {r.returncode}")
        ok("un link batea:// llega a la Batea abierta (--run-module batea.links)")
        (datos / "centinela.txt").write_text("datos de prueba: el desinstalador no los toca\n", encoding="utf-8")
        if not (datos / "batea.db").is_file():
            fallar("el servidor no creó batea.db en BATEA_HOME")
    except SystemExit:
        mostrar_log(LOGS / "Batea.log")
        raise
    finally:
        p.kill()                       # a la fuerza, como cerrar de golpe: los hijos tienen que morir con ella (Job Object)
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
    hasta = time.time() + 20
    while procesos_de_batea() and time.time() < hasta:
        time.sleep(0.5)
    sueltos = procesos_de_batea()
    if sueltos:
        fallar("quedaron procesos de Batea vivos: " + ", ".join(f"{q.pid} {q.info['exe']}" for q in sueltos))
    ok("no queda ningún proceso de Batea")
    if not (LOGS / "Batea.log").is_file():
        fallar(f"el exe no escribió {LOGS / 'Batea.log'}")
    ok("el registro está en %LOCALAPPDATA%\\Batea\\Logs\\Batea.log")


# ------------------------------------------------------------------ registro
def cmd_registro(a) -> None:
    comando = clave_links()
    if comando is None:
        fallar(f"no existe HKCU\\{CLAVE_LINKS}")
    esperado = f'"{DESTINO}\\Batea.exe" --run-module batea.links "%1"'
    if comando != esperado:
        fallar(f"el comando de batea:// es {comando!r} y tendría que ser {esperado!r}")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CLAVE_LINKS) as k:
        winreg.QueryValueEx(k, "URL Protocol")
    ok(f"HKCU\\{CLAVE_LINKS} → {comando}")


# ------------------------------------------------------------------ desinstalar
def cmd_desinstalar(a) -> None:
    datos = Path(a.datos)
    DATOS_USUARIO.mkdir(parents=True, exist_ok=True)
    (DATOS_USUARIO / "centinela-ci.txt").write_text("datos del usuario: el desinstalador no los toca\n", encoding="utf-8")
    antes = sorted(str(q.relative_to(datos)) for q in datos.rglob("*"))
    log_batea = LOGS / "Batea.log"
    if not log_batea.is_file():
        fallar("no hay Batea.log antes de desinstalar: la prueba no sirve")
    codigo = subprocess.call([str(DESTINO / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"])
    # El desinstalador se relanza desde una copia temporal: se espera a que el resultado aparezca.
    hasta = time.time() + 180
    while (DESTINO.exists() or hay_clave()) and time.time() < hasta:
        time.sleep(1)
    if codigo != 0:
        fallar(f"el desinstalador salió con código {codigo}")
    if DESTINO.exists():
        fallar(f"la carpeta {DESTINO} sigue existiendo: {sorted(q.name for q in DESTINO.iterdir())}")
    ok("la carpeta del programa ya no existe")
    if hay_clave():
        fallar(f"la clave HKCU\\{CLAVE_LINKS} sigue existiendo")
    ok("la clave batea:// ya no existe")
    menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Batea.lnk"
    if menu.exists():
        fallar("el acceso directo del menú Inicio sigue existiendo")
    ok("sin acceso directo en el menú Inicio")
    despues = sorted(str(q.relative_to(datos)) for q in datos.rglob("*"))
    if despues != antes:
        fallar(f"el desinstalador tocó la carpeta de datos: antes {antes}, después {despues}")
    ok(f"la carpeta de datos de prueba quedó igual ({len(antes)} archivos)")
    if not (DATOS_USUARIO / "centinela-ci.txt").is_file():
        fallar("el desinstalador tocó %APPDATA%\\Batea")
    (DATOS_USUARIO / "centinela-ci.txt").unlink()
    ok("%APPDATA%\\Batea intacta")
    if not log_batea.is_file():
        fallar("el desinstalador borró Batea.log")
    ok("el registro (Batea.log) quedó")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")      # Windows usa cp1252 y no tiene ✗
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for nombre, f, args in (("abierta", cmd_abierta, ["--instalador"]), ("instalar", cmd_instalar, ["--instalador"]),
                            ("servidor", cmd_servidor, ["--datos", "--puerto"]), ("registro", cmd_registro, []),
                            ("desinstalar", cmd_desinstalar, ["--datos"])):
        p = sub.add_parser(nombre)
        for x in args:
            p.add_argument(x, required=True, type=int if x == "--puerto" else str)
        p.set_defaults(f=f)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
