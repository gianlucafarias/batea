#!/usr/bin/env bash
# Arma Batea para Windows: la carpeta Batea\ (PyInstaller, onedir) y el instalador Batea-Setup-<VERSION>-beta.exe (Inno Setup).
# Corre en Git Bash de un Windows x86_64 (en GitHub Actions: .github/workflows/build-windows.yml). No es para macOS: ahí está make_dist.sh.
# Nunca firma, nunca publica nada y no toca la instalación de desarrollo: usa build/windows/ y deja todo ahí.
#
#   bash scripts/make_windows.sh
#
# Necesita: Python 3.12 (python), Node (npm), Inno Setup 6 (ISCC; se busca en el PATH, en la variable ISCC o en Archivos de programa).
# Plan y decisiones: docs/windows-etapa3.md (3.2–3.7) y docs/windows.md.
set -euo pipefail
export MSYS2_ARG_CONV_EXCL='*'     # Git Bash no tiene que "arreglar" argumentos como /DVersion=... ni origen;destino de --add-data

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"      # única fuente de la versión (no se cambia acá)
BUILD="$ROOT/build/windows"
VENV="$BUILD/venv"
DIST="$BUILD/carpeta"                                  # queda carpeta/Batea/Batea.exe
APP="$DIST/Batea"
OUT="$BUILD/instalador"
INSTALADOR="$OUT/Batea-Setup-$VERSION-beta.exe"
PYINSTALLER_VERSION="6.22.3"
PILLOW_VERSION="13.0.0"

# Rutas con barras normales y letra de unidad (C:/...): sirven para Python, PyInstaller y Node. Fuera de Windows no hay cygpath.
wp() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }
# Lo mismo con barras invertidas, que es lo que espera Inno Setup.
wpw() { if command -v cygpath >/dev/null 2>&1; then cygpath -w "$1"; else printf '%s\n' "$1"; fi; }
# Corre un programa y espera a que termine, sea de consola o de ventanas (bash no siempre espera a un .exe sin consola).
esperar() { "$PY" -c 'import subprocess, sys; sys.exit(subprocess.call(sys.argv[1:]))' "$@"; }

mkdir -p "$BUILD" "$OUT"
FPFULL="$(python - <<PY
import sys; sys.path.insert(0, "$(wp "$ROOT/scripts")")
import fingerprint as f; print(f.digest(f.file_hashes()))
PY
)"
echo "Batea $VERSION (beta) · x86_64 · huella ${FPFULL:0:12}"

echo "→ [1/8] Entorno de Python 3.12 (aparte de cualquier otro)"
python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)' || { echo "Hace falta Python 3.12, hay $(python -V 2>&1)"; exit 1; }
[[ -x "$VENV/Scripts/python.exe" ]] || python -m venv "$(wp "$VENV")"     # (Python de Windows: no entiende /d/a/... de Git Bash)
PY="$VENV/Scripts/python.exe"
"$PY" -m pip install --quiet --disable-pip-version-check --upgrade pip
"$PY" -m pip install --quiet --disable-pip-version-check -r "$(wp "$ROOT/backend/requirements-windows.in")" \
  "pyinstaller==$PYINSTALLER_VERSION" "pillow==$PILLOW_VERSION"
"$PY" -c "import platform, sys; print('   Python', sys.version.split()[0], platform.machine())"
"$PY" -m pip freeze > "$BUILD/requirements-instaladas.txt"

echo "→ [2/8] Interfaz (compilada aparte: no cambia frontend/dist)"
(cd "$ROOT/frontend" && { [[ -d node_modules ]] || npm ci --no-audit --no-fund --silent; } && npx tsc -b && npx vite build --outDir "$(wp "$BUILD/ui")" --emptyOutDir --logLevel warn)

echo "→ [3/8] Ícono y datos del ejecutable"
"$PY" - "$(wp "$ROOT/assets/icon.png")" "$(wp "$BUILD/Batea.ico")" <<'PYTHON'
import sys
from PIL import Image

Image.open(sys.argv[1]).convert("RGBA").save(sys.argv[2], sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
PYTHON
"$PY" - "$VERSION" "$(wp "$BUILD/version-info.txt")" <<'PYTHON'
import re
import sys

version, out = sys.argv[1:3]
partes = [int(x) for x in re.match(r"(\d+)\.(\d+)\.(\d+)", version).groups()] + [0]
tupla = ", ".join(map(str, partes))
punto = ".".join(map(str, partes))
open(out, "w", encoding="utf-8").write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tupla}), prodvers=({tupla}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Batea'),
      StringStruct('FileDescription', 'Batea'),
      StringStruct('FileVersion', '{punto}'),
      StringStruct('InternalName', 'Batea'),
      StringStruct('OriginalFilename', 'Batea.exe'),
      StringStruct('ProductName', 'Batea'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ])
