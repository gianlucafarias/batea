"""Las búsquedas (global, a mano y de carpeta) corren de a una: nunca dan de alta dos veces el mismo archivo."""
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from batea import config, db, discover, jobs, rutas


class ConcurrentScansTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mac = self.root / "Mac"
        self.downloads = self.mac / "Downloads"
        self.downloads.mkdir(parents=True)
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        self.enterContext(patch.object(discover, "roots", return_value=[self.mac]))
        # la medida de duración tarda: da tiempo a que las búsquedas se pisen si no se esperan
        self.enterContext(patch.object(discover, "_duration", side_effect=lambda p: (time.sleep(0.3), 200.0)[1]))
        db.init()

    def audio(self, folder, name):
        path = folder / name
        with path.open("wb") as f:
            f.truncate(11_000_000)
        return path

    def run_all(self, *calls):
        """Cada llamada en su hilo, todas arrancando a la vez."""
        start = threading.Barrier(len(calls))
        errors = []

        def go(call):
            try:
                start.wait()
                call()
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=go, args=(c,)) for c in calls]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])

    def job(self, kind="folder"):
        return jobs.Job("test", kind, "x")

    def folder_scan(self, folder):
        return lambda: discover.run(self.job(), folder=folder)

    def assert_each_path_once(self, expected):
        with db.conn() as c:
            paths = [r[0] for r in c.execute("SELECT path FROM tracks WHERE source='local'")]
        self.assertEqual(sorted(paths), sorted(rutas.guardar(str(p)) for p in expected))

    def test_same_folder_twice_at_once_inserts_each_file_once(self):
        files = [self.audio(self.downloads, f"Tema {i}.mp3") for i in range(3)]
        self.run_all(self.folder_scan(self.downloads), self.folder_scan(self.downloads))
        self.assert_each_path_once(files)

    def test_parent_and_child_folder_at_once_do_not_duplicate(self):
        files = [self.audio(self.downloads, f"Tema {i}.mp3") for i in range(3)] + [self.audio(self.mac, "Raíz.mp3")]
        self.run_all(self.folder_scan(self.mac), self.folder_scan(self.downloads))
        self.assert_each_path_once(files)

    def test_global_scan_and_folder_refresh_at_once_do_not_duplicate(self):
        files = [self.audio(self.downloads, f"Tema {i}.mp3") for i in range(3)]
        self.run_all(lambda: discover.run(self.job("discover")), self.folder_scan(self.downloads))
        self.assert_each_path_once(files)

    def test_manual_import_and_folder_refresh_at_once_do_not_duplicate(self):
        files = [self.audio(self.downloads, f"Tema {i}.mp3") for i in range(2)]
        self.run_all(lambda: discover.run(self.job("discover"), [str(self.downloads)]), self.folder_scan(self.downloads))
        self.assert_each_path_once(files)

    def test_start_for_same_folder_at_once_returns_one_job(self):
        self.audio(self.downloads, "Tema.mp3")
        got = []
        self.run_all(*[lambda: got.append(discover.start(folder=self.downloads)) for _ in range(6)])
        self.assertEqual(len({j.id for j in got}), 1)
        deadline = time.time() + 20
        while got[0].status == "running" and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(got[0].status, "done")

    def test_waiting_scan_says_so_and_can_be_cancelled(self):
        job = self.job()
        discover._scan_lock.acquire()
        try:
            t = threading.Thread(target=lambda: job.__setattr__("result", discover.run(job, folder=self.downloads)))
            t.start()
            time.sleep(0.5)
            self.assertIn("En espera", job.message)
            job.cancelled = True
            t.join(5)
            self.assertFalse(t.is_alive())
            self.assertTrue(job.result["cancelado"])
        finally:
            discover._scan_lock.release()

    def test_lock_is_released_when_a_scan_fails(self):
        with patch.object(discover, "walk", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                discover.run(self.job(), folder=self.downloads)
        self.assertTrue(discover._scan_lock.acquire(blocking=False))
        discover._scan_lock.release()


class InsertGuardTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        db.init()

    def test_insert_for_existing_path_reuses_the_row(self):
        path = str(self.root / "Tema.mp3")
        with db.conn() as c:
            discover.init(c)
            first = discover._insert_local(c, path, 130)
            again = discover._insert_local(c, path, 131)
            self.assertEqual(first, again)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0], 1)

    def test_insert_reuses_a_row_of_any_source_and_any_unicode_form(self):
        nfc = str(self.root / "Canción.mp3")
        nfd = unicodedata.normalize("NFD", nfc)
        self.assertNotEqual(nfc, nfd)
        with db.conn() as c:
            discover.init(c)
            rb = c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (nfd,)).lastrowid
            if sys.platform == "win32":    # NTFS distingue NFC de NFD: son dos archivos, dos temas
                self.assertNotEqual(discover._insert_local(c, nfc, 130), rb)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0], 2)
                return
            self.assertEqual(discover._insert_local(c, nfc, 130), rb)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0], 1)
            # una ruta distinta sí da de alta
            self.assertNotEqual(discover._insert_local(c, str(self.root / "Otro.mp3"), 130), rb)


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "dedupe_local_tracks.py"


