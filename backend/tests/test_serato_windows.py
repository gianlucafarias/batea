"""Serato en Windows (etapa 2, bloque E): rutas relativas a la raíz del disco, bibliotecas por disco y letra vieja.

Casi todo corre en cualquier sistema: se fuerza `plataforma.ES_WINDOWS` y los discos son carpetas temporales (`CapaDeDiscos`).
Las pruebas de equivalencia con macOS copian la expresión de antes y comprueban que el código nuevo da lo mismo.
Lo último corre con archivos reales (en Windows, la raíz es la letra de la carpeta temporal).
No hay una biblioteca real de Serato en Windows: los formatos son los mejor documentados (ver `docs/windows-etapa2.md`, bloque E).
"""
import os
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from batea import discos, plataforma, rutas
from batea.sources import serato
from batea.sources.serato import SeratoSource, _audio_path, _Library, _uri_path
from tests.fixtures.serato.build import SHARD, record, write
from tests.test_discos import CapaDeDiscos

SOLO_MAC = unittest.skipUnless(sys.platform == "darwin", "equivalencia con macOS")
NFC = "Música/Año ñandú.mp3"
NFD = unicodedata.normalize("NFD", NFC)


def windows():
    return patch.object(plataforma, "ES_WINDOWS", True)


class RutasRelativasTests(unittest.TestCase):
    """`_audio_path` y `_uri_path` con la forma de Windows: la ruta de Serato no lleva letra."""

    def test_tabla_de_rutas_relativas_a_la_raiz_del_disco(self):
        casos = [
            ("Music/a.mp3", "E:/Music/a.mp3"),                 # el ejemplo de serato-tools #55
            ("Music\\a.mp3", "E:/Music/a.mp3"),                # barra invertida
            ("/Music/a.mp3", "E:/Music/a.mp3"),                # con barra inicial
            ("Mi música/a b.mp3", "E:/Mi música/a b.mp3"),    # espacios y acentos
            ("Music/Sub/../a.mp3", "E:/Music/a.mp3"),
            ("e:/Music/a.mp3", "E:/Music/a.mp3"),              # ya trae letra: se deja (en mayúscula)
            ("F:\\Otro\\a.mp3", "F:/Otro/a.mp3"),
            ("//servidor/recurso/a.mp3", "//servidor/recurso/a.mp3"),
            (NFC, "E:/" + NFC),                                # sin conversión: se guarda lo que escribió Serato
            (NFD, "E:/" + NFD),
        ]
        with windows():
            for crudo, esperado in casos:
                with self.subTest(crudo=crudo):
                    self.assertEqual(_audio_path(crudo, Path("E:/")), esperado)
            self.assertNotEqual(_audio_path(NFC, Path("E:/")), _audio_path(NFD, Path("E:/")))
            self.assertIsNone(_audio_path("a\0b", Path("E:/")))
            self.assertIsNone(_audio_path(None, Path("E:/")))

    def test_uri(self):
        with windows():
            self.assertEqual(_uri_path("file:///D:/M%C3%BAsica/x.mp3"), "D:/Música/x.mp3")
            self.assertEqual(_uri_path("file://localhost/D:/x%20y.mp3"), "D:/x y.mp3")
            self.assertEqual(_uri_path("D:\\x.mp3"), "D:\\x.mp3")
            self.assertEqual(_uri_path("Music/a.mp3"), "Music/a.mp3")
            self.assertIsNone(_uri_path("streaming://tidal/1"))
            self.assertIsNone(_uri_path("file://servidor/recurso/x.mp3"))
            self.assertEqual(_audio_path("file:///D:/M%C3%BAsica/x.mp3", Path("E:/")), "D:/Música/x.mp3")

    def test_raiz_de_otro_disco(self):
        with windows():
            self.assertEqual(_audio_path("Music/a.mp3", Path("D:/")), "D:/Music/a.mp3")
            self.assertEqual(_audio_path("Music/a.mp3", Path("c:/")), "C:/Music/a.mp3")

    def test_letra_vieja_pasa_a_la_de_hoy(self):
        """La biblioteca se grabó cuando el disco era `W:`; hoy está en `X:`. Serato no cambia (no lleva letra): la ruta sale con la letra nueva."""
        with tempfile.TemporaryDirectory() as tmp, CapaDeDiscos(Path(tmp)) as capa:
            capa.montar("X:", "AAAA0002")
            (Path(tmp) / "disco-AAAA0002" / "Música").mkdir()
            (Path(tmp) / "disco-AAAA0002" / "Música" / "x.mp3").touch()
            with patch.dict(discos._viejas, {"W:": "X:"}):
                # relativa a la raíz de la `W:` vieja (así quedó en una base anterior) y una ruta absoluta con la letra vieja
                self.assertEqual(_audio_path("Música/x.mp3", Path("W:/")), "X:/Música/x.mp3")
                self.assertEqual(_audio_path("W:\\Música\\x.mp3", Path("E:/")), "X:/Música/x.mp3")
                self.assertEqual(_audio_path("Música/otro.mp3", Path("W:/")), "W:/Música/otro.mp3")    # no existe en X:


