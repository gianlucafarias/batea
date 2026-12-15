"""rekordbox y Traktor en Windows (etapa 2, bloque D): `Location` del XML, NML, Traktor en vivo y carpeta /PIONEER.

Casi todo corre en cualquier sistema: el sistema operativo se fuerza con `plataforma.ES_WINDOWS` (que `rutas` consulta en cada llamada).
Las pruebas «como en Mac» copian la expresión que había antes en cada lugar que se cambió y exigen que el código nuevo dé lo mismo.
Lo último corre solo en Windows, con archivos y discos reales.
"""
import os
import sys
import tempfile
import unicodedata
import unittest
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote, unquote

from batea import api, config, cues, db, discos, export_rekordbox, export_traktor, nowplaying_traktor, plataforma, rutas
from batea.sources.base import SourceLocation
from batea.sources.traktor import TraktorSource, _traktor_folders, location_to_path
from tests.test_discos import BaseTemporal
from tests.test_export import add_crate, add_track, make_db

SOLO_WINDOWS = unittest.skipUnless(sys.platform == "win32", "archivos y discos reales de Windows")


def nfd(s):
    return unicodedata.normalize("NFD", s)


@contextmanager
def windows():
    """Windows forzado; las letras que no existen en esta máquina cuentan como conectadas (las pruebas de LetraVieja usan discos simulados)."""
    with patch.object(plataforma, "ES_WINDOWS", True), patch.object(discos, "presente", return_value=True):
        yield


def mac():
    return patch.object(plataforma, "ES_WINDOWS", False)


MAC = [
    "/Volumes/Música/Techno/Canción.mp3",
    nfd("/Volumes/Música/Techno/Canción.mp3"),
    "/Users/dj/Music/Tema con espacios.mp3",
    "/Volumes/X/ñandú/Tema ñ.mp3",
    nfd("/Volumes/X/ñandú/Tema ñ.mp3"),
    "/Volumes/SSD 1/a/B.MP3",
    "/Volumes/SSD 1/[x] #1 %2 & y/Tema: uno.mp3",
    "/Volumes/Solo",
    "/m/Uno.mp3",
    "/Uno.mp3",
]

# (ruta guardada, Location esperado)
LOCATION_WINDOWS = [
    ("D:/Música/Techno/x.mp3", "file://localhost/D:/M%C3%BAsica/Techno/x.mp3"),
    ("D:/Mi música/Tema con espacios.mp3", "file://localhost/D:/Mi%20m%C3%BAsica/Tema%20con%20espacios.mp3"),
    ("D:/Sets/[Live] #1 100% & más.mp3", "file://localhost/D:/Sets/%5BLive%5D%20%231%20100%25%20%26%20m%C3%A1s.mp3"),
    (nfd("D:/Canción.mp3"), "file://localhost/D:/Cancio%CC%81n.mp3"),
    ("D:/Canción.mp3", "file://localhost/D:/Canci%C3%B3n.mp3"),
    ("//servidor/recurso/Música/x.mp3", "file://localhost//servidor/recurso/M%C3%BAsica/x.mp3"),
]


class LocationWindowsTest(unittest.TestCase):
    def test_tabla(self):
        with windows():
            for ruta, esperado in LOCATION_WINDOWS:
                with self.subTest(ruta=ruta):
                    self.assertEqual(rutas.a_location(ruta), esperado)
                    self.assertNotIn("%3A", rutas.a_location(ruta))

    def test_la_letra_en_minuscula_y_las_barras_invertidas_entran_como_la_guarda_batea(self):
        with windows():
            self.assertEqual(rutas.a_location("d:/Música/x.mp3"), "file://localhost/D:/M%C3%BAsica/x.mp3")
            self.assertEqual(rutas.a_location("d:\\Música\\x.mp3"), "file://localhost/D:/M%C3%BAsica/x.mp3")

    def test_ida_y_vuelta(self):
        with windows():
            for ruta, _ in LOCATION_WINDOWS:
                with self.subTest(ruta=ruta):
                    self.assertEqual(rutas.desde_location(rutas.a_location(ruta)), rutas.guardar(ruta))

    def test_lo_que_escribe_rekordbox(self):
        with windows():
            self.assertEqual(rutas.desde_location("file://localhost/C:/Users/dj/Music/a%20b.mp3"), "C:/Users/dj/Music/a b.mp3")
            self.assertEqual(rutas.desde_location("file://localhost/c:/x.mp3"), "c:/x.mp3")      # la letra la arregla `discos.guardar`
            self.assertEqual(rutas.desde_location("file://localhost//servidor/recurso/x.mp3"), "//servidor/recurso/x.mp3")

    def test_sin_letras_viejas_la_ruta_queda_como_llega(self):
        with windows():
            self.assertEqual(discos.guardar(rutas.desde_location("file://localhost/R:/Sets/a.mp3")), "R:/Sets/a.mp3")


