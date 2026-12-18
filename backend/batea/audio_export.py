"""Escritura incremental del audio de un set o una mezcla."""
from __future__ import annotations

import shutil
import subprocess
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import BinaryIO, Literal
from uuid import uuid4

import numpy as np
import soundfile as sf
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import plataforma

router = APIRouter(prefix="/api/export/audio")
CHANNELS = 2
FRAME_BYTES = CHANNELS * 4
MAX_CHUNK_BYTES = 65536 * FRAME_BYTES
EXTENSIONS = {"wav": ".wav", "aiff": ".aiff", "flac": ".flac", "mp3": ".mp3"}
IDLE_SECONDS = 15 * 60
EXTRA_BYTES = 256 * 1024


class StartExport(BaseModel):
    folder: str = Field(min_length=1, max_length=4096)
    name: str = Field(min_length=1, max_length=255)
    format: Literal["wav", "aiff", "flac", "mp3"]
    bits: Literal[16, 24] = 24
    rate: Literal[44100, 48000] = 44100
    frames: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=2048)
    artist: str = Field(default="", max_length=512)
    tracklist: str | None = Field(default=None, max_length=128 * 1024)


@dataclass
class ExportJob:
    id: str
    path: Path
    audio: sf.SoundFile
    file: BinaryIO
    total: int
    tracklist: str | None
    mp3_tags: tuple[str, str] | None
    frames: int = 0
    touched: float = 0


_lock = Lock()
_job: ExportJob | None = None
_finished: OrderedDict[str, Path] = OrderedDict()


def configure_mp3(audio: sf.SoundFile) -> None:
    """soundfile 0.14 / libsndfile 1.2: nivel 0 pide el bitrate máximo en modo CBR."""
    snd, ffi = sf._snd, sf._ffi
    # El primer comando activa el encoder. Cambiar el modo vuelve a aplicar ese nivel.
    level = ffi.new("double *", 0.0)
    mode = ffi.new("int *", snd.SF_BITRATE_MODE_CONSTANT)
    for command, value, ctype in (
        (snd.SFC_SET_COMPRESSION_LEVEL, level, "double"),
        (snd.SFC_SET_BITRATE_MODE, mode, "int"),
    ):
        if snd.sf_command(audio._file, command, value, ffi.sizeof(ctype)) != snd.SF_TRUE:
            raise RuntimeError("No pude configurar el codificador MP3 a 320 kbps.")


def check_mp3(path: Path) -> int:
    """Prueba el encoder real del bundle, incluido el modo y el bitrate resultante."""
    from mutagen.mp3 import BitrateMode, MP3

    with sf.SoundFile(path, "w", 44100, CHANNELS, format="MP3", subtype="MPEG_LAYER_III") as out:
        configure_mp3(out)
        out.write(np.zeros((44100, CHANNELS), dtype=np.float32))
    info = MP3(path).info
    if info.bitrate_mode != BitrateMode.CBR or abs(info.bitrate - 320_000) > 1000:
        raise RuntimeError(f"El codificador escribió {info.bitrate} bps en modo {info.bitrate_mode.name}.")
    return info.bitrate


def _close(job: ExportJob) -> None:
    try:
        job.audio.close()
    finally:
        job.file.close()


def _discard(job: ExportJob) -> None:
    global _job
    _job = None
    try:
        _close(job)
    finally:
        job.path.unlink(missing_ok=True)


@router.on_event("shutdown")
def cleanup() -> None:
    with _lock:
        if _job:
            _discard(_job)


