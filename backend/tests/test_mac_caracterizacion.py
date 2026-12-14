"""Pruebas de caracterización de macOS (etapa 2 de Windows, bloque A).

Fijan lo que el código hace HOY en una Mac con rutas, discos y nombres Unicode: son la red de seguridad para que los
cambios de la etapa 2 (rutas y discos de Windows) no rompan nada en Mac. No dicen que cada comportamiento sea el ideal:
si algo parece un defecto, está marcado con «DEFECTO ACTUAL» y se fija igual. Si un bloque posterior cambia a propósito
una de estas salidas en Mac, hay que decidirlo y cambiar la prueba a la vez.

Solo corren en macOS. Los datos son inventados.
"""
import json
import os
import sqlite3
import sys
import tempfile
import types
import unicodedata
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from batea import api_helpers, config, cues, db, discover, export_m3u, export_rekordbox, export_traktor, folders, jobs, links, nowplaying, setplan
from batea.sources.base import SourceLocation
from batea.sources.traktor import TraktorSource

FIX = Path(__file__).parent / "fixtures" / "mac"
SOLO_MAC = unittest.skipUnless(sys.platform == "darwin", "pruebas de caracterización de macOS")


def nfd(s):
    return unicodedata.normalize("NFD", s)


def nfc(s):
    return unicodedata.normalize("NFC", s)


