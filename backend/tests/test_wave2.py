"""wave2: formato, pico/RMS por banda, niveles, endpoint y re-análisis de a poco (sin arrancar nada solo)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from batea import analysis, wave2


def tone(sr, secs, f, amp):
    t = np.arange(int(sr * secs)) / sr
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)


class FormatTests(unittest.TestCase):
    def test_bandas_pico_y_rms(self):
        sr = 44100
        # 1 s de 80 Hz a 0,5 y 1 s de 8 kHz a 0,25
        x = np.concatenate([tone(sr, 1, 80, 0.5), tone(sr, 1, 8000, 0.25)])
        w = wave2.parse(wave2.from_audio(x, sr))
        base = w["levels"][0]
        self.assertEqual(base["hz"], 150.0)
        self.assertEqual(len(base["data"]), 300)
        lo_part, hi_part = base["data"][20:130], base["data"][170:280]
        pk = lambda d, k: float(wave2.dequantize(d[:, k]).max())
        self.assertAlmostEqual(pk(lo_part, 0), 0.5, delta=0.06)
        self.assertLess(pk(lo_part, 2), 0.02)                                   # los graves no pintan agudos
        self.assertAlmostEqual(pk(hi_part, 2), 0.25, delta=0.04)
        self.assertLess(pk(hi_part, 0), 0.02)
        rms = float(np.median(wave2.dequantize(lo_part[:, 3])))
        self.assertAlmostEqual(rms, 0.5 / np.sqrt(2), delta=0.05)               # RMS de una senoide = pico / raíz de 2

    def test_niveles_y_nivel_suelto(self):
        sr = 22050
        x = tone(sr, 6, 60, 0.4)
        blob = wave2.from_audio(x, sr)
        w = wave2.parse(blob)
        self.assertEqual([len(l["data"]) for l in w["levels"]], [900, 225, 57, 15])
        self.assertEqual([round(l["hz"], 2) for l in w["levels"]], [150.0, 37.5, 9.38, 2.34])
        one = wave2.parse(wave2.single_level(blob, 2))
        self.assertEqual(len(one["levels"]), 1)
        self.assertEqual(one["levels"][0]["hz"], 150.0 / 16)
        self.assertTrue((one["levels"][0]["data"] == w["levels"][2]["data"]).all())
        with self.assertRaises(ValueError):
            wave2.single_level(blob, 9)

    def test_pwv5(self):
        h = np.array([0.0, 0.5, 1.0], dtype=np.float32)
        b = np.array([[1, 0, 0], [0, 1, 0], [1, 1, 1]], dtype=np.float32)
        w = wave2.parse(wave2.from_pwv5(h, b))
        self.assertEqual(w["flags"], wave2.FLAG_REKORDBOX | wave2.FLAG_RMS_COPIED)
        d = w["levels"][0]["data"]
        self.assertEqual(list(d[0, :3]), [0, 0, 0])
        self.assertTrue((d[:, :3] == d[:, 3:]).all())
        self.assertEqual(d[2, 0], 255)

    def test_tamano_de_un_tema_de_6_minutos(self):
        x = np.zeros(22050 * 360, dtype=np.float32)
        n = len(wave2.from_audio(x, 22050))
        self.assertLess(n, 450_000)          # ~432 KB: 54 000 columnas × 6 bytes × 4/3 de los niveles


class EndpointTests(unittest.TestCase):
    def setUp(self):
        from batea import config, db
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(mock.patch.object(config, "CACHE_DIR", self.root / "cache"))
        self.enterContext(mock.patch.object(config, "ensure_dirs"))
        db.init()
        with mock.patch.object(db, "init"):
            from batea import api
        self.api, self.db = api, db
        with db.conn() as c:
            c.execute("INSERT INTO tracks(id, source, path) VALUES (1, 'local', '/x.mp3')")

    def test_sirve_el_archivo_con_etag_nivel_y_304(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as e:
            self.api.wave2_data(1)
        self.assertEqual(e.exception.status_code, 404)             # tema anterior: sin wave2
        blob = wave2.from_audio(tone(22050, 4, 60, 0.4), 22050)
        analysis.wave2_cache(1).write_bytes(blob)
        r = self.api.wave2_data(1)
        self.assertEqual((r.media_type, r.body), ("application/octet-stream", blob))
        etag = r.headers["etag"]
        self.assertEqual(r.headers["cache-control"], "private, no-cache")
        self.assertEqual(self.api.wave2_data(1, if_none_match=etag).status_code, 304)
        lv = wave2.parse(self.api.wave2_data(1, level=1).body)
        self.assertEqual((len(lv["levels"]), lv["levels"][0]["hz"]), (1, 37.5))
        with self.assertRaises(HTTPException) as e:
            self.api.wave2_data(1, level=7)
        self.assertEqual(e.exception.status_code, 400)
        self.assertNotEqual(self.api.wave2_data(1, level=1).headers["etag"], etag)

    def test_el_viejo_waveform_sigue_igual(self):
        import json
        analysis.waveform_cache(1).write_text(json.dumps({"duration": 4, "h": [1], "low": [1], "mid": [1], "high": [1]}))
        self.assertEqual(self.api.waveform(1)["h"], [1])


class GradualTests(unittest.TestCase):
    def test_subir_la_version_no_ofrece_ni_encola_nada(self):
        self.assertGreater(analysis.ANALYSIS_VERSION, analysis.OUTDATED_BELOW)
        with mock.patch.object(analysis, "enqueue") as enq:
            import batea.api  # noqa: F401  (importarlo no arranca nada)
            enq.assert_not_called()
        from batea import jobs
        self.assertIsNone(jobs.running("reanalyze"))

    def test_recorre_de_a_uno_y_se_puede_frenar(self):
        from batea import jobs
        from tests.test_export import make_db, add_track

        c = make_db()
        with tempfile.TemporaryDirectory() as tmp:
            ids = []
            for i in range(3):
                p = Path(tmp) / f"{i}.mp3"
                p.write_bytes(b"x")
                t = add_track(c, str(p), f"T{i}", "X")
                c.execute("UPDATE tracks SET source='local', analyzed='audio', analysis_ver=2, hidden=0 WHERE id=?", (t,))
                ids.append(t)
            seen = []

            class Q:
                status, result = "done", {}
                id = "q"

            def fake_enqueue(paths, kind="music", ids=None, **kw):
                seen.append((paths, ids))
                c.execute("UPDATE tracks SET analysis_ver=? WHERE id=?", (analysis.ANALYSIS_VERSION, ids[0]))
                return Q()

            class Ctx:
                def __enter__(s): return c
                def __exit__(s, *a): return False

            job = jobs.Job(id="x", kind="reanalyze", label="")
            with mock.patch.object(analysis.db, "conn", lambda: Ctx()), mock.patch.object(analysis, "enqueue", fake_enqueue), \
                    mock.patch.object(analysis, "GRADUAL_REST", 0):
                res = analysis._gradual(job, 2)
            self.assertEqual(res["reanalizados"], 2)
            self.assertEqual([i for _, i in seen], [[ids[0]], [ids[1]]])      # de a uno y respetando el límite
            job2 = jobs.Job(id="y", kind="reanalyze", label="", cancelled=True)
            with mock.patch.object(analysis.db, "conn", lambda: Ctx()), mock.patch.object(analysis, "enqueue", fake_enqueue):
                self.assertEqual(analysis._gradual(job2, None)["reanalizados"], 0)   # detenido: no encola nada


if __name__ == "__main__":
    unittest.main()
