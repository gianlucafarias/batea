"""Arranque de la ventana en Windows: Batea ya abierta, WebView2 que falta y procesos de análisis que no quedan sueltos.

Solo se usa con `plataforma.ES_WINDOWS`; en macOS `main` ni lo importa. Las llamadas a Windows (ctypes, registro)
están en funciones chicas para poder probar el resto en cualquier sistema. Lo que no se puede comprobar sin un
Windows real está en docs/windows.md.
"""
from __future__ import annotations

import ctypes
import sys
import webbrowser

TITULO = "Batea"
MUTEX = "Local\\Batea-instancia-unica"
ERROR_ALREADY_EXISTS = 183
WEBVIEW2_DESCARGA = "https://developer.microsoft.com/microsoft-edge/webview2/"
_WEBVIEW2_CLAVE = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
# Las tres ubicaciones que documenta Microsoft (Windows de 64 bits, de 32 bits y solo para el usuario); el valor `pv` es la versión.
_WEBVIEW2_REGISTRO = (
    ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node" + "\\" + _WEBVIEW2_CLAVE),
    ("HKEY_LOCAL_MACHINE", "SOFTWARE\\" + _WEBVIEW2_CLAVE),
    ("HKEY_CURRENT_USER", "Software\\" + _WEBVIEW2_CLAVE),
)
MB_OK, MB_YESNO, MB_ICONERROR, MB_ICONINFORMATION, IDYES = 0x0, 0x4, 0x10, 0x40, 6

JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000

_mutex = None   # el identificador tiene que seguir vivo mientras Batea esté abierta
_job = None     # ídem para el trabajo de Windows


class _LimitesBasicos(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", ctypes.c_uint32),
                ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32)]


class _LimitesExtendidos(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _LimitesBasicos), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _user32():
    return ctypes.WinDLL("user32", use_last_error=True)


def _ultimo_error() -> int:
    return ctypes.get_last_error()


def _mensaje(texto: str, flags: int) -> int:
    u = _user32()
    u.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    return u.MessageBoxW(None, texto, TITULO, flags)


def webview2_version() -> str | None:
    """La versión del runtime de WebView2 (valor `pv` del registro, distinta de vacío y de 0.0.0.0), o None si no está."""
    import winreg

    for raiz, ruta in _WEBVIEW2_REGISTRO:
        try:
            with winreg.OpenKey(getattr(winreg, raiz), ruta) as clave:
                version = winreg.QueryValueEx(clave, "pv")[0]
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return version
    return None


def webview2_instalado() -> bool:
    """El runtime de WebView2 figura en el registro."""
    return webview2_version() is not None


def ya_abierta() -> bool:
    """True si ya hay otra Batea abierta en esta sesión de Windows (mutex con nombre)."""
    global _mutex
    k = _kernel32()
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.CreateMutexW.restype = ctypes.c_void_p
    _mutex = k.CreateMutexW(None, False, MUTEX)
    return _ultimo_error() == ERROR_ALREADY_EXISTS


def matar_hijos_al_salir() -> bool:
    """Mete a Batea en un «trabajo» de Windows que mata a todos sus procesos cuando ella termina, aunque la maten a la fuerza.

    Los procesos de análisis (`ProcessPoolExecutor`) son hijos de Batea y heredan el trabajo; sin esto, cerrar Batea en pleno
    análisis los dejaba vivos (se midió en CI, ver docs/windows.md). True si quedó armado; si falla no frena el arranque.
    """
    global _job
    k = _kernel32()
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k.SetInformationJobObject.restype = ctypes.c_int
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k.AssignProcessToJobObject.restype = ctypes.c_int
    job = k.CreateJobObjectW(None, None)
    if not job:
        return False
    limites = _LimitesExtendidos()
    limites.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limites), ctypes.sizeof(limites)):
        return False
    if not k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
        return False
    _job = job
    return True


def avisar_sin_webview2() -> None:
    """Dice qué falta, ofrece abrir la descarga oficial de Microsoft y deja salir."""
    texto = ("Batea necesita WebView2, un componente gratuito de Microsoft, para mostrar su ventana. No está instalado en este equipo.\n\n"
             f"Descarga oficial:\n{WEBVIEW2_DESCARGA}\n\n"
             "Instala el \"Evergreen Bootstrapper\" y vuelve a abrir Batea.\n\n"
             "¿Abrir la página de descarga ahora?")
    if _mensaje(texto, MB_YESNO | MB_ICONERROR) == IDYES:
        webbrowser.open(WEBVIEW2_DESCARGA)


def preparar(con_ventana: bool) -> bool:
    """Qué hay que comprobar antes de arrancar. False: ya se avisó a la persona y Batea tiene que cerrarse."""
    matar_hijos_al_salir()
    if not con_ventana:   # `--server` (desarrollo y CI): sin ventana no hace falta WebView2 ni instancia única
        return True
    if ya_abierta():
        _mensaje("Batea ya está abierta.", MB_OK | MB_ICONINFORMATION)
        return False
    if not webview2_instalado():
        avisar_sin_webview2()
        return False
    return True
