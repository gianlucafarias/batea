"""Línea de tiempo en Windows (timeline.py): la de Edge/WebView2, que decodifica igual que FFmpeg.

Los valores esperados salen de las medidas del paso 1 en Edge real (docs/windows-etapa3.md, «Medidas del paso 1»): recorte de
libsndfile→Edge por clase de MP3. El archivo VBRI de esa medición era sintético: su fila está marcada A VERIFICAR.
Las cabeceras son sintéticas (mp3_head de test_timeline); el modo se fuerza con `plataforma.ES_WINDOWS`, así corre igual en Mac."""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from batea import plataforma, timeline
from tests.test_export import add_track, make_db
from tests.test_timeline import mp3_head


def vbri_head(rate: int = 0) -> bytes:
    """Cuadro de Fraunhofer: 'VBRI' en el byte 36 del cuadro (4 de cabecera + 32)."""
    h = bytearray(mp3_head(None, info=False, rate=rate))
    h[4 + 32:4 + 36] = b"VBRI"
    return bytes(h)


# (clase, primeros bytes, recorte libsndfile→Edge en muestras nativas): igual a 44,1 y a 48 kHz
CLASES = [
    ("sin cuadro Xing/Info", mp3_head(None, info=False), 0),
    ("Info sin encoder", mp3_head(None), -529),
    ("Info LAME", mp3_head(b"LAME3.100"), 0),
    ("Info Lame (minúscula)", mp3_head(b"Lame3.97"), -1105),
    ("Info Lavc", mp3_head(b"Lavc60.31"), 0),
    ("Info Lavf", mp3_head(b"Lavf58.76"), 0),
    ("VBRI (A VERIFICAR: archivo sintético)", vbri_head(), 1152),
]


class WindowsTests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(plataforma, "ES_WINDOWS", True)
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def archivo(self, head: bytes, nombre: str = "a.mp3") -> str:
        self.n += 1
        p = Path(self.tmp.name) / f"{self.n}_{nombre}"
        p.write_bytes(head)
        return str(p)

    def test_recorte_de_libsndfile_por_clase(self):
        for clase, head, esperado in CLASES:
            with self.subTest(clase):
                self.assertEqual(timeline.decode_trim_samples(self.archivo(head), 44100, "librosa"), esperado)

    def test_recorte_a_48_khz_y_a_otra_tasa(self):
        # a 48 kHz el recorte nativo es el mismo número; al sr de salida se reescala
        for clase, head, esperado in CLASES:
            if clase.startswith("VBRI"):
                head = vbri_head(rate=1)
            else:
                head = head[:2] + bytes([head[2] | 0x04]) + head[3:]     # índice de tasa 1 = 48 kHz
            with self.subTest(clase):
                self.assertEqual(timeline.decode_trim_samples(self.archivo(head), 48000, "librosa"), esperado)
        self.assertEqual(timeline.decode_trim_samples(self.archivo(CLASES[1][1]), 22050, "librosa"), round(-529 / 2))

    def test_essentia_ya_esta_en_la_linea_de_edge(self):
        for clase, head, _ in CLASES:
            with self.subTest(clase):
                self.assertEqual(timeline.decode_trim_samples(self.archivo(head), 44100, "essentia"), 0)

    def test_lo_que_no_es_mp3_o_no_se_entiende_no_se_toca(self):
        self.assertEqual(timeline.decode_trim_samples(self.archivo(CLASES[1][1], "a.flac"), 44100, "librosa"), 0)
        self.assertEqual(timeline.decode_trim_samples(str(Path(self.tmp.name) / "nada.mp3"), 44100, "librosa"), 0)
        self.assertEqual(timeline.decode_trim_samples(self.archivo(b"no es un mp3" * 50), 44100, "librosa"), 0)

    def test_rb_offset_es_la_definicion_1(self):
        # rekordbox no descarta nada; Edge descarta lo mismo que FFmpeg: sin el término del decodificador
        samples = lambda head: round(timeline.mp3_offset_ms(head) / 1000 * 44100)
        self.assertEqual(samples(mp3_head(b"LAME3.99r")), 1152 + 576 + 529)
        self.assertEqual(samples(mp3_head(b"Lavc60.31")), 1152)
        self.assertEqual(samples(mp3_head(b"Lavf58.76")), 1152)
        self.assertEqual(samples(mp3_head(None)), 1152)                      # Info sin encoder
        self.assertEqual(samples(mp3_head(b"Lame3.97")), 1152)               # «Lame» minúscula: FFmpeg no lee el retardo
        self.assertEqual(timeline.mp3_offset_ms(mp3_head(None, info=False)), 0.0)    # sin cuadro: 0
        self.assertEqual(samples(vbri_head()), 1152)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"LAME3.99r")), 51.18, places=2)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"Lavc60.31", rate=1)), 24.0, places=2)
        self.assertEqual(timeline.mp3_offset_ms(b"no es un mp3" * 50), 0.0)

    def test_compute_offset_ms(self):
        self.assertAlmostEqual(timeline.compute_offset_ms(self.archivo(mp3_head(b"Lavc60.31"))), 26.12, places=2)
        self.assertEqual(timeline.compute_offset_ms(self.archivo(mp3_head(None, info=False))), 0.0)
        self.assertEqual(timeline.compute_offset_ms(self.archivo(mp3_head(None), "a.flac")), 0.0)
        self.assertIsNone(timeline.compute_offset_ms(str(Path(self.tmp.name) / "nada.mp3")))

    def test_version_propia(self):
        self.assertEqual(timeline.offset_version(), timeline.OFFSET_VERSION_WINDOWS)
        self.assertNotEqual(timeline.OFFSET_VERSION_WINDOWS, timeline.OFFSET_VERSION)
        with mock.patch.object(plataforma, "ES_WINDOWS", False):
            self.assertEqual(timeline.offset_version(), 2)

    def test_un_valor_de_la_otra_plataforma_se_recalcula(self):
        c = make_db()
        t = add_track(c, self.archivo(mp3_head(b"Lavc60.31")), "A", "X")
        c.execute("UPDATE tracks SET rb_offset_ms=?, rb_offset_ver=? WHERE id=?", (99.0, timeline.OFFSET_VERSION, t))   # lo dejó Mac
        self.assertAlmostEqual(timeline.offset_ms(c, t), 26.12, places=2)
        self.assertEqual(c.execute("SELECT rb_offset_ver FROM tracks WHERE id=?", (t,)).fetchone()[0], timeline.OFFSET_VERSION_WINDOWS)
        self.assertAlmostEqual(timeline.offset_ms(c, t), 26.12, places=2)                                            # ya vigente

    def test_migracion_sin_archivo_no_inventa_los_529_de_mac(self):
        c = make_db()
        t = add_track(c, "/Volumes/NoMontado/x.mp3", "A", "X")
        c.execute("UPDATE tracks SET rb_offset_ms=0.0 WHERE id=?", (t,))
        timeline.migrate_offsets(c)
        row = c.execute("SELECT rb_offset_ms, rb_offset_ver FROM tracks WHERE id=?", (t,)).fetchone()
        self.assertEqual(tuple(row), (0.0, None))          # se queda como estaba y a recalcular cuando aparezca el archivo

    def test_recortar(self):
        a = np.arange(5, dtype=np.float32)
        self.assertEqual(timeline.recortar(a, 2).tolist(), [2, 3, 4])
        self.assertEqual(timeline.recortar(a, 0).tolist(), [0, 1, 2, 3, 4])
        r = timeline.recortar(a, -3)
        self.assertEqual(r.tolist(), [0, 0, 0, 0, 1, 2, 3, 4])
        self.assertEqual(r.dtype, np.float32)