""")
PYTHON

echo "→ [4/8] Empaquetando con PyInstaller (tarda varios minutos)"
printf '{"version": "%s", "arch": "x86_64", "fingerprint": "%s", "built_at": "%s"}\n' "$VERSION" "$FPFULL" "$(date '+%Y-%m-%d %H:%M:%S')" > "$BUILD/build_info.json"
rm -rf "$DIST" "$BUILD/work"
# PYTHONPATH: --collect-submodules corre ANTES de que se aplique --paths; sin esto no encuentra `batea` y no agrega nada
# (así se perdieron los módulos que se cargan con importlib, como el lector de rekordbox, de 0.3.0 a 0.5.0).
# --noupx: sin compresor de ejecutables (los antivirus lo marcan). --onedir: una carpeta, no un exe que se descomprime en cada arranque.
# Sin Essentia (no existe para Windows): la tonalidad usa librosa, como en el instalador de Intel.
PYTHONPATH="$(wp "$ROOT/backend")" "$PY" -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name Batea \
  --icon "$(wp "$BUILD/Batea.ico")" --version-file "$(wp "$BUILD/version-info.txt")" \
  --distpath "$(wp "$DIST")" --workpath "$(wp "$BUILD/work")" --specpath "$(wp "$BUILD")" \
  --paths "$(wp "$ROOT/backend")" --add-data "$(wp "$BUILD/ui");frontend_dist" --add-data "$(wp "$BUILD/build_info.json");." \
  --collect-submodules batea --collect-submodules uvicorn \
  --collect-all librosa --collect-all numba --collect-all sqlcipher3 \
  --collect-all pyrekordbox --collect-all webview --collect-all soundfile --collect-all mutagen \
  --collect-all pythonnet --collect-all clr_loader \
  --copy-metadata mcp --copy-metadata fastapi --copy-metadata uvicorn --copy-metadata pydantic \
  --hidden-import batea.menubar --hidden-import batea.links --hidden-import batea.mcp_server \
  --hidden-import batea.sources.rekordbox --hidden-import batea.sources.traktor --hidden-import batea.sources.serato \
  --hidden-import batea.nowplaying_traktor \
  --hidden-import psutil --hidden-import batea.arranque_win --hidden-import batea.audio_win \
  --hidden-import batea.discos --hidden-import batea.rutas \
  "$(wp "$ROOT/backend/run_batea.py")" > "$BUILD/pyinstaller.log" 2>&1 || {
    tail -60 "$BUILD/pyinstaller.log"
    echo "PyInstaller falló: no genero el instalador"; exit 1
  }
tail -25 "$BUILD/pyinstaller.log"
[[ -f "$APP/Batea.exe" ]] || { echo "PyInstaller no generó Batea.exe"; exit 1; }
du -sh "$APP" | sed 's/^/   carpeta: /'
# Todo módulo de backend/batea tiene que estar dentro del exe: si falta uno, no hay instalador.
"$PY" "$(wp "$ROOT/scripts/check_bundle.py")" "$(wp "$APP")" || { echo "✗ Faltan módulos en Batea.exe: no genero el instalador"; exit 1; }

echo "→ [5/8] Prueba sin ventanas del exe empaquetado"
T="$(mktemp -d)"; mkdir -p "$T/home" "$T/rb"
ST=0
BATEA_HOME="$(wp "$T/home")" BATEA_RB_DIR="$(wp "$T/rb")" BATEA_SELFTEST_LOG="$(wp "$BUILD/selftest.log")" \
  esperar "$(wp "$APP/Batea.exe")" --selftest || ST=$?
[[ -f "$BUILD/selftest.log" ]] && grep -vE "Deprecat|on_event|lifespan|FastAPI docs|^\s*$|Read more|return self.router" "$BUILD/selftest.log" || true
rm -rf "$T"
[[ $ST -eq 0 ]] || { echo "✗ La prueba falló (código $ST): no genero el instalador. Detalle en $BUILD/selftest.log"; exit 1; }

echo "→ [6/8] Instalador (Inno Setup)"
ISCC_EXE="${ISCC:-$(command -v ISCC.exe 2>/dev/null || true)}"
if [[ -z "$ISCC_EXE" ]]; then
  for d in "${PROGRAMFILES:-}" "${PROGRAMFILES_X86:-}" "C:/Program Files (x86)" "C:/Program Files"; do
    [[ -n "$d" && -f "$d/Inno Setup 6/ISCC.exe" ]] && { ISCC_EXE="$d/Inno Setup 6/ISCC.exe"; break; }
  done
fi
[[ -n "$ISCC_EXE" && -f "$ISCC_EXE" ]] || { echo "✗ No encuentro Inno Setup 6 (ISCC.exe). Instálalo (choco install innosetup) o define ISCC."; exit 1; }
rm -f "$OUT"/Batea-Setup-*.exe
"$ISCC_EXE" /Qp "/DVersion=$VERSION" "/DSourceDir=$(wpw "$APP")" "/DOutputDir=$(wpw "$OUT")" "/DIconFile=$(wpw "$BUILD/Batea.ico")" \
  "$(wpw "$ROOT/scripts/windows/batea.iss")"
[[ -f "$INSTALADOR" ]] || { echo "✗ Inno Setup no generó $INSTALADOR"; exit 1; }

echo "→ [7/8] Leeme de la carpeta"
cat > "$APP/LEEME.txt" <<'TXT'
BATEA (versión de prueba) — carpeta sin instalar

1. Abre Batea.exe. No hace falta instalar nada más que WebView2 (Windows 11 y casi todos los Windows 10 ya lo tienen).
2. Si Windows muestra "Windows protegió tu PC": "Más información" y después "Ejecutar de todos modos".
   Pasa porque la versión de prueba no está firmada.
3. Tus datos quedan en %APPDATA%\Batea, no en esta carpeta. Para quitar Batea, borra esta carpeta.
Registro de errores: %LOCALAPPDATA%\Batea\Logs\Batea.log
TXT

echo "→ [8/8] Resultado"
HASH="$(sha256sum "$INSTALADOR" | cut -d' ' -f1)"
echo "   instalador: $(basename "$INSTALADOR") ($(du -h "$INSTALADOR" | cut -f1))"
echo "   sha256: $HASH"
echo "✓ Listo: $INSTALADOR y $APP"
