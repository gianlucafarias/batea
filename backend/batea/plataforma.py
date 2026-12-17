"""Todo lo que depende del sistema operativo vive acá: carpetas, abrir cosas, procesos y prioridad.

En macOS todo funciona como siempre (los mismos comandos y rutas). En Windows cada función tiene su rama, elegida con
`ES_WINDOWS`; psutil solo se importa ahí y recién cuando se usa. Lo marcado `A VERIFICAR` no se pudo probar en un Windows real.
No importa nada de Batea para poder usarse desde cualquier módulo.
"""
from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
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


def _carpeta_usuario_windows(valor: str, defecto: str) -> Path:
    """Carpeta del usuario que puede estar movida (OneDrive, otro disco): se lee de «User Shell Folders» y, si falla, `%USERPROFILE%\\<defecto>`."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, valor)[0]))
    except (ImportError, OSError):
        return _userprofile() / defecto


def _documentos_windows() -> Path:
    """Carpeta Documentos del usuario (`Personal`)."""
    return _carpeta_usuario_windows("Personal", "Documents")


def carpeta_documentos() -> Path:
    """Carpeta Documentos (ahí guarda Traktor su colección: `Native Instruments\\Traktor x.y.z`)."""
    return _documentos_windows() if ES_WINDOWS else Path.home() / "Documents"


def carpeta_musica() -> Path:
    """Carpeta Música del usuario (ahí está la carpeta `_Serato_` del disco del sistema). Windows: `My Music` del registro, que puede estar en otro disco."""
    return _carpeta_usuario_windows("My Music", "Music") if ES_WINDOWS else Path.home() / "Music"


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
        # La librería vieja (Music\_Serato_\database V2) la busca sources/serato.py en la carpeta Música (`carpeta_musica`).
        # A VERIFICAR en Windows: dónde guarda Serato 4/5 su master.sqlite (mejor suposición: %APPDATA%\Serato\Library). Ver `serato_soportes`.
        return Path("AppData/Roaming/Serato/Library")
    return Path("Library/Application Support/Serato/Library")


def serato_soportes() -> list[Path]:
    """Todos los lugares donde puede estar la librería nueva de Serato (relativos a la carpeta personal), el principal primero.

    macOS: uno solo. Windows, A VERIFICAR (ninguno está confirmado para Serato DJ Pro): `%APPDATA%\Serato\Library` (la suposición de siempre),
    `%LOCALAPPDATA%\Serato\Serato DJ\Library` (un mensaje del foro de Serato sobre la versión 4.x, junio de 2026) y
    `%LOCALAPPDATA%\Serato\Library` (donde la ayuda de Serato dice que Serato Studio guarda `master.sqlite`)."""
    if ES_WINDOWS:
        return [serato_soporte(), Path("AppData/Local/Serato/Serato DJ/Library"), Path("AppData/Local/Serato/Library")]
    return [serato_soporte()]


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


# ------------------------------------------------------------------ discos
VOLUMES_DIR = "/Volumes"      # macOS: donde aparecen los discos externos (las pruebas lo cambian por una carpeta temporal)


@dataclass(frozen=True)
class Disco:
    """Un disco que se puede mirar. `raiz` es la ruta para tocarlo: `/Volumes/X` en macOS, `D:/` (con barra) en Windows.

    `letra` (`D:`) y `serie` (número de serie del volumen, en hexadecimal) solo existen en Windows.
    `tipo`: fijo, extraible o red. `es_sistema`: el disco donde está Windows (en macOS el del sistema no se lista)."""
    raiz: str
    letra: str
    etiqueta: str
    serie: str
    tipo: str
    es_sistema: bool


def nombre_equipo() -> str:
    """Cómo se llama en pantalla la carpeta personal."""
    return "Tu PC" if ES_WINDOWS else "Tu Mac"


def imagenes_solo_lectura(info: bytes) -> set[str]:
    """Puntos de montaje de las imágenes de disco de solo lectura, según `hdiutil info -plist`."""
    try:
        images = plistlib.loads(info).get("images", [])
    except Exception:
        return set()
    return {e["mount-point"] for img in images if not img.get("writeable", True)
            for e in img.get("system-entities", []) if e.get("mount-point")}


_images: tuple[tuple[str, ...], set[str]] = ((), set())


def _instaladores(vols: list[str]) -> set[str]:
    """Instaladores (.dmg) abiertos. Se pregunta solo cuando cambian los discos montados."""
    global _images
    key = tuple(vols)
    if key != _images[0]:
        try:
            found = imagenes_solo_lectura(subprocess.run(["/usr/bin/hdiutil", "info", "-plist"], capture_output=True, timeout=10).stdout)
        except (OSError, subprocess.SubprocessError):
            found = set()
        _images = (key, found)
    return _images[1]


def _discos_mac() -> list[Disco]:
    """Todo lo que haya en /Volumes salvo el arranque, Time Machine, instaladores `.dmg` y `com.apple*`."""
    try:
        vols = sorted(os.listdir(VOLUMES_DIR))
    except OSError:
        vols = []
    installers = _instaladores(vols) if vols else set()
    out = []
    for v in vols:
        p = Path(VOLUMES_DIR) / v
        try:
            if p.resolve() == Path("/") or not p.is_dir() or not os.access(p, os.R_OK):
                continue
        except OSError:
            continue
        if str(p) in installers or "timemachine" in v.lower() or v.startswith("com.apple") or (p / "Backups.backupdb").exists():
            continue
        out.append(Disco(str(p), "", v, "", "fijo", False))
    return out


_TIPOS_WINDOWS = {2: "extraible", 3: "fijo", 4: "red"}      # GetDriveTypeW; lo demás (CD, disco RAM, sin raíz) no cuenta
_error_mode_fijado = False


def _kernel32():
    import ctypes      # solo en Windows
    return ctypes.WinDLL("kernel32", use_last_error=True)


def letras_montadas() -> set[str]:
    """Letras de unidad que existen ahora (`{"C:", "D:"}`), sin leer ningún disco (máscara de GetLogicalDrives)."""
    mascara = _kernel32().GetLogicalDrives()
    return {f"{chr(65 + i)}:" for i in range(26) if mascara >> i & 1}


def _info_volumen(letra: str) -> tuple[str, str] | None:
    """(etiqueta, número de serie en hexadecimal) del volumen, o None si no responde (lector de tarjetas vacío)."""
    import ctypes
    from ctypes import wintypes
    etiqueta = ctypes.create_unicode_buffer(261)
    serie = wintypes.DWORD()
    if not _kernel32().GetVolumeInformationW(letra + "\\", etiqueta, 261, ctypes.byref(serie), None, None, None, 0):
        return None
    return etiqueta.value, f"{serie.value:08X}"


def serie_de(letra: str) -> str | None:
    """Número de serie del volumen que hay hoy en esa letra (`D:`); None si no responde. Solo Windows."""
    info = _info_volumen(letra)
    return info[1] if info else None


def _discos_windows() -> list[Disco]:
    global _error_mode_fijado
    k = _kernel32()
    if not _error_mode_fijado:      # sin cuadro «Inserte un disco» al preguntar por un lector vacío
        k.SetErrorMode(k.SetErrorMode(0) | 0x0001)       # SEM_FAILCRITICALERRORS
        _error_mode_fijado = True
    sistema = os.environ.get("SystemDrive", "C:").upper()
    out = []
    for letra in sorted(letras_montadas()):
        tipo = _TIPOS_WINDOWS.get(k.GetDriveTypeW(letra + "\\"))
        if tipo is None:
            continue
        if tipo == "red":      # un disco de red caído puede tardar segundos en responder: no se le pregunta nada
            etiqueta = serie = ""
        else:
            info = _info_volumen(letra)
            if info is None:
                continue
            etiqueta, serie = info
        out.append(Disco(letra + "/", letra, etiqueta, serie, tipo, letra == sistema))
    return out


def discos() -> list[Disco]:
    """Los discos conectados ahora. macOS: los de /Volumes (los mismos que siempre buscó Batea). Windows: cada letra con un volumen que responde."""
    return _discos_windows() if ES_WINDOWS else _discos_mac()
