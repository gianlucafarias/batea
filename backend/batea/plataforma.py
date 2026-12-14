"""Todo lo que depende del sistema operativo vive acá: carpetas, abrir cosas, procesos y prioridad.

En macOS todo funciona como siempre (los mismos comandos y rutas). En Windows cada función tiene su rama, elegida con
`ES_WINDOWS`; psutil solo se importa ahí y recién cuando se usa. Lo marcado `A VERIFICAR` no se pudo probar en un Windows real.
No importa nada de Batea para poder usarse desde cualquier módulo.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ES_MAC = sys.platform == "darwin"
ES_WINDOWS = sys.platform == "win32"


def _psutil():
    import psutil   # solo en Windows; no es dependencia de macOS
    return psutil


def _env_dir(nombre: str, *relativo: str) -> Path:
    """Carpeta de una variable de Windows (APPDATA, LOCALAPPDATA, USERPROFILE); si falta, su valor habitual bajo la carpeta personal."""
    valor = os.environ.get(nombre)
    if valor:
        return Path(valor)
    return Path.home().joinpath(*relativo)


def _userprofile() -> Path:
    return _env_dir("USERPROFILE")


def _appdata() -> Path:
    return _env_dir("APPDATA", "AppData", "Roaming")


def _localappdata() -> Path:
    return _env_dir("LOCALAPPDATA", "AppData", "Local")


# ------------------------------------------------------------------ carpetas y rutas
def carpeta_datos_defecto() -> Path:
    """Carpeta de datos de Batea si no hay BATEA_HOME."""
    if ES_WINDOWS:
        return _appdata() / "Batea"
    return Path.home() / "Library" / "Application Support" / "Batea"


def carpeta_logs() -> Path:
    """Carpeta donde Batea escribe Batea.log."""
    if ES_WINDOWS:
        return _localappdata() / "Batea" / "Logs"
    return Path.home() / "Library" / "Logs"


def carpeta_rekordbox_defecto() -> Path:
    """Carpeta de datos de rekordbox si no hay BATEA_RB_DIR."""
    if ES_WINDOWS:
        return _appdata() / "Pioneer" / "rekordbox"
    return Path.home() / "Library" / "Pioneer" / "rekordbox"


def serato_soporte() -> Path:
    """Carpeta de librería de Serato, relativa a la carpeta personal."""
    if ES_WINDOWS:
        # La librería vieja (Music\_Serato_\database V2) ya la busca sources/serato.py bajo la carpeta personal.
        # A VERIFICAR en Windows: dónde guarda Serato 4/5 su master.sqlite (mejor suposición: %APPDATA%\Serato\Library).
        return Path("AppData/Roaming/Serato/Library")
    return Path("Library/Application Support/Serato/Library")


def config_claude_desktop() -> Path:
    """Archivo de configuración de la app de escritorio de Claude."""
    if ES_WINDOWS:
        return _appdata() / "Claude" / "claude_desktop_config.json"
    return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"


def cursor_instalado() -> bool:
    """True si la app de Cursor está instalada."""
    if ES_WINDOWS:
        return (_localappdata() / "Programs" / "cursor").exists()   # A VERIFICAR en Windows
    return Path("/Applications/Cursor.app").exists()


def claude_desktop_instalado() -> bool:
    """True si la app de escritorio de Claude está instalada."""
    if ES_WINDOWS:
        return (_localappdata() / "AnthropicClaude").exists()   # A VERIFICAR en Windows
    return Path("/Applications/Claude.app").exists()


def candidatos_claude() -> list[Path]:
    """Lugares donde puede estar el comando claude, en orden de preferencia."""
    if ES_WINDOWS:
        lugares = [_userprofile() / ".local" / "bin" / "claude.exe",
                   _appdata() / "npm" / "claude.cmd"]
        encontrado = shutil.which("claude")
        if encontrado:
            lugares.append(Path(encontrado))
        return lugares
    return [Path.home() / ".local" / "bin" / "claude", Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")]


def path_para_claude(binario: str) -> str:
    """PATH con el que se ejecuta claude (su carpeta primero)."""
    if ES_WINDOWS:
        return os.pathsep.join([str(Path(binario).parent), os.environ.get("PATH", "")])
    return f"{Path(binario).parent}:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin"


def python_del_venv(backend: Path) -> Path:
    """Python del entorno virtual del backend."""
    if ES_WINDOWS:
        return backend / ".venv" / "Scripts" / "python.exe"
    return backend / ".venv" / "bin" / "python"


def bundle_defecto() -> Path:
    """Dónde se busca Batea.app si no corre empaquetada."""
    return Path.home() / "Applications" / "Batea.app"


def apps_rekordbox() -> list[Path]:
    """Carpetas rekordbox* en /Applications, de la más nueva a la más vieja (solo lista, no abre nada)."""
    if ES_WINDOWS:
        # A VERIFICAR: según pyrekordbox, rekordbox 7 va en Program Files\rekordbox\rekordbox 7.x.x y rekordbox 6 en Program Files\Pioneer\rekordbox 6.x.x
        base = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        return sorted([*(base / "rekordbox").glob("rekordbox *"), *(base / "Pioneer").glob("rekordbox *")], reverse=True)
    return sorted(Path("/Applications").glob("rekordbox*"), reverse=True)


# ------------------------------------------------------------------ abrir cosas
def revelar(ruta, check: bool = False, capturar: bool = False) -> None:
    """Muestra el archivo en Finder (en Windows, en el Explorador de archivos)."""
    if ES_WINDOWS:
        # explorer.exe devuelve código 1 aunque funcione: nunca se usa check.
        destino = Path(str(ruta))
        args = ["explorer", str(destino)] if destino.is_dir() else ["explorer", f"/select,{destino}"]
        subprocess.run(args, check=False, capture_output=True if capturar else False)
        return
    if capturar:
        subprocess.run(["open", "-R", str(ruta)], check=check, capture_output=True)
    else:
        subprocess.run(["open", "-R", str(ruta)], check=check)


def abrir(ruta_o_url) -> None:
    """Abre una carpeta, archivo o dirección web con el programa por defecto."""
    if ES_WINDOWS:
        os.startfile(str(ruta_o_url))
        return
    subprocess.run(["open", str(ruta_o_url)], check=False)


def abrir_app(bundle) -> None:
    """Lanza la app de Batea sin esperar a que termine (en Windows `bundle` es la ruta del .exe empaquetado; todavía no hay)."""
    if ES_WINDOWS:
        sin_ventana = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(bundle)], creationflags=sin_ventana, close_fds=True)
        return
    subprocess.Popen(["/usr/bin/open", str(bundle)])


# ------------------------------------------------------------------ procesos
# Nombres de proceso de cada programa en Windows. A VERIFICAR en un Windows real (patrones fnmatch, sin distinguir mayúsculas).
_PROCESOS_WINDOWS = {
    "rekordbox": ("rekordbox.exe",),
    "serato": ("Serato DJ Pro.exe", "Serato DJ Lite.exe"),
    "traktor": ("Traktor*.exe",),
}


def _pids_por_nombre(programa: str) -> list[int]:
    import fnmatch
    patrones = [p.lower() for p in _PROCESOS_WINDOWS[programa]]
    pids = []
    for proc in _psutil().process_iter(["pid", "name"]):
        nombre = (proc.info.get("name") or "").lower()
        if any(fnmatch.fnmatch(nombre, p) for p in patrones):
            pids.append(proc.info["pid"])
    return sorted(pids)


def procesos(*args: str, programa: str | None = None, ejecutable: str = "/usr/bin/pgrep", **kwargs) -> subprocess.CompletedProcess:
    """pgrep con los argumentos de quien llama (`-x nombre`, `-if patrón`, `-f patrón`).

    `programa` ("rekordbox", "serato" o "traktor") dice qué se busca: en macOS se ignora y se usa pgrep tal cual;
    en Windows se buscan sus procesos por nombre y el resultado tiene la misma forma
    (returncode 0 si hay alguno, y un pid por línea en stdout).
    """
    if ES_WINDOWS:
        pids = _pids_por_nombre(programa) if programa in _PROCESOS_WINDOWS else []
        return subprocess.CompletedProcess(["procesos", str(programa)], 0 if pids else 1,
                                           stdout="".join(f"{p}\n" for p in pids), stderr="")
    return subprocess.run([ejecutable, *args], **kwargs)


def archivos_abiertos(pids, timeout: float = 5) -> subprocess.CompletedProcess:
    """lsof de los archivos abiertos por esos procesos (salida `-Fn`: una ruta por línea con prefijo n)."""
    return subprocess.run(
        ["/usr/sbin/lsof", "-n", "-P", "-p", ",".join(map(str, pids)), "-Fn"],
        capture_output=True, text=True, timeout=timeout,
    )


def rutas_abiertas(pids, timeout: float = 5) -> list[str]:
    """Rutas de los archivos abiertos por esos procesos, sin repetir y en el orden en que aparecen.

    macOS: la salida de lsof (solo las líneas `n/...`). Windows: psutil `open_files()`; los procesos que ya
    no existen o no se pueden leer se saltean.
    """
    if ES_WINDOWS:
        psutil = _psutil()
        rutas: dict[str, None] = {}
        for pid in pids:
            try:
                for f in psutil.Process(pid).open_files():
                    rutas[f.path] = None
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue
        return list(rutas)
    out = archivos_abiertos(pids, timeout=timeout).stdout
    return [line[1:] for line in out.splitlines() if line.startswith("n/")]


def prefijos_sistema() -> tuple[str, ...]:
    """Carpetas del sistema donde los archivos abiertos no son música del DJ, en minúsculas."""
    if ES_WINDOWS:
        return ("c:\\windows\\", "c:\\program files\\", "c:\\program files (x86)\\", "c:\\programdata\\")
    return ()


def pid_vivo(pid: int) -> bool:
    """True si el proceso existe.

    En Windows os.kill(pid, 0) termina el proceso en vez de consultarlo; por eso esto está acá y no suelto en cada módulo.
    """
    if ES_WINDOWS:
        return _psutil().pid_exists(pid)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def bajar_prioridad() -> None:
    """Cede la CPU a todo lo demás (para los procesos de análisis)."""
    if ES_WINDOWS:
        try:
            psutil = _psutil()
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        except Exception:
            pass
        return
    try:
        os.nice(15)
    except OSError:
        pass


def reemplazar(tmp, destino) -> None:
    """Reemplaza `destino` con `tmp` (Path.replace). En Windows reintenta unas veces si otro proceso tiene el archivo abierto."""
    if not ES_WINDOWS:
        Path(tmp).replace(destino)
        return
    for intento in range(6):
        try:
            Path(tmp).replace(destino)
            return
        except PermissionError:
            if intento == 5:
                raise
            time.sleep(0.05 * (intento + 1))
