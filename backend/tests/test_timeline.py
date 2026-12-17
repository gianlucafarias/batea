"""Línea de tiempo de rekordbox vs Batea en MP3 (timeline.py): cálculo del desfase y conversión en las dos direcciones."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from unittest import mock

from batea import anlz, cues, export_rekordbox, plataforma, timeline
from tests.test_cues import RB_XML
from tests.test_export import add_crate, add_track, make_db

_mac = mock.patch.object(plataforma, "ES_WINDOWS", False)


def setUpModule():          # estas pruebas son de la línea de AudioToolbox (Mac): en el runner de Windows también valen esos números
    _mac.start()


def tearDownModule():
    _mac.stop()


def mp3_head(encoder: bytes | None, delay: int = 576, *, info: bool = True, id3: int = 0, mono: bool = False, rate: int = 0, mpeg2: bool = False) -> bytes:
    """Los primeros bytes de un MP3 MPEG-1 Layer III 44,1 kHz: [ID3] + cuadro con (o sin) Xing/Info y tag LAME."""
    out = b""
    if id3:
        out += b"ID3\x03\x00\x00" + bytes([(id3 >> 21) & 127, (id3 >> 14) & 127, (id3 >> 7) & 127, id3 & 127]) + bytes(id3)
    side = (9 if mono else 17) if mpeg2 else (17 if mono else 32)
    out += bytes([0xFF, 0xF3 if mpeg2 else 0xFB, 0x90 | (rate << 2), 0xC0 if mono else 0x00]) + bytes(side)
    if info:
        out += b"Info" + (15).to_bytes(4, "big") + bytes(4 + 4 + 100 + 4)
        if encoder:
            out += encoder.ljust(9, b" ") + bytes(12) + ((delay << 12) | 1000).to_bytes(3, "big")
    return out + bytes(4000)


class OffsetTests(unittest.TestCase):
    """rb_offset_ms = t_rekordbox - t_WebKit (AudioToolbox). Antes se medía contra Essentia/ffmpeg; la diferencia (`lag`) se midió con
    afconvert en 3 archivos por clase (ver timeline.py): sin cuadro Xing/Info +529 muestras, "Lame" +retardo+529, el resto 0."""

    def test_formula(self):
        samples = lambda ms: round(ms / 1000 * 44100)
        self.assertEqual(samples(timeline.mp3_offset_ms(mp3_head(b"LAME3.99r"))), 1152 + 576 + 529)      # cuadro Info + retardo
        self.assertEqual(samples(timeline.mp3_offset_ms(mp3_head(b"LAME3.100", id3=2156))), 2257)        # el ID3 no cambia nada
        self.assertEqual(samples(timeline.mp3_offset_ms(mp3_head(b"Lavc60.31"))), 1152)                 # Lavc/Lavf: solo el cuadro Info
        self.assertEqual(samples(timeline.mp3_offset_ms(mp3_head(b"Lavf58.76"))), 1152)
        self.assertEqual(samples(timeline.mp3_offset_ms(mp3_head(None))), 1152 + 529)                   # Info sin tag de encoder: cuadro + 529
        self.assertEqual(samples(timeline.mp3_offset_ms(mp3_head(b"Lame3.97"))), 1152 + 576 + 529)      # "Lame" minúscula: Essentia no lo lee, AudioToolbox sí
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"LAME3.99r")), 51.18, places=2)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"Lavc60.31")), 26.12, places=2)

    def test_a_48_khz_y_en_mpeg2(self):
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"Lavc60.31", rate=1)), 24.0, places=2)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"LAME3.100", rate=1)), (1152 + 576 + 529) / 48000 * 1000, places=2)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(None, info=False, rate=1)), 529 / 48000 * 1000, places=3)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"Lavc60.31", rate=0, mpeg2=True)), 576 / 22050 * 1000, places=2)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(b"Lavc60.31", rate=1, mono=True)), 24.0, places=2)

    def test_sin_cuadro_xing_son_529_muestras(self):
        # el caso de "Franky Rizardo - Shinjuku": sin Xing/Info ni LAME, AudioToolbox arranca 529 muestras (12,0 ms) antes que Essentia
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(None, info=False)), 12.0, places=1)
        self.assertAlmostEqual(timeline.mp3_offset_ms(mp3_head(None, info=False, id3=300)), 12.0, places=1)
        self.assertEqual(timeline.mp3_offset_ms(b"no es un mp3" * 50), 0.0)

    def test_recorte_del_decodificador_del_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            def f(name, head):
                p = Path(tmp) / name
                p.write_bytes(head)
                return str(p)
            trim = lambda path, sr=44100, dec="essentia": timeline.decode_trim_samples(path, sr, dec)
            self.assertEqual(trim(f("a.mp3", mp3_head(None, info=False))), 529)
            self.assertEqual(trim(f("b.mp3", mp3_head(None, info=False, rate=1))), 486)               # 529 a 48 kHz = 486 a 44,1
            self.assertEqual(trim(f("c.mp3", mp3_head(None, info=False)), 22050), 264)                 # al sr del audio de grilla
            self.assertEqual(trim(f("d.mp3", mp3_head(b"Lavc60.31"))), 0)
            self.assertEqual(trim(f("e.mp3", mp3_head(b"LAME3.99r"))), 0)
            self.assertEqual(trim(f("f.mp3", mp3_head(b"Lame3.97"))), 1105)
            self.assertEqual(trim(f("g.mp3", mp3_head(None))), 529)
            self.assertEqual(trim(f("h.flac", mp3_head(None, info=False))), 0)
            self.assertEqual(trim(str(Path(tmp) / "nada.mp3")), 0)
            # librosa (soundfile/mpg123) solo difiere en los MP3 sin ningún cuadro Xing/Info
            self.assertEqual(trim(f("a.mp3", mp3_head(None, info=False)), 44100, "librosa"), 529)
            self.assertEqual(trim(f("f.mp3", mp3_head(b"Lame3.97")), 44100, "librosa"), 0)

    def test_load_recorta_el_principio(self):
        import sys
        import types
        from batea import analysis
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sin_tag.mp3"
            p.write_bytes(mp3_head(None, info=False))
            audio = np.arange(44100, dtype=np.float32)
            std = types.SimpleNamespace(MonoLoader=lambda **kw: (lambda: audio.copy()))
            ess = types.SimpleNamespace(log=types.SimpleNamespace(infoActive=True, warningActive=True), standard=std)
            saved = {k: sys.modules.get(k) for k in ("essentia", "essentia.standard")}
            sys.modules.update({"essentia": ess, "essentia.standard": std})   # (no patch.dict: restaurar sys.modules re-importa soxr y revienta)
            try:
                y, a44 = analysis._load(str(p))
                self.assertEqual(len(a44), 44100 - 529)
                self.assertEqual(float(a44[0]), 529.0)
                self.assertAlmostEqual(len(y) / analysis.SR, (44100 - 529) / 44100, places=2)
                q = Path(tmp) / "lavc.mp3"
                q.write_bytes(mp3_head(b"Lavc60.31"))
                self.assertEqual(len(analysis._load(str(q))[1]), 44100)
            finally:
                for k, v in saved.items():
                    if v is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = v

    def test_migracion_de_offsets_guardados(self):
        c = make_db()
        with tempfile.TemporaryDirectory() as tmp:
            sin_tag, lame = Path(tmp) / "a.mp3", Path(tmp) / "b.mp3"
            sin_tag.write_bytes(mp3_head(None, info=False))
            lame.write_bytes(mp3_head(b"LAME3.99r"))
            a, b = add_track(c, str(sin_tag), "A", "X"), add_track(c, str(lame), "B", "X")
            off = add_track(c, "/Volumes/NoMontado/off.mp3", "C", "X")       # disco desconectado, tenía 0 = MP3 sin cuadro
            off2 = add_track(c, "/Volumes/NoMontado/off2.mp3", "D", "X")      # desconectado con valor que no se puede reinterpretar
            for t, v in ((a, 0.0), (b, 51.18), (off, 0.0), (off2, 26.12)):
                c.execute("UPDATE tracks SET rb_offset_ms=? WHERE id=?", (v, t))
            timeline.migrate_offsets(c)
            get = lambda t: c.execute("SELECT rb_offset_ms FROM tracks WHERE id=?", (t,)).fetchone()[0]
            self.assertAlmostEqual(get(a), 12.0, places=1)
            self.assertAlmostEqual(get(b), 51.18, places=2)
            self.assertAlmostEqual(get(off), 12.0, places=1)
            self.assertAlmostEqual(get(off2), 26.12, places=2)

    def test_valor_viejo_de_disco_desconectado_se_recalcula_al_aparecer_el_archivo(self):
        c = make_db()
        c.execute("CREATE TABLE IF NOT EXISTS found_files (path TEXT PRIMARY KEY, size INTEGER, mtime REAL, duration REAL, state TEXT, ref_id INTEGER)")
        t = add_track(c, "/Volumes/NoMontado/x.mp3", "A", "X")
        c.execute("UPDATE tracks SET rb_offset_ms=0.0 WHERE id=?", (t,))      # guardado con la definición vieja
        timeline.migrate_offsets(c)
        row = lambda: tuple(c.execute("SELECT rb_offset_ms, rb_offset_ver FROM tracks WHERE id=?", (t,)).fetchone())
        self.assertAlmostEqual(row()[0], 12.0, places=1)                       # la estimación
        self.assertIsNone(row()[1])                                            # y queda marcado como a recalcular
        self.assertAlmostEqual(timeline.offset_ms(c, t), 12.0, places=1)       # sin archivo: se devuelve tal cual
        self.assertIsNone(row()[1])
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copia.mp3"
            copy.write_bytes(mp3_head(b"Lame3.97"))                            # en realidad es una "Lame": 51,2 ms
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', ?)", (str(copy), t))
            self.assertAlmostEqual(timeline.offset_ms(c, t), 51.18, places=2)
            self.assertEqual(row()[1], timeline.OFFSET_VERSION)
            copy.unlink()
            self.assertAlmostEqual(timeline.offset_ms(c, t), 51.18, places=2)  # ya vigente: no se vuelve a mirar

    def test_la_copia_define_el_desfase_si_el_original_esta_desconectado(self):
        c = make_db()
        c.execute("CREATE TABLE IF NOT EXISTS found_files (path TEXT PRIMARY KEY, size INTEGER, mtime REAL, duration REAL, state TEXT, ref_id INTEGER)")
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copia.mp3"
            copy.write_bytes(mp3_head(None, info=False))
            t = add_track(c, "/Volumes/NoMontado/original.mp3", "A", "X")
            self.assertIsNone(timeline.offset_ms(c, t))                                  # sin archivo: no se inventa ni se guarda
            self.assertIsNone(c.execute("SELECT rb_offset_ms FROM tracks WHERE id=?", (t,)).fetchone()[0])
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', ?)", (str(copy), t))
            self.assertAlmostEqual(timeline.offset_ms(c, t), 12.0, places=1)             # el de la copia, que es la que suena
            self.assertAlmostEqual(c.execute("SELECT rb_offset_ms FROM tracks WHERE id=?", (t,)).fetchone()[0], 12.0, places=1)

    def test_archivos_y_cache(self):
        c = make_db()
        with tempfile.TemporaryDirectory() as tmp:
            mp3 = Path(tmp) / "a.mp3"
            mp3.write_bytes(mp3_head(b"LAME3.99r", id3=500))
            flac = Path(tmp) / "b.flac"
            flac.write_bytes(mp3_head(b"LAME3.99r"))        # aunque tenga los mismos bytes: lo lossless es siempre 0
            a, b = add_track(c, str(mp3), "A", "X"), add_track(c, str(flac), "B", "X")
            gone = add_track(c, str(Path(tmp) / "nada.mp3"), "C", "X")
            self.assertAlmostEqual(timeline.offset_ms(c, a), 51.18, places=2)
            self.assertEqual(timeline.offset_ms(c, b), 0.0)
            self.assertIsNone(timeline.offset_ms(c, gone))                      # desconectado: no se inventa
            self.assertIsNone(c.execute("SELECT rb_offset_ms FROM tracks WHERE id=?", (gone,)).fetchone()[0])
            mp3.unlink()
            self.assertAlmostEqual(timeline.offset_ms(c, a), 51.18, places=2)   # ya cacheado

    def test_curvas(self):
        n = 300
        cv = anlz.Curves(150.0, np.arange(n, dtype=np.float32), np.zeros((n, 3), np.float32), np.array([0.5, 1.0]), np.array([0.5]))
        s = anlz.shift_curves(cv, 0.05118)
        self.assertEqual((len(s.height), float(s.height[0])), (n - 8, 8.0))
        self.assertAlmostEqual(float(s.beats[0]), 0.5 - 0.05118)
        self.assertIs(anlz.shift_curves(cv, 0.0), cv)


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.c = make_db()
        self.t = add_track(self.c, "/m/rb.mp3", "En rekordbox", "X", bpm=128, duration=300)
        self.c.execute("UPDATE tracks SET rb_id='1', rb_offset_ms=51.18 WHERE id=?", (self.t,))
        self.crate = add_crate(self.c, "Set", tracks=[self.t])
        xml = self.dir / "rb.xml"
        xml.write_text(RB_XML, encoding="utf-8")
        cues.import_rb_xml(self.c, xml)

    def tearDown(self):
        self.tmp.cleanup()

    def node(self):
        out = self.dir / "o.xml"
        export_rekordbox.export(self.c, [self.crate], False, out, with_cues=True)
        return ET.parse(out).getroot().find("COLLECTION")[0]

    def test_de_rekordbox_a_batea(self):
        source, mine = cues.effective(self.c, self.t)
        self.assertEqual(source, "rekordbox-xml")
        self.assertEqual([q["start_ms"] for q in mine], [15000 - 51.18, 30000 - 51.18, 60000 - 51.18])
        self.assertEqual(mine[2]["end_ms"], 68000 - 51.18)
        self.assertEqual([t["inizio"] for t in cues.xml_tempo(self.c, self.t)], ["0.199", "47.975"])      # 0.250 y 48.026 menos 51 ms
        self.assertEqual([t["inizio"] for t in cues.xml_tempo(self.c, self.t, raw=True)], ["0.250", "48.026"])
        self.assertEqual(cues.pqtz_segments(None), [])

    def test_lo_de_rekordbox_sale_tal_cual(self):
        orig = ET.fromstring(RB_XML).find("COLLECTION")[0]
        node = self.node()
        self.assertEqual([t.attrib for t in node.findall("TEMPO")], [t.attrib for t in orig.findall("TEMPO")])
        self.assertEqual([m.attrib for m in node.findall("POSITION_MARK")], [m.attrib for m in orig.findall("POSITION_MARK")])

    def test_lo_de_batea_sale_en_la_linea_de_rekordbox(self):
        cues.save_user(self.c, self.t, [{"kind": "hot", "slot": 0, "start_ms": 10000}, {"kind": "loop", "slot": 1, "start_ms": 20000, "end_ms": 24000}])
        cues.save_user_grid(self.c, self.t, 0.100, 120.0, 1)
        node = self.node()
        self.assertEqual([(m.attrib["Start"], m.attrib.get("End")) for m in node.findall("POSITION_MARK")],
                         [("10.051", None), ("20.051", "24.051")])
        (tp,) = node.findall("TEMPO")
        self.assertEqual((tp.attrib["Inizio"], tp.attrib["Battito"]), ("0.151", "1"))
        # un Inizio de Batea justo antes de cero: en la línea de rekordbox ya es >= 0 y sigue siendo el primer beat
        cues.save_user_grid(self.c, self.t, 0.0, 120.0, 3)
        (tp,) = self.node().findall("TEMPO")
        self.assertEqual((tp.attrib["Inizio"], tp.attrib["Battito"]), ("0.051", "3"))

    def test_sin_desfase_nada_cambia(self):
        for off in (0.0, None):
            self.c.execute("UPDATE tracks SET rb_offset_ms=? WHERE id=?", (off, self.t))
            self.assertEqual([q["start_ms"] for q in cues.effective(self.c, self.t)[1]], [15000.0, 30000.0, 60000.0])
        cues.save_user(self.c, self.t, [{"kind": "memory", "start_ms": 10000}])
        self.assertEqual(self.node().find("POSITION_MARK").attrib["Start"], "10.000")


if __name__ == "__main__":
    unittest.main()
