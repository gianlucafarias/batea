import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from batea import config, db, discover, jobs, rutas


class FolderRefreshTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "Descargas"
        self.folder.mkdir()
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        self.enterContext(patch.object(discover, "roots", side_effect=AssertionError("Búsqueda global")))
        db.init()

    def scan(self, folder):
        return discover.run(jobs.Job("test", "discover", "Actualizando carpeta"), folder=folder)

    def audio(self, relative_path, seconds):
        path = self.folder / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            for _ in range(seconds):
                audio.writeframesraw(bytes(88200))
        return path

    def test_scoped_refresh_uses_automatic_filters_and_keeps_other_tracks(self):
        long = self.audio("Nuevos/Tema.wav", 130)
        short = self.audio("Corto.wav", 115)  # pasa el filtro de tamaño, falla por duración
        outside = self.root / "Ya estaba.mp3"
        outside.touch()
        for name in ("Samples/Loop.wav", "Proyecto/Mezcla.wav", "Tema.mp3.crdownload",
                     "Tema.mp3.part", "Tema.mp3.download", "Chico.mp3", "Copia.mp3"):
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as audio:
                audio.truncate(0 if name == "Chico.mp3" else 11_000_000)
        (self.folder / "Proyecto" / "Ableton Project Info").mkdir()

        with db.conn() as c:
            discover.init(c)
            tid = discover._insert_local(c, str(outside), 130)
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'track', ?)", (rutas.guardar(str(outside)), tid))
            c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (rutas.guardar(str(self.root / "Copia.mp3")),))
            db.set_meta(c, "discover_last", "búsqueda anterior")

        with patch.object(discover, "_duration", wraps=discover._duration) as duration:
            result = self.scan(self.folder)
        self.assertEqual({call.args[0] for call in duration.call_args_list}, {rutas.guardar(str(long)), rutas.guardar(str(short))})
        self.assertEqual((result["nuevos"], result["samples"], result["copias"]), (1, 1, 1))
        self.assertEqual(result["mensaje"], "1 tema nuevo en Descargas")
        self.assertEqual(self.scan(self.folder)["nuevos"], 0)
        with db.conn() as c:
            rows = c.execute("SELECT path, analyzed FROM tracks WHERE source='local'").fetchall()
            self.assertEqual({tuple(row) for row in rows}, {(rutas.guardar(str(outside)), None), (rutas.guardar(str(long)), None)})
            states = dict(c.execute("SELECT path, state FROM found_files"))
            self.assertEqual(states, {rutas.guardar(str(outside)): "track", rutas.guardar(str(long)): "track",
                                      rutas.guardar(str(short)): "short", rutas.guardar(str(self.folder / "Copia.mp3")): "copy"})
            self.assertEqual(db.get_meta(c, "discover_last"), "búsqueda anterior")

    def test_ignored_folder_and_its_children_are_never_walked_or_unignored(self):
        child = self.folder / "Subcarpeta"
        child.mkdir()
        with db.conn() as c:
            discover.ignore(c, str(self.folder))

        with patch.object(discover, "walk") as walk:
            self.assertEqual(self.scan(self.folder)["nuevos"], 0)
            self.assertEqual(self.scan(child)["nuevos"], 0)
            walk.assert_not_called()

        with db.conn() as c:
            self.assertEqual([row[0] for row in c.execute("SELECT path FROM ignored_folders")], [rutas.guardar(str(self.folder))])
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0], 0)

    def test_start_uses_its_own_job_kind_and_reuses_running_scans(self):
        self.audio("Tema.wav", 130)
        gate = threading.Event()
        real_run = discover.run
        self.enterContext(patch.object(discover, "run", side_effect=lambda j, **kw: (gate.wait(5), real_run(j, **kw))[1]))
        job = discover.start(folder=self.folder)
        self.assertEqual((job.kind, job.label), ("folder", "Actualizando Descargas"))
        self.assertIs(discover.start(folder=self.folder), job)  # no apila otra mientras corre
        busy = jobs.Job("global", "discover", "Buscando música nueva")
        with patch.object(jobs, "running", return_value=busy):
            self.assertIs(discover.start(folder=self.folder), busy)
        gate.set()
        for _ in range(100):
            if job.status != "running":
                break
            time.sleep(0.1)
        self.assertEqual((job.status, job.result["nuevos"]), ("done", 1))
