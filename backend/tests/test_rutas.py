"""rutas.py: cómo se guardan y se comparan las rutas (etapa 2 de Windows, bloque B).

Las dos formas se prueban en cualquier sistema: el sistema operativo se fuerza con `plataforma.ES_WINDOWS`, que `rutas` consulta
en cada llamada. Las pruebas de equivalencia de macOS copian la expresión que había antes en cada lugar que se cambió y exigen
que el código nuevo dé lo mismo con rutas de Mac (/Volumes, /Users, NFD, espacios, ñ).
"""
import ntpath
import sqlite3
import tempfile
import unicodedata
import unittest
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

from batea import config, db, discover, main, nowplaying, plataforma, rbsync, rutas
from batea.sources.base import SrcPlay, SrcTrack
from batea.sources.importer import import_dump
from batea.sources.base import SourceDump


def nfd(s):
    return unicodedata.normalize("NFD", s)


def nfc(s):
    return unicodedata.normalize("NFC", s)


def como(es_windows: bool):
    return patch.object(plataforma, "ES_WINDOWS", es_windows)


MAC = [
    "/Volumes/Música/Techno/Canción.mp3",
    nfd("/Volumes/Música/Techno/Canción.mp3"),
    "/Users/dj/Music/Tema con espacios.mp3",
    "/Volumes/X/ñandú/Tema ñ.mp3",
    nfd("/Volumes/X/ñandú/Tema ñ.mp3"),
    "/Volumes/SSD 1/a/B.MP3",
    "/m/Uno.mp3",
    "D:\\Música\\x.mp3",        # una ruta de Windows que llega a un Mac no se toca
    "/Volumes/X/",
]


class GuardarWindowsTest(unittest.TestCase):
    CASOS = [
        ("D:\\Música\\x.mp3", "D:/Música/x.mp3"),
        ("D:/Música/x.mp3", "D:/Música/x.mp3"),
        ("d:/Música/x.mp3", "D:/Música/x.mp3"),
        ("z:\\x", "Z:/x"),
        ("D:/a\\b/c.mp3", "D:/a/b/c.mp3"),
        ("D:\\\\a//b\\c.mp3", "D:/a/b/c.mp3"),
        ("D:\\x\\", "D:/x"),
        ("D:/x/", "D:/x"),
        ("\\\\?\\D:\\x\\y.mp3", "D:/x/y.mp3"),
        ("\\\\?\\d:\\x\\y.mp3", "D:/x/y.mp3"),
        ("//?/D:/x/y.mp3", "D:/x/y.mp3"),
        ("\\\\?\\UNC\\srv\\share\\x.mp3", "//srv/share/x.mp3"),
        ("\\\\srv\\share\\Música\\x.mp3", "//srv/share/Música/x.mp3"),
        ("//srv/share/x/", "//srv/share/x"),
        ("D:\\", "D:/"),
        ("D:/", "D:/"),
        ("d:\\", "D:/"),
        ("D:", "D:"),      # sin barra es «la carpeta actual en D»: no se inventa una raíz
        ("d:", "D:"),
        ("carpeta\\sub\\a.mp3", "carpeta/sub/a.mp3"),
        ("/Users/dj/a.mp3", "/Users/dj/a.mp3"),
        ("/", "/"),
        ("D:/Mayúsculas/Y/Minúsculas.MP3", "D:/Mayúsculas/Y/Minúsculas.MP3"),    # solo la letra de unidad cambia
    ]

    def test_tabla(self):
        with como(True):
            for entrada, esperado in self.CASOS:
                with self.subTest(entrada=entrada):
                    self.assertEqual(rutas.guardar(entrada), esperado)

    def test_vacio(self):
        with como(True):
            self.assertIsNone(rutas.guardar(None))
            self.assertEqual(rutas.guardar(""), "")

    def test_unicode_se_guarda_tal_cual(self):
        nombre = "D:\\Música\\Canción ñ.mp3"
        with como(True):
            self.assertEqual(rutas.guardar(nfd(nombre)), nfd("D:/Música/Canción ñ.mp3"))
            self.assertEqual(rutas.guardar(nfc(nombre)), nfc("D:/Música/Canción ñ.mp3"))
            self.assertNotEqual(rutas.guardar(nfd(nombre)), rutas.guardar(nfc(nombre)))

    def test_idempotente_y_acepta_rutas_de_pathlib(self):
        with como(True):
            for entrada, _ in self.CASOS:
                una = rutas.guardar(entrada)
                self.assertEqual(rutas.guardar(una), una, entrada)
            self.assertEqual(rutas.guardar(PureWindowsPath("d:\\x\\y.mp3")), "D:/x/y.mp3")

    def test_coincide_con_pathlib_de_windows(self):
        with como(True):
            for entrada in ("D:\\a\\b.mp3", "D:/a/b.mp3", "\\\\srv\\share\\a\\b.mp3"):
                self.assertEqual(rutas.guardar(entrada), PureWindowsPath(entrada).as_posix())

    def test_la_plataforma_se_consulta_en_cada_llamada(self):
        entrada = "D:\\a\\b.mp3"
        with como(False):
            self.assertEqual(rutas.guardar(entrada), entrada)
        with como(True):
            self.assertEqual(rutas.guardar(entrada), "D:/a/b.mp3")
        with como(False):
            self.assertEqual(rutas.guardar(entrada), entrada)


