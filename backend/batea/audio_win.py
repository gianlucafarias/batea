"""AIFF → WAV para el reproductor en Windows.

WebView2 (Chromium) no trae demuxer de AIFF, así que ahí los `.aif/.aiff` no suenan. La ruta `/api/tracks/{id}/audio`
los convierte a WAV con `soundfile` (mismas muestras y mismo subtipo, sin pérdida) y los guarda en una caché con límite.
Solo se usa si `plataforma.ES_WINDOWS`; en Mac nada de esto corre. Plan: docs/windows-etapa3.md, sección 1.3 (opción A).
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import soundfile as sf

from . import config, plataforma

EXTS = {".aif", ".aiff"}
LIMITE_BYTES = 2 * 1024 ** 3        # tamaño máximo de la caché; al pasarlo se borran los archivos menos usados
BLOQUE = 1 << 16                    # cuadros por lectura

# subtipo del AIFF → tipo con el que se leen y escriben las muestras sin tocarlas (24 bit va como int32 alineado a la izquierda)
_DTYPE = {"PCM_16": "int16", "PCM_24": "int32", "PCM_32": "int32", "FLOAT": "float32", "DOUBLE": "float64"}

_candados: dict[str, threading.Lock] = {}
_candados_mapa = threading.Lock()
_limpieza = threading.Lock()


def carpeta() -> Path:
    return config.CACHE_DIR / "audio-win"


def necesita_conversion(path: str | os.PathLike) -> bool:
    return plataforma.ES_WINDOWS and Path(path).suffix.lower() in EXTS


def wav_de(tid: int, path: str | os.PathLike) -> Path:
    """El WAV del AIFF `path`: el de la caché o, si no está, lo convierte (una sola vez aunque lleguen dos pedidos a la vez)."""
    st = os.stat(path)
    destino = carpeta() / f"{tid}-{st.st_mtime_ns}-{st.st_size}.wav"
    with _candado(destino.name):
        if destino.exists():
            os.utime(destino)           # el uso reciente decide qué se borra primero
            return destino
        destino.parent.mkdir(parents=True, exist_ok=True)
        parcial = destino.with_name(destino.name + ".part")
        try:
            _convertir(path, parcial)
            plataforma.reemplazar(parcial, destino)
        except BaseException:
            parcial.unlink(missing_ok=True)
            raise
    limpiar(conservar=destino)
    return destino


def _candado(nombre: str) -> threading.Lock:
    with _candados_mapa:
        return _candados.setdefault(nombre, threading.Lock())


def _convertir(origen, destino: Path) -> None:
    with sf.SoundFile(origen) as r:
        subtipo = r.subtype
        dtype = _DTYPE.get(subtipo)
        if dtype is None:               # 8 bit, u-law, etc.: no tienen igual en WAV; se pasan a 16 bit
            subtipo, dtype = "PCM_16", "int16"
        with sf.SoundFile(destino, "w", samplerate=r.samplerate, channels=r.channels, format="WAV", subtype=subtipo) as w:
            while len(bloque := r.read(BLOQUE, dtype=dtype, always_2d=True)):
                w.write(bloque)


def limpiar(conservar: Path | None = None) -> None:
    """Borra los WAV menos usados hasta que la caché entre en `LIMITE_BYTES`. Nunca borra `conservar`."""
    d = carpeta()
    if not d.is_dir():
        return
    with _limpieza:
        archivos = []
        for p in d.glob("*.wav"):
            try:
                st = p.stat()
            except OSError:
                continue
            archivos.append((st.st_mtime, p, st.st_size))
        total = sum(t for _, _, t in archivos)
        for _, p, tam in sorted(archivos):
            if total <= LIMITE_BYTES:
                break
            if p == conservar:
                continue
            try:
                p.unlink()
            except OSError:             # en uso (Windows): queda para la próxima
                continue
            total -= tam


def al_arrancar() -> None:
    """Quita los `.part` de una conversión que quedó a medias y ajusta la caché al límite."""
    d = carpeta()
    if not d.is_dir():
        return
    for p in d.glob("*.part"):
        try:
            p.unlink()
        except OSError:
            pass
    limpiar()
