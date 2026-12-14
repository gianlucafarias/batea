import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mutagen.mp3 import MP3, BitrateMode

from batea import audio_export, plataforma

URL = "/api/export/audio"
RATE = 44100


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(audio_export.router)
    with TestClient(app) as client:
        yield client


def start(client, folder, fmt="wav", bits=24, frames=RATE, rate=RATE, **opts):
    return client.post(URL, json=dict(folder=str(folder), name="Mi set", format=fmt, bits=bits,
                                      rate=rate, frames=frames, title="Mi set ñ", **opts))


def pcm(client, job, offset, samples):
    return client.post(f"{URL}/{job}/chunk", params={"offset": offset},
                       content=np.asarray(samples, dtype="<f4").tobytes())


@pytest.mark.parametrize("fmt,bits", [(kind, bits) for kind in ("wav", "aiff", "flac") for bits in (16, 24)] + [("mp3", 24)])
def test_export(client, tmp_path, fmt, bits):
    samples = (0.5 * np.sin(np.arange(RATE) * (2 * np.pi * 440 / RATE))).astype("float32")
    samples = np.stack([samples, -samples], axis=1)
    lines = "00:00 Uno – Primer tema\n00:04 Dos – Segundo tema\n"
    job = start(client, tmp_path, fmt, bits, tracklist=lines, artist="Decibél").json()["job"]
    assert pcm(client, job, 0, samples[:30000]).json() == {"frames": 30000}
    assert pcm(client, job, 30000, samples[30000:]).json() == {"frames": RATE}
    result = client.post(f"{URL}/{job}/finish")
    assert result.status_code == 200, result.text
    path = Path(result.json()["path"])
    assert path.name == f"Mi set.{fmt}"
    assert Path(result.json()["tracklist"]).read_text(encoding="utf-8") == lines
    with sf.SoundFile(path) as sound:
        assert (sound.samplerate, sound.channels) == (RATE, 2)
        assert sound.format.lower() == fmt
        if fmt == "mp3":
            info = MP3(path)
            assert info.info.bitrate_mode == BitrateMode.CBR
            assert abs(info.info.bitrate - 320000) < 1000
            assert info.tags["TIT2"].text == ["Mi set ñ"]
            assert info.tags["TPE1"].text == ["Decibél"]
            assert abs(sound.frames - RATE) < 2500
        else:
            assert sound.frames == RATE
            assert sound.subtype == f"PCM_{bits}"
            assert sound.title == "Mi set ñ"
            assert sound.artist == "Decibél"
            np.testing.assert_allclose(sound.read(dtype="float32"), samples, atol=2 ** (1 - bits))


def test_sequence_cancel_and_existing_file(client, tmp_path):
    job = start(client, tmp_path, frames=4).json()["job"]
    assert start(client, tmp_path).status_code == 409
    path = tmp_path / "Mi set.wav"
    assert path.exists()
    assert pcm(client, job, 2, np.zeros((2, 2))).status_code == 409
    assert pcm(client, job, 0, [0]).status_code == 400
    assert pcm(client, job, 0, np.zeros((5, 2))).status_code == 400
    assert pcm(client, job, 0, np.zeros((2, 2))).status_code == 200
    assert pcm(client, job, 0, np.zeros((2, 2))).status_code == 409
    assert client.post(f"{URL}/{job}/finish").status_code == 409
    assert client.delete(f"{URL}/{job}").status_code == 200
    assert client.delete(f"{URL}/{job}").status_code == 200
    assert not path.exists()
    path.write_bytes(b"existing")
    assert start(client, tmp_path).status_code == 409
    assert path.read_bytes() == b"existing"


def test_disk_check(client, tmp_path, monkeypatch):
    from collections import namedtuple

    stat = namedtuple("Stat", "free")
    monkeypatch.setattr(audio_export.shutil, "disk_usage", lambda _: stat(free=128))
    assert start(client, tmp_path).status_code == 507
    assert not list(tmp_path.iterdir())


def test_bundled_encoder(tmp_path):
    assert abs(audio_export.check_mp3(tmp_path / "probe.mp3") - 320_000) < 1000


@pytest.mark.skipif(sys.platform != "darwin", reason="solo macOS: open -R")
def test_48_khz_and_finder(client, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(plataforma.subprocess, "run", lambda args, **kwargs: calls.append(args))
    job = start(client, tmp_path, rate=48000, frames=1024).json()["job"]
    assert client.post(f"{URL}/{job}/reveal").status_code == 404
    assert pcm(client, job, 0, np.zeros((1024, 2))).status_code == 200
    result = client.post(f"{URL}/{job}/finish")
    assert result.status_code == 200
    path = result.json()["path"]
    assert sf.info(path).samplerate == 48000
    assert client.post(f"{URL}/{job}/reveal").status_code == 200
    assert calls == [["open", "-R", path]]