class LoadTests(unittest.TestCase):
    """analysis._load rellena con ceros cuando el recorte es negativo (solo Windows) y sigue recortando cuando es positivo."""

    def load(self, head: bytes, y: np.ndarray, windows: bool):
        from batea import analysis
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.mp3"
            p.write_bytes(head)
            with mock.patch.object(plataforma, "ES_WINDOWS", windows), \
                    mock.patch.dict(sys.modules, {"essentia": None}), \
                    mock.patch("librosa.load", return_value=(y.copy(), analysis.SR)):     # essentia: None = ImportError, como en Windows
                return analysis._load(str(p)), timeline.decode_trim_samples(str(p), analysis.SR, "librosa")

    def test_recorte_negativo_agrega_ceros_al_principio(self):
        y = np.arange(1, 22051, dtype=np.float32)
        for head in (mp3_head(None), mp3_head(b"Lame3.97")):
            (out, a44), n = self.load(head, y, True)
            self.assertLess(n, 0)
            self.assertIsNone(a44)
            self.assertEqual(len(out), len(y) - n)
            self.assertTrue((out[:-n] == 0).all())
            self.assertEqual(out[-n:].tolist(), y.tolist())

    def test_recorte_positivo_de_vbri_saca_muestras(self):
        y = np.arange(22050, dtype=np.float32)
        (out, _), n = self.load(vbri_head(), y, True)
        self.assertEqual(n, 576)
        self.assertEqual(out.tolist(), y[576:].tolist())

    def test_en_mac_el_mismo_archivo_no_agrega_ceros(self):
        y = np.arange(1, 22051, dtype=np.float32)
        (out, _), n = self.load(mp3_head(None), y, False)
        self.assertEqual(n, 0)
        self.assertEqual(out.tolist(), y.tolist())
        (out, _), n = self.load(mp3_head(None, info=False), y, False)
        self.assertEqual((n, len(out)), (264, len(y) - 264))


if __name__ == "__main__":
    unittest.main()