class MacEquivalenciaTests(unittest.TestCase):
    """En macOS el código nuevo da lo mismo que la expresión de antes."""

    @staticmethod
    def antes_audio(raw, root):
        decoded = _uri_path(raw) if raw else None
        if not decoded or "\0" in decoded:
            return None
        path = os.path.normpath(str(root / decoded))
        nfc = unicodedata.normalize("NFC", path)
        nfd = unicodedata.normalize("NFD", path)
        if Path(path).is_relative_to(root):
            relative = unicodedata.normalize("NFD", str(Path(path).relative_to(root)))
            nfd_on_mount = str(root / relative)
        else:
            nfd_on_mount = nfd
        for candidate in dict.fromkeys((nfc, path, nfd_on_mount, nfd)):
            if os.path.exists(candidate):
                return candidate
        return nfc

    @staticmethod
    def antes_uri(value):
        if value.lower().startswith("file:"):
            try:
                uri = urlsplit(value)
            except ValueError:
                return None
            return unquote(uri.path) if uri.netloc in {"", "localhost"} else None
        return value if "://" not in value else None

    @SOLO_MAC
    def test_audio_path_igual_que_antes(self):
        with tempfile.TemporaryDirectory() as tmp:
            disco = Path(tmp) / "Volumes" / "Mi disco"
            (disco / "Música").mkdir(parents=True)
            (disco / unicodedata.normalize("NFD", "Música/ñandú.mp3")).touch()
            crudos = ["Users/yo/Music/Bajo Ámbar.aiff", "/Users/yo/Music/Sol.mp3", NFC, NFD, "Música/ñandú.mp3", "Sets/a b.flac",
                      "Music/../x.mp3", "/Volumes/Otro/Música/x.mp3", "file:///Users/yo/M%C3%BAsica/x.mp3", "streaming://x/1", "a\0b", "", None]
            for root in (Path("/"), disco):
                for crudo in crudos:
                    with self.subTest(root=str(root), crudo=crudo):
                        self.assertEqual(_audio_path(crudo, root), self.antes_audio(crudo, root))

    @SOLO_MAC
    def test_uri_igual_que_antes(self):
        for valor in ["file:///Users/yo/M%C3%BAsica/x.mp3", "file://localhost/Volumes/X/a%20b.mp3", "file://otro/x.mp3",
                      "/Users/yo/x.mp3", "Music/a.mp3", "streaming://tidal/1", "FILE:///a/b"]:
            with self.subTest(valor=valor):
                self.assertEqual(_uri_path(valor), self.antes_uri(valor))

    @SOLO_MAC
    def test_volumen_igual_que_antes(self):
        for raiz in (Path("/"), Path("/Volumes/Mi disco"), Path("/Volumes/ñandú")):
            with self.subTest(raiz=str(raiz)):
                self.assertEqual(_Library(raiz / "x", raiz).volume, raiz.name or None)


class BibliotecasTests(unittest.TestCase):
    """Dónde busca Serato y con qué raíz: el disco del sistema (carpeta Música) y un `_Serato_` en la raíz de cada disco."""

    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.temp / "usuario"
        self.discos = self.temp / "discos"
        capa = self.enterContext(CapaDeDiscos(self.temp / "capa"))
        for letra in ("Y", "Z"):
            (self.discos / letra).mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {"BATEA_SERATO_DIR": str(self.home)}))
        self.capa = capa

    def candidatos(self):
        fuente = SeratoSource(volumes=self.discos)
        return fuente, {(lib.path, lib.root, lib.volume) for lib in fuente._candidates()}

    def test_disco_del_sistema_y_discos_externos(self):
        fuente, libs = self.candidatos()
        boot = fuente.boot
        self.assertEqual(fuente.music, self.home / "Music")
        self.assertIn((self.home / "Music/_Serato_/database V2", boot, rutas.partir_raiz(str(boot))[0] or None), libs)
        for letra in ("Y", "Z"):
            raiz = Path(f"{letra}:/")
            self.assertIn((self.discos / letra / SHARD, raiz, f"{letra}:"), libs)
            self.assertIn((self.discos / letra / "_Serato_/database V2", raiz, f"{letra}:"), libs)

    def test_la_carpeta_del_disco_del_sistema_no_cuenta_como_otro_disco(self):
        fuente = SeratoSource(volumes=self.discos)
        write(fuente.music / "_Serato_/database V2", record("vrsn", "2.0/Serato Scratch LIVE Database"))
        write(self.discos / "Z" / "_Serato_/database V2", record("vrsn", "2.0/Serato Scratch LIVE Database"))
        info = fuente.discover()
        self.assertEqual(info.detail, "también en el disco Z:")
        self.assertEqual({loc.volume for loc in info.locations} - {None}, {"Z:", fuente.boot_volume} - {None})

    def test_carpeta_musica_de_otro_disco(self):
        """La carpeta Música puede estar en otro disco (registro de Windows): la raíz es el disco de esa carpeta."""
        musica = self.discos / "Y" / "Mi musica"
        with patch.object(plataforma, "carpeta_musica", lambda: musica):
            fuente = SeratoSource(volumes=self.discos)
        self.assertEqual(fuente.music, self.home / "Music")        # con BATEA_SERATO_DIR manda la carpeta indicada
        self.assertEqual(fuente._raiz_de(musica), Path("Y:/"))
        self.assertEqual(fuente._raiz_de(self.discos / "Z" / "x"), Path("Z:/"))


