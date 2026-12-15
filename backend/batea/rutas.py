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
from pathlib import Path
from urllib.parse import quote, unquote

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


# ---------------------------------------------------------------- rekordbox XML y Traktor NML
def a_location(ruta: str) -> str:
    """`Location` del XML de rekordbox. macOS: `file://localhost/Volumes/X/a%20b.mp3`.
    Windows: `file://localhost/D:/M%C3%BAsica/x.mp3` (la letra con los dos puntos SIN codificar) y, en una ruta de red,
    `file://localhost//servidor/recurso/x.mp3` (A VERIFICAR con rekordbox real)."""
    if not _windows():
        return "file://localhost" + quote(ruta, safe="/")
    s = _guardar_windows(ruta)
    return "file://localhost" + ("" if s.startswith("/") else "/") + quote(s, safe="/:")


def desde_location(location: str) -> str:
    """La ruta que dice un `Location` del XML de rekordbox, sin guardar todavía (Windows: `/D:/x` -> `D:/x`)."""
    s = unquote(location.replace("file://localhost", ""))
    if _windows() and re.match(r"^/[A-Za-z]:", s):
        s = s[1:]
    return s


def _nml_esc(s: str) -> str:
    return s.replace(":", "//")


def a_nml(ruta: str) -> tuple[str | None, str, str]:
    """Una ruta guardada -> (VOLUME, DIR, FILE) en la notación de Traktor. VOLUME None = «el disco de arranque» (solo macOS, lo pone quien llama).

    macOS: `/Volumes/X/a/b.mp3` -> (`X`, `/:a/:`, `b.mp3`). Windows: `D:/a/b.mp3` -> (`D:`, `/:a/:`, `b.mp3`); una ruta de red `//srv/share/a.mp3`
    se escribe igual con `//srv/share` de VOLUME (A VERIFICAR: no hay forma conocida en NML). En Windows, una ruta sin unidad se trata como en macOS."""
    root, resto = partir_raiz(ruta) if _windows() else ("", "")
    if root and root != "/":
        parts = [p for p in resto.split("/") if p]
        volume = root
    else:
        parts = [p for p in ruta.split("/") if p]
        volume = None
        if len(parts) >= 2 and parts[0] == "Volumes":
            volume, parts = parts[1], parts[2:]
    file = parts[-1] if parts else ""
    return volume, "/:" + "".join(_nml_esc(p) + "/:" for p in parts[:-1]), _nml_esc(file)


def es_unidad(volume: str) -> bool:
    """¿El VOLUME de una LOCATION de Traktor es la letra de un disco de Windows (`D:`)? Siempre False en macOS."""
    return _windows() and bool(re.fullmatch(r"[A-Za-z]:", volume))


def desde_nml(volume: str, relativa: str) -> str:
    """La ruta de una LOCATION de Traktor ya decodificada (`volume` y `relativa` sin la notación `/:` ni `//`), sin tocar el disco.

    Windows con `D:` de volumen: `D:/<relativa>` (letra en mayúscula). Si no (macOS, o un NML con nombre de volumen): `/Volumes/<volume>/<relativa>`
    (o `/<relativa>` sin volumen), el candidato de siempre. Las rutas de red no se leen: en NML `//` es un `:`."""
    if es_unidad(volume):
        return f"{volume.upper()}/{relativa}"
    return f"/Volumes/{volume}/{relativa}" if volume else f"/{relativa}"


def bajo(base: Path, ruta: str) -> Path:
    """Una ruta relativa a una carpeta de datos de rekordbox (`/PIONEER/USBANLZ/...`) dentro de esa carpeta. Windows también acepta `\\`."""
    if _windows():
        ruta = ruta.replace("\\", "/")
    return base / ruta.lstrip("/")


def es_pioneer(ruta: str) -> bool:
    """¿Es una ruta de la carpeta `/PIONEER` de rekordbox (análisis, carátulas)?"""
    return (ruta.replace("\\", "/") if _windows() else ruta).startswith("/PIONEER")