def _size(body: StartExport) -> int:
    if body.format == "mp3":
        return (body.frames * 40_000 + body.rate - 1) // body.rate + EXTRA_BYTES
    raw_bytes = body.frames * CHANNELS * (body.bits // 8)
    # FLAC también puede guardar bloques sin compresión. Reservar margen para sus cabeceras.
    return raw_bytes + (raw_bytes // 100 if body.format == "flac" else 0) + EXTRA_BYTES


def _invalid_name(name: str) -> bool:
    """Windows no deja `\\ * ? " < > |`, ni caracteres de control, ni terminar en punto, y `/:` como en macOS."""
    if plataforma.ES_WINDOWS:
        return any(ch in name for ch in '/\\:*?"<>|') or any(ord(ch) < 32 for ch in name) or name.endswith(".")
    return any(ch in name for ch in "/:\0")


def _target(body: StartExport) -> Path:
    name = body.name.strip()
    if not name or name in {".", ".."} or _invalid_name(name) or len(name.encode("utf-8")) > 250:
        raise HTTPException(400, "Elegí un nombre de archivo válido.")
    try:
        folder = Path(body.folder.strip()).expanduser()
    except RuntimeError as exc:
        raise HTTPException(400, "Ingresá una carpeta con su ruta completa.") from exc
    if not folder.is_absolute() or "\0" in str(folder):
        raise HTTPException(400, "Ingresá una carpeta con su ruta completa.")
    return folder / f"{name}{EXTENSIONS[body.format]}"


@router.post("")
def start(body: StartExport) -> dict:
    global _job
    target = _target(body)
    size = _size(body)
    if body.format in {"wav", "aiff"} and size >= 2**32:
        raise HTTPException(400, "El audio supera el límite de 4 GB de este formato.")
    with _lock:
        if _job and time.monotonic() - _job.touched > IDLE_SECONDS:
            _discard(_job)
        if _job:
            raise HTTPException(409, "Ya hay una exportación en marcha.")

        audio = None
        file = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target = target.parent.resolve() / target.name
            if shutil.disk_usage(target.parent).free < size:
                raise HTTPException(507, "No hay espacio libre para exportar en esa carpeta.")
            if body.tracklist is not None and target.with_suffix(".txt").exists():
                raise FileExistsError
            # Reservá el nombre en forma exclusiva, sin seguir enlaces ni pisar un archivo existente.
            file = target.open("xb")
            audio = sf.SoundFile(
                file.fileno(), "w", body.rate, CHANNELS, format=body.format.upper(),
                subtype="MPEG_LAYER_III" if body.format == "mp3" else f"PCM_{body.bits}",
                closefd=False,
            )
            mp3_tags = None
            if body.format == "mp3":
                configure_mp3(audio)
                mp3_tags = (body.title, body.artist)
            # Reservar el tamaño de la etiqueta MP3 para corregir su codificación al cerrar.
            audio.title = body.title
            if body.artist:
                audio.artist = body.artist

            job = ExportJob(uuid4().hex, target, audio, file, body.frames, body.tracklist,
                            mp3_tags, touched=time.monotonic())
            _job = job
            return {"job": job.id}
        except FileExistsError as exc:
            raise HTTPException(409, "Ya hay un archivo con ese nombre. Elegí otro.") from exc
        except Exception as exc:
            try:
                if audio is not None:
                    audio.close()
            finally:
                if file is not None:
                    file.close()
                    target.unlink(missing_ok=True)
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(500, f"No pude abrir el archivo de exportación. {exc}") from exc


def _active(job_id: str) -> ExportJob:
    if _job is None or _job.id != job_id:
        raise HTTPException(404, "No encontré esa exportación.")
    return _job


def _write(job_id: str, offset: int, data: bytearray) -> dict:
    with _lock:
        job = _active(job_id)
        if offset != job.frames:
            raise HTTPException(409, "Llegó un bloque de audio fuera de orden.")
        if not data or len(data) % FRAME_BYTES:
            raise HTTPException(400, "El bloque de audio está incompleto.")
        pcm = np.frombuffer(data, dtype="<f4").reshape(-1, CHANNELS)
        if job.frames + len(pcm) > job.total or not np.isfinite(pcm).all():
            raise HTTPException(400, "El bloque de audio no es válido.")
        try:
            job.audio.write(pcm)
        except (OSError, sf.SoundFileError) as exc:
            _discard(job)
            raise HTTPException(500, f"No pude escribir el audio. {exc}") from exc
        job.frames += len(pcm)
        job.touched = time.monotonic()
        return {"frames": job.frames}


@router.post("/{job_id}/chunk")
async def chunk(job_id: str, offset: int, request: Request) -> dict:
    data = bytearray()
    async for block in request.stream():
        if len(data) + len(block) > MAX_CHUNK_BYTES:
            raise HTTPException(413, "El bloque de audio es demasiado grande.")
        data.extend(block)
    return await run_in_threadpool(_write, job_id, offset, data)


@router.post("/{job_id}/finish")
def finish(job_id: str) -> dict:
    global _job
    with _lock:
        job = _active(job_id)
        if job.frames != job.total:
            raise HTTPException(409, "Todavía falta audio para terminar la exportación.")
        tracklist = None
        try:
            _close(job)
            if job.mp3_tags:
                from mutagen.id3 import ID3, TIT2, TPE1, Encoding

                title, artist = job.mp3_tags
                tags = ID3(job.path)
                tags.add(TIT2(encoding=Encoding.UTF8, text=[title]))
                if artist:
                    tags.add(TPE1(encoding=Encoding.UTF8, text=[artist]))
                tags.save(job.path, padding=lambda _: 0)
            if job.tracklist is not None:
                path = job.path.with_suffix(".txt")
                with path.open("x", encoding="utf-8") as file:
                    tracklist = path
                    file.write(job.tracklist)
        except Exception as exc:
            if tracklist:
                tracklist.unlink(missing_ok=True)
            _discard(job)
            raise HTTPException(500, f"No pude terminar la exportación. {exc}") from exc

        _job = None
        _finished[job_id] = job.path
        if len(_finished) > 100:
            _finished.popitem(last=False)
        return {"path": str(job.path), "tracklist": str(tracklist) if tracklist else None}


@router.delete("/{job_id}")
def cancel(job_id: str) -> dict:
    with _lock:
        if _job and _job.id == job_id:
            _discard(_job)
    return {"ok": True}


@router.post("/{job_id}/reveal")
def reveal(job_id: str) -> dict:
    with _lock:
        path = _finished.get(job_id)
    if path is None or not path.is_file():
        raise HTTPException(404, "No encontré el archivo exportado.")
    try:
        plataforma.revelar(path, check=True, capturar=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise HTTPException(500, "No pude mostrar el archivo en el Explorador." if plataforma.ES_WINDOWS else "No pude mostrar el archivo en Finder.") from exc
    return {"ok": True}