class ClaveTest(unittest.TestCase):
    def test_windows_unifica_formas(self):
        grupos = [
            ["D:\\Música\\X.mp3", "D:/Música/X.mp3", "d:/música/x.mp3", "\\\\?\\D:\\Música\\X.mp3", nfd("d:\\música\\x.MP3")],
            ["D:", "D:/", "d:\\"],
            ["//srv/share/A.mp3", "\\\\SRV\\Share\\a.mp3"],
        ]
        with como(True):
            for grupo in grupos:
                self.assertEqual(len({rutas.clave(p) for p in grupo}), 1, grupo)
            self.assertNotEqual(rutas.clave("D:/a.mp3"), rutas.clave("E:/a.mp3"))
            self.assertNotEqual(rutas.clave("D:/a/b.mp3"), rutas.clave("D:/a/c.mp3"))
            self.assertIsNone(rutas.clave(None))
            self.assertIsNone(rutas.clave(""))

    def test_mac_no_unifica_barras_ni_letras(self):
        with como(False):
            self.assertNotEqual(rutas.clave("D:\\Música\\x.mp3"), rutas.clave("D:/Música/x.mp3"))
            self.assertEqual(rutas.clave(nfd("/Volumes/X/Canción.MP3")), rutas.clave("/volumes/x/canción.mp3"))

    def test_mac_equivale_a_la_canon_path_de_antes(self):
        def antes(p):
            return unicodedata.normalize("NFC", p).casefold() if p else None
        with como(False):
            for p in MAC + [None, ""]:
                self.assertEqual(rutas.clave(p), antes(p), p)
                self.assertEqual(db.canon_path(p), antes(p), p)


