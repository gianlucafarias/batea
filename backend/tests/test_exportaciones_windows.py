"""Exportaciones, links y utilidades en Windows (etapa 2, bloque F): M3U, `count_missing`, `setplan._disk_of`, links `dir:`,
`dir_prefix`, `folder_refresh`, nombre del audio exportado y el aviso del cambio de letra.

Casi todo corre en cualquier sistema: el sistema operativo se fuerza con `plataforma.ES_WINDOWS` y los discos son carpetas temporales
(`CapaDeDiscos`). Las pruebas «como en Mac» copian la expresión que había antes en cada lugar que se cambió y exigen que el código nuevo dé lo mismo.
Lo último corre solo en Windows, con archivos reales.
"""
import json
import os
import sys
import tempfile
import unicodedata
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from batea import ai_tools, api, api_helpers, audio_export, db, discos, discover, export_common, export_m3u, links, plataforma, rutas, setplan
from tests.test_discos import BaseTemporal
from tests.test_export import add_crate, add_track, make_db

SOLO_WINDOWS = unittest.skipUnless(sys.platform == "win32", "archivos reales de Windows")


def nfd(s):
    return unicodedata.normalize("NFD", s)


@contextmanager
def windows():
    """Windows forzado; las letras que no existen en esta máquina cuentan como conectadas."""
    with patch.object(plataforma, "ES_WINDOWS", True), patch.object(discos, "presente", return_value=True):
        yield


def mac():
    return patch.object(plataforma, "ES_WINDOWS", False)


MAC = [
    "/Volumes/Música/Techno/Canción.mp3", nfd("/Volumes/Música/Techno/Canción.mp3"), "/Users/dj/Music/Tema con espacios.mp3",
    "/Volumes/X/ñandú/Tema ñ.mp3", nfd("/Volumes/X/ñandú/Tema ñ.mp3"), "/Volumes/SSD 1/[x] #1 %2 & y/Tema: uno.mp3", "/m/Uno.mp3", "/Uno.mp3",
]


class M3uTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.c = make_db()
        self.a = add_track(self.c, "D:/Música/Techno/Ñandú – Sol.mp3", "Sol", "Ñandú", duration=360.4)
        self.b = add_track(self.c, "//servidor/recurso/Sets/Luna.flac", "Luna", None)
        self.m = add_track(self.c, "/Volumes/Disco DJ/Sets/Luna.flac", "Luna", None)
        self.cid = add_crate(self.c, "Noche", tracks=[self.a, self.b, self.m])

    def test_en_windows_las_rutas_llevan_barra_invertida(self):
        with windows():
            res = export_m3u.export(self.c, [self.cid], out_dir=self.dir / "out")
            p = Path(res["files"][0])
            self.assertEqual(p.suffix, ".m3u8")
            self.assertEqual(p.read_bytes().decode("utf-8").splitlines(), [
                "#EXTM3U",
                "#EXTINF:360,Ñandú - Sol", "D:\\Música\\Techno\\Ñandú – Sol.mp3",
                "#EXTINF:-1,Luna", "\\\\servidor\\recurso\\Sets\\Luna.flac",
                "#EXTINF:-1,Luna", "\\Volumes\\Disco DJ\\Sets\\Luna.flac",
            ])

    def test_en_mac_la_ruta_se_escribe_tal_cual(self):
        paths = MAC + ["D:/Música/x.mp3"]
        tracks = {i: {"duration": 120.4, "path": p, "title": "T", "artist": "A"} for i, p in enumerate(paths)}
        with mac():
            lines = export_m3u.render(list(tracks), tracks).splitlines()
        self.assertEqual(lines[2::2], paths)
        antes = ["#EXTM3U"]      # lo que escribía antes
        for t in tracks.values():
            antes += ["#EXTINF:120,A - T", t["path"]]
        self.assertEqual(lines, antes)


class ContarFaltantesTest(BaseTemporal):
    def test_count_missing_con_letra_de_disco(self):
        self.capa.montar("R:", "AAAA0001", "Techno SSD")
        self.archivo("R:", "/Música/Uno.mp3")
        with db.conn() as c:
            ids = [add_track(c, p, "T", "A") for p in ("R:/Música/Uno.mp3", "R:/Música/Falta.mp3", "S:/No/Existe.mp3")]
            tracks = export_common.load_tracks(c, ids)
        self.assertEqual(export_common.count_missing(tracks), 2)