class LocationComoEnMacTest(unittest.TestCase):
    def test_a_location_es_la_expresion_de_antes(self):
        with mac():
            for r in MAC:
                with self.subTest(ruta=r):
                    self.assertEqual(rutas.a_location(r), "file://localhost" + quote(r, safe="/"))
                    self.assertEqual(export_rekordbox._location(r), "file://localhost" + quote(r, safe="/"))

    def test_desde_location_es_la_expresion_de_antes(self):
        with mac():
            for r in MAC + ["/Volumes/X/a%20b.mp3", "file://localhost/Volumes/X/%E2%80%93.mp3"]:
                loc = "file://localhost" + quote(r, safe="/")
                for x in (loc, "file://localhost" + r):
                    self.assertEqual(rutas.desde_location(x), unquote(x.replace("file://localhost", "")))
            # una ruta con `/C:` no es un caso especial en Mac
            self.assertEqual(rutas.desde_location("file://localhost/C:/x.mp3"), "/C:/x.mp3")

    def test_carpeta_pioneer(self):
        base = Path("/rb/share")
        with mac():
            for a in ("/PIONEER/USBANLZ/a/b/ANLZ0000.DAT", "/PIONEER/Artwork/00001/a1.jpg", "/Users/x/foto.jpg", "PIONEER/x", "/PIONEERX"):
                self.assertEqual(rutas.es_pioneer(a), a.startswith("/PIONEER"))
                self.assertEqual(rutas.bajo(base, a), base / a.lstrip("/"))
            self.assertEqual(rutas.bajo(base, "/PIONEER\\x"), base / "PIONEER\\x")       # la barra invertida solo cuenta en Windows

    def test_anlz_resolve_dir_como_antes(self):
        from batea import anlz
        with mac(), patch.object(config, "RB_SHARE", Path("/rb/share")):
            self.assertEqual(anlz.resolve_dir("/PIONEER/USBANLZ/abc/def/ANLZ0000.DAT"), Path("/rb/share/PIONEER/USBANLZ/abc/def"))
            self.assertIsNone(anlz.resolve_dir(None))


class PioneerWindowsTest(unittest.TestCase):
    def test_se_resuelve_bajo_la_carpeta_de_datos_de_rekordbox(self):
        base = Path(tempfile.gettempdir()) / "rb" / "share"
        with windows():
            for a in ("/PIONEER/USBANLZ/abc/def/ANLZ0000.DAT", "\\PIONEER\\USBANLZ\\abc\\def\\ANLZ0000.DAT"):
                self.assertTrue(rutas.es_pioneer(a))
                self.assertEqual(rutas.bajo(base, a), base / "PIONEER" / "USBANLZ" / "abc" / "def" / "ANLZ0000.DAT")
            self.assertFalse(rutas.es_pioneer("D:/Música/a.jpg"))

    def test_la_carpeta_de_datos_sale_de_plataforma(self):
        with windows(), patch.dict(os.environ, {"APPDATA": "X:\\Datos"}, clear=False):
            self.assertEqual(plataforma.carpeta_rekordbox_defecto(), plataforma._appdata() / "Pioneer" / "rekordbox")


