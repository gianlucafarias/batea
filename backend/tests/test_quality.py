"""Puntuación de calidad: mediciones contra señales con respuesta conocida y reglas de la nota."""
import os
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf
from scipy import signal

from batea import db, quality

SR = 44100


def _write(y: np.ndarray, subtype: str = "PCM_16", sr: int = SR) -> str:
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    sf.write(path, y, sr, subtype=subtype)
    return path


def _noise(seconds: float = 30, seed: int = 3) -> np.ndarray:
    """Ruido rosado-ish estéreo con golpes, con agudos hasta Nyquist."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    w = rng.standard_normal((n, 2))
    b, a = signal.butter(1, 2000, "lowpass", fs=SR)
    y = 0.6 * signal.lfilter(b, a, w, axis=0) + 0.05 * w
    env = 0.5 + 0.5 * (np.arange(n) % (SR // 2) < SR // 8)[:, None]
    y = y * env
    return (0.5 * y / np.abs(y).max()).astype(np.float32)


class MeasureTest(unittest.TestCase):
    def setUp(self):
        self.paths: list[str] = []

    def tearDown(self):
        for p in self.paths:
            os.unlink(p)

    def w(self, *a, **k) -> str:
        p = _write(*a, **k)
        self.paths.append(p)
        return p

    def test_ebu_sine_is_minus_23_lufs(self):
        # EBU Tech 3341, caso 1: seno de 1 kHz a −23 dBFS en los dos canales → −23,0 LUFS
        t = np.arange(int(20 * SR)) / SR
        s = (10 ** (-23 / 20) * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
        m = quality.measure(self.w(np.stack([s, s], axis=1), "FLOAT"))
        self.assertAlmostEqual(m["lufs"], -23.0, delta=0.15)
        self.assertLess(m["side_ratio"], 1e-6)            # L = R

    def test_full_band_has_no_cutoff(self):
        m = quality.measure(self.w(_noise()))
        self.assertNotIn("cutoff_hz", m)

    def test_brick_wall_is_detected(self):
        # lo que deja un MP3 de 128 inflado a WAV: nada arriba de ~16,5 kHz
        y = _noise()
        sos = signal.ellip(12, 0.1, 100, 16500, "lowpass", fs=SR, output="sos")
        y = signal.sosfiltfilt(sos, y, axis=0).astype(np.float32)
        m = quality.measure(self.w(y))
        self.assertIn("cutoff_hz", m)
        self.assertTrue(15800 <= m["cutoff_hz"] <= 17300, m["cutoff_hz"])
        s = quality.score(quality.inspect(self.paths[-1]), m)
        self.assertLess(s["score"], 6.5)
        self.assertIn("inflado", {i["key"] for i in s["items"]})

    def test_out_of_phase_bass(self):
        t = np.arange(int(20 * SR)) / SR
        bass = 0.4 * np.sin(2 * np.pi * 55 * t)
        y = np.stack([bass, -bass], axis=1).astype(np.float32)
        m = quality.measure(self.w(y))
        self.assertLess(m["corr_low"], -0.9)

    def test_clipping_counted(self):
        y = np.clip(_noise() * 4, -1, 1)
        m = quality.measure(self.w(y))
        self.assertGreater(m["clip_runs_min"], 100)

    def test_true_peak_above_sample_peak(self):
        # seno a fs/4 con fase de 45°: las muestras quedan en 0,707 del pico real
        n = int(5 * SR)
        s = np.sin(2 * np.pi * (SR / 4) * np.arange(n) / SR + np.pi / 4).astype(np.float32) * 0.9
        m = quality.measure(self.w(np.stack([s, s], axis=1), "FLOAT"))
        self.assertGreater(m["true_peak_db"], m["sample_peak_db"] + 2.5)

    def test_wav_float_header(self):
        p = self.w(_noise(6), "FLOAT")
        info = quality.inspect(p)
        self.assertTrue(info["float"])
        s = quality.score(info)
        self.assertLessEqual(s["score"], 4.0)
        self.assertIn("cdj", {i["key"] for i in s["items"]})


    def test_silent_wav_has_no_score(self):
        p = self.w(np.zeros(SR))
        res = quality.check_file(p)
        self.assertTrue(res["measure"]["silent"])
        self.assertEqual(res["measure"]["seconds"], 1)
        report = quality.score(res["info"], res["measure"])
        self.assertIsNone(report["score"])
        self.assertEqual([i["key"] for i in report["items"]], ["silent"])

    def test_nonfinite_samples_are_a_measurement_error(self):
        y = np.zeros(SR)
        y[0], y[1] = np.nan, np.inf
        with self.assertRaisesRegex(ValueError, "no finitas"):
            quality.measure(self.w(y, "FLOAT"))

    def test_wav_parser_can_supply_header_without_mutagen(self):
        p = self.w(np.zeros(SR))
        with patch("mutagen.File", return_value=None):
            info = quality.inspect(p)
        self.assertEqual(info["duration"], 1)
        self.assertEqual(info["sample_rate"], SR)


class QualityStorageTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = str(Path(tmp) / "test.wav")
        sf.write(self.path, np.zeros(SR), SR)
        self.c = sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(db.SCHEMA)
        self.c.execute("INSERT INTO tracks(id, path) VALUES (1, ?)", (self.path,))
        self.snapshot = quality._stat(self.path)
        self.info = quality.inspect(self.path)

    def row(self):
        return self.c.execute("SELECT * FROM track_quality WHERE track_id=1").fetchone()

    def test_empty_unreadable_and_truncated_wav(self):
        good = Path(self.path).read_bytes()
        short_fmt = b"RIFF" + struct.pack("<I", 16) + b"WAVEfmt " + struct.pack("<I", 2) + b"\x01\x00"
        for content in (b"", b"garbage", short_fmt, good[:-1]):
            with self.subTest(size=len(content)):
                Path(self.path).write_bytes(content)
                self.assertIsNone(quality.score(quality.inspect(self.path)))
                self.assertIsNone(quality.get(self.c, 1, self.path))
                with patch.object(quality, "measure") as measure:
                    res = quality.check_file(self.path)
                    measure.assert_not_called()
                self.assertTrue(res["info"]["invalid"])
                self.assertIsNone(res["measure"])
        Path(self.path).unlink()
        self.assertIsNone(quality.get(self.c, 1, self.path))
        with self.assertRaises(ValueError):
            quality.check_file(self.path)

    def test_invalid_is_reused_until_mtime_changes(self):
        Path(self.path).write_bytes(b"unreadable")
        self.assertIsNone(quality.get(self.c, 1, self.path))
        self.assertFalse(quality.needs_listen(self.c, 1, self.path))
        self.assertFalse(quality.needs_listen(self.c, 1, self.path, again=True))
        with patch.object(quality, "inspect", wraps=quality.inspect) as inspect:
            self.assertIsNone(quality.get(self.c, 1, self.path))
            inspect.assert_not_called()
            timestamp = self.row()["mtime"] + 1
            os.utime(self.path, (timestamp, timestamp))
            self.assertTrue(quality.needs_listen(self.c, 1, self.path))
            self.assertIsNone(quality.get(self.c, 1, self.path))
            inspect.assert_called_once_with(self.path)
        self.assertFalse(quality.needs_listen(self.c, 1, self.path))

    def test_provisional_upsert_keeps_current_full_measurement(self):
        res = quality.check_file(self.path)
        quality.save(self.c, 1, self.path, res["info"], res["measure"], expected=res["stat"])
        quality.save(self.c, 1, self.path, self.info, None, expected=self.snapshot)
        self.assertEqual(self.row()["full"], 1)
        self.assertIsNone(quality.get(self.c, 1, self.path)["score"])
        self.assertFalse(quality.needs_listen(self.c, 1, self.path))

    def test_changed_file_keeps_no_stale_measurement(self):
        # El reemplazo conserva el tamaño y cambia el mtime menos de dos segundos.
        res = quality.check_file(self.path)
        os.utime(self.path, (self.snapshot[1], self.snapshot[1] + 0.5))
        with self.assertRaisesRegex(ValueError, "cambió"):
            quality.save(self.c, 1, self.path, res["info"], res["measure"], expected=res["stat"])
        self.assertIsNone(self.row())

    def test_needs_listen_after_mtime_size_path_or_version_change(self):
        self.assertTrue(quality.needs_listen(self.c, 1, self.path))
        quality.save(self.c, 1, self.path, self.info, None, expected=self.snapshot)
        self.assertTrue(quality.needs_listen(self.c, 1, self.path))
        meas = {"lufs": -9}
        quality.save(self.c, 1, self.path, self.info, meas, expected=self.snapshot)
        self.assertFalse(quality.needs_listen(self.c, 1, self.path))
        alias = self.path + ".copy"
        os.link(self.path, alias)
        self.assertTrue(quality.needs_listen(self.c, 1, alias))
        with patch.object(quality, "QUALITY_VERSION", quality.QUALITY_VERSION + 1):
            self.assertTrue(quality.needs_listen(self.c, 1, self.path))
        os.utime(self.path, (self.snapshot[1], self.snapshot[1] + 0.5))
        self.assertTrue(quality.needs_listen(self.c, 1, self.path))
        quality.save(self.c, 1, self.path, self.info, meas, expected=quality._stat(self.path))
        sf.write(self.path, np.zeros(SR * 2), SR)
        self.assertTrue(quality.needs_listen(self.c, 1, self.path))
        self.assertTrue(quality.get(self.c, 1, self.path)["provisional"])
        self.assertEqual(self.row()["full"], 0)

    def test_nonfinite_measurement_cannot_be_saved(self):
        with self.assertRaises(ValueError):
            quality.save(self.c, 1, self.path, self.info, {"lufs": float("nan")}, expected=self.snapshot)
        self.assertIsNone(self.row())


class ScoreTest(unittest.TestCase):
    def test_partial_measurement_reports_the_time_limit(self):
        info = {"codec": "wav", "duration": 1470}
        meas = {"seconds": 1200, "lufs": -9}
        report = quality.score(info, meas)
        self.assertIn("Se midieron los primeros 20 minutos", [i["text"] for i in report["items"]])
        self.assertNotIn("partial", {i["key"] for i in quality.score({**info, "duration": 1200}, meas)["items"]})

    def test_examples(self):
        wav = quality.score({"codec": "wav", "sample_rate": 44100, "bits": 16, "kbps": 1411})
        flac = quality.score({"codec": "flac", "sample_rate": 44100, "bits": 16, "kbps": 900})
        mp3_320 = quality.score({"codec": "mp3", "sample_rate": 44100, "kbps": 320})
        mp3_192 = quality.score({"codec": "mp3", "sample_rate": 44100, "kbps": 192})
        mp3_128 = quality.score({"codec": "mp3", "sample_rate": 44100, "kbps": 128})
        self.assertEqual(wav["score"], 10.0)
        self.assertEqual(flac["score"], 9.9)
        self.assertEqual(mp3_320["score"], 8.8)
        self.assertEqual(mp3_192["score"], 7.0)
        self.assertEqual(mp3_128["score"], 5.5)
        self.assertTrue(all(s["provisional"] for s in (wav, flac, mp3_320)))

    def test_fake_320(self):
        s = quality.score(
            {"codec": "mp3", "sample_rate": 44100, "kbps": 320},
            {"cutoff_hz": 16800, "lufs": -8, "corr_low": 0.5},
        )
        self.assertEqual(s["score"], 5.5)
        reason = s["items"][0]
        self.assertEqual(reason["key"], "recodificado")
        self.assertEqual(reason["short"], "Parece un ~128 kbps recodificado")
        positives = {i["short"] for i in s["items"] if i["level"] == "ok" and i["delta"] == 0}
        self.assertIn("Volumen dentro del rango de club", positives)
        self.assertIn("Graves en fase", positives)
        self.assertFalse(s["provisional"])

    def test_file_positives_and_provisional_short_texts(self):
        s = quality.score({"codec": "flac", "sample_rate": 44100, "bits": 16})
        self.assertEqual(s["score"], 9.9)
        self.assertTrue(s["provisional"])
        self.assertEqual(
            {i["key"]: i["short"] for i in s["items"]},
            {
                "cdj_flac": "No carga en CDJ viejos · en AIFF o WAV sí",
                "fuente": "Formato sin pérdida",
                "hz": "Muestreo estándar",
                "provisional": "Sin analizar",
            },
        )

    def test_compatibility_short_texts_are_plain(self):
        alac = quality.score({"codec": "alac", "sample_rate": 44100, "bits": 16})
        self.assertEqual({i["key"]: i["short"] for i in alac["items"]}["cdj_flac"], "No carga en CDJ viejos · en AIFF o WAV sí")
        hi = quality.score({"codec": "wav", "sample_rate": 96000, "bits": 24})
        self.assertEqual({i["key"]: i["short"] for i in hi["items"]}["cdj_hz"], "No carga en CDJ viejos · a 44,1 kHz sí")
        for sample in (alac, hi):
            for item in sample["items"]:
                if item["level"] in ("warn", "bad"):
                    self.assertLessEqual(len(item["short"]), 50, item["short"])

    def test_phase_positive_requires_a_measurement(self):
        info = {"codec": "mp3", "kbps": 320}
        for measure in (None, {"lufs": -8}, {"corr_low": None}, {"corr_low": 0.49}):
            with self.subTest(measure=measure):
                items = quality.score(info, measure)["items"]
                self.assertFalse(any(i["key"] == "fase" and i["level"] == "ok" for i in items))

    def test_short_problem_texts(self):
        s = quality.score(
            {"codec": "mp3", "kbps": 128, "vbr": True},
            {"lufs": -15, "clip_runs_min": 700, "corr_low": -0.1},
        )
        self.assertEqual(s["score"], 2.8)
        self.assertEqual(
            {i["key"]: i["short"] for i in s["items"]},
            {"bitrate": "MP3 ~128 kbps", "lufs": "Volumen bajo", "fase": "Graves en contrafase", "clip": "Saturado"},
        )

    def test_not_for_cdj(self):
        self.assertLessEqual(quality.score({"codec": "vorbis", "sample_rate": 44100, "kbps": 320})["score"], 3.0)
        self.assertLessEqual(quality.score({"codec": "wav", "sample_rate": 192000, "bits": 24})["score"], 4.0)
        hi = quality.score({"codec": "wav", "sample_rate": 96000, "bits": 24})
        self.assertIn("cdj_hz", {i["key"] for i in hi["items"]})

    def test_low_sample_rate(self):
        self.assertLessEqual(quality.score({"codec": "mp3", "sample_rate": 22050, "kbps": 64})["score"], 2.5)

    def test_cutoff_tiers(self):
        self.assertEqual(quality.kbps_from_cutoff(16800), 128)
        self.assertEqual(quality.kbps_from_cutoff(19000), 192)
        self.assertEqual(quality.kbps_from_cutoff(19600), 256)
        self.assertEqual(quality.kbps_from_cutoff(20300), 320)
        self.assertIsNone(quality.kbps_from_cutoff(21500))   # filtro de un cambio de frecuencia, no un MP3


if __name__ == "__main__":
    unittest.main()