class RaizTest(unittest.TestCase):
    def test_partir_raiz_windows(self):
        casos = {
            "D:/a/b": ("D:", "a/b"), "d:\\a\\b": ("D:", "a/b"), "D:/": ("D:", ""), "D:": ("D:", ""),
            "//srv/share/a": ("//srv/share", "a"), "\\\\?\\UNC\\srv\\share": ("//srv/share", ""),
            "a/b": ("", "a/b"), "/x/y": ("/", "x/y"),
        }
        with como(True):
            for entrada, esperado in casos.items():
                self.assertEqual(rutas.partir_raiz(entrada), esperado, entrada)

    def test_partir_raiz_mac(self):
        casos = {
            "/Volumes/X/a/b": ("/Volumes/X", "a/b"), "/Volumes/X": ("/Volumes/X", ""),
            nfd("/Volumes/Música/a"): (nfd("/Volumes/Música"), "a"),
            "/Users/g/a": ("/", "Users/g/a"), "/Volumes": ("/", "Volumes"), "rel/a": ("", "rel/a"),
        }
        with como(False):
            for entrada, esperado in casos.items():
                self.assertEqual(rutas.partir_raiz(entrada), esperado, entrada)

    def test_raiz_de_disco_windows_siempre_con_barra(self):
        with como(True):
            for entrada in ("D:/x/y.mp3", "d:\\x", "D:", "D:/", "\\\\?\\D:\\x"):
                self.assertEqual(rutas.raiz_disco(entrada), "D:/", entrada)     # `D:` solo sería «la carpeta actual en D»
            self.assertEqual(rutas.raiz_disco("E:/x"), "E:/")                   # ninguna letra es especial
            self.assertEqual(rutas.raiz_disco("//srv/share/x"), "//srv/share/")
            self.assertIsNone(rutas.raiz_disco("carpeta/a.mp3"))
            self.assertIsNone(rutas.raiz_disco("/Users/dj/a.mp3"))

    def test_raiz_de_disco_mac(self):
        with como(False):
            self.assertEqual(rutas.raiz_disco("/Volumes/X/a/b.mp3"), "/Volumes/X")
            self.assertEqual(rutas.raiz_disco(nfd("/Volumes/Música/a")), nfd("/Volumes/Música"))
            self.assertIsNone(rutas.raiz_disco("/Users/dj/Music/a.mp3"))
            self.assertIsNone(rutas.raiz_disco("/Volumes"))
            self.assertIsNone(rutas.raiz_disco("D:/x"))


class NativaTest(unittest.TestCase):
    def test_windows(self):
        with como(True):
            self.assertEqual(rutas.nativa("D:/Música/x.mp3"), "D:\\Música\\x.mp3")
            self.assertEqual(rutas.nativa("//srv/share/x.mp3"), "\\\\srv\\share\\x.mp3")
            self.assertEqual(rutas.nativa("D:/"), "D:\\")
            self.assertEqual(ntpath.splitdrive(rutas.nativa("d:/x/y"))[0], "D:")
            self.assertEqual(rutas.nativa(rutas.nativa("D:/a/b")), "D:\\a\\b")

    def test_mac_no_cambia(self):
        with como(False):
            for p in MAC:
                self.assertEqual(rutas.nativa(p), p)