class XmlRekordboxTest(unittest.TestCase):
    """Exportar y leer el XML con las dos formas."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def ida_y_vuelta(self, rutas_guardadas, lee_con=None):
        c = make_db()
        ids = [add_track(c, r, f"T{i}", "A", 120) for i, r in enumerate(rutas_guardadas)]
        cid = add_crate(c, "Caja", tracks=ids)
        out = self.dir / "batea.xml"
        export_rekordbox.export(c, [cid], False, out_path=out)
        stats = cues.import_rb_xml(lee_con or c, out)
        return c, ids, out, stats

    def test_windows_exporta_y_lee_el_mismo_tema(self):
        todas = [r for r, _ in LOCATION_WINDOWS if not r.startswith("//") and r != nfd("D:/Canción.mp3")]   # la variante NFD y la NFC son la misma clave de comparación + ["D:/Sets/Ñandú no.mp3"]
        with windows():
            c, ids, out, stats = self.ida_y_vuelta(todas)
            xml = out.read_text(encoding="utf-8")
        self.assertIn('Location="file://localhost/D:/M%C3%BAsica/Techno/x.mp3"', xml)
        self.assertNotIn("%3A", xml)
        self.assertEqual((stats["tracks"], stats["not_found"]), (len(todas), 0))
        self.assertEqual(sorted(r[0] for r in c.execute("SELECT track_id FROM rb_xml_tracks")), sorted(ids))

    def test_ruta_de_red(self):
        with windows():
            c, ids, out, stats = self.ida_y_vuelta(["//servidor/recurso/Música/x.mp3"])
        self.assertIn('Location="file://localhost//servidor/recurso/M%C3%BAsica/x.mp3"', out.read_text(encoding="utf-8"))
        self.assertEqual(stats["tracks"], 1)

    def test_mac_exporta_y_lee_como_siempre(self):
        with mac():
            c, ids, out, stats = self.ida_y_vuelta(MAC[:7])
            xml = out.read_text(encoding="utf-8")
        self.assertIn('Location="file://localhost/Volumes/M%C3%BAsica/Techno/Canci%C3%B3n.mp3"', xml)
        self.assertEqual((stats["tracks"], stats["not_found"]), (7, 0))


class LetraVieja(BaseTemporal):
    """El XML o el NML se escribieron con `R:`, pero el disco está hoy en `T:`: se importa con la letra de hoy."""

    def setUp(self):
        super().setUp()
        carpeta = self.capa.montar("R:", "AAAA0001", "SSD")
        self.archivo("R:", "/Sets/Música/a.mp3")
        discos.leer()
        self.capa.desmontar("R:")
        self.capa.montar("T:", "AAAA0001", "SSD", carpeta=carpeta)
        discos.leer()
        with db.conn() as c:        # la base ya se corrigió: lo guardado está con `T:`
            c.execute("INSERT INTO tracks(path, title, artist, source) VALUES ('T:/Sets/Música/a.mp3', 'Uno', 'A', 'local')")
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def escribir(self):
        c = make_db()
        t = add_track(c, "R:/Sets/Música/a.mp3", "Uno", "A", 124, "8A", 300)
        cid = add_crate(c, "Caja", tracks=[t])
        return c, cid

    def test_xml_de_rekordbox(self):
        c, cid = self.escribir()
        out = self.tmp / "batea.xml"
        export_rekordbox.export(c, [cid], False, out_path=out)
        self.assertIn("file://localhost/R:/Sets/M%C3%BAsica/a.mp3", out.read_text(encoding="utf-8"))
        with db.conn() as destino:
            stats = cues.import_rb_xml(destino, out)
            self.assertEqual((stats["tracks"], stats["not_found"]), (1, 0))

    def test_nml_de_traktor(self):
        c, cid = self.escribir()
        res = export_traktor.export(c, [cid], out_dir=self.tmp / "out")
        self.assertIn('VOLUME="R:"', Path(res["files"][0]).read_text(encoding="utf-8"))
        dump = leer_nml(self.tmp, res)
        self.assertEqual([t.path for t in dump.tracks], ["T:/Sets/Música/a.mp3"])


def leer_nml(carpeta, res):
    snap = carpeta / "snap"
    (snap / "Traktor 3.11.1").mkdir(parents=True)
    (snap / "Traktor 3.11.1" / "collection.nml").write_bytes(Path(res["files"][0]).read_bytes())
    (snap / "warnings.json").write_text("[]")
    return TraktorSource().read(snap, SourceLocation(snap / "Traktor 3.11.1" / "collection.nml", version="3.11.1"))


# (ruta guardada, (VOLUME, DIR, FILE))
NML_WINDOWS = [
    ("D:/Música/Techno/x.mp3", ("D:", "/:Música/:Techno/:", "x.mp3")),
    ("D:/Mi música/Tema con espacios.mp3", ("D:", "/:Mi música/:", "Tema con espacios.mp3")),
    ("D:/Sets/[Live] #1 100% & más/a.mp3", ("D:", "/:Sets/:[Live] #1 100% & más/:", "a.mp3")),
    (nfd("D:/Canción/a.mp3"), ("D:", "/:" + nfd("Canción") + "/:", "a.mp3")),
    ("d:/x.mp3", ("D:", "/:", "x.mp3")),
    ("D:\\Música\\x.mp3", ("D:", "/:Música/:", "x.mp3")),
    ("//servidor/recurso/Música/x.mp3", ("//servidor/recurso", "/:Música/:", "x.mp3")),
]


class NmlWindowsTest(unittest.TestCase):
    def test_tabla(self):
        with windows(), patch.object(export_traktor, "boot_volume_name", side_effect=AssertionError("en Windows no hay disco de arranque")):
            for ruta, esperado in NML_WINDOWS:
                with self.subTest(ruta=ruta):
                    self.assertEqual(rutas.a_nml(ruta), esperado)
                    self.assertEqual(export_traktor.split_location(ruta), esperado)

    def test_ida_y_vuelta(self):
        with windows():
            for ruta, (volume, d, f) in NML_WINDOWS:
                if ruta.startswith("//"):
                    continue          # las rutas de red no se leen: A VERIFICAR
                with self.subTest(ruta=ruta):
                    self.assertEqual(location_to_path(volume, d, f), rutas.guardar(ruta))

    def test_clave_de_la_playlist(self):
        with windows():
            v, d, f = export_traktor.split_location("D:/Música/Techno/x.mp3")
        self.assertEqual(v + d + f, "D:/:Música/:Techno/:x.mp3")

    def test_solo_una_letra_es_un_disco(self):
        with windows():
            self.assertEqual(location_to_path("D:", "/:Música/:", "x.mp3"), "D:/Música/x.mp3")
            self.assertEqual(location_to_path("d:", "/:", "x.mp3"), "D:/x.mp3")
            # un NML con nombre de volumen (de una Mac) se lee como en macOS
            self.assertEqual(location_to_path("SSD DJ", "/:Música/:", "x.mp3"), unicodedata.normalize("NFC", "/Volumes/SSD DJ/Música/x.mp3"))
            self.assertEqual(export_traktor.split_location("/Volumes/SSD DJ/a/b.mp3", boot="HD"), ("SSD DJ", "/:a/:", "b.mp3"))
            self.assertEqual(export_traktor.split_location("/a.mp3", boot="HD"), ("HD", "/:", "a.mp3"))

    def test_exporta_y_lee_el_mismo_tema(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        todas = [r for r, _ in NML_WINDOWS if r[0] != "d" and "\\" not in r and not r.startswith("//")]
        with windows():
            c = make_db()
            ids = [add_track(c, r, f"T{i}", "A") for i, r in enumerate(todas)]
            res = export_traktor.export(c, [add_crate(c, "Caja", tracks=ids)], out_dir=tmp / "out")
            xml = Path(res["files"][0]).read_text(encoding="utf-8")
            dump = leer_nml(tmp, res)
        self.assertIn('VOLUME="D:"', xml)
        self.assertIn('DIR="/:M\u00fasica/:Techno/:"', xml)
        self.assertEqual(sorted(t.path for t in dump.tracks), sorted(todas))
        self.assertEqual(len(dump.crates[0].track_ext_ids), len(todas))


class NmlComoEnMacTest(unittest.TestCase):
    @staticmethod
    def split_antes(path, boot):
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2 and parts[0] == "Volumes":
            volume, parts = parts[1], parts[2:]
        else:
            volume = boot
        file = parts[-1] if parts else ""
        d = "/:" + "".join(p.replace(":", "//") + "/:" for p in parts[:-1])
        return volume, d, file.replace(":", "//")

    @staticmethod
    def location_antes(volume, dir, file):
        from batea.sources.traktor import _location_dir, _path_component, _unicode_forms
        volume = _path_component(volume)
        directory = _location_dir(dir).strip("/")
        relative = "/".join(part for part in (directory, _path_component(file)) if part)
        root_path = f"/{relative}"
        if not volume:
            candidates = [root_path]
        else:
            mount = f"/Volumes/{volume}"
            candidates = [f"{mount}/{relative}"]
            if any(os.path.realpath(form) == "/" for form in _unicode_forms(mount)):
                candidates.insert(0, root_path)
        for candidate in candidates:
            for form in _unicode_forms(candidate):
                if os.path.exists(form):
                    return form
        return unicodedata.normalize("NFC", candidates[-1])

    def test_split_location_es_la_expresion_de_antes(self):
        with mac():
            for r in MAC:
                with self.subTest(ruta=r):
                    self.assertEqual(export_traktor.split_location(r, boot="Macintosh HD"), self.split_antes(r, "Macintosh HD"))
            with patch.object(export_traktor, "boot_volume_name", return_value="HD"):
                self.assertEqual(export_traktor.split_location("/Users/x/a.mp3"), ("HD", "/:Users/:x/:", "a.mp3"))

    def test_location_to_path_es_la_expresion_de_antes(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (tmp / "Música").mkdir()
        (tmp / "Música" / "a b.mp3").write_bytes(b"x")
        nodo = "/:" + str(tmp).strip("/").replace("/", "/:") + "/:Música/:"
        casos = [(f"{v}", f"/:{d}/:", f) for v, d, f in [
            ("SSD DJ", "Música", "Canción.mp3"), ("SSD DJ", "Sets/Vol// 2", "ñ.mp3"), ("", "Users/x", "a.mp3"), ("X", "", "a.mp3")]]
        casos += [("", nodo, "a b.mp3"), ("Macintosh HD", nodo, "a b.mp3"), ("\ufeffSSD", "/:", "a.mp3")]
        with mac():
            for caso in casos:
                with self.subTest(caso=caso):
                    self.assertEqual(location_to_path(*caso), self.location_antes(*caso))
                    self.assertEqual(rutas.desde_nml(caso[0], "a/b"), f"/Volumes/{caso[0]}/a/b" if caso[0] else "/a/b")

    def test_carpeta_de_documentos(self):
        with mac():
            self.assertEqual(plataforma.carpeta_documentos(), Path.home() / "Documents")
            with patch.dict(os.environ, {"BATEA_TRAKTOR_DIR": ""}), patch.object(Path, "home", return_value=Path("/Users/dj")):
                with patch.object(Path, "iterdir", side_effect=FileNotFoundError):
                    self.assertEqual(_traktor_folders(), [])

    def test_en_mac_el_NML_exportado_no_cambia_de_forma(self):
        with mac():
            c = make_db()
            t = add_track(c, "/Volumes/Disco DJ/Sets: 1/Jardín: ecos.flac", "J", "A")
            res = export_traktor.export(c, [add_crate(c, "Caja", tracks=[t])], out_dir=Path(self.enterContext(tempfile.TemporaryDirectory())) / "o")
        loc = ET.parse(res["files"][0]).getroot().find(".//LOCATION")
        self.assertEqual(loc.attrib, {"DIR": "/:Sets// 1/:", "FILE": "Jardín// ecos.flac", "VOLUME": "Disco DJ", "VOLUMEID": "Disco DJ"})


class DocumentosWindowsTest(unittest.TestCase):
    def registro(self, valor):
        class Clave:
            def __enter__(self): return self
            def __exit__(self, *a): return False

        class Winreg:
            HKEY_CURRENT_USER = 1
            OpenKey = staticmethod(lambda *a: Clave())
            QueryValueEx = staticmethod(lambda k, nombre: (valor, 1) if nombre == "Personal" else (_ for _ in ()).throw(OSError()))
        return patch.dict(sys.modules, {"winreg": Winreg})

    def test_lee_la_carpeta_movida_del_registro(self):
        with windows(), self.registro("D:\\Docs\\Mis documentos"):
            self.assertEqual(plataforma.carpeta_documentos(), Path("D:\\Docs\\Mis documentos"))

    def test_sin_registro_usa_la_carpeta_personal(self):
        with windows(), patch.dict(sys.modules, {"winreg": None}), patch.dict(os.environ, {"USERPROFILE": "X:\\Usuarios\\dj"}):
            self.assertEqual(plataforma.carpeta_documentos(), Path("X:\\Usuarios\\dj") / "Documents")

    def test_traktor_busca_su_coleccion_en_documentos(self):
        docs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for v in ("Traktor 3.11.1", "Traktor 4.0.2", "Otra cosa"):
            (docs / "Native Instruments" / v).mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if k != "BATEA_TRAKTOR_DIR"}
        with patch.dict(os.environ, env, clear=True), patch.object(plataforma, "carpeta_documentos", return_value=docs):
            self.assertEqual([p.name for p in _traktor_folders()], ["Traktor 4.0.2", "Traktor 3.11.1"])


class TraktorEnVivoTest(unittest.TestCase):
    ABIERTAS = ["D:\\Música\\a.mp3", "\\\\?\\D:\\Música\\b ñ.flac", "C:\\Windows\\Media\\x.wav", "D:\\Traktor Factory Content\\f.mp3",
                "D:\\notas.txt", "d:\\Sets\\c.aiff"]

    def test_windows_deja_las_rutas_como_las_guarda_batea(self):
        with windows(), patch.object(nowplaying_traktor, "_IGNORE_PREFIXES", nowplaying_traktor._IGNORE_PREFIXES + ("c:\\windows\\",)), \
                patch.object(plataforma, "rutas_abiertas", return_value=self.ABIERTAS):
            self.assertEqual(nowplaying_traktor._open_audio_files((1,)), ["D:/Música/a.mp3", "D:/Música/b ñ.flac", "D:/Sets/c.aiff"])

    def test_letra_vieja_entra_con_la_de_hoy(self):
        # `discos.alinear` solo actúa con una letra vieja registrada; aquí se prueba que la salida pasa por `discos.guardar`
        with windows(), patch.object(nowplaying_traktor.discos, "guardar", side_effect=lambda p: "T:" + rutas.guardar(p)[2:]), \
                patch.object(plataforma, "rutas_abiertas", return_value=["R:\\Sets\\a.mp3"]):
            self.assertEqual(nowplaying_traktor._open_audio_files((1,)), ["T:/Sets/a.mp3"])

    @staticmethod
    def antes(abiertas):
        files = {}
        for path in abiertas:
            lower_path = path.casefold()
            if os.path.splitext(lower_path)[1] not in nowplaying_traktor._AUDIO_EXTS:
                continue
            if lower_path.startswith(nowplaying_traktor._IGNORE_PREFIXES) or any(part in nowplaying_traktor._FACTORY_DIRS for part in lower_path.split("/")[:-1]):
                continue
            if ".app/contents/" not in lower_path:
                files[path] = None
        return list(files)

    def test_mac_como_antes(self):
        abiertas = MAC + ["/Applications/Traktor.app/Contents/MacOS/x.mp3", "/System/Library/a.mp3", "/Volumes/X/Traktor Factory Content/a.mp3",
                          "/Users/dj/Music/Traktor/Mi tema.WAV", "/Users/dj/notas.txt", "/Volumes/X/Foo.app/Contents/Resources/a.mp3"]
        with mac(), patch.object(plataforma, "rutas_abiertas", return_value=abiertas):
            self.assertEqual(nowplaying_traktor._open_audio_files((1,)), self.antes(abiertas))
            self.assertTrue(self.antes(abiertas))


@SOLO_WINDOWS
class WindowsRealTest(unittest.TestCase):
    """Archivos reales en el disco temporal: la letra se lee de la ruta, nunca se supone."""

    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.unidad = os.path.splitdrive(str(self.dir))[0].upper()
        self.reales = []
        for nombre in ("Música (1) [x] #2 %3 & y.mp3", "Tema con espacios.mp3", "ñandú.mp3"):
            p = self.dir / "Sets" / nombre
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(b"x")
            self.reales.append(rutas.guardar(str(p)))

    def test_xml_de_rekordbox(self):
        c = make_db()
        ids = [add_track(c, r, f"T{i}", "A", 120) for i, r in enumerate(self.reales)]
        out = self.dir / "batea.xml"
        export_rekordbox.export(c, [add_crate(c, "Caja", tracks=ids)], False, out_path=out)
        xml = out.read_text(encoding="utf-8")
        self.assertIn(f"file://localhost/{self.unidad}/", xml)
        self.assertNotIn("%3A", xml)
        stats = cues.import_rb_xml(c, out)
        self.assertEqual((stats["tracks"], stats["not_found"]), (3, 0))
        self.assertEqual(sorted(r[0] for r in c.execute("SELECT track_id FROM rb_xml_tracks")), sorted(ids))

    def test_nml_de_traktor(self):
        c = make_db()
        ids = [add_track(c, r, f"T{i}", "A") for i, r in enumerate(self.reales)]
        res = export_traktor.export(c, [add_crate(c, "Caja", tracks=ids)], out_dir=self.dir / "out")
        self.assertEqual(res["missing"], 0)
        self.assertIn(f'VOLUME="{self.unidad}"', Path(res["files"][0]).read_text(encoding="utf-8"))
        dump = leer_nml(self.dir, res)
        self.assertEqual(sorted(t.path for t in dump.tracks), sorted(self.reales))
        self.assertTrue(all(os.path.exists(t.path) for t in dump.tracks))

    def test_documentos_existe(self):
        self.assertTrue(plataforma.carpeta_documentos().is_absolute())
