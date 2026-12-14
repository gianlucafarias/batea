"""Arranque en Windows: sin AppKit, sin barra de menús, sin caché de WebKit y con el actualizador apagado.

Corre en macOS parchando la plataforma; en macOS real todo sigue como antes (lo cubren los otros tests)."""
import sys
import unittest
from unittest.mock import MagicMock, patch

from batea import main, plataforma, runtime, updater, updates


class ArranqueWindowsTests(unittest.TestCase):
    def test_sin_barra_de_menus(self):
        with patch.object(sys, "platform", "win32"), patch("subprocess.Popen") as popen:
            self.assertIsNone(main.start_menubar())
            popen.assert_not_called()

    def test_sin_cache_de_webkit(self):
        with patch.object(sys, "platform", "win32"), patch.object(runtime, "frozen", return_value=True), \
                patch("shutil.rmtree") as rmtree:
            main._fresh_webview_cache()
            rmtree.assert_not_called()

    def test_sin_appkit_al_traer_al_frente(self):
        appkit, tools = MagicMock(), MagicMock()
        with patch.object(sys, "platform", "win32"), patch.dict(sys.modules, {"AppKit": appkit, "PyObjCTools": tools}):
            window = MagicMock()
            main._bring_to_front(window)
        window.show.assert_called_once()
        self.assertEqual(appkit.mock_calls, [])
        self.assertEqual(tools.mock_calls, [])


class ActualizadorWindowsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(plataforma, "ES_WINDOWS", True))

    def test_no_se_puede_instalar_ni_bloquea(self):
        with patch.object(runtime, "frozen", return_value=True):
            self.assertEqual(updater.can_install(), (False, "windows"))
        self.assertEqual(updater.can_install(), (False, "dev"))
        self.assertFalse(updates.enforced())
        self.assertFalse(updates.evaluate({"version": "9.0.0", "min_version": "9.0.0"}, "0.1.0")["must_update"])

    def test_instalar_devuelve_aviso_sin_tocar_nada(self):
        disponible = {"update_available": True, "latest": "9.9.9", "download": "https://github.com/x"}
        with patch.object(updates, "check", return_value=disponible), \
                patch("subprocess.Popen") as popen, patch("threading.Thread") as thread:
            estado = updater.start_install()
        self.assertEqual((estado["state"], estado["manual"], estado["error"]), ("error", True, updater.NO_WINDOWS))
        popen.assert_not_called()
        thread.assert_not_called()
        updater._set(state="idle", error=None, manual=False)

    def test_reiniciar_no_hace_nada(self):
        with patch("subprocess.Popen") as popen, patch("os.kill") as kill:
            with self.assertRaises(ValueError):
                updater.restart()
        popen.assert_not_called()
        kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