class DiscoDeTest(BaseTemporal):
    def disco(self, ruta):
        with db.conn() as c:
            tid = add_track(c, ruta, "T", "A") if ruta is not None else c.execute("INSERT INTO tracks(path, source) VALUES (NULL, 'local')").lastrowid
            return setplan._disk_of(c, tid)

    def test_windows_usa_la_etiqueta_del_disco(self):
        self.capa.montar("Q:", "SIS00001", "Windows")            # el sistema (la capa marca Q: como del sistema)
        self.capa.montar("R:", "AAAA0001", "Techno SSD")
        self.capa.montar("S:", "BBBB0002", "")
        discos.leer()
        self.assertEqual(self.disco("R:/Sets/Sub/a.mp3"), "Techno SSD (R:)")
        self.assertEqual(self.disco("S:/a.mp3"), "Disco (S:)")
        self.assertEqual(self.disco("U:/a.mp3"), "Disco (U:)")        # desconectado y sin etiqueta recordada
        self.assertIsNone(self.disco("Q:/Users/dj/a.mp3"))            # el disco del sistema no cuenta como externo
        self.assertIsNone(self.disco("/Uno.mp3"))
        self.assertIsNone(self.disco(None))
        self.assertEqual(self.disco("/Volumes/SSD DJ/a.wav"), "SSD DJ")      # una ruta de Mac guardada en Windows se lee como allá

    def test_una_etiqueta_recordada_sirve_con_el_disco_desconectado(self):
        self.capa.montar("R:", "AAAA0001", "Techno SSD")
        discos.leer()
        self.capa.desmontar("R:")
        discos.leer()
        self.assertEqual(self.disco("R:/Sets/a.mp3"), "Techno SSD (R:)")

    def test_mac_da_lo_mismo_que_antes(self):
        def antes(path):
            parts = (path or "").split("/")
            return parts[2] if len(parts) > 3 and parts[1] == "Volumes" else None
        paths = MAC + ["/Volumes/X", "/Volumes/X/", "/Volumes/X/Sets/Sub/a.mp3", "Volumes/X/a.mp3", "/Volumes/" + nfd("Música") + "/a.mp3", "D:/Música/x.mp3"]
        with mac():
            self.assertEqual([self.disco(p) for p in paths], [antes(p) for p in paths])


class LinksTest(unittest.TestCase):
    CARPETAS = ["D:/Música/Sets", "D:/", "d:/Música/Año: uno [2026]", "C:/Users/dj/Música", "//servidor/recurso/Sets", nfd("D:/Canción")]

    def test_ida_y_vuelta_con_letra_de_disco(self):
        with windows():
            for ruta in self.CARPETAS:
                with self.subTest(ruta=ruta):
                    url = links.crate_url("dir:" + ruta)
                    self.assertEqual(links.parse(url), {"kind": "carpeta", "value": ruta, "play": False})

    def test_en_windows_la_url_no_cambia_la_forma_de_armarse(self):
        with windows():
            self.assertEqual(links.crate_url("dir:D:/Música/Sets"), "batea://carpeta/D%3A/M%C3%BAsica/Sets")
            self.assertEqual(links.crate_url("dir:/Volumes/X"), "batea://carpeta//Volumes/X")      # la barra doble de siempre
            self.assertEqual(links.parse("batea://carpeta//Volumes/X")["value"], "/Volumes/X")
            self.assertEqual(links.parse("batea://carpeta/Volumes/X")["value"], "/Volumes/X")      # sin letra: se le antepone la barra como antes

    def test_mac_sigue_anteponiendo_la_barra(self):
        with mac():
            self.assertEqual(links.parse("batea://carpeta/D%3A/Musica")["value"], "/D:/Musica")
            self.assertEqual(links.parse("batea://carpeta/D:/Musica")["value"], "/D:/Musica")
            self.assertEqual(links.crate_url("dir:/Users/dj/Música/"), "batea://carpeta//Users/dj/M%C3%BAsica/")
            self.assertEqual(links.crate_url("dir:/"), "batea://carpeta//")
            self.assertEqual([links.parse(links.crate_url("dir:" + p))["value"] for p in MAC], MAC)


