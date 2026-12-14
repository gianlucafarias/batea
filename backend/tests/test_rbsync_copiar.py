"""rbsync.copiar: igual que shutil.copy2 en macOS; en Windows, copia compartida si rekordbox tiene la base abierta."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from batea import plataforma, rbsync


class CopiarTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.origen = self.dir / "master.db"
        self.origen.write_bytes(b"datos")
        self.destino = self.dir / "copia.db"

    def test_copia_normal(self):
        rbsync.copiar(self.origen, self.destino)
        self.assertEqual(self.destino.read_bytes(), b"datos")

    def test_en_mac_el_permiso_denegado_sigue_igual(self):
        with patch.object(plataforma, "ES_WINDOWS", False), patch("shutil.copy2", side_effect=PermissionError), \
                patch.object(rbsync, "_abrir_compartido") as compartido:
            with self.assertRaises(PermissionError):
                rbsync.copiar(self.origen, self.destino)
            compartido.assert_not_called()

    def test_en_windows_usa_la_copia_compartida(self):
        with patch.object(plataforma, "ES_WINDOWS", True), patch("shutil.copy2", side_effect=PermissionError), \
                patch.object(rbsync, "_abrir_compartido", side_effect=lambda p: io.BytesIO(b"compartido")) as compartido:
            rbsync.copiar(self.origen, self.destino)
        compartido.assert_called_once_with(self.origen)
        self.assertEqual(self.destino.read_bytes(), b"compartido")

    def test_en_windows_si_tampoco_se_puede_avisa(self):
        with patch.object(plataforma, "ES_WINDOWS", True), patch("shutil.copy2", side_effect=PermissionError), \
                patch.object(rbsync, "_abrir_compartido", side_effect=PermissionError("denegado")):
            with self.assertRaises(OSError) as cm:
                rbsync.copiar(self.origen, self.destino)
        self.assertIsInstance(cm.exception, rbsync.BaseAbierta)
        self.assertEqual(str(cm.exception), "rekordbox tiene la base abierta: hay que cerrarlo y sincronizar de nuevo")

    def test_en_windows_otros_errores_no_se_disfrazan(self):
        with patch.object(plataforma, "ES_WINDOWS", True), patch("shutil.copy2", side_effect=FileNotFoundError), \
                patch.object(rbsync, "_abrir_compartido") as compartido:
            with self.assertRaises(FileNotFoundError):
                rbsync.copiar(self.origen, self.destino)
            compartido.assert_not_called()

    def test_snapshot_usa_copiar(self):
        rb, snap = self.dir / "rb", self.dir / "snap"
        rb.mkdir()
        (rb / "master.db").write_bytes(b"x")
        with patch.object(rbsync.config, "RB_DIR", rb), patch.object(rbsync.config, "RB_SNAPSHOT_DIR", snap), \
                patch.object(rbsync, "copiar", wraps=rbsync.copiar) as copiar:
            self.assertEqual(rbsync.snapshot(), snap / "master.db")
        copiar.assert_called_once_with(rb / "master.db", snap / "master.db")


if __name__ == "__main__":
    unittest.main()
