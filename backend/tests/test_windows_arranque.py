"""Etapa 3, paso 4: arranque en Windows (WebView2, instancia única, selftest a archivo, ruta de la app, carpeta de exportación).

Corre en macOS parchando `plataforma.ES_WINDOWS` y con funciones falsas de ctypes y del registro. Cada parte tiene su
prueba de que en Mac todo sigue como antes."""
import ctypes
import os
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

from batea import arranque_win, config, links, main, plataforma, runtime, selftest


def registro_falso(valores: dict[tuple[str, str], str]):
    """Un `winreg` con solo esas claves: {(raíz, ruta): valor de pv}."""
    m = types.ModuleType("winreg")
    m.HKEY_LOCAL_MACHINE, m.HKEY_CURRENT_USER = "HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"

    @contextmanager
    def abrir(raiz, ruta):
        if (raiz, ruta) not in valores:
            raise FileNotFoundError(ruta)
        yield (raiz, ruta)

    m.OpenKey = abrir
    m.QueryValueEx = lambda clave, nombre: (valores[clave], 1)
    return m


CLAVE = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
HKLM64 = ("HKEY_LOCAL_MACHINE", "SOFTWARE\\WOW6432Node\\" + CLAVE)
HKLM32 = ("HKEY_LOCAL_MACHINE", "SOFTWARE\\" + CLAVE)
HKCU = ("HKEY_CURRENT_USER", "Software\\" + CLAVE)


class WebView2Tests(unittest.TestCase):
    def instalado(self, valores) -> bool:
        with patch.dict(sys.modules, {"winreg": registro_falso(valores)}):
            return arranque_win.webview2_instalado()

    def test_instalado_en_cualquiera_de_las_tres_claves(self):
        for clave in (HKLM64, HKLM32, HKCU):
            with self.subTest(clave=clave):
                self.assertTrue(self.instalado({clave: "126.0.2592.87"}))

    def test_sin_claves_no_esta_instalado(self):
        self.assertFalse(self.instalado({}))

    def test_version_vacia_o_cero_no_cuenta(self):
        self.assertFalse(self.instalado({HKLM64: "0.0.0.0", HKCU: ""}))
        self.assertTrue(self.instalado({HKLM64: "0.0.0.0", HKCU: "126.0.2592.87"}))

    def aviso(self, respuesta: int):
        usuario = MagicMock()
        usuario.MessageBoxW.return_value = respuesta
        with patch.object(arranque_win, "_user32", return_value=usuario), patch("webbrowser.open") as abrir:
            arranque_win.avisar_sin_webview2()
        return usuario.MessageBoxW.call_args.args, abrir

    def test_aviso_explica_que_falta_y_da_el_link_oficial(self):
        args, abrir = self.aviso(7)    # IDNO
        _, texto, titulo, flags = args
        self.assertEqual(titulo, "Batea")
        self.assertIn("WebView2", texto)
        self.assertIn("No está instalado", texto)
        self.assertIn("https://developer.microsoft.com/microsoft-edge/webview2/", texto)
        self.assertTrue(flags & arranque_win.MB_YESNO)
        abrir.assert_not_called()

    def test_aviso_abre_la_descarga_solo_si_se_acepta(self):
        _, abrir = self.aviso(arranque_win.IDYES)
        abrir.assert_called_once_with(arranque_win.WEBVIEW2_DESCARGA)

    def test_texto_neutro_sin_voseo(self):
        args, _ = self.aviso(7)
        for voseo in ("instalá", "abrí", "descargá", "tenés", "vos "):
            self.assertNotIn(voseo, args[1].lower())


class TrabajoDeWindowsTests(unittest.TestCase):
    def armar(self, **fallas):
        kernel = MagicMock()
        kernel.CreateJobObjectW.return_value = fallas.get("crear", 77)
        kernel.SetInformationJobObject.return_value = fallas.get("configurar", 1)
        kernel.AssignProcessToJobObject.return_value = fallas.get("asignar", 1)
        kernel.GetCurrentProcess.return_value = 99
        with patch.object(arranque_win, "_kernel32", return_value=kernel), patch.object(arranque_win, "_job", None):
            return arranque_win.matar_hijos_al_salir(), kernel

    def test_arma_el_trabajo_con_cierre_que_mata_y_se_asigna(self):
        ok, kernel = self.armar()
        self.assertTrue(ok)
        job, clase, _, tamano = kernel.SetInformationJobObject.call_args.args
        self.assertEqual((job, clase), (77, 9))     # JobObjectExtendedLimitInformation
        self.assertEqual(tamano, ctypes.sizeof(arranque_win._LimitesExtendidos))
        kernel.AssignProcessToJobObject.assert_called_once_with(77, 99)

    def test_la_marca_de_matar_al_cerrar_esta_en_las_banderas(self):
        capturadas = []
        kernel = MagicMock()
        kernel.CreateJobObjectW.return_value = 77
        kernel.SetInformationJobObject.side_effect = lambda j, c, ptr, n: capturadas.append(ctypes.cast(ptr, ctypes.POINTER(arranque_win._LimitesExtendidos)).contents.BasicLimitInformation.LimitFlags) or 1
        kernel.AssignProcessToJobObject.return_value = 1
        with patch.object(arranque_win, "_kernel32", return_value=kernel), patch.object(arranque_win, "_job", None):
            arranque_win.matar_hijos_al_salir()
        self.assertEqual(capturadas, [0x2000])

    def test_si_algo_falla_no_frena_el_arranque(self):
        for falla in ({"crear": None}, {"configurar": 0}, {"asignar": 0}):
            with self.subTest(falla=falla):
                self.assertFalse(self.armar(**falla)[0])


