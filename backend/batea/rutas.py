"""Cómo se guardan y se comparan las rutas de archivos. Funciones puras: no tocan el disco.

El sistema operativo se consulta en cada llamada (`plataforma.ES_WINDOWS`), no al importar, para poder probar las dos formas.

macOS: `guardar` no cambia nada (la ruta se guarda como llega) y `clave` es la `db.canon_path` de siempre (NFC y sin mayúsculas).
Windows: la forma guardada es `D:/Música/x.mp3` (barras `/`, letra de unidad en mayúscula, sin barra final, sin prefijo `\\\\?\\`);
las rutas de red quedan `//servidor/recurso/x.mp3`. El texto de los nombres no se toca (ni NFC ni NFD): NTFS y exFAT distinguen las dos formas.

Ojo: `D:` sin barra no es el disco D sino «la carpeta actual en D». Lo que se use para tocar el disco debe ser `D:/` (`raiz_disco`).
Las letras de unidad nunca se suponen: cualquier letra es válida.
"""
from __future__ import annotations

import re
import unicodedata

from . import plataforma

_REPETIDAS = re.compile(r"/{2,}")
_LETRA = re.compile(r"^[A-Za-z]:")


def _windows() -> bool:
    return plataforma.ES_WINDOWS


def _guardar_windows(ruta) -> str:
    s = str(ruta).replace("\\", "/")
    if s.startswith("//?/UNC/"):          # \\?\UNC\servidor\recurso\x
        s = "//" + s[len("//?/UNC/"):]
    elif s.startswith("//?/") or s.startswith("//./"):    # \\?\D:\x
        s = s[4:]
    red = s.startswith("//") and not s.startswith("///")
    s = _REPETIDAS.sub("/", s)
    if red:
        s = "/" + s
    if _LETRA.match(s):
        s = s[0].upper() + s[1:]
    if len(s) > 1 and s.endswith("/") and not re.fullmatch(r"[A-Za-z]:/", s):
        s = s.rstrip("/") or "/"
    return s


def guardar(ruta):
    """Forma en que una ruta entra a la base. macOS: la misma ruta. Windows: `D:/Música/x.mp3` (ver arriba).

    `D:/` (raíz) se conserva con la barra; `D:` solo se deja como llegó.
    """
    if not ruta or not _windows():
        return ruta
    return _guardar_windows(ruta)


def clave(ruta) -> str | None:
    """Clave para comparar rutas entre programas. macOS: NFC y sin mayúsculas (la `db.canon_path` de siempre).

    Windows: además unifica barras, prefijos y la letra de unidad, y la raíz `D:` con `D:/`.
    """
    if not ruta:
        return None
    if not _windows():
        return unicodedata.normalize("NFC", ruta).casefold()
    k = unicodedata.normalize("NFC", _guardar_windows(ruta)).casefold()
    return k.rstrip("/") or k


def partir_raiz(ruta: str) -> tuple[str, str]:
    """(raíz, resto) de una ruta, sin barras sobrantes: `/Volumes/X/a/b` -> (`/Volumes/X`, `a/b`) en macOS,
    `D:/a/b` -> (`D:`, `a/b`) y `//srv/share/a` -> (`//srv/share`, `a`) en Windows. Sin raíz de disco: (`/`, resto) o (``, ruta).
    """
    if _windows():
        s = _guardar_windows(ruta)
        m = re.match(r"^([A-Za-z]:)(?:/(.*))?$", s)
        if m:
            return m.group(1), m.group(2) or ""
        m = re.match(r"^(//[^/]+/[^/]+)(?:/(.*))?$", s)
        if m:
            return m.group(1), m.group(2) or ""
    else:
        s = ruta
        m = re.match(r"^(/Volumes/[^/]+)(?:/(.*))?$", s)
        if m:
            return m.group(1), m.group(2) or ""
    if s.startswith("/"):
        return "/", s.lstrip("/")
    return "", s


def raiz_disco(ruta: str) -> str | None:
    """Raíz del disco que contiene la ruta, lista para tocar el disco: `/Volumes/X` en macOS; `D:/` o `//srv/share/` en Windows.
    None si la ruta no está en un disco aparte (en macOS, casa o el disco del sistema)."""
    raiz, _ = partir_raiz(ruta)
    if _windows():
        return raiz + "/" if raiz and raiz != "/" else None
    return raiz if raiz.startswith("/Volumes/") else None


def nativa(ruta):
    """La ruta como la escribe el sistema (para el Explorador, un M3U o un diálogo). macOS: la misma. Windows: `D:\\Música\\x.mp3`."""
    if not ruta or not _windows():
        return ruta
    s = _guardar_windows(ruta)
    return s.replace("/", "\\")