class DirPrefixTest(BaseTemporal):
    def test_windows(self):
        with windows():
            for crate, esperado in [
                ("dir:D:/Música/Sets", "D:/Música/Sets/"), ("dir:D:/Música/Sets/", "D:/Música/Sets/"), ("dir:D:/", "D:/"),
                ("dir:d:/x", "D:/x/"), ("dir:D:\\Música\\Sets\\", "D:/Música/Sets/"), ("dir://servidor/recurso/Sets", "//servidor/recurso/Sets/"),
            ]:
                with self.subTest(crate=crate):
                    self.assertEqual(api_helpers.dir_prefix(crate), esperado)

    def test_mac_da_lo_mismo_que_antes(self):
        with mac():
            for p in MAC + ["/", "/Volumes/X", "/Volumes/X/", "/Volumes/Mi Disco [2]/Año", ""]:
                with self.subTest(p=p):
                    self.assertEqual(api_helpers.dir_prefix("dir:" + p), p.rstrip("/") + "/")

    def test_nombre_de_la_caja_exportada(self):
        with windows(), db.conn() as c:
            self.assertEqual(api_helpers.crate_track_ids(c, "dir:D:/Música/Sets/")[0], "Sets")
            self.assertEqual(api_helpers.crate_track_ids(c, "dir:D:\\Música\\Techno")[0], "Techno")
        with mac(), db.conn() as c:
            for p, nombre in [("/Volumes/X/Sets/", "Sets"), ("/Users/dj/Música", "Música"), ("/", "Carpeta"), ("", "Carpeta")]:
                self.assertEqual(api_helpers.crate_track_ids(c, "dir:" + p)[0], nombre)
                self.assertEqual(nombre, os.path.basename(p.rstrip("/")) or "Carpeta")      # la expresión de antes

    def test_la_consulta_de_una_carpeta_trae_lo_de_abajo_y_no_otra_carpeta_parecida(self):
        self.capa.montar("R:", "AAAA0001", "Techno SSD")
        rutas_ = ["R:/Sets/Uno.mp3", "R:/Sets/Sub/Dos.mp3", "R:/Sets2/Tres.mp3", "R:/Música/Cuatro.mp3"]
        with db.conn() as c:
            for p in rutas_:
                self.archivo("R:", p[2:])
                c.execute("INSERT INTO tracks(path, source) VALUES (?, 'local')", (p,))

        def ids(crate):
            with db.conn() as c:
                return sorted(r["id"] for r in api_helpers.query_tracks(c, crate, {}, use_universe=False))
        self.assertEqual(ids("dir:R:/Sets"), [1, 2])
        self.assertEqual(ids("dir:R:/Sets/"), [1, 2])
        self.assertEqual(ids("dir:R:\\Sets\\Sub"), [2])
        self.assertEqual(ids("dir:R:/"), [1, 2, 3, 4])


class FolderRefreshTest(unittest.TestCase):
    def llamar(self, carpeta):
        with patch.object(discover, "start", return_value=SimpleNamespace(ok=True)) as start:
            r = api.folder_refresh(SimpleNamespace(folder=carpeta))
        return r, start

    def test_rechaza_rutas_relativas_y_con_puntos(self):
        for malo in ("Sets/Techno", "", ".", "../x"):
            with self.subTest(malo=malo), self.assertRaises(HTTPException) as e:
                self.llamar(malo)
            self.assertEqual(e.exception.status_code, 400)

    @unittest.skipIf(sys.platform == "win32", "ruta de macOS")
    def test_mac_acepta_una_ruta_absoluta(self):
        r, start = self.llamar("/Volumes/X/Sets")
        self.assertEqual(r, {"ok": True})
        start.assert_called_once_with(folder=Path("/Volumes/X/Sets"))
        with self.assertRaises(HTTPException):
            self.llamar("/Volumes/X/../Sets")

    @SOLO_WINDOWS
    def test_windows_acepta_la_letra_del_disco(self):
        for ok in ("D:/Música/Sets", "D:\\Música\\Sets", "D:/", "//servidor/recurso/Sets"):
            with self.subTest(ok=ok):
                self.assertEqual(self.llamar(ok)[0], {"ok": True})
        for malo in ("D:", "D:Música", "D:/Música/../x", "\\Música"):
            with self.subTest(malo=malo), self.assertRaises(HTTPException):
                self.llamar(malo)


class NombreDelAudioTest(unittest.TestCase):
    def nombre(self, name, folder="D:/x" if sys.platform == "win32" else "/tmp/x"):
        body = audio_export.StartExport(folder=folder, name=name, format="wav", frames=10, title="t")
        try:
            return audio_export._target(body)
        except HTTPException:
            return None

    def test_windows_rechaza_lo_que_el_sistema_no_deja(self):
        malos = ["a/b", "a\\b", "a:b", "a*b", "a?b", 'a"b', "a<b", "a>b", "a|b", "a\x01b", "termina.", ".", ".."]
        buenos = ["Set 2026", "Año [Nuevo] & Co", "Canción #1 (mix)", "a.b"]
        with windows():
            for n in malos:
                with self.subTest(n=n):
                    self.assertIsNone(self.nombre(n))
            for n in buenos:
                with self.subTest(n=n):
                    self.assertIsNotNone(self.nombre(n))

    def test_mac_da_lo_mismo_que_antes(self):
        def antes(name):
            name = name.strip()
            return not name or name in {".", ".."} or any(ch in name for ch in "/:\0") or len(name.encode("utf-8")) > 250
        nombres = ["Set 2026", "Año [Nuevo] & Co", "a/b", "a:b", "a\\b", "a*b", "a?b", 'a"b', "a<b", "a|b", "termina.", ".", "..", "a\x01b", "ñ" * 126, "ñ" * 125]
        with mac():
            for n in nombres:
                with self.subTest(n=n):
                    self.assertEqual(self.nombre(n) is None, antes(n))


