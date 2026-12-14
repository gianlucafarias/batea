"""plataforma.py (parte macOS): los mismos comandos, rutas y tiempos que había antes de moverlos."""
import os
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from batea import plataforma


@unittest.skipUnless(sys.platform == "darwin", "solo macOS: rutas de Library")
class RutasTests(unittest.TestCase):
    def test_carpetas_por_defecto(self):
        home = Path.home()
        self.assertEqual(plataforma.carpeta_datos_defecto(), home / "Library" / "Application Support" / "Batea")
        self.assertEqual(plataforma.carpeta_logs(), home / "Library" / "Logs")
        self.assertEqual(plataforma.carpeta_rekordbox_defecto(), home / "Library" / "Pioneer" / "rekordbox")
        self.assertEqual(plataforma.serato_soporte(), Path("Library/Application Support/Serato/Library"))
        self.assertEqual(plataforma.config_claude_desktop(),
                         home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json")
        self.assertEqual(plataforma.bundle_defecto(), home / "Applications" / "Batea.app")

    def test_comando_claude_y_python(self):
        home = Path.home()
        self.assertEqual(plataforma.candidatos_claude(),
                         [home / ".local" / "bin" / "claude", Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")])
        self.assertEqual(plataforma.path_para_claude("/x/y/claude"), "/x/y:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin")
        self.assertEqual(plataforma.python_del_venv(Path("/b")), Path("/b/.venv/bin/python"))

    def test_apps_instaladas(self):
        with patch.object(Path, "exists", return_value=True):
            self.assertTrue(plataforma.cursor_instalado())
            self.assertTrue(plataforma.claude_desktop_instalado())
        with patch.object(Path, "glob", return_value=iter([Path("/Applications/rekordbox 6"), Path("/Applications/rekordbox 7")])) as g:
            self.assertEqual(plataforma.apps_rekordbox(), [Path("/Applications/rekordbox 7"), Path("/Applications/rekordbox 6")])
            g.assert_called_once_with("rekordbox*")

    def test_config_conserva_los_valores_y_las_variables_ganan(self):
        code = ("from batea import config; print(config.APP_DIR); print(config.RB_DIR); print(config.EXPORT_DIR)")
        base = {k: v for k, v in os.environ.items() if not k.startswith("BATEA_")}
        backend = Path(__file__).resolve().parent.parent

        def run(extra):
            return subprocess.run([sys.executable, "-c", code], cwd=backend, env={**base, **extra},
                                  capture_output=True, text=True, check=True).stdout.split("\n")[:3]

        home = Path.home()
        self.assertEqual(run({}), [str(home / "Library/Application Support/Batea"),
                                   str(home / "Library/Pioneer/rekordbox"), str(home / "Music/Batea")])
        self.assertEqual(run({"BATEA_HOME": "/h", "BATEA_RB_DIR": "/rb", "BATEA_EXPORT_DIR": "/ex"}), ["/h", "/rb", "/ex"])


@unittest.skipUnless(sys.platform == "darwin", "solo macOS: open -R")
class AbrirTests(unittest.TestCase):
    def test_revelar_abrir_y_abrir_app(self):
        with patch("subprocess.run") as run, patch("subprocess.Popen") as popen:
            plataforma.revelar(Path("/a/b.mp3"))
            run.assert_called_with(["open", "-R", "/a/b.mp3"], check=False)
            plataforma.revelar("/a/b.mp3", check=True, capturar=True)
            run.assert_called_with(["open", "-R", "/a/b.mp3"], check=True, capture_output=True)
            plataforma.abrir("https://x.test/y")
            run.assert_called_with(["open", "https://x.test/y"], check=False)
            plataforma.abrir(Path("/carpeta"))
            run.assert_called_with(["open", "/carpeta"], check=False)
            plataforma.abrir_app(Path("/Applications/Batea.app"))
            popen.assert_called_once_with(["/usr/bin/open", "/Applications/Batea.app"])


@unittest.skipUnless(sys.platform == "darwin", "solo macOS: pgrep, lsof, os.kill y os.nice")
class ProcesosTests(unittest.TestCase):
    def test_procesos(self):
        with patch("subprocess.run") as run:
            plataforma.procesos("-x", "rekordbox", capture_output=True, text=True, timeout=3)
            run.assert_called_with(["/usr/bin/pgrep", "-x", "rekordbox"], capture_output=True, text=True, timeout=3)
            plataforma.procesos("-f", "patron", ejecutable="pgrep", stdout=subprocess.DEVNULL, timeout=2)
            run.assert_called_with(["pgrep", "-f", "patron"], stdout=subprocess.DEVNULL, timeout=2)

    def test_archivos_abiertos(self):
        with patch("subprocess.run") as run:
            plataforma.archivos_abiertos([42])
            run.assert_called_with(["/usr/sbin/lsof", "-n", "-P", "-p", "42", "-Fn"],
                                   capture_output=True, text=True, timeout=5)
            plataforma.archivos_abiertos((1, 2, 3))
            run.assert_called_with(["/usr/sbin/lsof", "-n", "-P", "-p", "1,2,3", "-Fn"],
                                   capture_output=True, text=True, timeout=5)

    def test_pid_vivo(self):
        self.assertTrue(plataforma.pid_vivo(os.getpid()))
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        self.assertFalse(plataforma.pid_vivo(proc.pid))
        with patch("os.kill", side_effect=PermissionError):
            self.assertTrue(plataforma.pid_vivo(1))

    def test_bajar_prioridad(self):
        with patch("os.nice") as nice:
            plataforma.bajar_prioridad()
            nice.assert_called_once_with(15)
        with patch("os.nice", side_effect=OSError):
            plataforma.bajar_prioridad()

    def test_low_priority_sigue_existiendo(self):
        from batea import analysis
        with patch("os.nice") as nice:
            analysis.low_priority()
            nice.assert_called_once_with(15)


@unittest.skipUnless(sys.platform == "darwin", "solo macOS: pgrep y lsof")
class RutasAbiertasMacTests(unittest.TestCase):
    def test_parsea_lsof_igual_que_antes(self):
        salida = "p42\nfcwd\nn/Users/x/a.mp3\nn/Users/x/b.flac\nnTCP *:80\nn->socket\n"
        with patch("subprocess.run") as run:
            run.return_value = types.SimpleNamespace(stdout=salida)
            self.assertEqual(plataforma.rutas_abiertas([42]), ["/Users/x/a.mp3", "/Users/x/b.flac"])
            run.assert_called_with(["/usr/sbin/lsof", "-n", "-P", "-p", "42", "-Fn"],
                                   capture_output=True, text=True, timeout=5)

    def test_procesos_con_programa_usa_el_mismo_pgrep(self):
        with patch("subprocess.run") as run:
            plataforma.procesos("-x", "rekordbox", programa="rekordbox", capture_output=True, text=True, timeout=3)
            run.assert_called_with(["/usr/bin/pgrep", "-x", "rekordbox"], capture_output=True, text=True, timeout=3)

    def test_prefijos_de_sistema_vacios_en_mac(self):
        self.assertEqual(plataforma.prefijos_sistema(), ())


class FakePsutil:
    BELOW_NORMAL_PRIORITY_CLASS = 16384

    class NoSuchProcess(Exception):
        pass

    class AccessDenied(Exception):
        pass

    def __init__(self, procesos=(), abiertos=None, vivos=()):
        self._procesos = procesos      # [(pid, nombre)]
        self._abiertos = abiertos or {}  # pid -> [rutas] o excepción
        self._vivos = set(vivos)
        self.nice_llamado = None
        fake = self

        class Process:
            def __init__(self, pid=0):
                self.pid = pid

            def open_files(self):
                r = fake._abiertos[self.pid]
                if isinstance(r, Exception):
                    raise r
                return [types.SimpleNamespace(path=x) for x in r]

            def nice(self, valor):
                fake.nice_llamado = valor

        self.Process = Process

    def process_iter(self, attrs=None):
        return [types.SimpleNamespace(info={"pid": p, "name": n}) for p, n in self._procesos]

    def pid_exists(self, pid):
        return pid in self._vivos


class WindowsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(plataforma, "ES_WINDOWS", True))
        self.enterContext(patch.dict(os.environ, {"APPDATA": "/w/AppData/Roaming", "LOCALAPPDATA": "/w/AppData/Local",
                                                  "USERPROFILE": "/w/user"}))

    def psutil(self, **kw):
        fake = FakePsutil(**kw)
        self.enterContext(patch.object(plataforma, "_psutil", lambda: fake))
        return fake

    def test_carpetas(self):
        self.assertEqual(plataforma.carpeta_datos_defecto(), Path("/w/AppData/Roaming/Batea"))
        self.assertEqual(plataforma.carpeta_logs(), Path("/w/AppData/Local/Batea/Logs"))
        self.assertEqual(plataforma.carpeta_rekordbox_defecto(), Path("/w/AppData/Roaming/Pioneer/rekordbox"))
        self.assertEqual(plataforma.config_claude_desktop(), Path("/w/AppData/Roaming/Claude/claude_desktop_config.json"))
        self.assertEqual(plataforma.serato_soporte(), Path("AppData/Roaming/Serato/Library"))

    def test_sin_variables_usa_la_carpeta_personal(self):
        with patch.dict(os.environ, clear=False):
            for k in ("APPDATA", "LOCALAPPDATA"):
                os.environ.pop(k, None)
            self.assertEqual(plataforma.carpeta_datos_defecto(), Path.home() / "AppData" / "Roaming" / "Batea")
            self.assertEqual(plataforma.carpeta_logs(), Path.home() / "AppData" / "Local" / "Batea" / "Logs")

    def test_claude_y_python(self):
        with patch("shutil.which", return_value="/otro/claude.exe"):
            self.assertEqual(plataforma.candidatos_claude(),
                             [Path("/w/user/.local/bin/claude.exe"), Path("/w/AppData/Roaming/npm/claude.cmd"),
                              Path("/otro/claude.exe")])
        with patch("shutil.which", return_value=None):
            self.assertEqual(len(plataforma.candidatos_claude()), 2)
        with patch.dict(os.environ, {"PATH": "a" + os.pathsep + "b"}):
            self.assertEqual(plataforma.path_para_claude("/x/y/claude.exe"),
                             str(Path("/x/y")) + os.pathsep + "a" + os.pathsep + "b")
        self.assertEqual(plataforma.python_del_venv(Path("/b")), Path("/b/.venv/Scripts/python.exe"))

    def test_apps_instaladas(self):
        vistos = []
        with patch.object(Path, "exists", lambda self: vistos.append(self) or True):
            self.assertTrue(plataforma.cursor_instalado())
            self.assertTrue(plataforma.claude_desktop_instalado())
        self.assertEqual(vistos, [Path("/w/AppData/Local/Programs/cursor"), Path("/w/AppData/Local/AnthropicClaude")])

    def test_apps_rekordbox(self):
        carpetas = {Path("/pf/rekordbox"): [Path("/pf/rekordbox/rekordbox 7.0")], Path("/pf/Pioneer"): [Path("/pf/Pioneer/rekordbox 6.8")]}
        with patch.dict(os.environ, {"ProgramFiles": "/pf"}), patch.object(
                Path, "glob", lambda self, pat: iter(carpetas.get(self, []))):
            self.assertEqual(plataforma.apps_rekordbox(),
                             [Path("/pf/rekordbox/rekordbox 7.0"), Path("/pf/Pioneer/rekordbox 6.8")])

    def test_abrir_y_revelar(self):
        with patch.object(os, "startfile", create=True) as sf, patch("subprocess.run") as run, patch("subprocess.Popen") as popen:
            plataforma.abrir("https://x.test/y")
            sf.assert_called_once_with("https://x.test/y")
            plataforma.revelar("/no/existe/b.mp3", check=True)
            run.assert_called_with(["explorer", f"/select,{Path('/no/existe/b.mp3')}"], check=False, capture_output=False)
            with patch.object(Path, "is_dir", return_value=True):
                plataforma.revelar(Path("/una/carpeta"), capturar=True)
            run.assert_called_with(["explorer", str(Path("/una/carpeta"))], check=False, capture_output=True)
            plataforma.abrir_app(Path("/p/Batea.exe"))
            self.assertEqual(popen.call_args.args[0], [str(Path("/p/Batea.exe"))])

    def test_procesos_por_nombre(self):
        self.psutil(procesos=[(10, "explorer.exe"), (20, "rekordbox.exe"), (30, "Serato DJ Pro.exe"),
                              (40, "Traktor.exe"), (41, "Traktor Pro 4.exe"), (50, "rekordboxAgent.exe")])
        with patch("subprocess.run") as run:
            r = plataforma.procesos("-x", "rekordbox", programa="rekordbox", capture_output=True, text=True, timeout=3)
            self.assertEqual((r.returncode, r.stdout.split()), (0, ["20"]))
            r = plataforma.procesos("-f", "x", ejecutable="pgrep", programa="serato", stdout=subprocess.DEVNULL)
            self.assertEqual((r.returncode, r.stdout.split()), (0, ["30"]))
            r = plataforma.procesos("-if", "x", programa="traktor", capture_output=True, text=True)
            self.assertEqual(r.stdout.split(), ["40", "41"])
            run.assert_not_called()

    def test_procesos_ninguno(self):
        self.psutil(procesos=[(10, "explorer.exe")])
        r = plataforma.procesos("-x", "rekordbox", programa="rekordbox")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(plataforma.procesos("-x", "otra").returncode, 1)

    def test_rutas_abiertas(self):
        fake = self.psutil(abiertos={1: [r"C:\Music\a.mp3", r"C:\Music\b.flac"], 2: [r"C:\Music\a.mp3"],
                                      3: FakePsutil.AccessDenied(), 4: FakePsutil.NoSuchProcess()})
        with patch.object(plataforma, "archivos_abiertos") as lsof:
            self.assertEqual(plataforma.rutas_abiertas([1, 2, 3, 4]), [r"C:\Music\a.mp3", r"C:\Music\b.flac"])
            lsof.assert_not_called()
        self.assertIsNotNone(fake)

    def test_prefijos_de_sistema(self):
        self.assertIn("c:\\windows\\", plataforma.prefijos_sistema())
        self.assertIn("c:\\program files (x86)\\", plataforma.prefijos_sistema())

    def test_pid_vivo_no_usa_os_kill(self):
        self.psutil(vivos=[7])
        with patch("os.kill", side_effect=AssertionError("os.kill termina procesos en Windows")):
            self.assertTrue(plataforma.pid_vivo(7))
            self.assertFalse(plataforma.pid_vivo(8))

    def test_bajar_prioridad(self):
        fake = self.psutil()
        with patch("os.nice", create=True, side_effect=AssertionError):
            plataforma.bajar_prioridad()
        self.assertEqual(fake.nice_llamado, FakePsutil.BELOW_NORMAL_PRIORITY_CLASS)
        fake.Process = MagicMock(side_effect=OSError)
        plataforma.bajar_prioridad()


class ReemplazarTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "solo macOS: comprueba que no hay reintentos")
    def test_en_mac_es_path_replace_a_secas(self):
        with patch.object(Path, "replace") as replace, patch("time.sleep") as sleep:
            plataforma.reemplazar(Path("/a/tmp"), Path("/a/final"))
            replace.assert_called_once_with(Path("/a/final"))
            sleep.assert_not_called()
            replace.side_effect = PermissionError
            with self.assertRaises(PermissionError):
                plataforma.reemplazar("/a/tmp", "/a/final")
            self.assertEqual(replace.call_count, 2)       # sin reintentos
            sleep.assert_not_called()

    def test_reemplaza_de_verdad(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a", Path(d) / "b"
            a.write_text("nuevo", encoding="utf-8")
            b.write_text("viejo", encoding="utf-8")
            plataforma.reemplazar(a, b)
            self.assertEqual(b.read_text(encoding="utf-8"), "nuevo")
            self.assertFalse(a.exists())

    def test_en_windows_reintenta_si_el_archivo_esta_abierto(self):
        with patch.object(plataforma, "ES_WINDOWS", True), patch("time.sleep") as sleep, \
                patch.object(Path, "replace", side_effect=[PermissionError, PermissionError, None]) as replace:
            plataforma.reemplazar("/a/tmp", "/a/final")
            self.assertEqual(replace.call_count, 3)
            self.assertEqual(sleep.call_count, 2)

    def test_en_windows_se_rinde_despues_de_varios_intentos(self):
        with patch.object(plataforma, "ES_WINDOWS", True), patch("time.sleep"), \
                patch.object(Path, "replace", side_effect=PermissionError) as replace:
            with self.assertRaises(PermissionError):
                plataforma.reemplazar("/a/tmp", "/a/final")
            self.assertEqual(replace.call_count, 6)


class DiscoverWindowsTests(unittest.TestCase):
    NOMBRES = ("Windows", "Program Files", "Program Files (x86)", "ProgramData", "AppData", "$Recycle.Bin",
               "System Volume Information", "WINDOWS")

    @unittest.skipUnless(sys.platform == "darwin", "solo macOS: en Windows esas carpetas sí se saltean")
    def test_en_mac_esas_carpetas_no_se_saltean(self):
        from batea import discover
        for n in self.NOMBRES:
            self.assertFalse(discover._skip_dir(n), n)
        self.assertTrue(discover._skip_dir("Library"))

    def test_en_windows_se_saltean(self):
        from batea import discover
        with patch.object(plataforma, "ES_WINDOWS", True):
            for n in self.NOMBRES:
                self.assertTrue(discover._skip_dir(n), n)
            self.assertFalse(discover._skip_dir("Musica"))
            self.assertTrue(discover._skip_dir("Library"))


if __name__ == "__main__":
    unittest.main()
