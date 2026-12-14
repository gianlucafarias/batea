import plistlib
import sqlite3
import unittest

from batea import discover, setplan


class ReadonlyImages(unittest.TestCase):
    def test_solo_las_imagenes_de_solo_lectura(self):
        info = plistlib.dumps({"images": [
            {"writeable": False, "system-entities": [{"dev-entry": "/dev/disk4"}, {"mount-point": "/Volumes/Instalador 1.0"}]},
            {"writeable": True, "system-entities": [{"mount-point": "/Volumes/Mi imagen"}]},
        ]})
        self.assertEqual(discover.readonly_images(info), {"/Volumes/Instalador 1.0"})

    def test_salida_vacia_o_rota(self):
        self.assertEqual(discover.readonly_images(b""), set())
        self.assertEqual(discover.readonly_images(b"no es un plist"), set())


class DiscoDelArchivoQueFalta(unittest.TestCase):
    def test_nombra_el_disco_y_no_la_ruta(self):
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE tracks(id INTEGER, path TEXT)")
        c.executemany("INSERT INTO tracks VALUES (?,?)", [(1, "/Volumes/SSD DJ/techno/a.wav"), (2, "/Users/x/Music/b.wav"), (3, None)])
        self.assertEqual([setplan._disk_of(c, i) for i in (1, 2, 3, 4)], ["SSD DJ", None, None, None])


if __name__ == "__main__":
    unittest.main()
