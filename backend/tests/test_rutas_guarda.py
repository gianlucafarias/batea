"""Ninguna ruta entra a la base con barras invertidas ni con la letra de unidad en minúscula (etapa 2 de Windows, bloque B).

La parte del sistema de archivos corre en el sistema donde se ejecuta (en Windows CI es el caso real: `os.walk` devuelve `\\`).
La parte de rutas de otros programas fuerza el modo Windows y corre en cualquier sistema.
"""
import os
import re
import sys
import tempfile
import unicodedata
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from batea import config, db, discover, jobs, nowplaying, plataforma, rutas
from batea.sources.base import SourceDump, SrcTrack
from batea.sources.importer import import_dump

COLUMNAS = (("tracks", "path"), ("found_files", "path"), ("ignored_folders", "path"))


class GuardaTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        db.init()

    def rutas_guardadas(self, c):
        return {(t, col): [r[0] for r in c.execute(f"SELECT {col} FROM {t} WHERE {col} IS NOT NULL")] for t, col in COLUMNAS}

    def comprobar_formato(self, c):
        for (tabla, col), valores in self.rutas_guardadas(c).items():
            for v in valores:
                self.assertNotIn("\\", v, f"{tabla}.{col}: {v}")
                self.assertIsNone(re.match(r"^[a-z]:", v), f"{tabla}.{col}: {v}")

    def audio(self, carpeta, nombre, segundos=25):
        ruta = carpeta / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(ruta), "wb") as w:
            w.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
            w.writeframes(bytes(8000 * segundos))
        return ruta

    def test_discover_sobre_arbol_real_con_nombres_nfc_y_nfd(self):
        arbol = self.root / "Música"
        nombres = [unicodedata.normalize("NFC", "Canción uno.wav"), unicodedata.normalize("NFD", "Canción dos.wav"),
                   "Sub carpeta/Tema ñ.wav"]
        for n in nombres:
            self.audio(arbol, n)
        reales = {os.path.join(d, f) for d, _, fs in os.walk(arbol) for f in fs}
        discover.run(jobs.Job("test", "discover", "x"), [str(arbol)])
        with db.conn() as c:
            guardadas = self.rutas_guardadas(c)
            self.comprobar_formato(c)
        pistas = guardadas[("tracks", "path")]
        self.assertEqual(len(pistas), len(reales))
        for p in pistas:
            self.assertTrue(os.path.exists(p), p)                 # lo que se guardó se puede abrir
        if sys.platform == "win32":
            # NTFS distingue NFC de NFD: se guarda el nombre que devolvió el sistema, sin convertir
            self.assertEqual(sorted(os.path.basename(p) for p in pistas), sorted(os.path.basename(p) for p in reales))
        self.assertEqual(sorted(guardadas[("found_files", "path")]), sorted(pistas))

    def test_ignorar_y_volver_a_traer_con_la_ruta_nativa(self):
        arbol = self.root / "Descargas"
        self.audio(arbol, "Tema.wav")
        discover.run(jobs.Job("test", "discover", "x"), [str(arbol)])
        with db.conn() as c:
            discover.ignore(c, str(arbol) + os.sep)                # el selector entrega la ruta nativa
            self.comprobar_formato(c)
            self.assertEqual(self.rutas_guardadas(c)[("ignored_folders", "path")], [rutas.guardar(str(arbol))])
            discover.unignore(c, str(arbol))
            self.assertEqual(self.rutas_guardadas(c)[("ignored_folders", "path")], [])

    def test_la_misma_ruta_con_barras_distintas_es_un_tema(self):
        with patch.object(plataforma, "ES_WINDOWS", True), db.conn() as c:
            discover.init(c)
            a = discover._insert_local(c, "D:\\Música\\Techno\\uno.mp3", 130)
            b = discover._insert_local(c, "D:/Música/Techno/uno.mp3", 130)
            d = discover._insert_local(c, "d:\\Música\\Techno\\uno.mp3", 130)
            self.assertEqual((a, b, d), (a, a, a))
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0], 1)
            self.comprobar_formato(c)

    def test_importacion_estilo_rekordbox_y_otros_programas(self):
        with patch.object(plataforma, "ES_WINDOWS", True), db.conn() as c:
            discover.init(c)
            for i, ruta in enumerate(("D:/Música/Uno.mp3", "D:/Música/Dos.mp3")):    # como los deja rbsync
                c.execute("INSERT INTO tracks(path, source, rb_id) VALUES (?, 'rekordbox', ?)", (rutas.guardar(ruta), str(i)))
            pistas = [SrcTrack(ext_id="a", path="d:\\Música\\Uno.mp3", title="Uno"),
                      SrcTrack(ext_id="b", path="\\\\?\\D:\\Música\\Dos.mp3", title="Dos"),
                      SrcTrack(ext_id="c", path="e:\\Nueva\\Tres.mp3", title="Tres")]
            import_dump(c, SourceDump(kind="traktor", tracks=pistas))
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT path FROM tracks")),
                             ["D:/Música/Dos.mp3", "D:/Música/Uno.mp3", "E:/Nueva/Tres.mp3"])
            self.comprobar_formato(c)

    def test_nowplaying_con_ruta_de_psutil(self):
        with patch.object(plataforma, "ES_WINDOWS", True), db.conn() as c:
            discover.init(c)
            tid = c.execute("INSERT INTO tracks(path, source) VALUES ('D:/Música/Uno.mp3', 'rekordbox')").lastrowid
            with patch.object(plataforma, "rutas_abiertas", return_value=["\\\\?\\D:\\Música\\Uno.mp3"]):
                abiertos = nowplaying.open_audio_files(1)
            self.assertEqual(abiertos, ["D:/Música/Uno.mp3"])
            self.assertEqual(nowplaying._track_for_path(c, "D:\\Música\\Uno.mp3"), tid)
            self.assertEqual(nowplaying._track_for_path(c, abiertos[0]), tid)


if __name__ == "__main__":
    unittest.main()