class TempDbCase(unittest.TestCase):
    """Base temporal con la base real de Batea (esquema completo) y HOME dentro de la carpeta temporal."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.enterContext(patch.object(config, "APP_DIR", self.root / "app"))
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        self.enterContext(patch.object(folders, "HOME", str(self.home)))
        api_helpers.reset_online_cache()
        self.addCleanup(api_helpers.reset_online_cache)
        db.init()

    def touch(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            f.truncate(11_000_000)
        return path

    def hide_root(self, value, token="<R>"):
        """Cambia la carpeta temporal por un texto fijo."""
        return json.loads(json.dumps(value, ensure_ascii=False).replace(json.dumps(str(self.root))[1:-1], token))


class VolumeFake:
    """Un disco «conectado» de mentira: /Volumes/<nombre>/… se lee de una carpeta temporal.

    No se toca /Volumes de verdad (cambia de una Mac a otra y en CI no hay discos externos)."""

    def __init__(self, name, target):
        self.prefix, self.target = f"/Volumes/{name}", str(target)
        self.real = {"listdir": os.listdir, "exists": os.path.exists, "isdir": os.path.isdir}

    def redirect(self, p):
        if isinstance(p, str) and (p == self.prefix or p.startswith(self.prefix + "/")):
            return self.target + p[len(self.prefix):]
        return p

    def __enter__(self):
        self.patches = [
            patch.object(os, "listdir", lambda p=".": self.real["listdir"](self.redirect(p))),
            patch.object(os.path, "exists", lambda p: self.real["exists"](self.redirect(p))),
            patch.object(os.path, "isdir", lambda p: self.real["isdir"](self.redirect(p))),
        ]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *a):
        for p in reversed(self.patches):
            p.stop()


def mounted(*names):
    """Sustituto de `_volume_mounted`: solo esos discos están conectados."""
    return lambda vol: vol in {f"/Volumes/{n}" for n in names}


@SOLO_MAC
class ArbolDeCarpetasTest(TempDbCase):
    """1. folders.tree: JSON completo con un disco desconectado, uno conectado, HOME, nombre NFD y una copia encontrada."""

    def test_tree_json(self):
        self.maxDiff = None
        h = self.home
        vol = self.root / "disco-conectado"
        self.touch(h / "Sets" / "Uno.mp3")
        self.touch(h / nfd("Canción") / nfd("Ñandú.mp3"))
        self.touch(h / "Copias" / "Viejo.mp3")
        self.touch(vol / "Sets" / "Tres.mp3")
        with db.conn() as c:
            discover.init(c)

            def ins(path, src="rekordbox"):
                return c.execute("INSERT INTO tracks(path, source) VALUES (?, ?)", (path, src)).lastrowid
            ins(str(h / "Sets" / "Uno.mp3"))                                       # 1: en HOME
            ins(str(h / nfd("Canción") / nfd("Ñandú.mp3")))                        # 2: carpeta con nombre descompuesto (NFD)
            ins("/Users/otro/Escritorio/Viejo.mp3")                                # 3: ruta vieja de rekordbox, fuera de HOME
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', 3)", (str(h / "Copias" / "Viejo.mp3"),))
            ins("/Volumes/Fantasma/Música/Cuatro.mp3")                              # 4: disco desconectado
            ins("/Volumes/Fantasma/Música/Techno/Cinco.mp3")                        # 5
            ins("/Volumes/Conectado/Sets/Tres.mp3")                                 # 6: disco conectado y el archivo está
            ins("/Volumes/Conectado/Sets/Falta.mp3")                                # 7: conectado y el archivo ya no está
            ins("/Volumes/Fantasma/Música/Techno/Cinco.mp3", "local")               # 8: mismo archivo, otro tema
        with patch.object(folders, "_volume_mounted", mounted("Conectado")), \
                patch.object(api_helpers, "_volume_mounted", mounted("Conectado")), \
                VolumeFake("Conectado", vol), db.conn() as c:
            tree = folders.tree(c, None)
        H = "<R>/home"
        self.assertEqual(self.hide_root(tree), [
            {"p": H, "n": "Tu Mac", "c": 3, "root": True, "k": [
                {"p": f"{H}/{nfd('Canción')}", "n": nfd("Canción"), "c": 1},
                {"p": f"{H}/Copias", "n": "Copias", "c": 1},
                {"p": f"{H}/Sets", "n": "Sets", "c": 1},
            ]},
            {"p": "/Volumes/Conectado", "n": "Conectado", "c": 1, "root": True, "k": [{"p": "/Volumes/Conectado/Sets", "n": "Sets", "c": 1}]},
            {"p": "/Volumes/Fantasma", "n": "Fantasma", "c": 3, "root": True, "off": True, "k": [
                {"p": "/Volumes/Fantasma/Música", "n": "Música", "c": 3, "k": [
                    {"p": "/Volumes/Fantasma/Música/Techno", "n": "Techno", "c": 2},
                ]},
            ]},
        ])


@SOLO_MAC
class EnLineaTest(TempDbCase):
    """2. is_online, FileCheck.exists, mark_online y dir_prefix con /Volumes/X/…"""

    def setUp(self):
        super().setUp()
        self.vol = self.root / "X"
        self.touch(self.vol / "Sets" / nfd("Canción.mp3"))      # en el disco el nombre está descompuesto (NFD)
        self.touch(self.vol / "Sets" / "Plano.mp3")

    def run_with(self, names, fn):
        api_helpers.reset_online_cache()
        with patch.object(api_helpers, "_volume_mounted", mounted(*names)), VolumeFake("X", self.vol):
            return fn()

    def test_is_online(self):
        self.assertEqual(self.run_with(["X"], lambda: (
            api_helpers.is_online("/Volumes/X/Sets/Plano.mp3"),            # conectado y existe
            api_helpers.is_online("/Volumes/X/Sets/No esta.mp3"),          # conectado y no existe
            api_helpers.is_online(nfc("/Volumes/X/Sets/Canción.mp3")),     # se pregunta en NFC y está en NFD
            api_helpers.is_online(nfd("/Volumes/X/Sets/Canción.mp3")),
            api_helpers.is_online(None), api_helpers.is_online(""),
        )), (True, False, True, True, False, False))
        self.assertEqual(self.run_with([], lambda: (
            api_helpers.is_online("/Volumes/X/Sets/Plano.mp3"),            # desconectado: nunca en línea
            api_helpers.is_online(nfd("/Volumes/X/Sets/Canción.mp3")))), (False, False))
        self.assertTrue(api_helpers.is_online(str(self.vol / "Sets" / "Plano.mp3")))   # fuera de /Volumes: solo cuenta que exista

    def test_filecheck_exists(self):
        def check():
            f = api_helpers.FileCheck()
            return (f.exists("/Volumes/X/Sets/Plano.mp3"), f.exists("/Volumes/X/Sets/PLANO.MP3"),
                    f.exists(nfc("/Volumes/X/Sets/Canción.mp3")), f.exists(nfd("/Volumes/X/Sets/Canción.mp3")),
                    f.exists("/Volumes/X/Sets/No esta.mp3"), f.exists("/Volumes/X/Otra/Plano.mp3"))
        self.assertEqual(self.run_with(["X"], check), (True, True, True, True, False, False))
        # disco desconectado: no se puede comprobar, se da por presente
        self.assertEqual(self.run_with([], check), (True,) * 6)

    def test_mark_online(self):
        with db.conn() as c:
            discover.init(c)
            for p in ("/Volumes/X/Sets/Plano.mp3",           # 1: está
                      "/Volumes/X/Sets/Falta.mp3",           # 2: falta y no hay copia
                      "/Volumes/Y/Sets/Otro.mp3",            # 3: disco desconectado
                      "/Volumes/X/Sets/Falta2.mp3",          # 4: falta, pero hay una copia en el disco conectado
                      "/Users/viejo/Escritorio/Viejo.mp3",   # 5: ruta vieja, hay una copia fuera de /Volumes
                      "/Volumes/Y/Sets/Viejo2.mp3"):         # 6: desconectado, la copia está en otro disco desconectado
                c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (p,))
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES ('/Volumes/X/Sets/Plano.mp3', 'copy', 4)")
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES ('/Volumes/Y/Sets/Copia.mp3', 'copy', 6)")
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', 5)", (str(self.vol / "Sets" / "Plano.mp3"),))

            def mark():
                rows = [{"id": r["id"], "path": r["path"]} for r in c.execute("SELECT id, path FROM tracks ORDER BY id")]
                api_helpers.mark_online(c, rows)
                return {r["id"]: r["online"] for r in rows}
            got = self.run_with(["X"], mark)
        self.assertEqual(got, {1: True, 2: False, 3: False, 4: True, 5: True, 6: False})

    def test_dir_prefix(self):
        self.assertEqual([api_helpers.dir_prefix(x) for x in (
            "dir:/Volumes/X/Sets", "dir:/Volumes/X/Sets/", "dir:/Volumes/X", "dir:/",
            "dir:/Volumes/X/" + nfd("Canción"), "dir:/Volumes/Mi Disco [2]/Año")],
            ["/Volumes/X/Sets/", "/Volumes/X/Sets/", "/Volumes/X/", "/", "/Volumes/X/" + nfd("Canción") + "/", "/Volumes/Mi Disco [2]/Año/"])


@SOLO_MAC
class ConsultaDirTest(TempDbCase):
    """3. query_tracks("dir:…"): una carpeta (con sus subcarpetas), una subcarpeta y nombres con `_` y `%` (aquí son literales)."""

    def test_dir_ids(self):
        names = {
            "Sets/Uno.mp3": 1, "Sets/Sub/Dos.mp3": 2, "Sets/Sub/Hondo/Tres.mp3": 3,
            "Mix_1/Cuatro.mp3": 4, "MixA1/Cinco.mp3": 5, "100%/Seis.mp3": 6, "100x/Siete.mp3": 7,
            "Sets2/Ocho.mp3": 8, "Set/Nueve.mp3": 9,
            f"{nfd('Canción')}/Diez.mp3": 10,
        }
        with db.conn() as c:
            for rel, n in names.items():
                self.touch(self.home / rel)
                self.assertEqual(c.execute("INSERT INTO tracks(path, source) VALUES (?, 'local')", (str(self.home / rel),)).lastrowid, n)

        def ids(folder):
            with db.conn() as c:
                return sorted(r["id"] for r in api_helpers.query_tracks(c, f"dir:{folder}", {}, use_universe=False))
        h = self.home
        self.assertEqual(ids(h / "Sets"), [1, 2, 3])            # lo de la carpeta y de todas sus subcarpetas; no «Sets2» ni «Set»
        self.assertEqual(ids(f"{h}/Sets/"), [1, 2, 3])          # con barra final es lo mismo
        self.assertEqual(ids(h / "Sets" / "Sub"), [2, 3])
        self.assertEqual(ids(h / "Sets" / "Sub" / "Hondo"), [3])
        self.assertEqual(ids(h / "Mix_1"), [4])                 # `_` es literal: no trae MixA1
        self.assertEqual(ids(h / "100%"), [6])                  # `%` es literal: no trae 100x
        self.assertEqual(ids(h / "Mix"), [])                    # un prefijo parcial del nombre no cuenta
        self.assertEqual(ids(h), list(range(1, 11)))            # la carpeta raíz trae todo lo de abajo
        self.assertEqual(ids(nfd(f"{h}/Canción")), [10])
        # DEFECTO ACTUAL: el prefijo se compara exacto en puntos de código, así que el mismo nombre en NFC
        # no encuentra lo guardado en NFD (la interfaz manda la ruta tal cual la dio el árbol, por eso no se nota)
        self.assertEqual(ids(nfc(f"{h}/Canción")), [])


@SOLO_MAC
class BuscarMusicaTest(TempDbCase):
    """4. discover.run sobre un árbol con nombres NFD: rutas guardadas, found_files, archivo movido, carpetas ignoradas."""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(discover, "roots", side_effect=AssertionError("Búsqueda global")))
        self.enterContext(patch.object(discover, "_duration", return_value=200.0))

    def scan(self, folder):
        return discover.run(jobs.Job("test", "folder", "x"), folder=folder)

    def snapshot(self):
        with db.conn() as c:
            tracks = [list(r) for r in c.execute("SELECT id, path, source, title, artist, filetype FROM tracks ORDER BY id")]
            found = [list(r) for r in c.execute("SELECT path, state, ref_id, size FROM found_files ORDER BY path")]
            ignored = [r[0] for r in c.execute("SELECT path FROM ignored_folders ORDER BY path")]
        return self.hide_root({"tracks": tracks, "found": found, "ignored": ignored})

    def test_new_files_are_stored_in_nfc(self):
        self.touch(self.root / "Bib" / nfd("Ñandú") / nfd("Pablo - Canción de Mañana.mp3"))
        self.touch(self.root / "Bib" / "Plano.mp3")
        res = self.scan(self.root / "Bib")
        self.assertEqual(res, {"archivos": 2, "nuevos": 2, "movidos": 0, "copias": 0, "samples": 0, "errores": 0, "mensaje": "2 temas nuevos en Bib"})
        self.assertEqual(self.snapshot(), {
            "tracks": [[1, "<R>/Bib/Plano.mp3", "local", "Plano", None, "mp3"],
                       [2, "<R>/Bib/Ñandú/Pablo - Canción de Mañana.mp3", "local", "Canción de Mañana", "Pablo", "mp3"]],
            "found": [["<R>/Bib/Plano.mp3", "track", 1, 11000000],
                      ["<R>/Bib/Ñandú/Pablo - Canción de Mañana.mp3", "track", 2, 11000000]],
            "ignored": [],
        })
        # lo guardado está compuesto (NFC) aunque en el disco el nombre esté descompuesto (NFD)
        with db.conn() as c:
            stored = c.execute("SELECT path FROM tracks WHERE id=2").fetchone()[0]
        self.assertEqual(stored, nfc(stored))
        self.assertIn(nfd("Ñandú"), os.listdir(self.root / "Bib"))
        self.assertNotIn(nfd("Ñandú"), stored)
        self.assertEqual(self.scan(self.root / "Bib")["nuevos"], 0)        # volver a mirar no duplica

    def test_moved_file_and_copy_branches(self):
        with db.conn() as c:
            discover.init(c)
            # tema local que estaba en «Vieja» (guardado en NFD) y un tema de rekordbox con otra ruta
            c.execute("INSERT INTO tracks(path, source, duration) VALUES (?, 'local', 200)", (nfd(str(self.root / "Vieja" / "Canción.mp3")),))
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'track', 1)", (nfc(str(self.root / "Vieja" / "Canción.mp3")),))
            c.execute("INSERT INTO tracks(path, source, duration) VALUES (?, 'rekordbox', 200)", ("/Users/otro/Escritorio/Copia.mp3",))
        self.touch(self.root / "Nueva" / nfd("Canción.mp3"))
        self.touch(self.root / "Nueva" / "Copia.mp3")
        res = self.scan(self.root / "Nueva")
        self.assertEqual((res["movidos"], res["copias"], res["nuevos"], res["mensaje"]), (1, 1, 0, "1 tema movido a Nueva"))
        self.assertEqual(self.snapshot(), {
            "tracks": [[1, "<R>/Nueva/Canción.mp3", "local", None, None, None],
                       [2, "/Users/otro/Escritorio/Copia.mp3", "rekordbox", None, None, None]],
            "found": [["<R>/Nueva/Canción.mp3", "track", 1, 11000000], ["<R>/Nueva/Copia.mp3", "copy", 2, 11000000]],
            "ignored": [],
        })

    def test_ignored_folders_add_and_remove(self):
        for rel in ("Sets_1/Uno.mp3", "SetsX1/Dos.mp3", "Otros/Tres.mp3"):
            self.touch(self.root / "Bib" / rel)
        self.scan(self.root / "Bib")
        with db.conn() as c:
            self.assertEqual(discover.ignore(c, str(self.root / "Bib" / "Sets_1") + "/"), {"quitados": 2, "ocultos": 0})
        # DEFECTO ACTUAL: ignore() usa LIKE y `_` es comodín, así que también sacó el tema de «SetsX1»
        self.assertEqual(self.snapshot(), {
            "tracks": [[3, "<R>/Bib/Otros/Tres.mp3", "local", "Tres", None, "mp3"]],
            "found": [["<R>/Bib/Otros/Tres.mp3", "track", 3, 11000000]],
            "ignored": ["<R>/Bib/Sets_1"],
        })
        self.assertEqual(self.scan(self.root / "Bib" / "Sets_1"),
                         {"archivos": 0, "nuevos": 0, "movidos": 0, "copias": 0, "samples": 0, "errores": 0})   # carpeta ignorada: ni se mira
        with db.conn() as c:
            discover.unignore(c, str(self.root / "Bib" / "Sets_1"))
        self.assertEqual(self.snapshot()["ignored"], [])
        # traer a mano una carpeta ignorada la saca de la lista
        with db.conn() as c:
            discover.ignore(c, str(self.root / "Bib" / "Otros"))
        self.assertEqual(self.snapshot()["ignored"], ["<R>/Bib/Otros"])
        self.touch(self.root / "Bib" / "Otros" / "Cuatro.mp3")
        res = discover.run(jobs.Job("test", "discover", "x"), [str(self.root / "Bib" / "Otros")])
        self.assertEqual((res["nuevos"], self.snapshot()["ignored"]), (2, []))   # Tres (se había sacado al ignorar) y Cuatro


def _fixed_datetime():
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 2, 3, 4, 5)
    return Fixed


def _fake_uuid():
    counter = iter(range(1, 100))
    return types.SimpleNamespace(uuid4=lambda: types.SimpleNamespace(hex=f"{next(counter):032x}"))


class ExportCase(TempDbCase):
    """Biblioteca inventada con rutas de Mac: ñ, `:`, espacios, `[ ]`, `&` y un nombre descompuesto (NFD)."""

    PATHS = [
        "/Volumes/Disco DJ/Música ñandú/Vol: 2/Tema [Remix] ñ.mp3",
        "/Users/dj/Música/Año Nuevo & Co.mp3",
        "/Volumes/Disco DJ/" + nfd("Canción") + "/Pista 01.mp3",
        "/Volumes/Disco DJ/Sets [2026]/Dos tres.mp3",
    ]

    def setUp(self):
        super().setUp()
        with db.conn() as c:
            rows = [
                (self.PATHS[0], "Tema [Remix]", "Ñandú", 128.0, "8A", 400.7, 4, "Techno", "nota & más", "2026-01-02"),
                (self.PATHS[1], None, None, None, None, None, None, None, None, None),
                (self.PATHS[2], "Canción", "Pablo", 122.5, "1B", 300.2, 0, None, None, "2026-01-03"),
                (self.PATHS[3], "Dos tres", "Ana", 140.0, "12A", 61.0, 5, "House", None, None),
            ]
            for r in rows:
                c.execute("INSERT INTO tracks(path, title, artist, bpm, key, duration, rating, genre, rb_comment, date_added, filetype) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?, 'mp3')", r)
            # cajas 1 y 2: playlists sueltas; 3: carpeta «Gigs» con la playlist 4 adentro
            c.execute("INSERT INTO crates(name, kind, source) VALUES ('Noche: uno / dos', 'user', 'user')")
            c.execute("INSERT INTO crates(name, kind, source) VALUES ('Otra', 'user', 'user')")
            c.execute("INSERT INTO crates(name, kind, source) VALUES ('Gigs', 'folder', 'user')")
            c.execute("INSERT INTO crates(name, kind, parent_id, source) VALUES ('Apertura', 'playlist', 3, 'user')")
            for crate, tids in ((1, [1, 2, 3, 4]), (2, [4, 1]), (4, [3, 2])):
                for pos, tid in enumerate(tids):
                    c.execute("INSERT INTO crate_tracks(crate_id, track_id, position) VALUES (?,?,?)", (crate, tid, pos))
        self.out = self.root / "out"

    def assert_fixture(self, produced, name):
        self.assertEqual(Path(produced).read_bytes(), (FIX / name).read_bytes(), f"{name} cambió respecto a lo que hacía en Mac")


@SOLO_MAC
class ExportacionBytesTest(ExportCase):
    """5. Los archivos exportados son byte a byte iguales a los de fixtures/mac/."""

    def test_rekordbox_xml(self):
        with patch.object(export_rekordbox, "datetime", _fixed_datetime()), db.conn() as c:
            res = export_rekordbox.export(c, [1, 2], tags_in_comment=False, out_path=self.out / "batea.xml")
        self.assertEqual((res["tracks"], res["playlists"]), (4, 2))
        self.assert_fixture(self.out / "batea.xml", "rekordbox.xml")

    def test_rekordbox_location_encoding(self):
        # los «:» de la ruta se codifican (%3A); en Windows la letra de unidad no puede, ver etapa 2
        self.assertEqual([export_rekordbox._location(p) for p in self.PATHS], [
            "file://localhost/Volumes/Disco%20DJ/M%C3%BAsica%20%C3%B1and%C3%BA/Vol%3A%202/Tema%20%5BRemix%5D%20%C3%B1.mp3",
            "file://localhost/Users/dj/M%C3%BAsica/A%C3%B1o%20Nuevo%20%26%20Co.mp3",
            "file://localhost/Volumes/Disco%20DJ/Canci" "o%CC%81n/Pista%2001.mp3",
            "file://localhost/Volumes/Disco%20DJ/Sets%20%5B2026%5D/Dos%20tres.mp3",
        ])

    def test_traktor_nml(self):
        with patch.object(export_traktor, "boot_volume_name", return_value="Macintosh HD"), \
                patch.object(export_traktor, "datetime", _fixed_datetime()), \
                patch.object(export_traktor, "uuid", _fake_uuid()), db.conn() as c:
            res = export_traktor.export(c, [3, 2], out_dir=self.out)
        self.assertEqual((Path(res["files"][0]).name, res["tracks"], res["playlists"], res["missing"]), ("Batea 2026-01-02 0304.nml", 4, 2, 4))
        self.assert_fixture(res["files"][0], "traktor.nml")

    def test_traktor_split_location(self):
        boot = "Macintosh HD"
        self.assertEqual([export_traktor.split_location(p, boot) for p in self.PATHS + ["/a.mp3", "/Volumes/Solo", "/Volumes/D/a.mp3"]], [
            ("Disco DJ", "/:Música ñandú/:Vol// 2/:", "Tema [Remix] ñ.mp3"),
            (boot, "/:Users/:dj/:Música/:", "Año Nuevo & Co.mp3"),
            ("Disco DJ", "/:" + nfd("Canción") + "/:", "Pista 01.mp3"),
            ("Disco DJ", "/:Sets [2026]/:", "Dos tres.mp3"),
            (boot, "/:", "a.mp3"),
            ("Solo", "/:", ""),
            ("D", "/:", "a.mp3"),
        ])

    def test_m3u8(self):
        with db.conn() as c:
            res = export_m3u.export(c, [1], out_dir=self.out)
        self.assertEqual((Path(res["files"][0]).name, res["tracks"], res["missing"]), ("Noche uno dos.m3u8", 4, 4))
        self.assert_fixture(res["files"][0], "playlist.m3u8")
        with db.conn() as c:
            res = export_m3u.export(c, [3], out_dir=self.out / "carpeta")
        self.assertEqual([Path(f).relative_to(self.out / "carpeta").as_posix() for f in res["files"]], ["Gigs/Apertura.m3u8"])
        self.assertEqual(Path(res["files"][0]).read_bytes(),
                         ("#EXTM3U\n#EXTINF:300,Pablo - Canción\n" + self.PATHS[2] + "\n#EXTINF:-1,Año Nuevo & Co\n" + self.PATHS[1] + "\n").encode("utf-8"))


@SOLO_MAC
class IdaYVueltaTest(ExportCase):
    """6. Lo exportado se vuelve a leer y cae en el mismo tema."""

    def test_rekordbox_xml_comes_back_to_same_tracks(self):
        with patch.object(export_rekordbox, "datetime", _fixed_datetime()), db.conn() as c:
            export_rekordbox.export(c, [1], tags_in_comment=False, out_path=self.out / "batea.xml")
            stats = cues.import_rb_xml(c, self.out / "batea.xml")
            covered = sorted(r[0] for r in c.execute("SELECT track_id FROM rb_xml_tracks"))
        self.assertEqual((stats["product"], stats["tracks"], stats["not_found"], stats["with_grid"], stats["with_cues"]), ("Batea 0.1", 4, 0, 0, 0))
        self.assertEqual(covered, [1, 2, 3, 4])

    def test_rekordbox_xml_with_grid_and_nfc_location_for_nfd_track(self):
        # rekordbox escribe el Location compuesto (NFC); el tema está guardado en NFD y tiene que encontrarlo
        xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0"><PRODUCT Name="rekordbox" Version="6.8"/><COLLECTION Entries="3">\n'
               '<TRACK TrackID="1" Location="file://localhost/Volumes/Disco%20DJ/Canci%C3%B3n/Pista%2001.mp3">'
               '<TEMPO Inizio="0.050" Bpm="122.50" Metro="4/4" Battito="1"/>'
               '<POSITION_MARK Name="Drop" Type="0" Start="12.5" Num="0" Red="40" Green="226" Blue="20"/></TRACK>\n'
               '<TRACK TrackID="2" Location="file://localhost/Users/dj/M%C3%BAsica/A%C3%B1o%20Nuevo%20%26%20Co.mp3"/>\n'
               '<TRACK TrackID="3" Location="file://localhost/Volumes/Otro/No%20esta.mp3"/>\n'
               '</COLLECTION></DJ_PLAYLISTS>\n')
        p = self.root / "rb.xml"
        p.write_text(xml, encoding="utf-8")
        with db.conn() as c:
            stats = cues.import_rb_xml(c, p)
            tempo = [list(r) for r in c.execute("SELECT track_id, idx, inizio, bpm, metro, battito FROM rb_xml_tempo")]
            marks = [list(r) for r in c.execute("SELECT track_id, idx, name, type, start, num, red, green, blue FROM rb_xml_marks")]
        self.assertEqual((stats["product"], stats["tracks"], stats["not_found"], stats["with_grid"], stats["with_cues"], stats["cues"]),
                         ("rekordbox 6.8", 2, 1, 1, 1, 1))
        self.assertEqual(tempo, [[3, 0, "0.050", "122.50", "4/4", "1"]])        # el tema 3 de la base es la «Canción» NFD
        self.assertEqual(marks, [[3, 0, "Drop", "0", "12.5", "0", "40", "226", "20"]])

    def test_traktor_nml_comes_back_to_same_tracks(self):
        with patch.object(export_traktor, "boot_volume_name", return_value="Macintosh HD"), db.conn() as c:
            res = export_traktor.export(c, [1], out_dir=self.out)
        snap = self.root / "snap"
        (snap / "Traktor 3.11.1").mkdir(parents=True)
        (snap / "Traktor 3.11.1" / "collection.nml").write_bytes(Path(res["files"][0]).read_bytes())
        (snap / "warnings.json").write_text("[]")
        dump = TraktorSource().read(snap, SourceLocation(snap / "Traktor 3.11.1" / "collection.nml", version="3.11.1"))
        # QUIRK ACTUAL: un archivo del disco de arranque que ya no existe vuelve como /Volumes/<disco de arranque>/…
        # (la ruta «/…» solo se prefiere si el archivo existe; ver la prueba siguiente)
        self.assertEqual({t.title: t.path for t in dump.tracks}, {
            "Tema [Remix]": self.PATHS[0],
            "Año Nuevo & Co": "/Volumes/Macintosh HD" + self.PATHS[1],
            "Canción": nfc(self.PATHS[2]),            # vuelve compuesto (NFC) aunque se exportó descompuesto
            "Dos tres": self.PATHS[3],
        })
        self.assertEqual(sorted(db.canon_path(t.path) for t in dump.tracks),
                         sorted(db.canon_path(p) for p in self.PATHS[:1] + ["/Volumes/Macintosh HD" + self.PATHS[1]] + self.PATHS[2:]))

    def test_traktor_nml_boot_volume_file_that_exists_comes_back_as_root_path(self):
        real_file = self.touch(self.home / "Música" / "Tema: uno.mp3")
        with db.conn() as c:
            tid = c.execute("INSERT INTO tracks(path, title, source) VALUES (?, 'Uno', 'local')", (str(real_file),)).lastrowid
            cid = c.execute("INSERT INTO crates(name, kind, source) VALUES ('Caja', 'user', 'user')").lastrowid
            c.execute("INSERT INTO crate_tracks(crate_id, track_id, position) VALUES (?, ?, 0)", (cid, tid))
        with patch.object(export_traktor, "boot_volume_name", return_value="Macintosh HD"), db.conn() as c:
            res = export_traktor.export(c, [cid], out_dir=self.out)
        snap = self.root / "snap"
        (snap / "Traktor 3.11.1").mkdir(parents=True)
        (snap / "Traktor 3.11.1" / "collection.nml").write_bytes(Path(res["files"][0]).read_bytes())
        (snap / "warnings.json").write_text("[]")
        real = os.path.realpath
        # en una Mac normal /Volumes/<disco de arranque> es un enlace a «/»
        with patch("batea.sources.traktor.os.path.realpath", lambda p: "/" if p == "/Volumes/Macintosh HD" else real(p)):
            dump = TraktorSource().read(snap, SourceLocation(snap / "Traktor 3.11.1" / "collection.nml", version="3.11.1"))
        self.assertEqual([t.path for t in dump.tracks], [str(real_file)])


@SOLO_MAC
class TablasTest(TempDbCase):
    """7. canon_path, _disk_of, links.crate_url / parse y nowplaying._track_for_path."""

    def test_canon_path(self):
        cases = [None, "", "/Volumes/X/a.mp3", "/Volumes/X/Ñandú.MP3", nfd("/Volumes/X/Ñandú.MP3"), nfc("/Volumes/X/ÑANDÚ.mp3"),
                 "/Users/dj/Año Nuevo.mp3", "D:\\Música\\x.mp3", "D:/Música/x.mp3"]
        self.assertEqual([db.canon_path(p) for p in cases], [
            None, None, "/volumes/x/a.mp3", "/volumes/x/ñandú.mp3", "/volumes/x/ñandú.mp3", "/volumes/x/ñandú.mp3",
            "/users/dj/año nuevo.mp3", "d:\\música\\x.mp3", "d:/música/x.mp3"])
        self.assertNotEqual(db.canon_path("D:\\Música\\x.mp3"), db.canon_path("D:/Música/x.mp3"))   # \ y / no se unifican

    def test_disk_of(self):
        paths = ["/Volumes/Disco DJ/Sets/a.mp3", "/Volumes/X/a.mp3", "/Volumes/X", "/Volumes/X/", "/Volumes/X/Sets/Sub/a.mp3",
                 "/Users/dj/a.mp3", "/a.mp3", "Volumes/X/a.mp3", None, "/Volumes/" + nfd("Música") + "/a.mp3"]
        with db.conn() as c:
            for p in paths:
                c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (p,))
            got = [setplan._disk_of(c, i) for i in range(1, len(paths) + 1)] + [setplan._disk_of(c, 999)]
        self.assertEqual(got, ["Disco DJ", "X", None, "X", "X", None, None, None, None, nfd("Música"), None])

    def test_links(self):
        crates = ["dir:/Volumes/Disco DJ/Sets [2026]/Año: uno", "dir:/Users/dj/Música/", "dir:/Volumes/X/" + nfd("Canción"),
                  "dir:/", "artist:  Ñandú & Co ", "12", "inbox"]
        urls = [links.crate_url(c) for c in crates]
        self.assertEqual(urls, [
            "batea://carpeta//Volumes/Disco%20DJ/Sets%20%5B2026%5D/A%C3%B1o%3A%20uno",
            "batea://carpeta//Users/dj/M%C3%BAsica/",
            "batea://carpeta//Volumes/X/Canci" "o%CC%81n",
            "batea://carpeta//",     # la barra inicial de la ruta queda doble; parse() la entiende igual
            "batea://artista/%C3%91and%C3%BA%20%26%20Co",
            "batea://caja/12",
            "batea://caja/inbox",
        ])
        self.assertEqual([links.parse(u) for u in urls[:3]], [
            {"kind": "carpeta", "value": "/Volumes/Disco DJ/Sets [2026]/Año: uno", "play": False},
            {"kind": "carpeta", "value": "/Users/dj/Música/", "play": False},
            {"kind": "carpeta", "value": "/Volumes/X/" + nfd("Canción"), "play": False},
        ])
        self.assertEqual(links.parse("batea://carpeta/Volumes/X")["value"], "/Volumes/X")
        self.assertEqual(links.parse("batea://tema/12?play=1"), {"kind": "tema", "value": "12", "play": True})
        with self.assertRaises(ValueError):
            links.parse("batea://carpeta/")

    def test_nowplaying_track_for_path(self):
        with db.conn() as c:
            discover.init(c)
            c.execute("INSERT INTO tracks(path, source) VALUES (?, 'local')", (nfc("/Volumes/X/Sets/Canción.mp3"),))   # 1: guardado en NFC
            c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (nfd("/Volumes/X/Sets/Ñu.mp3"),))    # 2: guardado en NFD
            c.execute("INSERT INTO tracks(path, source) VALUES ('/Volumes/X/Sets/Doble.mp3', 'local')")               # 3
            c.execute("INSERT INTO tracks(path, source) VALUES ('/Volumes/X/Sets/Doble.mp3', 'rekordbox')")           # 4: gana rekordbox
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES ('/Volumes/X/Sets/Copia.mp3', 'copy', 2)")

            def f(p):
                return nowplaying._track_for_path(c, p)
            got = [f(nfc("/Volumes/X/Sets/Canción.mp3")), f(nfd("/Volumes/X/Sets/Canción.mp3")),
                   f(nfc("/Volumes/X/Sets/Ñu.mp3")), f(nfd("/Volumes/X/Sets/Ñu.mp3")),
                   f("/Volumes/X/Sets/Doble.mp3"), f("/Volumes/X/Sets/Copia.mp3"),
                   f("/Volumes/X/Sets/COPIA.mp3"), f("/volumes/x/sets/canción.mp3"), f("/Volumes/X/Sets/No.mp3")]
        # prueba la forma que llega, la compuesta y la descompuesta; distingue mayúsculas (los tres últimos)
        self.assertEqual(got, [1, 1, 2, 2, 4, 2, None, None, None])


@SOLO_MAC
class EsquemaTest(unittest.TestCase):
    """8. El esquema de una base nueva no cambia (los bloques de Windows no deben tocar el de Mac)."""

    def test_schema_golden(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(config, "APP_DIR", Path(tmp)), patch.object(config, "DB_PATH", Path(tmp) / "batea.db"), \
                patch.object(config, "ensure_dirs"):
            db.init()
            with closing(sqlite3.connect(config.DB_PATH)) as c:
                rows = c.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
        dump = "".join(f"-- {t} {n}\n{s}\n" if s else f"-- {t} {n} (sin SQL)\n" for t, n, s in rows)
        self.assertEqual(dump, (FIX / "schema.sql").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
