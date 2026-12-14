import os
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

from batea import api_helpers, config, db, discover, folders, jobs


def find(nodes, path):
    for n in nodes:
        if n["p"] == path:
            return n
        hit = find(n.get("k", []), path)
        if hit:
            return hit
    return None


class MovedFilesTest(unittest.TestCase):
    """Mover un archivo de carpeta: sale de la vieja y aparece en la nueva, sin tocar nada del tema."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.a, self.b = self.root / "Vieja", self.root / "Nueva"
        self.a.mkdir()
        self.b.mkdir()
        self.enterContext(patch.object(config, "DB_PATH", self.root / "batea.db"))
        self.enterContext(patch.object(config, "ensure_dirs"))
        self.enterContext(patch.object(folders, "HOME", str(self.root)))
        self.enterContext(patch.object(discover, "roots", side_effect=AssertionError("Búsqueda global")))
        db.init()

    def touch(self, folder, name="Tema.mp3"):
        path = folder / name
        with path.open("wb") as f:
            f.truncate(11_000_000)
        return path

    def scan(self, folder):
        return discover.run(jobs.Job("test", "folder", "Actualizando carpeta"), folder=folder)

    def move(self, src, folder):
        dst = folder / src.name
        src.rename(dst)
        return dst

    def where(self, tid):
        """Carpetas (A / B) donde aparece el tema en la lista de la carpeta."""
        with db.conn() as c:
            return {name for name, d in (("A", self.a), ("B", self.b))
                    if tid in [r["id"] for r in api_helpers.query_tracks(c, f"dir:{d}", {}, use_universe=False)]}

    def menu(self):
        """Temas que cuenta el menú de la izquierda en A y en B."""
        with db.conn() as c:
            tree = folders.tree(c, None)
        return tuple((find(tree, str(d)) or {}).get("c", 0) for d in (self.a, self.b))

    def local_track(self, path):
        with db.conn() as c:
            discover.init(c)
            tid = discover._insert_local(c, str(path), 130)
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'track', ?)", (str(path), tid))
            c.execute("INSERT INTO tags(name, category) VALUES ('Peak', 'vibe')")
            c.execute("INSERT INTO track_tags(track_id, tag_id) VALUES (?, 1)", (tid,))
        return tid

    @unittest.skipIf(sys.platform == "win32", "etapa 2: rutas y discos de Windows")
    def test_local_track_moved_shows_only_in_the_new_folder(self):
        old = self.touch(self.a)
        tid = self.local_track(old)
        self.assertEqual((self.where(tid), self.menu()), ({"A"}, (1, 0)))

        self.move(old, self.b)
        self.assertEqual((self.where(tid), self.menu()), (set(), (0, 0)))  # ya no está en A y Batea aún no vio B

        result = self.scan(self.b)
        self.assertEqual((result["movidos"], result["nuevos"]), (1, 0))
        self.assertEqual(result["mensaje"], "1 tema movido a Nueva")
        self.assertEqual((self.where(tid), self.menu()), ({"B"}, (0, 1)))
        with db.conn() as c:
            self.assertEqual(c.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()[0], str(self.b / "Tema.mp3"))
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT tag_id FROM track_tags WHERE track_id=?", (tid,)).fetchall()[0][0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM found_files WHERE path=?", (str(old),)).fetchone()[0], 0)
        self.assertEqual(self.scan(self.a)["nuevos"], 0)
        self.assertEqual(self.where(tid), {"B"})

    @unittest.skipIf(sys.platform == "win32", "etapa 2: rutas y discos de Windows")
    def test_rekordbox_copy_row_follows_the_file_and_stale_row_goes_on_refresh(self):
        old = self.touch(self.a)
        with db.conn() as c:
            discover.init(c)
            tid = c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (str(self.root / "Escritorio" / "Tema.mp3"),)).lastrowid
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', ?)", (str(old), tid))
            before = tuple(c.execute("SELECT * FROM tracks WHERE id=?", (tid,)).fetchone())
        self.assertEqual(self.where(tid), {"A"})

        self.move(old, self.b)
        self.assertEqual(self.where(tid), set())
        result = self.scan(self.b)
        self.assertEqual((result["copias"], result["movidos"], result["nuevos"]), (1, 0, 0))
        self.assertEqual((self.where(tid), self.menu()), ({"B"}, (0, 1)))  # la fila vieja de A sigue en la base pero no cuenta
        with db.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM found_files WHERE path=?", (str(old),)).fetchone()[0], 1)

        self.scan(self.a)
        self.assertEqual(self.where(tid), {"B"})
        with db.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM found_files WHERE path=?", (str(old),)).fetchone()[0], 0)
            self.assertEqual(dict(c.execute("SELECT path, state FROM found_files")), {str(self.b / "Tema.mp3"): "copy"})
            self.assertEqual(tuple(c.execute("SELECT * FROM tracks WHERE id=?", (tid,)).fetchone()), before)

    @unittest.skipIf(sys.platform == "win32", "etapa 2: rutas y discos de Windows")
    def test_deleted_file_disappears_from_the_folder_but_the_track_stays(self):
        keep = self.touch(self.a, "Otro.mp3")
        gone = self.touch(self.a)
        tid, other = self.local_track(gone), None
        with db.conn() as c:
            other = discover._insert_local(c, str(keep), 130)
        self.assertEqual(self.where(tid), {"A"})

        gone.unlink()
        self.assertEqual((self.where(tid), self.where(other), self.menu()), (set(), {"A"}, (1, 0)))
        self.scan(self.a)
        with db.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tracks WHERE id=?", (tid,)).fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM track_tags WHERE track_id=?", (tid,)).fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM found_files WHERE path=?", (str(gone),)).fetchone()[0], 0)
        self.assertEqual(self.where(tid), set())

    @unittest.skipIf(sys.platform == "win32", "etapa 2: rutas y discos de Windows")
    def test_unicode_names_match_in_either_form(self):
        name = "Ñandú – Café.mp3"
        for form in ("NFC", "NFD"):
            with self.subTest(en_disco=form):
                folder = self.root / f"Unicode {form}"
                folder.mkdir()
                path = self.touch(folder, unicodedata.normalize(form, name))
                other = "NFD" if form == "NFC" else "NFC"
                with db.conn() as c:
                    ids = [c.execute("INSERT INTO tracks(path, source) VALUES (?, 'local')", (p,)).lastrowid
                           for p in (str(path), str(folder / unicodedata.normalize(other, name)))]
                    tree = folders.tree(c, None)
                    listed = {r["id"] for r in api_helpers.query_tracks(c, f"dir:{folder}", {}, use_universe=False)}
                self.assertEqual(find(tree, str(folder))["c"], 2)
                self.assertEqual(listed, set(ids))

    def test_disconnected_volume_keeps_showing_what_was_known(self):
        ghost = "/Volumes/Fantasma/Musica"
        with db.conn() as c:
            discover.init(c)
            tid = c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (f"{ghost}/Uno.mp3",)).lastrowid
            copy = c.execute("INSERT INTO tracks(path, source) VALUES (?, 'rekordbox')", (str(self.root / "Escritorio" / "Dos.mp3"),)).lastrowid
            c.execute("INSERT INTO found_files(path, state, ref_id) VALUES (?, 'copy', ?)", (f"{ghost}/Dos.mp3", copy))
        with patch.object(folders, "_volume_mounted", return_value=False), \
                patch.object(api_helpers, "_volume_mounted", return_value=False), db.conn() as c:
            node = find(folders.tree(c, None), "/Volumes/Fantasma")
            self.assertTrue(node["off"])
            self.assertEqual(node["c"], 2)
            listed = {r["id"] for r in api_helpers.query_tracks(c, f"dir:{ghost}", {}, use_universe=False)}
            self.assertEqual(listed, {tid, copy})

        with patch.object(folders, "_volume_mounted", return_value=True), \
                patch.object(api_helpers, "_volume_mounted", return_value=True), db.conn() as c:
            self.assertIsNone(find(folders.tree(c, None), "/Volumes/Fantasma"))  # conectado y sin los archivos: ya no están
            self.assertEqual(api_helpers.query_tracks(c, f"dir:{ghost}", {}, use_universe=False), [])

    def test_unreadable_folder_counts_as_missing(self):
        path = self.touch(self.a)
        tid = self.local_track(path)
        with patch.object(os, "listdir", side_effect=PermissionError):
            self.assertEqual(self.where(tid), set())


if __name__ == "__main__":
    unittest.main()