class OtrasRutasTest(unittest.TestCase):
    """`ai_tools._folder` y el contexto de carpeta de `recommend` usan `os.path.dirname/basename`, que sirven con `D:/`."""

    def test_carpeta_del_tema(self):
        self.assertEqual(ai_tools._folder("D:/Música/Techno/x.mp3"), "Techno")
        self.assertEqual(ai_tools._folder("/Volumes/X/Sets/x.mp3"), "Sets")
        self.assertEqual(ai_tools._folder(None), "")


class AvisoTest(BaseTemporal):
    REGISTRO = {"etiqueta": "Techno SSD", "de": "D:", "a": "F:", "filas": 12, "fecha": "2026-12-16T10:00:00"}

    def anotar(self, **cambios):
        with db.conn() as c:
            db.set_meta(c, "discos_ultima_correccion", json.dumps({**self.REGISTRO, **cambios}))

    def test_devuelve_la_correccion_una_sola_vez(self):
        self.assertIsNone(discos.aviso())
        self.anotar()
        r = discos.aviso()
        self.assertEqual(r["texto"], "Tu disco «Techno SSD» ahora está en F:. Batea actualizó 12 temas.")
        self.assertEqual((r["de"], r["a"], r["filas"]), ("D:", "F:", 12))
        self.assertIsNone(discos.aviso())
        self.assertIsNone(discos.aviso())
        self.anotar(a="G:", fecha="2026-12-17T09:00:00")      # una corrección nueva vuelve a avisar
        self.assertIn("ahora está en G:", discos.aviso()["texto"])
        self.assertIsNone(discos.aviso())

    def test_sin_etiqueta_y_con_un_solo_tema(self):
        self.anotar(etiqueta="", filas=1)
        self.assertEqual(discos.aviso()["texto"], "Tu disco ahora está en F:. Batea actualizó 1 tema.")

    def test_el_endpoint_lo_devuelve_una_vez(self):
        self.assertEqual(api.discos_aviso(), {"aviso": None})
        self.anotar()
        self.assertIn("Techno SSD", api.discos_aviso()["aviso"]["texto"])
        self.assertEqual(api.discos_aviso(), {"aviso": None})

    def test_en_mac_nunca_hay_aviso(self):
        self.anotar()
        with mac():
            self.assertIsNone(discos.aviso())
            self.assertEqual(api.discos_aviso(), {"aviso": None})
        self.assertIsNotNone(discos.aviso())          # el registro sigue sin marcar: en Mac ni siquiera se mira

    def test_la_correccion_deja_el_registro_que_lee_el_aviso(self):
        self.capa.montar("R:", "AAAA0001", "Techno SSD")
        self.archivo("R:", "/Sets/Uno.mp3")
        with db.conn() as c:
            c.execute("INSERT INTO discos(serie, etiqueta, letra, visto) VALUES ('AAAA0001', 'Techno SSD', 'S:', '2026-01-01')")
            c.execute("INSERT INTO tracks(path, source) VALUES ('S:/Sets/Uno.mp3', 'local')")
        self.assertEqual(discos.corregir(), 1)
        r = discos.aviso()
        self.assertEqual(r["texto"], "Tu disco «Techno SSD» ahora está en R:. Batea actualizó 1 tema.")
        self.assertIsNone(discos.aviso())


@SOLO_WINDOWS
class M3uRealTest(unittest.TestCase):
    def test_el_m3u_tiene_las_rutas_nativas_y_los_archivos_existen(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archivos = [base / "Música" / "Ñandú – Sol.mp3", base / "Sets [2026]" / "Luna ñ.flac"]
            c = make_db()
            ids = []
            for f in archivos:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b"x")
                ids.append(add_track(c, rutas.guardar(str(f)), f.stem, "A", duration=100))
            cid = add_crate(c, "Noche", tracks=ids)
            res = export_m3u.export(c, [cid], out_dir=base / "out")
            self.assertEqual(res["missing"], 0)
            lineas = Path(res["files"][0]).read_bytes().decode("utf-8").splitlines()
            rutas_m3u = [x for x in lineas if not x.startswith("#")]
            self.assertEqual(rutas_m3u, [str(f) for f in archivos])
            for r in rutas_m3u:
                self.assertIn("\\", r)
                self.assertNotIn("/", r)
                self.assertTrue(os.path.exists(r))
            self.assertEqual(Path(res["files"][0]).suffix, ".m3u8")


if __name__ == "__main__":
    unittest.main()