class EquivalenciaMacTest(unittest.TestCase):
    """En Mac cada lugar donde entra una ruta da lo mismo que la expresión de antes."""

    def setUp(self):
        self.enterContext(como(False))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        db.init()

    def test_guardar_es_la_identidad(self):
        for p in MAC + [None, ""]:
            self.assertIs(rutas.guardar(p), p)

    def test_discover_n_y_key(self):
        for p in MAC:
            self.assertEqual(discover._n(p), unicodedata.normalize("NFC", p), p)
            self.assertEqual(discover._key(p), unicodedata.normalize("NFC", p).lower(), p)

    def test_discover_find_track(self):
        def antes(c, path):
            nfc_ = unicodedata.normalize("NFC", path)
            r = c.execute("SELECT id FROM tracks WHERE path IN (?,?,?) ORDER BY id LIMIT 1",
                          (path, nfc_, unicodedata.normalize("NFD", nfc_))).fetchone()
            return r[0] if r else None

        with db.conn() as c:
            discover.init(c)
            for guardada in MAC:
                c.execute("DELETE FROM tracks")
                c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (guardada,))
                for buscada in MAC:
                    self.assertEqual(discover._find_track(c, buscada), antes(c, buscada), (guardada, buscada))

    def test_discover_insert_guarda_la_ruta_como_llega(self):
        with db.conn() as c:
            discover.init(c)
            for p in MAC[:-1]:
                c.execute("DELETE FROM tracks")
                tid = discover._insert_local(c, p, 130)
                self.assertEqual(c.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()[0], p)

    def test_nowplaying_track_for_path(self):
        def antes(c, p):
            for v in dict.fromkeys((p, unicodedata.normalize("NFC", p), unicodedata.normalize("NFD", p))):
                r = c.execute("SELECT id FROM tracks WHERE path=? ORDER BY source='rekordbox' DESC LIMIT 1", (v,)).fetchone()
                if r:
                    return r[0]
                try:
                    r = c.execute("SELECT ref_id FROM found_files WHERE path=? AND ref_id IS NOT NULL LIMIT 1", (v,)).fetchone()
                except sqlite3.OperationalError:
                    r = None
                if r:
                    return r[0]
            return None

        with db.conn() as c:
            discover.init(c)
            for guardada in MAC:
                c.execute("DELETE FROM tracks")
                c.execute("DELETE FROM found_files")
                tid = c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (guardada,)).lastrowid
                c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', ?)", (nfd(guardada) + ".copia", tid))
                for buscada in MAC + [nfd(guardada) + ".copia", "/no/esta.mp3"]:
                    self.assertEqual(nowplaying._track_for_path(c, buscada), antes(c, buscada), (guardada, buscada))

    def test_nowplaying_open_audio_files(self):
        ignorar = ("/Applications/", "/System/", "/Library/", "/Users/dj/Library/Pioneer/rekordbox/")     # los de macOS, en cualquier sistema
        self.enterContext(patch.object(nowplaying, "IGNORE_PREFIXES", ignorar))
        abiertas = ["/Users/dj/a.mp3", "/Users/dj/a.mp3", nfd("/Volumes/X/Canción.flac"), "/Applications/rekordbox.app/x.mp3",
                    "/Users/dj/notas.txt", "/Users/dj/Library/Pioneer/rekordbox/master.mp3", "/Volumes/X/ñ.wav"]

        def antes(rutas_):
            files = []
            for p in rutas_:
                if p.lower().endswith(tuple(config.AUDIO_EXTS)) and not p.startswith(ignorar) and p not in files:
                    files.append(p)
            return files

        with patch.object(plataforma, "rutas_abiertas", return_value=abiertas):
            self.assertEqual(nowplaying.open_audio_files(1), antes(abiertas))
            self.assertEqual(len(nowplaying.open_audio_files(1)), 3)

    def test_rbsync_path(self):
        for p in MAC + [None, "", "  /Volumes/X/a.mp3  "]:
            self.assertEqual(rutas.guardar(rbsync._s(p)), rbsync._s(p))

    def test_fuentes_externas_no_cambian_la_ruta(self):
        for p in MAC + [None]:
            self.assertEqual(SrcTrack(ext_id="1", path=p).path, p)
            self.assertEqual(SrcPlay(track_ext_id="1", position=0, path=p).path, p)

    def test_importador_guarda_la_ruta_de_la_fuente_tal_cual(self):
        rutas_ = [MAC[1], MAC[2], MAC[4], MAC[5]]      # la forma NFD de cada una; NFC y NFD de un mismo archivo se funden
        pistas = [SrcTrack(ext_id=str(i), path=p, title=f"t{i}") for i, p in enumerate(rutas_)]
        with db.conn() as c:
            import_dump(c, SourceDump(kind="traktor", tracks=pistas))
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT path FROM tracks")), sorted(rutas_))

    def test_selector_de_carpeta_y_soltar_archivos(self):
        class Ventana:
            def create_file_dialog(self, *_a, **_k):
                return [nfd("/Volumes/X/Música")]

        api = main.JsApi()
        api.window = Ventana()
        with patch.dict("sys.modules", {"webview": type("W", (), {"FileDialog": type("F", (), {"FOLDER": 1})})}):
            self.assertEqual(api.pick_folder(), nfd("/Volumes/X/Música"))
        with patch.object(discover, "start") as start:
            fuera = main.on_drop({"dataTransfer": {"files": [{"pywebviewFullPath": p} for p in MAC[:3]] + [{}]}})
        self.assertEqual(fuera, MAC[:3])
        start.assert_called_once_with(MAC[:3])