class MusicaTests(unittest.TestCase):
    """La carpeta Música del usuario (donde está la `_Serato_` del disco del sistema) y los lugares de la librería nueva."""

    def registro(self, valor):
        class Clave:
            def __enter__(self): return self
            def __exit__(self, *a): return False

        class Winreg:
            HKEY_CURRENT_USER = 1
            OpenKey = staticmethod(lambda *a: Clave())
            QueryValueEx = staticmethod(lambda k, nombre: (valor, 1) if nombre == "My Music" else (_ for _ in ()).throw(OSError()))
        return patch.dict(sys.modules, {"winreg": Winreg})

    def test_windows_lee_la_carpeta_movida_del_registro(self):
        with windows(), self.registro("E:\\Mi música"):
            self.assertEqual(plataforma.carpeta_musica(), Path("E:\\Mi música"))

    def test_windows_sin_registro_usa_la_carpeta_personal(self):
        with windows(), patch.dict(sys.modules, {"winreg": None}), patch.dict(os.environ, {"USERPROFILE": "X:\\Usuarios\\dj"}):
            self.assertEqual(plataforma.carpeta_musica(), Path("X:\\Usuarios\\dj") / "Music")

    def test_lugares_de_la_libreria_nueva(self):
        with windows():
            soportes = plataforma.serato_soportes()
            self.assertEqual(soportes[0], plataforma.serato_soporte())      # la suposición de siempre va primero
            self.assertEqual(len(set(soportes)), len(soportes))
            self.assertIn(Path("AppData/Local/Serato/Serato DJ/Library"), soportes)

    @SOLO_MAC
    def test_en_mac_no_cambia(self):
        self.assertEqual(plataforma.carpeta_musica(), Path.home() / "Music")
        self.assertEqual(plataforma.serato_soportes(), [Path("Library/Application Support/Serato/Library")])
        self.assertEqual(serato._SUPPORT, plataforma.serato_soporte())


class ArchivosRealesTests(unittest.TestCase):
    """Una biblioteca `_Serato_` mínima en una carpeta temporal real: las rutas que salen existen.

    En Windows la raíz es la letra de la carpeta temporal (la rutas de Serato son relativas a ella); en macOS corre con la forma de Windows forzada."""

    def test_la_biblioteca_se_lee_y_las_rutas_existen(self):
        with tempfile.TemporaryDirectory() as tmp, windows():
            temp = Path(tmp).resolve()
            audio = temp / "audio" / "Año ñandú 1.mp3"
            audio.parent.mkdir()
            audio.touch()
            relativa = audio.relative_to(audio.anchor).as_posix()          # `Users/.../audio/...`, sin letra, como la escribe Serato
            home = temp / "home"
            write(home / "Music/_Serato_/database V2",
                  record("vrsn", "2.0/Serato Scratch LIVE Database")
                  + record("otrk", record("pfil", relativa) + record("tsng", "Tema real")))
            with patch.dict(os.environ, {"BATEA_SERATO_DIR": str(home)}):
                fuente = SeratoSource()
                loc = fuente.discover().locations[0]
                dump = fuente.read(fuente.snapshot(loc, temp / "cache"), loc)
            pista, = dump.tracks
            self.assertEqual(pista.path, rutas.guardar(str(audio)))
            self.assertTrue(os.path.exists(pista.path))
            self.assertEqual(pista.path_raw, relativa)


if __name__ == "__main__":
    unittest.main()