class InstanciaUnicaTests(unittest.TestCase):
    def mutex(self, error: int):
        kernel = MagicMock()
        kernel.CreateMutexW.return_value = 4321
        with patch.object(arranque_win, "_kernel32", return_value=kernel), patch.object(arranque_win, "_ultimo_error", return_value=error):
            return arranque_win.ya_abierta(), kernel

    def test_primera_vez_no_hay_otra(self):
        abierta, kernel = self.mutex(0)
        self.assertFalse(abierta)
        _, inicial, nombre = kernel.CreateMutexW.call_args.args
        self.assertEqual((inicial, nombre), (False, "Local\\Batea-instancia-unica"))

    def test_mutex_ya_tomado_es_otra_batea(self):
        abierta, _ = self.mutex(183)   # ERROR_ALREADY_EXISTS
        self.assertTrue(abierta)

    def setUp(self):
        self.trabajo = self.enterContext(patch.object(arranque_win, "matar_hijos_al_salir"))

    def test_preparar_arma_el_trabajo_siempre(self):
        with patch.object(arranque_win, "ya_abierta", return_value=False), patch.object(arranque_win, "webview2_instalado", return_value=True):
            arranque_win.preparar(con_ventana=True)
            arranque_win.preparar(con_ventana=False)
        self.assertEqual(self.trabajo.call_count, 2)

    def test_preparar_avisa_y_sale_si_ya_esta_abierta(self):
        with patch.object(arranque_win, "ya_abierta", return_value=True), patch.object(arranque_win, "_mensaje") as mensaje, \
                patch.object(arranque_win, "webview2_instalado") as webview2:
            self.assertFalse(arranque_win.preparar(con_ventana=True))
        self.assertEqual(mensaje.call_args.args[0], "Batea ya está abierta.")
        webview2.assert_not_called()

    def test_preparar_sin_webview2_avisa_y_sale(self):
        with patch.object(arranque_win, "ya_abierta", return_value=False), patch.object(arranque_win, "webview2_instalado", return_value=False), \
                patch.object(arranque_win, "avisar_sin_webview2") as aviso:
            self.assertFalse(arranque_win.preparar(con_ventana=True))
        aviso.assert_called_once()

    def test_preparar_todo_en_orden_sigue(self):
        with patch.object(arranque_win, "ya_abierta", return_value=False), patch.object(arranque_win, "webview2_instalado", return_value=True):
            self.assertTrue(arranque_win.preparar(con_ventana=True))

    def test_modo_servidor_no_comprueba_nada(self):
        with patch.object(arranque_win, "ya_abierta") as abierta, patch.object(arranque_win, "webview2_instalado") as webview2:
            self.assertTrue(arranque_win.preparar(con_ventana=False))
        abierta.assert_not_called()
        webview2.assert_not_called()


class MainTests(unittest.TestCase):
    """`main()` solo consulta a arranque_win en Windows."""

    def correr(self, es_windows: bool, preparar_devuelve: bool = True):
        servidor = MagicMock()
        with patch.object(plataforma, "ES_WINDOWS", es_windows), patch.object(sys, "argv", ["batea", "--server"]), \
                patch.object(main, "_log_to_file"), patch.object(main, "_start_traktor_broadcast"), \
                patch("uvicorn.Server", return_value=servidor), patch.object(links, "publish"), patch.object(links, "unpublish"), \
                patch.object(arranque_win, "preparar", return_value=preparar_devuelve) as preparar, patch("builtins.print"):
            main.main()
        return preparar, servidor

    def test_en_mac_no_se_consulta(self):
        preparar, servidor = self.correr(False)
        preparar.assert_not_called()
        servidor.run.assert_called_once()

    def test_en_windows_se_consulta_sin_ventana_en_modo_servidor(self):
        preparar, servidor = self.correr(True)
        preparar.assert_called_once_with(con_ventana=False)
        servidor.run.assert_called_once()

    def test_en_windows_si_preparar_dice_que_no_se_cierra_sin_arrancar(self):
        _, servidor = self.correr(True, preparar_devuelve=False)
        servidor.run.assert_not_called()


class SelftestSinConsolaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {}, clear=False))
        os.environ.pop("BATEA_SELFTEST_LOG", None)

    def correr(self, es_windows: bool, stdout) -> int:
        def falso() -> int:
            print("hola informe")
            return 3

        with patch.object(plataforma, "ES_WINDOWS", es_windows), patch.object(sys, "stdout", stdout), patch.object(selftest, "_run", falso):
            return selftest.run()

    def test_windows_sin_stdout_escribe_al_archivo_y_conserva_el_codigo(self):
        log = self.tmp / "logs" / "mi.log"
        os.environ["BATEA_SELFTEST_LOG"] = str(log)
        self.assertEqual(self.correr(True, None), 3)
        self.assertEqual(log.read_text(encoding="utf-8"), "hola informe\n")

    def test_windows_sin_stdout_usa_la_carpeta_de_logs(self):
        with patch.object(plataforma, "carpeta_logs", return_value=self.tmp / "Logs"):
            self.assertEqual(self.correr(True, None), 3)
        self.assertIn("hola informe", (self.tmp / "Logs" / "selftest.log").read_text(encoding="utf-8"))

    def test_windows_con_consola_imprime_y_no_crea_archivo(self):
        os.environ["BATEA_SELFTEST_LOG"] = str(self.tmp / "no.log")
        with patch("sys.stdout", new_callable=__import__("io").StringIO) as salida:
            self.assertEqual(self.correr(True, salida), 3)
        self.assertIn("hola informe", salida.getvalue())
        self.assertFalse((self.tmp / "no.log").exists())

    def test_mac_no_cambia_ni_con_stdout_vacio(self):
        os.environ["BATEA_SELFTEST_LOG"] = str(self.tmp / "no.log")
        self.assertEqual(self.correr(False, None), 3)
        self.assertFalse((self.tmp / "no.log").exists())


class RutaDeLaAppTests(unittest.TestCase):
    def test_windows_empaquetada_es_el_exe(self):
        exe = Path(tempfile.gettempdir()) / "Batea" / "Batea.exe"
        with patch.object(plataforma, "ES_WINDOWS", True), patch.object(runtime, "frozen", return_value=True), patch.object(sys, "executable", str(exe)):
            self.assertEqual(runtime.bundle_root(), exe)
            self.assertEqual(links._app_bundle(), exe)

    def test_windows_sin_empaquetar_no_hay_app(self):
        with patch.object(plataforma, "ES_WINDOWS", True), patch.object(runtime, "frozen", return_value=False):
            self.assertIsNone(runtime.bundle_root())
            self.assertEqual(links._app_bundle(), plataforma.bundle_defecto())

    def test_mac_empaquetada_sigue_siendo_el_app(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d).resolve() / "Batea.app" / "Contents" / "MacOS" / "Batea"
            exe.parent.mkdir(parents=True)
            exe.touch()
            with patch.object(plataforma, "ES_WINDOWS", False), patch.object(runtime, "frozen", return_value=True), patch.object(sys, "executable", str(exe)):
                self.assertEqual(runtime.bundle_root(), exe.parents[2])
                self.assertEqual(links._app_bundle(), exe.parents[2])

    def test_mac_sin_empaquetar_cae_en_la_carpeta_de_siempre(self):
        with patch.object(plataforma, "ES_WINDOWS", False), patch.object(runtime, "frozen", return_value=False):
            self.assertIsNone(runtime.bundle_root())
            self.assertEqual(links._app_bundle(), Path.home() / "Applications" / "Batea.app")


class CarpetaDeExportacionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=False))
        os.environ.pop("BATEA_EXPORT_DIR", None)

    def test_windows_usa_la_carpeta_musica_aunque_este_movida(self):
        movida = Path(tempfile.gettempdir()) / "OneDrive" / "Música"
        with patch.object(plataforma, "ES_WINDOWS", True), patch.object(plataforma, "carpeta_musica", return_value=movida):
            self.assertEqual(config.export_dir(), movida / "Batea")

    def test_la_variable_de_entorno_manda_en_todos_lados(self):
        os.environ["BATEA_EXPORT_DIR"] = "/x/export"
        for es_windows in (False, True):
            with self.subTest(windows=es_windows), patch.object(plataforma, "ES_WINDOWS", es_windows):
                self.assertEqual(config.export_dir(), Path("/x/export"))

    def test_mac_sigue_en_music_batea(self):
        with patch.object(plataforma, "ES_WINDOWS", False):
            self.assertEqual(config.export_dir(), Path.home() / "Music" / "Batea")


if __name__ == "__main__":
    unittest.main()