class DedupeScriptTest(unittest.TestCase):
    """scripts/dedupe_local_tracks.py sobre una base con duplicados plantados."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.root / "batea.db"
        self.enterContext(patch.object(config, "DB_PATH", self.db))
        self.enterContext(patch.object(config, "ensure_dirs"))
        db.init()
        path = str(self.root / "Downloads" / "Tema.mp3")
        with db.conn() as c:
            discover.init(c)
            self.plain = discover._insert_local(c, path, 130)        # id bajo, sin nada
            self.rich = c.execute(
                "INSERT INTO tracks(path, title, duration, source, analyzed, bpm, key, rating, notes, energy) "
                "VALUES (?, 'Tema', 130, 'local', 'audio', 128, '8A', 4, 'abrir con esto', 7)",
                (rutas.guardar(path),)).lastrowid
            self.other = discover._insert_local(c, str(self.root / "Otro.mp3"), 130)  # sin repetir
            c.execute("INSERT INTO tags(name, category) VALUES ('Peak', 'vibe')")
            tag = c.execute("SELECT id FROM tags WHERE name='Peak'").fetchone()[0]
            c.execute("INSERT INTO track_tags(track_id, tag_id, source) VALUES (?, ?, 'user')", (self.rich, tag))
            c.execute("INSERT INTO crates(name, kind) VALUES ('Mi caja', 'user')")
            crate = c.execute("SELECT id FROM crates").fetchone()[0]
            c.execute("INSERT INTO crate_tracks(crate_id, track_id) VALUES (?, ?)", (crate, self.plain))   # solo el repetido
            c.execute("INSERT INTO user_cues(track_id, kind, start_ms) VALUES (?, 'hot', 1000)", (self.plain,))
            c.execute("INSERT INTO relations(a, b, kind) VALUES (?, ?, 'mix')", (self.plain, self.other))
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'track', ?)", (path, self.plain))
        self.crate, self.tag = crate, tag

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(self.db), *args], capture_output=True, text=True, check=True).stdout

    def snapshot(self):
        with closing(sqlite3.connect(self.db)) as c:
            return {t: c.execute(f"SELECT * FROM {t}").fetchall()
                    for t in ("tracks", "track_tags", "crate_tracks", "user_cues", "relations", "found_files")}

    def test_dry_run_is_the_default_and_changes_nothing(self):
        before = self.snapshot()
        out = self.run_script()
        self.assertIn("conserva #%d, borra #%d" % (self.rich, self.plain), out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_script("--dry-run"), out)
        self.assertEqual([p.name for p in self.root.iterdir() if "antes-de-limpiar" in p.name], [])

    def test_apply_keeps_the_analyzed_tagged_row_repoints_references_and_backs_up(self):
        self.run_script("--apply")
        backups = [p for p in self.root.iterdir() if "antes-de-limpiar" in p.name]
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as b:   # la copia es la base de antes
            self.assertEqual(b.execute("SELECT COUNT(*) FROM tracks").fetchone()[0], 3)
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("PRAGMA foreign_keys = ON")
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT id FROM tracks")), sorted([self.rich, self.other]))
            self.assertEqual(c.execute("SELECT track_id FROM crate_tracks").fetchall(), [(self.rich,)])
            self.assertEqual(c.execute("SELECT track_id FROM user_cues").fetchall(), [(self.rich,)])
            self.assertEqual(c.execute("SELECT track_id FROM track_tags").fetchall(), [(self.rich,)])
            self.assertEqual(c.execute("SELECT a, b FROM relations").fetchall(), [(self.rich, self.other)] if self.rich < self.other
                             else [(self.other, self.rich)])
            self.assertEqual(c.execute("SELECT ref_id FROM found_files").fetchall(), [(self.rich,)])
            self.assertEqual(c.execute("SELECT analyzed, bpm FROM tracks WHERE id=?", (self.rich,)).fetchone(), ("audio", 128))
        self.assertEqual(self.run_script("--apply").splitlines()[1], "0 rutas con temas locales repetidos")  # idempotente

    def test_tie_keeps_lowest_id_and_with_nothing_to_tell_them_apart(self):
        with db.conn() as c:
            c.execute("DELETE FROM track_tags")
            c.execute("DELETE FROM crate_tracks")
            c.execute("DELETE FROM user_cues")
            c.execute("DELETE FROM relations")
            c.execute("UPDATE tracks SET analyzed=NULL, bpm=NULL, key=NULL, rating=NULL, notes=NULL, energy=NULL WHERE id=?", (self.rich,))
        self.run_script("--apply")
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT id FROM tracks")), sorted([self.plain, self.other]))


if __name__ == "__main__":
    unittest.main()