class EntradaWindowsTest(unittest.TestCase):
    """Con Windows forzado: la misma ruta escrita de formas distintas llega a la base de una sola manera."""

    def setUp(self):
        self.enterContext(como(True))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        db.init()

    def test_discover_n_no_convierte_unicode(self):
        self.assertEqual(discover._n("D:\\" + nfd("Música") + "\\x.mp3"), "D:/" + nfd("Música") + "/x.mp3")
        self.assertEqual(discover._key(nfd("Música.MP3")), nfc("música.mp3"))     # el nombre para comparar sí se une

    def test_fuentes_externas_normalizan(self):
        self.assertEqual(SrcTrack(ext_id="1", path="d:\\Música\\x.mp3").path, "D:/Música/x.mp3")
        self.assertEqual(SrcPlay(track_ext_id="1", position=0, path="\\\\?\\D:\\x.mp3").path, "D:/x.mp3")
        self.assertIsNone(SrcTrack(ext_id="1", path=None).path)

    def test_misma_ruta_de_rekordbox_y_de_traktor_es_un_tema(self):
        with db.conn() as c:
            discover.init(c)
            c.execute("INSERT INTO tracks(path, source, rb_id) VALUES (?, 'rekordbox', '7')", (rutas.guardar(rbsync._s("D:/Música/Uno.mp3")),))
            pistas = [SrcTrack(ext_id="a", path="d:\\música\\UNO.mp3", title="Uno"), SrcTrack(ext_id="b", path="E:\\Otro\\Dos.mp3", title="Dos")]
            import_dump(c, SourceDump(kind="traktor", tracks=pistas))
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT path FROM tracks")), ["D:/Música/Uno.mp3", "E:/Otro/Dos.mp3"])

    def test_nowplaying_busca_con_barras_invertidas(self):
        with db.conn() as c:
            discover.init(c)
            tid = c.execute("INSERT INTO tracks(path, source) VALUES ('D:/Música/Uno.mp3', 'rekordbox')").lastrowid
            for forma in ("D:\\Música\\Uno.mp3", "\\\\?\\D:\\Música\\Uno.mp3", "d:/Música/Uno.mp3"):
                self.assertEqual(nowplaying._track_for_path(c, forma), tid, forma)
            self.assertIsNone(nowplaying._track_for_path(c, "D:\\Música\\Otro.mp3"))

    def test_nowplaying_open_audio_files(self):
        abiertas = ["\\\\?\\D:\\Música\\Uno.mp3", "D:\\Música\\Uno.mp3", "d:/Música/Uno.mp3", "D:\\Música\\notas.txt"]
        with patch.object(plataforma, "rutas_abiertas", return_value=abiertas):
            self.assertEqual(nowplaying.open_audio_files(1), ["D:/Música/Uno.mp3"])

    def test_find_track_no_une_nfc_con_nfd(self):
        with db.conn() as c:
            discover.init(c)
            tid = c.execute("INSERT INTO tracks(path, source) VALUES (?, 'local')", ("D:/" + nfd("Canción.mp3"),)).lastrowid
            self.assertEqual(discover._find_track(c, "D:\\" + nfd("Canción.mp3")), tid)
            self.assertIsNone(discover._find_track(c, "D:\\" + nfc("Canción.mp3")))
            self.assertEqual(discover._insert_local(c, "D:\\" + nfc("Canción.mp3"), 130) != tid, True)


if __name__ == "__main__":
    unittest.main()
