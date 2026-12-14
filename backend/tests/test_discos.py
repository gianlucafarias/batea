"""Discos y cambio de letra automático (etapa 2 de Windows, bloque C).

Casi todo corre en cualquier sistema: se fuerza `plataforma.ES_WINDOWS` y los discos son carpetas temporales
(`CapaDeDiscos`), así que las comprobaciones de «el archivo existe» son reales. Lo de macOS prueba que `plataforma.discos`,
`discover.roots/volumes` y la presencia dan lo mismo que antes. Lo último corre solo en Windows, con los discos del sistema.
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from batea import api_helpers, config, db, discos, discover, folders, jobs, plataforma, rutas
from batea.plataforma import Disco
from batea.sources.base import SrcTrack

SOLO_MAC = unittest.skipUnless(sys.platform == "darwin", "equivalencia con macOS")
SOLO_WINDOWS = unittest.skipUnless(sys.platform == "win32", "discos reales de Windows")


class CapaDeDiscos:
    """Discos de mentira: cada letra apunta a una carpeta temporal. Reemplaza las funciones de `plataforma` y el sistema de archivos
    para las rutas `R:/…`, así que `os.path.exists` y `os.listdir` leen de verdad esas carpetas."""

    def __init__(self, base: Path):
        self.base = base
        self.montados: dict[str, tuple[str, str, str, Path]] = {}     # letra -> (serie, etiqueta, tipo, carpeta)
        self.real = {"listdir": os.listdir, "exists": os.path.exists, "isdir": os.path.isdir}

    def montar(self, letra, serie, etiqueta="", tipo="fijo", carpeta=None):
        carpeta = carpeta or self.base / f"disco-{serie}"
        carpeta.mkdir(parents=True, exist_ok=True)
        self.montados[letra] = (serie, etiqueta, tipo, carpeta)
        return carpeta

    def desmontar(self, letra):
        self.montados.pop(letra, None)

    def lista(self):
        return [Disco(f"{letra}/", letra, etq, serie, tipo, letra == "Q:")
                for letra, (serie, etq, tipo, _) in sorted(self.montados.items())]

    def redirigir(self, p):
        if isinstance(p, str) and len(p) >= 2 and p[1] == ":" and p[:2].upper() in self.montados and (len(p) == 2 or p[2] in "/\\"):
            return str(self.montados[p[:2].upper()][3]) + p[2:]
        return p

    def existe(self, p):
        return self.real["exists"](self.redirigir(p))

    def __enter__(self):
        self.parches = [
            patch.object(plataforma, "ES_WINDOWS", True),
            patch.object(plataforma, "discos", self.lista),
            patch.object(plataforma, "letras_montadas", lambda: set(self.montados)),
            patch.object(plataforma, "serie_de", lambda letra: self.montados[letra][0] if letra in self.montados else None),
            patch.object(discos, "_existe", self.existe),
            patch.object(os, "listdir", lambda p=".": self.real["listdir"](self.redirigir(p))),
            patch.object(os.path, "exists", self.existe),
            patch.object(os.path, "isdir", lambda p: self.real["isdir"](self.redirigir(p))),
        ]
        for p in self.parches:
            p.start()
        api_helpers.reset_online_cache()
        return self

    def __exit__(self, *a):
        for p in reversed(self.parches):
            p.stop()
        api_helpers.reset_online_cache()


class BaseTemporal(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "APP_DIR", self.root / "app"))
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        self.enterContext(patch.object(folders, "HOME", str(self.root / "casa")))
        (self.root / "casa").mkdir()
        self.capa = self.enterContext(CapaDeDiscos(self.root))
        self.restaurar = (discos._recordadas, discos._etiquetas, discos._sistema, discos._viejas, discos._montados)
        self.addCleanup(self.volver_al_estado)
        self.vaciar_estado()
        db.init()

    def vaciar_estado(self):
        discos._recordadas, discos._etiquetas, discos._sistema, discos._viejas, discos._montados = {}, {}, set(), {}, set()

    def volver_al_estado(self):
        discos._recordadas, discos._etiquetas, discos._sistema, discos._viejas, discos._montados = self.restaurar

    def archivo(self, letra, ruta):
        p = Path(self.capa.redirigir(f"{letra}{ruta}"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return p

    def filas(self, tabla, col="path"):
        with db.conn() as c:
            return sorted(r[0] for r in c.execute(f"SELECT {col} FROM {tabla}"))


class TablaTest(BaseTemporal):
    def test_la_tabla_discos_solo_existe_en_windows(self):
        def tablas():
            with closing(sqlite3.connect(config.DB_PATH)) as c:
                return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("discos", tablas())          # esta clase fuerza Windows
        (self.root / "batea.db").unlink()
        with patch.object(plataforma, "ES_WINDOWS", False):
            db.init()
        self.assertNotIn("discos", tablas())

    def test_leer_anota_cada_disco_con_su_letra_y_etiqueta(self):
        self.capa.montar("Q:", "AAAA0001", "Windows")
        self.capa.montar("R:", "BBBB0002", "Techno SSD")
        self.capa.montar("Y:", "", "", tipo="red")          # sin serie: no se anota
        discos.leer()
        with db.conn() as c:
            filas = [tuple(r) for r in c.execute("SELECT serie, etiqueta, letra FROM discos ORDER BY serie")]
        self.assertEqual(filas, [("AAAA0001", "Windows", "Q:"), ("BBBB0002", "Techno SSD", "R:")])
        self.assertEqual(discos.nombre("R:"), "Techno SSD (R:)")
        self.assertEqual(discos.nombre("S:"), "Disco (S:)")


class PresenciaTest(BaseTemporal):
    def test_presente_ausente_y_otro_disco_en_la_misma_letra(self):
        self.capa.montar("R:", "BBBB0002", "SSD")
        self.archivo("R:", "/Sets/a.mp3")
        discos.leer()
        self.assertTrue(api_helpers.is_online("R:/Sets/a.mp3"))
        self.assertFalse(api_helpers.is_online("R:/Sets/falta.mp3"))

        self.capa.desmontar("R:")                                  # desconectado
        api_helpers.reset_online_cache()
        self.assertFalse(api_helpers.is_online("R:/Sets/a.mp3"))
        self.assertTrue(api_helpers.FileCheck().exists("R:/Sets/a.mp3"))     # no se puede comprobar: se da por presente

        otra = self.capa.montar("R:", "CCCC0003", "Otro")          # otro disco ocupa la letra y todavía no se lo conoce
        (otra / "Sets").mkdir()
        (otra / "Sets" / "a.mp3").write_bytes(b"x")
        api_helpers.reset_online_cache()
        self.assertFalse(api_helpers.is_online("R:/Sets/a.mp3"))   # «esa letra ahora es otro disco»
        self.assertTrue(api_helpers.FileCheck().exists("R:/Sets/a.mp3"))

    def test_mark_online_usa_la_misma_regla(self):
        self.capa.montar("R:", "BBBB0002", "SSD")
        self.archivo("R:", "/Sets/a.mp3")
        discos.leer()
        rows = [{"id": 1, "path": "R:/Sets/a.mp3"}, {"id": 2, "path": "S:/Sets/b.mp3"}]
        with db.conn() as c:
            api_helpers.mark_online(c, rows)
        self.assertEqual([r["online"] for r in rows], [True, False])


class CorreccionTest(BaseTemporal):
    """El mismo disco (misma serie) vuelve con otra letra: Batea corrige sus rutas solo."""

    def preparar(self):
        # el disco A estaba en R: y tenía estos archivos; el disco B tiene hoy la R:
        dir_a = self.capa.montar("R:", "AAAA0001", "Techno SSD")
        for nombre in ("a.mp3", "c.mp3"):
            self.archivo("R:", f"/Sets/{nombre}")
        self.archivo("R:", "/Skip/x.mp3")
        discos.leer()
        with db.conn() as c:
            discover.init(c)
            for p in ("R:/Sets/a.mp3", "R:/Sets/b.mp3", "R:/Sets/c.mp3", "R:/Otro/ajeno.mp3"):
                c.execute("INSERT INTO tracks(path, source) VALUES (?, 'local')", (p,))
            c.execute("INSERT INTO track_quality(track_id, path, info) VALUES (1, 'R:/Sets/a.mp3', '{}')")
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES ('R:/Sets/a.mp3', 'copy', 1)")
            c.execute("INSERT INTO ignored_folders(path) VALUES ('R:/Skip')")
            c.execute("INSERT INTO tracks(path, source) VALUES ('T:/Sets/c.mp3', 'local')")     # ya hay una fila con la ruta nueva
        # ahora: A en T: y otro disco B en R: (con un archivo que A no tiene)
        self.capa.desmontar("R:")
        self.capa.montar("T:", "AAAA0001", "Techno SSD", carpeta=dir_a)
        otro = self.capa.montar("R:", "BBBB0002", "Otro")
        (otro / "Otro").mkdir()
        (otro / "Otro" / "ajeno.mp3").write_bytes(b"x")

    def test_reescribe_solo_lo_que_existe_en_la_letra_nueva(self):
        self.preparar()
        with patch.object(jobs, "running", return_value=None):
            discos.actualizar()
        self.assertEqual(self.filas("tracks"), [
            "R:/Otro/ajeno.mp3",           # del otro disco: no existe en T:
            "R:/Sets/b.mp3",               # no existe en T:: se queda como estaba
            "R:/Sets/c.mp3",               # existe en T:, pero esa ruta ya es otra fila: se salta
            "T:/Sets/a.mp3",
            "T:/Sets/c.mp3",
        ])
        self.assertEqual(self.filas("found_files"), ["T:/Sets/a.mp3"])
        self.assertEqual(self.filas("ignored_folders"), ["T:/Skip"])
        self.assertEqual(self.filas("track_quality"), ["T:/Sets/a.mp3"])
        with db.conn() as c:
            self.assertEqual(c.execute("SELECT letra FROM discos WHERE serie='AAAA0001'").fetchone()[0], "T:")
            reg = json.loads(db.get_meta(c, "discos_ultima_correccion"))
        self.assertEqual({k: reg[k] for k in ("etiqueta", "de", "a", "filas")}, {"etiqueta": "Techno SSD", "de": "R:", "a": "T:", "filas": 3})
        self.assertEqual(len(list((config.APP_DIR / "backups").glob("batea-*.db"))), 1)      # una copia, hecha antes
        with patch.object(jobs, "running", return_value=None):
            discos.actualizar()                                                              # ya no hay nada que corregir
        self.assertEqual(len(list((config.APP_DIR / "backups").glob("batea-*.db"))), 1)

    def test_no_corrige_con_una_importacion_de_rekordbox_en_curso(self):
        self.preparar()
        with patch.object(jobs, "running", return_value=object()):
            discos.actualizar()
        self.assertIn("R:/Sets/a.mp3", self.filas("tracks"))
        with patch.object(jobs, "running", return_value=None):
            discos.actualizar()
        self.assertIn("T:/Sets/a.mp3", self.filas("tracks"))

    def test_si_la_letra_vieja_sigue_con_el_mismo_disco_no_hay_nada_que_corregir(self):
        self.capa.montar("R:", "AAAA0001", "SSD")
        self.archivo("R:", "/Sets/a.mp3")
        discos.leer()
        with db.conn() as c:
            c.execute("INSERT INTO tracks(path, source) VALUES ('R:/Sets/a.mp3', 'local')")
        with patch.object(jobs, "running", return_value=None):
            discos.actualizar()
        self.assertEqual(self.filas("tracks"), ["R:/Sets/a.mp3"])
        self.assertEqual(list((config.APP_DIR / "backups").glob("batea-*.db")), [])


class LetraVieja(BaseTemporal):
    """Lo que llega de rekordbox o Traktor con la letra de antes se guarda con la de hoy."""

    def setUp(self):
        super().setUp()
        carpeta = self.capa.montar("R:", "AAAA0001", "SSD")
        self.archivo("R:", "/Sets/a.mp3")
        discos.leer()
        self.capa.desmontar("R:")
        self.capa.montar("T:", "AAAA0001", "SSD", carpeta=carpeta)

    def test_antes_de_corregir_y_despues(self):
        discos.leer()                                        # el disco ya está en T:, la tabla todavía dice R:
        self.assertEqual(discos.guardar("R:\\Sets\\a.mp3"), "T:/Sets/a.mp3")
        self.assertEqual(discos.guardar("R:/Sets/no-esta.mp3"), "R:/Sets/no-esta.mp3")      # no existe en T:
        self.assertEqual(discos.guardar("S:/Sets/a.mp3"), "S:/Sets/a.mp3")
        with patch.object(jobs, "running", return_value=None):
            discos.actualizar()
        self.assertEqual(discos.guardar("R:/Sets/a.mp3"), "T:/Sets/a.mp3")                   # la letra vieja se recuerda
        self.vaciar_estado()                                                                  # «se reinicia la app»
        discos.leer()
        self.assertEqual(discos.guardar("R:/Sets/a.mp3"), "T:/Sets/a.mp3")

    def test_si_otro_disco_tiene_ese_archivo_en_la_letra_vieja_no_se_toca(self):
        discos.leer()
        otro = self.capa.montar("R:", "BBBB0002", "Otro")
        (otro / "Sets").mkdir()
        (otro / "Sets" / "a.mp3").write_bytes(b"x")
        self.assertEqual(discos.guardar("R:/Sets/a.mp3"), "R:/Sets/a.mp3")

    def test_pasa_por_todas_las_entradas(self):
        discos.leer()
        self.assertEqual(discover._n("R:\\Sets\\a.mp3"), "T:/Sets/a.mp3")
        self.assertEqual(SrcTrack(ext_id="1", path="R:/Sets/a.mp3").path, "T:/Sets/a.mp3")

    def test_en_mac_no_hace_nada(self):
        discos.leer()
        with patch.object(plataforma, "ES_WINDOWS", False):
            self.assertEqual(discos.guardar("R:/Sets/a.mp3"), "R:/Sets/a.mp3")


class BusquedaTest(BaseTemporal):
    def test_discos_externos_y_vigilancia(self):
        self.capa.montar("Q:", "AAAA0001", "Windows")
        self.capa.montar("R:", "BBBB0002", "SSD")
        self.capa.montar("Y:", "", "", tipo="red")
        self.assertEqual([str(r) for r in discover.roots()[1:]], [str(Path("R:/"))])      # ni el del sistema ni el de red
        antes = discover.volumes()
        self.assertEqual(len(antes), 1)
        self.capa.desmontar("R:")
        self.capa.montar("R:", "CCCC0003", "Otro")              # otro disco en la misma letra
        self.assertNotEqual(discover.volumes(), antes)

    def test_archivos_solo_en_la_nube_no_se_recorren(self):
        carpeta = self.root / "musica"
        carpeta.mkdir()
        local, nube = carpeta / "local.mp3", carpeta / "nube.mp3"
        for p in (local, nube):
            p.write_bytes(b"x" * 10)
        real = os.stat

        def stat(p, *a, **k):
            r = real(p, *a, **k)
            if str(p).endswith("nube.mp3"):
                return type("S", (), {"st_size": r.st_size, "st_mtime": r.st_mtime, "st_file_attributes": 0x400000})()
            return r
        with patch("batea.discover.os.stat", stat):
            hallados = [p for p, _, _ in discover.walk([carpeta], [])]
        self.assertEqual([os.path.basename(p) for p in hallados], ["local.mp3"])


class ArbolTest(BaseTemporal):
    def test_nombres_de_disco_y_desconectados(self):
        self.capa.montar("Q:", "AAAA0001", "Windows")
        self.capa.montar("R:", "BBBB0002", "Techno SSD")
        self.capa.montar("S:", "CCCC0003", "")
        self.archivo("R:", "/Sets/uno.mp3")
        self.archivo("S:", "/Dos/dos.mp3")
        self.archivo("Q:", "/Otra/tres.mp3")
        home = self.root / "casa" / "Sets"
        home.mkdir()
        (home / "casa.mp3").write_bytes(b"x")
        discos.leer()
        with db.conn() as c:
            for p in ("R:/Sets/uno.mp3", "S:/Dos/dos.mp3", "Q:/Otra/tres.mp3", str(home / "casa.mp3"), "U:/Perdido/cuatro.mp3"):
                c.execute("INSERT INTO tracks(path, source) VALUES (?, 'local')", (p,))
            with patch.object(folders, "HOME", str(self.root / "casa")):
                arbol = folders.tree(c, None)
        self.assertEqual([(n["n"], n["p"], n.get("off", False)) for n in arbol],
                         [("Tu PC", rutas.guardar(str(self.root / "casa")), False),
                          ("Disco (S:)", "S:", False),
                          ("Disco (U:)", "U:", True),             # nunca estuvo conectado: se muestra apagado, como en Mac
                          ("Techno SSD (R:)", "R:", False)])      # Q: (sistema) no se muestra

        # el disco R: se desconecta: sigue en el árbol, apagado y con su etiqueta
        self.capa.desmontar("R:")
        api_helpers.reset_online_cache()
        with db.conn() as c:
            arbol = folders.tree(c, None)
        self.assertEqual([(n["n"], n.get("off", False), n["c"]) for n in arbol if n["p"] == "R:"], [("Techno SSD (R:)", True, 1)])


@SOLO_MAC
class EquivalenciaMacTest(unittest.TestCase):
    """En macOS, `plataforma.discos`, `roots` y `volumes` dan lo mismo que el código de antes."""

    @staticmethod
    def antes(vols_dir, instaladores):
        """Copia de `discover.roots` de antes de la etapa 2."""
        out = [config.HOME]
        try:
            vols = sorted(os.listdir(vols_dir))
        except OSError:
            vols = []
        for v in vols:
            p = Path(vols_dir) / v
            try:
                if p.resolve() == Path("/") or not p.is_dir() or not os.access(p, os.R_OK):
                    continue
            except OSError:
                continue
            if str(p) in instaladores or "timemachine" in v.lower() or v.startswith("com.apple") or (p / "Backups.backupdb").exists():
                continue
            out.append(p)
        return out

    def test_carpeta_de_discos_simulada(self):
        with tempfile.TemporaryDirectory() as tmp:
            vols = Path(tmp).resolve()
            for nombre in ("SSD DJ", "Instalador 1.0", "Mi TimeMachine", "com.apple.fs", "Con copias", "Otro"):
                (vols / nombre).mkdir()
            (vols / "Con copias" / "Backups.backupdb").mkdir()
            (vols / "archivo.txt").write_text("x")
            (vols / "Macintosh HD").symlink_to("/")
            instaladores = {str(vols / "Instalador 1.0")}
            with patch.object(plataforma, "VOLUMES_DIR", str(vols)), patch.object(plataforma, "_instaladores", return_value=instaladores):
                esperado = self.antes(vols, instaladores)
                self.assertEqual(discover.roots(), esperado)
                self.assertEqual(discover.volumes(), {str(p) for p in esperado[1:]})
                self.assertEqual([d.raiz for d in plataforma.discos()], [str(p) for p in esperado[1:]])
                self.assertEqual([d.etiqueta for d in plataforma.discos()], ["Otro", "SSD DJ"])
                self.assertFalse(any(d.es_sistema or d.serie or d.letra for d in plataforma.discos()))
        self.assertEqual(sorted(str(p) for p in esperado[1:]), [str(vols / "Otro"), str(vols / "SSD DJ")])

    def test_los_discos_de_esta_mac(self):
        with patch.object(plataforma, "_instaladores", return_value=set()):
            self.assertEqual(discover.roots(), self.antes("/Volumes", set()))

    def test_nombre_de_la_carpeta_personal(self):
        self.assertEqual(plataforma.nombre_equipo(), "Tu Mac")
        with patch.object(plataforma, "ES_WINDOWS", True):
            self.assertEqual(plataforma.nombre_equipo(), "Tu PC")

    def test_presencia_como_antes(self):
        with tempfile.TemporaryDirectory() as tmp:
            api_helpers.reset_online_cache()
            self.assertFalse(api_helpers._volume_mounted("/Volumes/No existe nunca"))
            self.assertTrue(api_helpers._volume_mounted(tmp))
            self.assertFalse(api_helpers.is_online("/Volumes/No existe nunca/a.mp3"))
            self.assertTrue(api_helpers.FileCheck().exists("/Volumes/No existe nunca/a.mp3"))
            self.assertTrue(api_helpers.is_online(str(Path(tmp))))
        self.assertEqual([rutas.raiz_disco(p) for p in ("/Volumes/X/a/b.mp3", "/Users/x/a.mp3", "/Volumes/X")], ["/Volumes/X", None, "/Volumes/X"])
        self.assertFalse(discos.alinear("R:/x") != "R:/x")


@SOLO_WINDOWS
class DiscosRealesTest(unittest.TestCase):
    def test_lista_de_discos_del_sistema(self):
        lista = plataforma.discos()
        self.assertTrue(lista)
        self.assertTrue(all(d.raiz.endswith("/") and d.raiz == d.letra + "/" for d in lista))
        self.assertEqual([d.letra for d in lista if d.es_sistema], [os.environ.get("SystemDrive", "C:").upper()])
        sistema = next(d for d in lista if d.es_sistema)
        self.assertEqual(len(sistema.serie), 8)
        self.assertIn(sistema.letra, plataforma.letras_montadas())
        self.assertEqual(plataforma.serie_de(sistema.letra), sistema.serie)
        self.assertNotIn(sistema.raiz, [str(r).replace("\\", "/") for r in discover.roots()[1:]])

    def test_presencia_y_tabla(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "DB_PATH", Path(tmp) / "batea.db"), \
                patch.object(config, "APP_DIR", Path(tmp) / "app"), patch.object(config, "ensure_dirs"):
            db.init()
            discos.leer()
            archivo = Path(tmp) / "tema.mp3"
            archivo.write_bytes(b"x")
            api_helpers.reset_online_cache()
            self.assertTrue(api_helpers.is_online(rutas.guardar(str(archivo))))
            self.assertFalse(api_helpers.is_online(rutas.guardar(str(Path(tmp) / "falta.mp3"))))
            with closing(sqlite3.connect(config.DB_PATH)) as c:
                self.assertEqual(c.execute("SELECT name FROM sqlite_master WHERE name='discos'").fetchone()[0], "discos")
                self.assertTrue(c.execute("SELECT 1 FROM discos").fetchone())


if __name__ == "__main__":
    unittest.main()
