"""Empaquetado: que la app instalada traiga TODOS los módulos de Batea.

De 0.3.0 a 0.5.0 la app salió sin el lector de rekordbox (`batea.sources.rekordbox`) ni `batea.nowplaying_traktor`:
se cargan con importlib, PyInstaller no los ve siguiendo los imports, y `--collect-submodules batea` corría antes de
que se aplicara `--paths backend`, así que no agregaba nada. En la app se veía «rekordbox no está en esta Mac».

    cd backend && .venv/bin/python -m unittest tests.test_packaging

Las pruebas que necesitan PyInstaller se saltean si no está instalado; en GitHub Actions corren siempre
(BATEA_REQUIRE_PYINSTALLER=1 hace fallar en vez de saltear).
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
SRC = BACKEND / "batea"
MAKE_DIST = ROOT / "scripts" / "make_dist.sh"
MAKE_WINDOWS = ROOT / "scripts" / "make_windows.sh"
INSTALADOR_ISS = ROOT / "scripts" / "windows" / "batea.iss"
BUILD_WORKFLOW = ROOT / ".github" / "workflows" / "build-windows.yml"
HAS_PYINSTALLER = importlib.util.find_spec("PyInstaller") is not None
if os.environ.get("BATEA_REQUIRE_PYINSTALLER") and not HAS_PYINSTALLER:   # en GitHub Actions: no saltearlas en silencio
    raise RuntimeError("BATEA_REQUIRE_PYINSTALLER=1 pero PyInstaller no está instalado")

# Textos con forma de módulo que en realidad son nombres de archivo (batea.db = la base, batea.xml = la exportación).
NOT_MODULES = {"batea.db", "batea.xml"}


def load_check_bundle():
    spec = importlib.util.spec_from_file_location("check_bundle", ROOT / "scripts" / "check_bundle.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def hidden_imports(script: Path = MAKE_DIST) -> set[str]:
    return set(re.findall(r"--hidden-import\s+(\S+)", script.read_text(encoding="utf-8")))


def pyinstaller_command(script: Path = MAKE_DIST) -> str:
    """El comando de PyInstaller de make_dist.sh (o del script que se pase), con sus líneas continuadas unidas."""
    text = script.read_text(encoding="utf-8").replace("\\\n", " ")
    lines = [ln for ln in text.splitlines() if "-m PyInstaller" in ln]
    assert len(lines) == 1, f"esperaba un solo llamado a PyInstaller, hay {len(lines)}"
    return lines[0]


def modules_named_in_code() -> dict[str, str]:
    """Módulos de batea que el código nombra como texto (importlib, procesos aparte, ADAPTERS) → archivo donde aparece."""
    out: dict[str, str] = {}
    for f in SRC.rglob("*.py"):
        if f.name == "selftest.py":           # la prueba de humo nombra módulos para importarlos ella misma
            continue
        for name in re.findall(r"[\"'](batea(?:\.\w+)+)[\"']", f.read_text(encoding="utf-8")):
            if name in NOT_MODULES:
                continue
            rel = Path(*name.split("."))
            if (BACKEND / rel).with_suffix(".py").exists() or (BACKEND / rel / "__init__.py").exists():
                out[name] = str(f.relative_to(ROOT))
    return out


class MakeDistRules(unittest.TestCase):
    """Reglas sobre make_dist.sh: rápidas y sin PyInstaller."""

    def test_pyinstaller_corre_con_pythonpath(self):
        cmd = pyinstaller_command()
        self.assertRegex(cmd, r'PYTHONPATH="\$ROOT/backend"\s+"\$\{PY\[@\]\}"\s+-m PyInstaller',
                         "sin PYTHONPATH, --collect-submodules batea no encuentra el paquete y no agrega nada")
        self.assertIn("--collect-submodules batea", cmd)

    def test_check_bundle_corta_el_build(self):
        text = MAKE_DIST.read_text(encoding="utf-8")
        self.assertRegex(text, r'check_bundle\.py" "\$APP" \|\| \{[^}]*exit 1',
                         "make_dist.sh tiene que correr check_bundle.py y cortar si falta algo")
        self.assertLess(text.index("-m PyInstaller"), text.index("check_bundle.py"))
        self.assertLess(text.index("check_bundle.py"), text.index("--selftest"))

    def test_modulos_cargados_por_nombre_son_hidden_imports(self):
        """Todo módulo que el código carga por nombre tiene que estar como --hidden-import (no depender solo de collect)."""
        named = modules_named_in_code()
        self.assertIn("batea.sources.rekordbox", named)          # el que se perdió: si deja de detectarlo, la prueba no sirve
        self.assertIn("batea.nowplaying_traktor", named)
        missing = {m: where for m, where in named.items() if m not in hidden_imports()}
        self.assertEqual(missing, {}, "agregalos como --hidden-import en scripts/make_dist.sh")

    def test_adaptadores_del_registro_son_hidden_imports(self):
        sys.path.insert(0, str(BACKEND))
        try:
            from batea.sources import registry
        finally:
            sys.path.remove(str(BACKEND))
        for kind, (module, _cls) in registry.ADAPTERS.items():
            self.assertIn(module, hidden_imports(), f"el lector de {kind} no está como --hidden-import")

    def test_hidden_imports_existen(self):
        """Un --hidden-import con un nombre viejo o mal escrito no protege nada."""
        for name in hidden_imports():
            if not name.startswith("batea."):
                continue
            rel = Path(*name.split("."))
            self.assertTrue((BACKEND / rel).with_suffix(".py").exists() or (BACKEND / rel / "__init__.py").exists(),
                            f"{name} no existe en backend/")

    def test_selftest_prueba_los_modulos_dinamicos(self):
        text = (SRC / "selftest.py").read_text(encoding="utf-8")
        self.assertIn("def dynamic_modules", text)
        self.assertIn("registry.ADAPTERS", text)
        self.assertIn('"batea.nowplaying_traktor"', text)


class CheckBundle(unittest.TestCase):
    def setUp(self):
        self.cb = load_check_bundle()

    def test_lista_todos_los_modulos_del_codigo(self):
        mods = self.cb.source_modules()
        files = [f for f in SRC.rglob("*.py") if "__pycache__" not in f.parts]
        self.assertEqual(len(mods), len(files))
        for m in ("batea", "batea.sources", "batea.sources.rekordbox", "batea.nowplaying_traktor", "batea.api"):
            self.assertIn(m, mods)
        self.assertFalse(any("__init__" in m for m in mods))

    def run_main(self, have: set[str]) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(self.cb, "bundled_modules", return_value=have), \
                mock.patch.object(sys, "argv", ["check_bundle.py", "/x/Batea.app"]), contextlib.redirect_stdout(out):
            code = self.cb.main()
        return code, out.getvalue()

    def test_falla_si_falta_el_lector_de_rekordbox(self):
        """El caso real de 0.3.0–0.5.0."""
        have = self.cb.source_modules() - {"batea.sources.rekordbox", "batea.nowplaying_traktor"}
        code, out = self.run_main(have)
        self.assertEqual(code, 1)
        self.assertIn("batea.sources.rekordbox", out)
        self.assertIn("batea.nowplaying_traktor", out)

    def test_pasa_con_todos(self):
        code, out = self.run_main(self.cb.source_modules() | {"batea.algo_extra"})
        self.assertEqual(code, 0, out)

    @unittest.skipUnless(HAS_PYINSTALLER, "necesita PyInstaller")
    def test_lee_una_app_de_pyinstaller_de_verdad(self):
        """Arma un ejecutable con el formato de PyInstaller (CArchive con un PYZ adentro) y lo lee como lo hace el build."""
        from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stub = tmp / "m.py"
            stub.write_text("x = 1\n", encoding="utf-8")
            want = sorted(self.cb.source_modules() - {"batea.sources.rekordbox"})
            pyz = tmp / "PYZ.pyz"
            names = want + ["numpy"]
            code = compile(stub.read_text(encoding="utf-8"), str(stub), "exec")
            ZlibArchiveWriter(str(pyz), [(m, str(stub), "PYMODULE") for m in names], code_dict={m: code for m in names})
            exe = tmp / "Batea.app" / "Contents" / "MacOS" / "Batea"
            exe.parent.mkdir(parents=True)
            CArchiveWriter(str(exe), [("PYZ.pyz", str(pyz), False, "z")], "Python")
            have = self.cb.bundled_modules(tmp / "Batea.app")
            self.assertEqual(have, set(want), "solo los módulos de batea, sin numpy")
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_bundle.py"), str(tmp / "Batea.app")],
                               capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("batea.sources.rekordbox", r.stdout)

    def test_la_app_de_mac_sigue_leyendo_el_mismo_ejecutable(self):
        """La rama de Windows no cambia nada para la .app: el ejecutable es Contents/MacOS/Batea."""
        app = Path("/x/Batea.app")
        self.assertEqual(self.cb.executable(app), app / "Contents" / "MacOS" / "Batea")

    def test_el_exe_de_windows_se_reconoce_suelto_o_en_su_carpeta(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp) / "Batea"
            carpeta.mkdir()
            (carpeta / "Batea.exe").write_bytes(b"MZ")
            self.assertEqual(self.cb.executable(carpeta), carpeta / "Batea.exe")
            self.assertEqual(self.cb.executable(carpeta / "Batea.exe"), carpeta / "Batea.exe")
            self.assertEqual(self.cb.executable(Path(tmp) / "Otro.EXE"), Path(tmp) / "Otro.EXE")

    def test_falla_si_a_un_exe_le_falta_el_lector_de_rekordbox(self):
        have = self.cb.source_modules() - {"batea.sources.rekordbox"}
        out = io.StringIO()
        with mock.patch.object(self.cb, "bundled_modules", return_value=have), \
                mock.patch.object(sys, "argv", ["check_bundle.py", "C:/x/Batea/Batea.exe"]), contextlib.redirect_stdout(out):
            code = self.cb.main()
        self.assertEqual(code, 1)
        self.assertIn("batea.sources.rekordbox", out.getvalue())
        self.assertIn("make_windows.sh", out.getvalue())

    @unittest.skipUnless(HAS_PYINSTALLER, "necesita PyInstaller")
    def test_lee_un_exe_de_windows_de_pyinstaller_de_verdad(self):
        """Un archivo falso con el formato de PyInstaller (CArchive con un PYZ) llamado Batea.exe, dado como carpeta y como archivo."""
        from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stub = tmp / "m.py"
            stub.write_text("x = 1\n", encoding="utf-8")
            want = sorted(self.cb.source_modules() - {"batea.sources.rekordbox"})
            pyz = tmp / "PYZ.pyz"
            names = want + ["numpy"]
            code = compile(stub.read_text(encoding="utf-8"), str(stub), "exec")
            ZlibArchiveWriter(str(pyz), [(m, str(stub), "PYMODULE") for m in names], code_dict={m: code for m in names})
            exe = tmp / "Batea" / "Batea.exe"
            exe.parent.mkdir()
            CArchiveWriter(str(exe), [("PYZ.pyz", str(pyz), False, "z")], "Python")
            self.assertEqual(self.cb.bundled_modules(exe.parent), set(want))
            self.assertEqual(self.cb.bundled_modules(exe), set(want))
            for destino in (exe.parent, exe):
                r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_bundle.py"), str(destino)],
                                   capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("batea.sources.rekordbox", r.stdout)


class MakeWindowsRules(unittest.TestCase):
    """Reglas sobre make_windows.sh (etapa 3, paso 5): las mismas de make_dist.sh más las de Windows. Rápidas y sin PyInstaller."""

    def test_pyinstaller_corre_con_pythonpath(self):
        cmd = pyinstaller_command(MAKE_WINDOWS)
        self.assertRegex(cmd, r'PYTHONPATH="\$\(wp "\$ROOT/backend"\)"\s+"\$PY"\s+-m PyInstaller',
                         "sin PYTHONPATH, --collect-submodules batea no encuentra el paquete y no agrega nada")
        self.assertIn("--collect-submodules batea", cmd)

    def test_carpeta_sin_compresor_y_sin_consola(self):
        cmd = pyinstaller_command(MAKE_WINDOWS)
        for flag in ("--onedir", "--windowed", "--noupx"):
            self.assertIn(flag, cmd)
        self.assertNotIn("--onefile", cmd)
        self.assertNotRegex(MAKE_WINDOWS.read_text(encoding="utf-8").replace("--noupx", ""), r"(?i)upx",
                            "ni UPX ni nada parecido: los antivirus lo marcan")

    def test_add_data_usa_punto_y_coma(self):
        cmd = pyinstaller_command(MAKE_WINDOWS)
        datos = re.findall(r'--add-data\s+"\$\(wp "([^"]+)"\);([^"]+)"', cmd)
        self.assertEqual(len(datos), 2, datos)
        self.assertEqual({destino for _, destino in datos}, {"frontend_dist", "."}, "en Windows --add-data separa origen y destino con ;")
        self.assertEqual({origen for origen, _ in datos}, {"$BUILD/ui", "$BUILD/build_info.json"})

    def test_coleccion_de_paquetes_con_piezas_nativas(self):
        cmd = pyinstaller_command(MAKE_WINDOWS)
        for pkg in ("webview", "pythonnet", "clr_loader", "sqlcipher3", "pyrekordbox", "soundfile", "librosa", "numba"):
            self.assertIn(f"--collect-all {pkg}", cmd)

    def test_cada_paso_corta_el_build_y_en_orden(self):
        text = MAKE_WINDOWS.read_text(encoding="utf-8")
        self.assertRegex(text, r'check_bundle\.py"[^\n]*\|\| \{[^}]*exit 1', "check_bundle.py tiene que cortar el build si falta algo")
        self.assertRegex(text, r'--selftest[^\n]*\|\| ST=\$\?')
        self.assertRegex(text, r'\[\[ \$ST -eq 0 \]\] \|\| \{[^}]*exit 1')
        orden = [text.index(x) for x in ("-m PyInstaller", "check_bundle.py", "--selftest", "ISCC_EXE\" /Qp")]
        self.assertEqual(orden, sorted(orden), "PyInstaller → check_bundle → selftest → Inno Setup")

    def test_modulos_cargados_por_nombre_son_hidden_imports(self):
        named = modules_named_in_code()
        self.assertIn("batea.sources.rekordbox", named)
        missing = {m: where for m, where in named.items() if m not in hidden_imports(MAKE_WINDOWS)}
        self.assertEqual(missing, {}, "agregalos como --hidden-import en scripts/make_windows.sh")

    def test_adaptadores_y_modulos_de_windows_son_hidden_imports(self):
        sys.path.insert(0, str(BACKEND))
        try:
            from batea.sources import registry
        finally:
            sys.path.remove(str(BACKEND))
        ocultos = hidden_imports(MAKE_WINDOWS)
        for kind, (module, _cls) in registry.ADAPTERS.items():
            self.assertIn(module, ocultos, f"el lector de {kind} no está como --hidden-import")
        for m in ("psutil", "batea.arranque_win", "batea.audio_win", "batea.discos", "batea.rutas"):
            self.assertIn(m, ocultos)

    def test_hidden_imports_existen(self):
        for name in hidden_imports(MAKE_WINDOWS):
            if name.startswith("batea."):
                rel = Path(*name.split("."))
                self.assertTrue((BACKEND / rel).with_suffix(".py").exists() or (BACKEND / rel / "__init__.py").exists(), f"{name} no existe en backend/")

    def test_mismos_hidden_imports_de_batea_que_en_mac(self):
        """Todo lo que Mac pide a mano, Windows también (Windows suma psutil y los módulos propios, no resta)."""
        self.assertEqual(hidden_imports(MAKE_DIST) - hidden_imports(MAKE_WINDOWS), set())

    def test_el_instalador_sale_con_el_nombre_de_la_version(self):
        text = MAKE_WINDOWS.read_text(encoding="utf-8")
        self.assertIn('Batea-Setup-$VERSION-beta.exe', text)
        self.assertIn('VERSION="$(tr -d \'[:space:]\' < "$ROOT/VERSION")"', text)

    def test_no_edita_lo_de_mac(self):
        """make_dist.sh sigue siendo la única fuente de la huella de Mac: make_windows.sh no está en la lista de la huella."""
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import fingerprint
        finally:
            sys.path.remove(str(ROOT / "scripts"))
        for nuevo in ("scripts/make_windows.sh", "scripts/windows/batea.iss", ".github/workflows/build-windows.yml"):
            self.assertFalse(any(nuevo == i or nuevo.startswith(i + "/") for i in fingerprint.INCLUDE), nuevo)


class InstaladorWindows(unittest.TestCase):
    """El instalador de Inno Setup (scripts/windows/batea.iss): por usuario, sin administrador, con las claves y el nombre que se acordaron."""

    @classmethod
    def setUpClass(cls):
        cls.raw = INSTALADOR_ISS.read_bytes()
        cls.iss = cls.raw.decode("utf-8-sig")

    def secciones(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        actual = None
        for linea in self.iss.splitlines():
            if linea.startswith(";") or not linea.strip():
                continue
            if m := re.fullmatch(r"\[(\w+)\]", linea.strip()):
                actual = out.setdefault(m.group(1), [])
            elif actual is not None:
                actual.append(linea)
        return out

    def setup(self) -> dict[str, str]:
        return dict(linea.split("=", 1) for linea in self.secciones()["Setup"])

    def test_utf8_con_bom(self):
        """Sin el BOM, Inno lee el archivo como ANSI y los acentos salen mal."""
        self.assertTrue(self.raw.startswith(b"\xef\xbb\xbf"))

    def test_por_usuario_sin_administrador(self):
        s = self.setup()
        self.assertEqual(s["PrivilegesRequired"], "lowest")
        self.assertEqual(s["DefaultDirName"], r"{localappdata}\Programs\Batea")
        self.assertNotIn("PrivilegesRequiredOverridesAllowed", s)

    def test_identidad(self):
        s = self.setup()
        self.assertEqual(s["AppName"], "Batea")
        self.assertEqual(s["AppPublisher"], "Batea")
        self.assertRegex(s["AppId"], r"^\{\{[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\}$")
        self.assertEqual(s["AppId"], "{{6C1E3A7B-4F52-4B8D-9A3E-5D0B7E2F81C4}", "el AppId no se cambia nunca: una versión nueva ya no reemplazaría a la anterior")
        self.assertEqual(s["OutputBaseFilename"], "Batea-Setup-{#Version}-beta")
        self.assertEqual(s["VersionInfoVersion"], "{#Version}.0")

    def test_pide_cerrar_batea_con_el_mismo_mutex_de_la_app(self):
        from batea import arranque_win

        self.assertEqual(self.setup()["AppMutex"], arranque_win.MUTEX, "el instalador tiene que mirar el mismo mutex que crea la app")

    def test_en_espanol(self):
        self.assertRegex("\n".join(self.secciones()["Languages"]), r'Name: "es"; MessagesFile: "compiler:Languages\\Spanish\.isl"')

    def test_acceso_directo_del_escritorio_viene_desmarcado(self):
        tareas = "\n".join(self.secciones()["Tasks"])
        self.assertRegex(tareas, r'Name: "desktopicon".*Flags: unchecked')
        iconos = "\n".join(self.secciones()["Icons"])
        self.assertIn(r'{autoprograms}\Batea', iconos)
        self.assertRegex(iconos, r'\{autodesktop\}\\Batea.*Tasks: desktopicon')

    def test_links_batea_igual_que_el_applet_de_mac(self):
        """El comando es el mismo punto de entrada que usa «Batea Links.app»: `Batea --run-module batea.links <link>`."""
        reg = "\n".join(self.secciones()["Registry"])
        self.assertIn(r'Root: HKCU; Subkey: "Software\Classes\batea\shell\open\command"', reg)
        self.assertIn('ValueData: """{app}\\Batea.exe"" --run-module batea.links ""%1"""', reg)
        self.assertIn("uninsdeletekey", reg)
        self.assertNotIn("HKLM", reg)
        self.assertNotIn("HKCR", reg)
        self.assertIn("--run-module batea.links", MAKE_DIST.read_text(encoding="utf-8"))
        self.assertIn('sys.argv[1] == "--run-module"', (SRC / "main.py").read_text(encoding="utf-8"))

    def test_desinstalar_borra_el_programa_y_no_los_datos(self):
        self.assertRegex("\n".join(self.secciones()["UninstallDelete"]), r'Type: filesandordirs; Name: "\{app\}"')
        sin_comentarios = "\n".join(l for l in self.iss.splitlines() if not l.startswith(";"))
        for dato in ("%APPDATA%", "{userappdata}", "{localappdata}\\Batea", "{userdocs}", "{commonappdata}"):
            self.assertNotIn(dato, sin_comentarios, "el desinstalador no puede tocar los datos ni los registros")

    def test_instala_solo_batea(self):
        """Nada de WebView2, de runtimes ni de otros programas: un solo [Files] (la carpeta de PyInstaller) y un solo [Run] (abrir Batea)."""
        archivos = self.secciones()["Files"]
        self.assertEqual(len(archivos), 1)
        self.assertIn("{#SourceDir}", archivos[0])
        correr = self.secciones()["Run"]
        self.assertEqual(len(correr), 1)
        self.assertRegex(correr[0], r'Filename: "\{app\}\\Batea\.exe".*postinstall.*skipifsilent')
        codigo = "\n".join(l for l in self.iss.splitlines() if not l.startswith(";")).lower()
        self.assertNotRegex(codigo, r"webview2|upx|bootstrapper")


class WorkflowWindows(unittest.TestCase):
    """.github/workflows/build-windows.yml: solo arma y sube un artefacto. Lo que NO puede pasar está en estas pruebas."""

    @classmethod
    def setUpClass(cls):
        cls.yml = BUILD_WORKFLOW.read_text(encoding="utf-8")
        cls.codigo = "\n".join(l for l in cls.yml.splitlines() if not l.lstrip().startswith("#"))

    def test_disparadores(self):
        self.assertRegex(self.codigo, r"push:\s+branches: \[windows-ci\]")
        self.assertIn("workflow_dispatch:", self.codigo)
        self.assertIn("contains(github.event.head_commit.message, '[build-windows]')", self.codigo)
        self.assertIn('refs/heads/windows-ci', self.codigo, "falta la guarda de rama")

    def test_solo_lectura_y_sin_secretos(self):
        self.assertRegex(self.codigo, r"permissions:\s+contents: read\n")
        self.assertNotIn("contents: write", self.codigo)
        self.assertNotIn("secrets.", self.codigo)
        self.assertNotIn("GITHUB_TOKEN", self.codigo)

    def test_no_publica_nada(self):
        for prohibido in ("release", "gh ", "git push", "git tag", "update.json", "landing", "batea-web", "softprops", "action-gh-release", "create-release"):
            self.assertNotIn(prohibido, self.codigo.lower(), prohibido)
        self.assertNotIn("release.yml", self.codigo)

    def test_entorno(self):
        self.assertIn("runs-on: windows-latest", self.codigo)
        self.assertIn('python-version: "3.12"', self.codigo)
        self.assertIn("node-version: 22", self.codigo)

    def test_pasos_en_orden(self):
        orden = ["make_windows.sh", "probar_instalador.py abierta", "probar_instalador.py instalar", "check_bundle.py", "--selftest",
                 "probar_instalador.py servidor", "probar_instalador.py registro", "probar_instalador.py desinstalar", "upload-artifact"]
        posiciones, desde = [], 0
        for x in orden:                      # cada uno se busca después del anterior (el nombre de un paso puede repetir una palabra)
            desde = self.codigo.index(x, desde)
            posiciones.append(desde)
        self.assertEqual(posiciones, sorted(posiciones))

    def test_artefactos(self):
        self.assertEqual(self.codigo.count("actions/upload-artifact@v4"), 2, "solo dos artefactos y nada más sube archivos")
        self.assertIn("name: batea-windows-instalador-${{ github.run_number }}", self.codigo)
        self.assertIn("name: batea-windows-carpeta-${{ github.run_number }}", self.codigo)
        self.assertEqual(self.codigo.count("retention-days: 14"), 2)

    def test_resumen_con_sha256(self):
        self.assertIn("sha256sum", self.codigo)
        self.assertIn("GITHUB_STEP_SUMMARY", self.codigo)

    def test_inno_setup_con_version_fija(self):
        self.assertRegex(self.codigo, r'INNO_SETUP_VERSION: "\d+\.\d+\.\d+"')
        self.assertIn("choco install innosetup --version=", self.codigo)


@unittest.skipUnless(HAS_PYINSTALLER, "necesita PyInstaller")
class CollectSubmodules(unittest.TestCase):
    """Lo mismo que hace el spec de make_dist.sh, en un proceso aparte con el mismo entorno."""

    def collect(self, env: dict) -> list[str]:
        code = "import json; from PyInstaller.utils.hooks import collect_submodules; print(json.dumps(collect_submodules('batea')))"
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def base_env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        return env

    def test_con_pythonpath_encuentra_todos(self):
        found = set(self.collect({**self.base_env(), "PYTHONPATH": str(BACKEND)}))
        self.assertEqual(load_check_bundle().source_modules() - found, set())

    def test_sin_pythonpath_no_encuentra_nada(self):
        """Documenta la causa del fallo: si esto cambia, PyInstaller arregló su orden y la regla sigue sin molestar."""
        self.assertEqual(self.collect(self.base_env()), [])


class RegistryAndNowPlaying(unittest.TestCase):
    """Un lector que no carga se anota en el registro (stderr) en vez de pasar como «no encontrado»."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ.setdefault("BATEA_HOME", cls.tmp.name)
        os.environ.setdefault("BATEA_RB_DIR", str(Path(cls.tmp.name) / "rb"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_todos_los_lectores_cargan(self):
        from batea.sources import registry

        for kind in registry.ADAPTERS:
            with registry.adapter(kind) as a:
                self.assertIsNotNone(a, f"el lector de {kind} no carga desde el código")

    def test_lector_que_no_carga_queda_anotado(self):
        from batea.sources import registry

        err = io.StringIO()
        fake = {**registry.ADAPTERS, "rekordbox": ("batea.sources.no_existe", "RekordboxSource")}
        with mock.patch.object(registry, "ADAPTERS", fake), contextlib.redirect_stderr(err):
            with registry.adapter("rekordbox") as a:
                self.assertIsNone(a)
        self.assertIn("no se pudo cargar el lector de rekordbox", err.getvalue())
        self.assertIn("batea.sources.no_existe", err.getvalue())

    def test_traktor_en_vivo_carga(self):
        from batea import nowplaying

        self.assertIsNotNone(nowplaying._traktor())
        self.assertIn("traktor", nowplaying._readers())

    def test_traktor_en_vivo_que_no_carga_avisa_una_vez(self):
        from batea import nowplaying

        err = io.StringIO()
        with mock.patch.object(nowplaying.importlib, "import_module", side_effect=ImportError("falta")), \
                mock.patch.object(nowplaying, "_traktor_warned", False), contextlib.redirect_stderr(err):
            self.assertIsNone(nowplaying._traktor())
            self.assertIsNone(nowplaying._traktor())
            self.assertNotIn("traktor", nowplaying._readers())
        self.assertEqual(err.getvalue().count("no se pudo cargar batea.nowplaying_traktor"), 1)


if __name__ == "__main__":
    unittest.main()
