"""Etapa 3, paso 5: lo que el selftest comprueba solo en Windows (en el exe empaquetado).

En Mac se prueban las partes que no necesitan Windows de verdad (SQLCipher, AIFF a WAV, lista de discos, registro falso de WebView2)
y que el selftest de Mac no suma ninguna de estas comprobaciones."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from batea import arranque_win, selftest

from tests.test_windows_arranque import CLAVE, HKCU, registro_falso


class ChecksWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls.tmpdir.name)
        os.environ.setdefault("BATEA_HOME", cls.tmpdir.name)
        os.environ.setdefault("BATEA_RB_DIR", str(cls.tmp / "rb"))

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def test_la_lista_trae_las_seis_comprobaciones(self):
        nombres = [n for n, _ in selftest._checks_windows(self.tmp)]
        self.assertEqual(len(nombres), 6)
        self.assertTrue(all(n.startswith("Windows: ") for n in nombres), nombres)

    def test_sqlcipher_cifra_abre_y_rechaza_otra_clave(self):
        detalle = selftest._sqlcipher_cifrada(self.tmp)
        self.assertIn("SQLCipher", detalle)
        self.assertTrue((self.tmp / "cifrada.db").is_file())

    def test_aiff_a_wav(self):
        self.assertIn("AIFF 16 bit → WAV", selftest._aiff_a_wav(self.tmp))

    def test_discos_no_explota(self):
        self.assertIn("disco(s)", selftest._discos())

    def test_runtime_de_webview2_informa_y_no_falla(self):
        with patch.dict("sys.modules", {"winreg": registro_falso({HKCU: "159.0.1"})}):
            self.assertEqual(selftest._webview2_runtime(), "runtime 159.0.1")
        with patch.dict("sys.modules", {"winreg": registro_falso({})}):
            self.assertIn("no figura en el registro", selftest._webview2_runtime())

    def test_webview2_version_y_instalado_coinciden(self):
        with patch.dict("sys.modules", {"winreg": registro_falso({HKCU: "0.0.0.0"})}):
            self.assertIsNone(arranque_win.webview2_version())
            self.assertFalse(arranque_win.webview2_instalado())
        with patch.dict("sys.modules", {"winreg": registro_falso({HKCU: "159.0.1"})}):
            self.assertEqual(arranque_win.webview2_version(), "159.0.1")
            self.assertTrue(arranque_win.webview2_instalado())

    def test_el_selftest_de_mac_no_suma_comprobaciones_de_windows(self):
        """`_run` solo llama a `_checks_windows` dentro de `if plataforma.ES_WINDOWS:` (correr todo `_run` en Mac tarda minutos)."""
        lineas = Path(selftest.__file__).read_text(encoding="utf-8").splitlines()
        llamadas = [n for n, l in enumerate(lineas) if "in _checks_windows(tmp):" in l]
        self.assertEqual(len(llamadas), 1)
        self.assertIn("if plataforma.ES_WINDOWS:", lineas[llamadas[0] - 1])


if __name__ == "__main__":
    unittest.main()
