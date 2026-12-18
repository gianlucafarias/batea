# Windows, etapa 3: audio y una versión de prueba para instalar en un PC real

Plan (sin implementar nada). Rama `windows`, worktree `batea-windows`, partiendo de 6dd4cf4. Las rutas `archivo:línea` son de ese commit.

## Resumen

1. Hoy todo el audio sale de una sola ruta del backend, `GET /api/tracks/{id}/audio` (`backend/batea/api.py:1057`), que entrega el archivo tal cual. La usan el `<audio>` del reproductor y todos los que decodifican con Web Audio (`bufferPlayer.ts`, editor de cues, set continuo, mezclas, exportación). Un solo punto de cambio.
2. Chromium (WebView2) no trae demuxer de AIFF: los `.aif/.aiff` no suenan. MP3, WAV, FLAC, OGG y AAC sí. ALAC en `.m4a` no está confirmado y se trata como «no suena».
3. Recomendación de reproducción: **solo en Windows**, los AIFF se convierten a WAV (mismas muestras, sin pérdida) con `soundfile`, que ya está empaquetado, y se guardan en una caché con límite. `FileResponse` ya soporta `Range`, así que el salto de posición y la onda siguen funcionando. En Mac no cambia ni una línea de comportamiento.
4. `.m4a`: `librosa` 1.0.1 ya no tiene el respaldo de `audioread` (solo `soundfile`), y libsndfile no lee M4A. Sin Essentia (que en Mac trae su propio ffmpeg), en Windows no se pueden analizar ni convertir. Cubrirlo cuesta agregar PyAV (unos 30 MB). Es una decisión tuya (pregunta 1); el plan lo deja fuera de la versión de prueba por defecto.
5. Grilla: los desfases de `timeline.py` están medidos contra AudioToolbox. Chromium decodifica con FFmpeg, igual que Essentia, que es el decodificador «viejo» contra el que se midió rekordbox. Hipótesis: en Windows valen los números «viejos» (versión 1 de `OFFSET_VERSION`) y el audio del backend se ajusta al revés. Se puede **medir sin PC** en GitHub Actions con Edge/WebView2 real; falta solo comparar con rekordbox de Windows en el PC.
6. Build: PyInstaller **onedir** (no onefile), en `windows-latest`, con un script propio `scripts/make_windows.sh` y un workflow nuevo que solo sube un artefacto de la corrida. Nada de releases, `update.json`, landing ni secretos. El `make_dist.sh`, `release.yml` y el dmg no se tocan.
7. Hallazgo importante: la rama `windows` está 59 commits atrás de `main` y **no tiene** `scripts/check_bundle.py`, el arreglo de 0.5.1 (`PYTHONPATH` + `--hidden-import`) ni `test_packaging.py`. Sin traerlos, un build de Windows saldría igual que 0.3.0–0.5.0 (sin el lector de rekordbox). Paso 0 del plan.
8. Formato de la prueba: carpeta `Batea\` comprimida (zip), sin instalador. El instalador (Inno Setup), la firma, el actualizador, el ícono de bandeja, los textos de Windows y el botón de la landing quedan para etapas siguientes.
9. Para que el PC real sirva de algo, antes se comprueba todo lo posible en CI: tabla de formatos en Edge real, medición de desfases, `--selftest` del exe empaquetado y arranque del exe en modo servidor.
10. Lo que solo se puede ver en el PC: rekordbox, Traktor y Serato aceptando los archivos de Batea, discos reales con cambio de letra, el oído (sincronía de la onda) y los permisos de Windows.

---

## 1. Reproducción en WebView2

### 1.1 Cómo se reproduce hoy

- `frontend/src/api.ts:366` define `audioUrl(id) = /api/tracks/${id}/audio`.
- Reproductor principal: un `new Audio()` (`frontend/src/store.ts:367`) con `audio.src = audioUrl(...)` (`store.ts:438`, `461`, `468`). Un error del `<audio>` muestra «No se pudo reproducir este archivo» (`store.ts:414`).
- MP3: `RISKY = {mp3, mpeg, mp2}` (`store.ts:380`). Al saltar de posición se decodifica el tema entero con `decodeAudioData` y se reproduce un `AudioBufferSourceNode` (`frontend/src/lib/bufferPlayer.ts:69`), con la latencia de salida descontada (`bufferPlayer.ts:30-33`).
- Otros que bajan los bytes de la misma URL y decodifican con Web Audio: editor de cues (`components/cueeditor/engine.ts:34`), set continuo (`components/set/setEngine.ts:205-210`), mezclas (`components/mixlab/useMixAudio.ts:261`) y exportación de audio (`components/set/audioExport.ts:71`, `OfflineAudioContext`).
- Backend: `api.py:1052-1065`. Resuelve la ruta real y devuelve `FileResponse(p, media_type=...)` con una tabla de MIME propia (`AUDIO_MIME`). Starlette 1.10.0 (`backend/uv.lock:1918`) ya contesta pedidos `Range` en `FileResponse`.
- Formatos que Batea acepta: `config.AUDIO_EXTS = {.mp3 .wav .aif .aiff .flac .m4a .mp4 .ogg}` (`config.py:25`).

### 1.2 Qué reproduce Chromium / WebView2

Fuentes:
- El script de FFmpeg de Chromium habilita estos demuxers en todas las builds: `ogg, matroska, wav, flac, mp3, mov`; y en Chrome (con códecs propietarios) el decodificador y demuxer `aac`. **No hay demuxer `aiff`** ni decodificador `alac`: [build_ffmpeg.py](https://raw.githubusercontent.com/chromium/chromium/main/media/ffmpeg/scripts/build_ffmpeg.py). (La lectura fue de una página resumida; los decodificadores PCM, FLAC, MP3 y Vorbis van por otra lista del mismo script que no se pudo leer entera. Por eso la tabla de abajo se confirma en CI, paso 1.)
- La página de Chromium sobre audio y video lista WAV con varios PCM, FLAC, MP3, Opus, Vorbis, y AAC solo en Chrome: [chromium.org/audio-video](https://www.chromium.org/audio-video/).
- WebView2 corre sobre el mismo motor que Edge. Las builds de Edge/WebView2 incluyen AAC; ALAC no aparece en ninguna lista pública.

| Formato | Esperado en WebView2 | Cómo se confirma |
|---|---|---|
| MP3 | Sí | CI (Edge) |
| WAV 16/24 bit entero, float32 | Sí (demuxer `wav` de FFmpeg; incluye `WAVE_FORMAT_EXTENSIBLE`) | CI |
| FLAC | Sí | CI |
| OGG (Vorbis) | Sí | CI |
| AAC en `.m4a` / `.mp4` | Sí (códec propietario incluido en Edge) | CI |
| **AIFF / AIFF-C** | **No** (sin demuxer) | CI |
| **ALAC en `.m4a`** | **No** (sin decodificador listado) | CI |

El `<audio>` no trae «la lista de lo que soporto» por archivo: `canPlayType('audio/aiff')` no es confiable, por eso se prueba reproduciendo.

### 1.3 Opciones para lo que no suena

| Opción | Qué hace | Costo |
|---|---|---|
| **A. Convertir a WAV con `soundfile` y cachear (recomendada para AIFF)** | `soundfile` (libsndfile 1.2.2 en la rueda de Windows, ya empaquetado y con prueba en CI) lee AIFF/AIFF-C de 16, 24, 32 bit y float, y escribe WAV con el mismo subtipo. Se guarda `cache/audio-win/<id>-<mtime>-<tamaño>.wav` y se responde con `FileResponse` (con `Range`). | CPU casi nula (copiar muestras y cambiar el orden de bytes). Disco: igual al AIFF original (≈ 74 MB por tema de 7 min a 16 bit, 111 MB a 24 bit), con límite. Latencia a empezar: ≈ 0,3 a 1 s en SSD, más en un disco externo lento (manda la lectura). |
| B. Streaming sin caché (cabecera WAV a mano + muestras al vuelo con soporte `Range`) | Arranca al instante, sin disco. | Más código: hay que calcular desplazamientos para `Range` y empaquetar 24 bit a mano. Se descarta para la prueba; se puede hacer después si la caché molesta. |
| C. Bundlear FFmpeg (PyAV `av`, wheel `cp312-win_amd64` de unos 26-27 MB en las versiones 12.x; [PyPI](https://pypi.org/project/av/)) y convertir M4A/ALAC/AAC | Resuelve `.m4a` para reproducir **y** para analizar (hoy fallaría). | +30 MB aprox. y una dependencia nueva. Decodificar a WAV 16/24 bit tarda ≈ 1-3 s por tema (CPU). |
| D. Pedirle a WebView2 que use Media Foundation | No hay forma documentada. | Descartada. |

Recomendación: **A para `.aif/.aiff`** en la versión de prueba. **C solo si en tu librería hay `.m4a` ALAC** (pregunta 1). Mientras no esté C, un `.m4a` ALAC en Windows dará el error de siempre en el reproductor («No se pudo reproducir este archivo»), y AAC sí suena.

Detalles de A:
- Se activa solo con `plataforma.ES_WINDOWS` y extensión `.aif/.aiff` (los `.m4a` entran cuando se decida C). Todo lo demás, y todo en Mac, pasa por el mismo `FileResponse` de hoy. Una prueba compara la respuesta de Mac con la de hoy.
- La conversión corre en un hilo (la ruta es `def`, no `async`, así que FastAPI ya la ejecuta en el pool) con un candado por archivo, para que dos pedidos del mismo tema no conviertan dos veces. Se escribe a `.part` y se renombra con `plataforma.reemplazar`.
- Caché: carpeta dentro de `config.CACHE_DIR`, límite de 2 GB por fecha de uso (se limpia al abrir y al agregar). Se avisa en `docs/windows.md`.
- Seguir sincronizados: un AIFF convertido tiene exactamente las mismas muestras que lee `soundfile` en el análisis (`analysis._load` en Windows, sin Essentia), así que el desfase de AIFF queda en 0 y la onda coincide.
- `decodeAudioData` de Chromium recibe un WAV normal: el editor de cues, el set y las mezclas siguen igual. `Content-Length` correcto y `Accept-Ranges` los pone Starlette.
- Seek en el `<audio>`: con un WAV el salto es exacto (PCM tiene posición por byte). No hace falta pasar el AIFF por el buffer (`RISKY` queda solo con MP3).
- Plan B si algún WAV o FLAC raro no suena en el PC: ruta con `?wav=1` y reintento del frontend ante el evento `error`. No se hace antes de saber que hace falta (regla de «nada especulativo»).

---

## 2. Grilla y línea de tiempo en MP3

### 2.1 Qué compensan los desfases de `timeline.py`

Un MP3 no empieza en el primer sonido del tema:
- El **retardo del codificador** (LAME agrega ≈ 576 muestras de relleno; el valor exacto queda en el cuadro `Xing/Info`, tag `LAME`, 12 bits altos del campo de retardo; `timeline.py:70-72`).
- El **retardo del decodificador** (529 muestras en MP3 con filtro polifásico; `_AT = 529`, `timeline.py:42`).
- El **cuadro Xing/Info** (1152 muestras de silencio al principio: rekordbox no lo descarta, el backend sí; `timeline.py:112-131`).

Cada decodificador descarta distinto. Los números medidos están en la cabecera de `timeline.py` (líneas 1-37):
- rekordbox no descarta nada: sus grillas, cues y PWV5 caen más tarde (`rb_offset_ms`: 0 en FLAC/WAV, +12 ms en MP3 sin tag, +51,2 ms en LAME).
- AudioToolbox (WebKit, hoy la «línea de Batea») descarta el retardo del codificador **y** 529 muestras del decodificador.
- Essentia (FFmpeg) descarta el retardo del codificador si hay tag LAME/Lavc/Lavf, pero **no** los 529; por eso llega «más tarde» que AudioToolbox según la tabla de `_decoder_lag` (`timeline.py:75-92`): +529 en MP3 sin tag o con Info sin encoder, +retardo+529 en tags `Lame` en minúscula, 0 en el resto.
- `analysis._load` (`analysis.py:353-379`) recorta del audio del backend lo necesario para llevarlo a la línea de AudioToolbox (`decode_trim_samples`, `timeline.py:95-109`).

### 2.2 Qué hace Chromium

- El demuxer MP3 de Chromium es el de FFmpeg (`demuxer=mp3`, ver 1.2). FFmpeg lee el tag LAME, deja el retardo en `start_skip_samples` y Chromium lo descarta con su `AudioDiscardHelper`. Es el mismo comportamiento que Essentia (que también usa FFmpeg). Esto está inferido del código de FFmpeg y Chromium, no confirmado para `decodeAudioData`: no se asume, se mide (2.3).
- Hipótesis de trabajo: **la línea de Chromium es la de Essentia**, es decir, `X(h) = _decoder_lag(h)` en la notación de `timeline.py`. De ser cierto:
  - `rb_offset_ms` de Windows = el valor «viejo» (versión 1), sin el término `_decoder_lag(h)`.
  - `decode_trim_samples` para `libsndfile` (el decodificador del backend en Windows, `decoder="librosa"`) pasa a ser `(529 si no hay cuadro, 0 si hay) − _decoder_lag(h)`: da 0 en casi todos los casos, y **negativo** (hay que agregar ceros al principio, no recortar) en MP3 con tag `Lame` en minúscula, donde da −(retardo+529).
- Las otras líneas (`mpg123` de libsndfile contra AudioToolbox) están en la cabecera de `timeline.py` («`librosa`: coincide con AudioToolbox salvo en los MP3 sin ningún cuadro Xing/Info»).

### 2.3 Qué se mide sin PC y qué no

**En CI (windows-latest, sin PC real):**
1. Generar MP3 con una señal conocida (silencio, ráfaga de ruido de 5 ms a t = 1,000 s) para cada clase de `_decoder_lag`: sin cuadro, Info sin encoder, `LAME`, `Lame`, `Lavc`, `Lavf`, VBRI, 44,1 y 48 kHz. Con PyAV (libmp3lame) y con el codificador de libsndfile, instalados solo en el job de CI.
2. Decodificar cada archivo de tres maneras: FFmpeg (PyAV), libsndfile, y **Edge real** (`decodeAudioData` sobre `OfflineAudioContext`, que no necesita placa de sonido; Playwright con `channel="msedge"` o pywebview/WebView2 en el runner. Cuál de los dos anda en `windows-latest` se descubre en la primera corrida; ambos usan el mismo Chromium que WebView2).
3. Medir el primer instante de la ráfaga (cruce de 50 % del pico) en cada decodificación. Salida: tabla `clase × decodificador → muestras`, publicada en el resumen del job.
4. Con eso se decide `X(h)` de Chromium por clase. Si coincide con `_decoder_lag`, la hipótesis queda confirmada.
5. También: tabla de formatos de 1.2 (reproduce / decodifica / duración correcta), con `<audio>` y `decodeAudioData`.

**Solo en el PC real:**
- Que **rekordbox de Windows** descarte lo mismo que el de Mac (los `rb_offset_ms` salen de Mac). Prueba: exportar un XML de Batea con cues en 3 MP3 (con tag `LAME`, sin tag, `Lavf`), importarlo en rekordbox y mirar si el cue cae sobre el bombo.
- La **latencia de salida** de WASAPI/dispositivo contra lo que reporta `AudioContext.outputLatency` (el cabezal descuenta ese número, `bufferPlayer.ts:30-33`, y hoy está ajustado a CoreAudio). Prueba de oído: arrancar un tema con bombo claro y mirar si el cabezal coincide.
- Cualquier diferencia entre la versión de WebView2 del PC y la del runner.

### 2.4 Cómo se toca el código sin tocar Mac

- `timeline.py` queda con las constantes de Mac **como están** y se agrega, junto a ellas, una función `_linea()` que devuelve la tabla de Windows cuando `plataforma.ES_WINDOWS`. Las funciones públicas (`mp3_offset_ms`, `decode_trim_samples`, `compute_offset_ms`, `to_batea_s`, …) mantienen su firma y su resultado en Mac (las pruebas de `tests/test_timeline.py` no cambian de expectativa).
- `decode_trim_samples` hoy devuelve `int >= 0`. En Windows puede ser negativo; `analysis._load` completa con ceros al principio cuando es negativo (tres líneas, solo se ejecuta en Windows).
- `OFFSET_VERSION`: Windows usa `100 + 2` (o una constante aparte) para que una base copiada de Mac a Windows (o al revés) recalcule los desfases en vez de creerse un valor de la otra plataforma. En Mac el valor sigue siendo 2.
- `ANALYSIS_VERSION` no se toca (la base de Windows es nueva).
- Si la medición contradice la hipótesis, solo cambian los números de la tabla de Windows.

---

## 3. Versión de prueba para Windows

### 3.1 Estado de partida (hallazgos)

- No hay ningún empaquetado de Windows. El de Mac es `scripts/make_dist.sh` (zsh, PyInstaller `--windowed`, `iconutil`, `PlistBuddy`, `codesign`, `hdiutil`), con `release.yml` (macOS, firma y notarización) y `tests.yml` (macOS, `test_packaging`).
- **Falta en la rama `windows`** (viene de `main`, commit 0fe5358): `scripts/check_bundle.py`, `PYTHONPATH="$ROOT/backend"` y los cuatro `--hidden-import batea.sources.*` / `batea.nowplaying_traktor` en `make_dist.sh`, `backend/tests/test_packaging.py` y `.github/workflows/tests.yml`. El `git diff HEAD...origin/main` del worktree da 61 archivos, 59 commits. `origin/windows-ci` tampoco tiene `check_bundle.py` ni `test_packaging.py` (su árbol sale de `windows`).
- **Paso 0**: traer `origin/main` a `windows` (merge, sin la landing, como ya se hace para `windows-ci`) y que las pruebas de Mac y de Windows sigan verdes. Sin esto, el build de Windows repetiría el bug de 0.3.0–0.5.0.

### 3.2 Por qué onedir

- **onedir** (carpeta `Batea\` con `Batea.exe` y `_internal\`). Elegido.
  - onefile se descomprime en `%TEMP%` en cada arranque: con numba, llvmlite, scipy y scikit-learn son cientos de MB, y el arranque tardaría decenas de segundos.
  - La app relanza su propio exe: los procesos de análisis (`ProcessPoolExecutor`, que en Windows usa `spawn`), el servidor MCP (`runtime.self_command`, `runtime.py:35-40`) y `--run-module`. En onefile cada uno volvería a descomprimir.
  - Los antivirus marcan mucho más los onefile de PyInstaller.
  - `check_bundle.py` lee el PYZ del `Batea.exe` igual que lo lee del binario de la `.app` (también en onedir, el PYZ va dentro del exe).
- `--windowed` (sin consola) para que el DJ no vea una ventana negra. Con eso `sys.stdout` y `sys.stderr` son `None` (ver 3.5).

### 3.3 Piezas nativas y cuidados

| Pieza | Cuidado |
|---|---|
| pywebview + pythonnet 3.2.1 + clr_loader | `--collect-all webview` trae `WebView2Loader.dll` y los `.dll` de .NET de pywebview. Agregar `--collect-all pythonnet --collect-all clr_loader` (se confirma con el selftest, ver 3.6). Requiere .NET Framework 4.x (viene con Windows 10/11) y el runtime de WebView2. |
| WebView2 Runtime | Viene con Windows 11 y con la gran mayoría de Windows 10; faltar es raro pero posible ([Microsoft](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)). Si falta, pywebview puede caer en el motor viejo de Internet Explorer y la interfaz se ve rota. Qué hacer en la prueba: al arrancar (solo Windows) leer `HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}` o `HKCU\Software\...` (valor `pv`) y, si no hay o es `0.0.0.0`, mostrar un `MessageBoxW` (ctypes) con el link a descargarlo y salir. El instalador de WebView2 no se incluye en la prueba (≈ 2 MB el bootstrapper, 150 MB el offline); lo resuelve el instalador de etapas siguientes. |
| `sqlcipher3-wheels` 0.5.7 | Rueda `cp312-win_amd64` confirmada en `docs/windows.md`. `--collect-all sqlcipher3` como en Mac. El selftest ya lo importa; sumar abrir una base cifrada de ejemplo (clave pública del propio pyrekordbox) para probar el DLL de cifrado, no solo el import. |
| `psutil` | Rueda normal. Solo se importa en Windows (`plataforma.py`); PyInstaller lo ve por el import dentro de `if`, pero se agrega `--hidden-import psutil` por si el análisis estático no lo sigue. |
| `ctypes` (discos, `GetVolumeInformationW`, copia compartida de `master.db`) | Es de la biblioteca estándar y está en el bundle. Sin DLL extra. |
| `pyrekordbox` | `--collect-all pyrekordbox` (ya está en Mac). Usa `psutil` y `sqlcipher3`. |
| `soundfile` | `--collect-all soundfile` trae `_soundfile_data\libsndfile_x86_64.dll` (en Mac trae `libsndfile_arm64.dylib`). Esa DLL trae MP3 y el selftest ya lo prueba (`check_mp3`). |
| `librosa`, `numba`, `llvmlite`, `scipy`, `sklearn`, `soxr` | `--collect-all librosa --collect-all numba` como en Mac; los hooks de `pyinstaller-hooks-contrib` traen `llvmlite.dll`. numba escribe su caché al lado de los `.py`: si la carpeta es de solo lectura, cae a la carpeta del usuario. Aceptable. |
| Essentia | No existe para Windows (`backend/requirements-windows.in`). Se arma sin ella, como el Intel de Mac: tonalidad con `librosa` (`make_dist.sh` ya tiene ese caso). |
| FFmpeg | **No hay ninguno empaquetado** (`grep ffmpeg` en el backend: solo comentarios). Solo entra si se decide C (PyAV). |

Diferencias de comando de PyInstaller respecto de Mac:
- `--add-data "origen;destino"` usa **`;`** en Windows (en Mac `:`). El script debe usar `;`.
- `--osx-bundle-identifier`, `--codesign-identity` y `--osx-entitlements-file` no se pasan.
- `--icon` recibe un `.ico` (3.4).
- `PYTHONPATH="$ROOT/backend"` igual que en el 0.5.1 (en Git Bash de Windows: `PYTHONPATH="$(cygpath -w "$ROOT/backend")"`).

### 3.4 Script, ícono y chequeo de módulos

- **`scripts/make_windows.sh`** (bash, que viene con Git for Windows en `windows-latest`). Hace: entorno (`pip install -r backend/requirements-windows.in pyinstaller pillow`), interfaz (`npx tsc -b && npx vite build --outDir build/windows/ui`), ícono, `build_info.json` con `arch: x86_64` y la huella (`fingerprint.digest(file_hashes())` funciona, solo usa la biblioteca estándar), PyInstaller onedir, `check_bundle.py`, `Batea.exe --selftest`, carpeta final con `LEEME.txt`. No llama a `fingerprint.py parity` (compara con `requirements-intel.in`) ni a `record` (es de dmg). Fingerprint: `scripts/make_dist.sh` está en `INCLUDE`, así que **no se edita**; el script nuevo no está en la lista y no cambia la huella de Mac.
- **Ícono**: `assets/icon.png` → `.ico` con Pillow (16, 32, 48, 64, 128, 256) en un paso del script. PyInstaller lo incrusta en el exe.
- **Chequeo de módulos (regla del usuario)**: `scripts/check_bundle.py` hoy busca `Contents/MacOS/Batea`. Se le agrega una rama que, si el argumento es una carpeta con `Batea.exe` o un `.exe`, lee ese archivo con el mismo `CArchiveReader`. Nada cambia para la `.app`. El build de Windows **falla** si falta un módulo de `backend/batea` (hay 16 pruebas en `test_packaging.py` que se amplían con el caso `.exe`). Además, el selftest tiene que correr la prueba `dynamic_modules` (módulos por `importlib`) también en Windows: hoy las comprobaciones de módulos de `selftest.imports` son las que existen; se revisa que `dynamic_modules` (de 0.5.1) llegue con el merge del paso 0.
- **`--hidden-import`** de `psutil` y de los lectores que se cargan por nombre (como ya hace 0.5.1).

### 3.5 Datos, logs, instancia única y links

- **Datos**: `%APPDATA%\Batea` (`batea.db`, `cache\`, `rekordbox-snapshot\`, `sources\`) (`plataforma.carpeta_datos_defecto`, `plataforma.py:48`). **Logs**: `%LOCALAPPDATA%\Batea\Logs\Batea.log` (`plataforma.py:80`). El exe no escribe nada junto a sí mismo: borrar la carpeta del exe desinstala y los datos quedan (como en Mac).
- **Log desde el exe sin consola**: `main._log_to_file` (`main.py:134-155`) ya redirige fds 1 y 2 al archivo cuando está empaquetada; en `--windowed` `sys.stderr is None` y la condición `sys.stderr is not None and isatty()` lo permite. No se necesita cambio. **Sí** hay que revisar el modo `--selftest`: se ejecuta antes de `_log_to_file` (`main.py:101-104`) y en un exe sin consola `print` no sale a ningún lado. Cambio mínimo: si `sys.stdout is None`, `selftest.run` escribe a `%LOCALAPPDATA%\Batea\Logs\selftest.log` (o al archivo de la variable `BATEA_SELFTEST_LOG`). El workflow lo lee y falla según el código de salida (`Start-Process -Wait -PassThru`).
- **Carpeta de exportaciones**: `config.EXPORT_DIR = HOME/Music/Batea` (`config.py:19`) ignora la carpeta Música movida a OneDrive que sí resuelve `plataforma.carpeta_musica()`. Cambio mínimo y solo Windows para que los XML, NML y M3U no queden en una carpeta que el usuario no ve.
- **Instancia única**: hoy no hay; en Mac la garantiza LaunchServices. En Windows un doble clic abre dos Bateas, con dos servidores y la misma base SQLite, y `app.json` (`links.publish`) queda apuntando a la última. Mínimo para la prueba: un mutex con nombre (`CreateMutexW`, ctypes); si ya existe, mensaje «Batea ya está abierta» y salir. Traer la ventana existente al frente queda para después.
- **Links `batea://`**: fuera de la prueba. Hace falta, más adelante, una clave `HKCU\Software\Classes\batea` que apunte a `"…\Batea.exe" --run-module batea.links "%1"` (se hace al instalar o la primera vez que abre, sin permisos de administrador). Lo que sí se corrige ahora, por ser un error evidente: `links.APP_BUNDLE` usa `runtime.bundle_root()` (busca un `.app`, `runtime.py:23-29`) y en Windows cae en `~/Applications/Batea.app` (`plataforma.bundle_defecto`, `plataforma.py:161`), así que «abrir un link con Batea cerrada» fallaría. En Windows empaquetado debe devolver `sys.executable`. Es un cambio de 3 líneas con prueba.

### 3.6 Selftest y prueba del exe en CI

El selftest actual corre sin ventanas (`selftest.py`). Para Windows se agrega, solo cuando `sys.platform == "win32"`:
- `from webview.platforms import edgechromium` (carga pythonnet y los DLL de .NET sin abrir ventana) y la lectura de la clave de WebView2 (se informa, no falla: el runner puede no tenerlo).
- Abrir una base SQLCipher de prueba.
- Convertir un AIFF generado a WAV por la función nueva y comprobar cabecera y duración.
- `disks()` de `plataforma` no explota.
- Las comprobaciones de Mac (`objc`, `AppKit`, `menubar`) ya están saltadas fuera de macOS (`selftest.py:61-65`).

Además, en el workflow, tras el build:
1. `Batea.exe --selftest` (con `BATEA_HOME` y `BATEA_RB_DIR` temporales: el selftest aborta si no están, `selftest.py:46-49`).
2. `Batea.exe --server` con `BATEA_PORT` fijo y `BATEA_HOME` temporal; esperar a que `GET /api/status` y `GET /` contesten (la interfaz está dentro del exe) y cerrarlo con `taskkill`. No abre ventana. Prueba que el exe congelado sirve la interfaz y la API. Se comprueba además que no quedan procesos hijos de Python.
3. Opcional, si el runner lo permite: abrir de verdad la ventana de WebView2 unos segundos y evaluar JS (`window.__batea`) para ver que carga. Se decide después de las corridas 1 y 2; no es condición para la prueba en el PC.

### 3.7 Workflow y qué NO puede pasar

Archivo nuevo `.github/workflows/build-windows.yml`:
- `on: push: branches: [windows-ci]` solo si el mensaje del commit contiene `[build-windows]` (para no gastar 15 minutos en cada push) y `workflow_dispatch`. Se pone `push` porque un `workflow_dispatch` solo aparece si el archivo está en la rama por defecto; es el mismo motivo por el que `tests-windows.yml` se dispara con push.
- `permissions: contents: read`. Sin acceso de escritura no puede crear releases ni subir archivos al repositorio aunque un paso lo intente.
- No usa secretos (ni `MACOS_*` ni `NOTARY_*`), no depende de `release.yml` y no lo llama.
- Un paso de guarda al principio: falla si `github.ref != refs/heads/windows-ci`.
- El único destino de subida es `actions/upload-artifact@v4`, nombre `batea-windows-prueba-<run_number>`, `retention-days: 14`. Descargarlo exige estar conectado a GitHub con acceso al repositorio. Ningún paso toca `update.json`, releases, tags, la landing ni `batea-web`.
- `runs-on: windows-latest`, Python 3.12 (`setup-python`), Node 22 (`setup-node`), mismas versiones que `release.yml`.
- Los pasos de prueba del paso 1 (tabla de formatos) y los de desfases se meten en `tests-windows.yml` como job aparte `audio-windows`, no en el build.

El build de Mac y el dmg no cambian: no se edita `make_dist.sh`, `release.yml` ni `tests.yml`; el único archivo de Mac que se toca es `check_bundle.py`, y solo para agregar una rama. Los cambios en `backend/batea` van detrás de `plataforma.ES_WINDOWS`.

### 3.8 Formato: zip, no instalador

Recomendado: **carpeta `Batea\` en el artefacto** (GitHub la entrega como un zip). Es lo más simple y deja el PC limpio (sin claves de registro ni desinstalador). Un instalador de Inno Setup (accesos directos, desinstalar, `batea://`, instalar WebView2) es trabajo de la etapa siguiente y se arma con el mismo `Batea\` de esta etapa, así que no se pierde nada.

Lo que verá el usuario:
- El zip bajado del navegador lleva la marca «descargado de Internet». Al abrir `Batea.exe` aparece **«Windows protegió su PC» (SmartScreen, «editor desconocido»)**: «Más información» → «Ejecutar de todas formas». Para evitar la advertencia en cada archivo: clic derecho en el zip → Propiedades → «Desbloquear» antes de extraer.
- Windows Defender puede dar un falso positivo con un exe de PyInstaller. Si lo hace: «Permitir en el dispositivo». Es una de las razones para firmar más adelante.
- Textos todavía con «Finder», «Mac», «Aplicaciones» (`TrackMenu.tsx:112`, `TrackPanel.tsx:218`, `AudioExportDialog.tsx:144`, `audio_export.py:286`): no se cambian en esta etapa (textos de Windows quedan para después).

---

## 4. Arranque y cierre en Windows (lo que hace falta para una prueba usable)

Lo que hace `main.py` hoy en Windows (etapa 1 saltó lo de Mac):
- `_log_to_file` redirige a `Batea.log` si está empaquetada (`main.py:134`).
- Servidor uvicorn en un hilo daemon, ventana pywebview con `webview.start(private_mode=False)` (`main.py:236`), `try/finally` que despublica `app.json` y pide `server.should_exit = True` (`main.py:237-241`).
- Sin AppKit al traer al frente (`_bring_to_front`), sin caché de WebKit (`_fresh_webview_cache`), sin barra de menús (`start_menubar` devuelve `None`), actualizador apagado. Cubierto por `tests/test_windows_startup.py`.
- Arrastrar archivos usa `pywebviewFullPath` (`on_drop`): pywebview lo da en Windows.

Cerrar la ventana: `webview.start` vuelve, se baja el servidor y `main()` termina; el hilo del servidor es daemon, así que el proceso principal sale. Riesgo real a comprobar: **procesos de análisis huérfanos**. `analysis.py:516` y `keyfill.py:158` usan `ProcessPoolExecutor` (en Windows `spawn`) y, si se cierra la ventana en medio de un análisis, los hijos no mueren con el padre por sí solos. Plan: la prueba de CI del punto 3.6 lanza el exe en modo servidor, dispara un análisis, mata al padre y comprueba que no queda ningún `Batea.exe` hijo; si queda, se les pone un trabajo de Windows (Job Object `KILL_ON_JOB_CLOSE` con ctypes) al arrancar. Si no se puede automatizar, se mira en el PC (Administrador de tareas).

Imprescindible para la prueba (y nada más):
1. Aviso si falta WebView2 (3.3).
2. Instancia única mínima (3.5).
3. `selftest` con log a archivo (3.5).
4. `links.APP_BUNDLE` en Windows (3.5).
5. Exportar a la carpeta Música real (3.5).

Fuera de esta etapa: ícono en la bandeja (equivale a la barra de menús), «Salir» desde bandeja, actualizador, textos.

---

## 5. Lista para la prueba en el PC (en español, para quien la hace)

> **Qué necesitás**: el PC con Windows, tu música (o un disco USB con música), y si querés probar esos programas: rekordbox, Traktor, Serato. Anotá la versión de Windows (Inicio → Configuración → Sistema → Acerca de).
>
> **1. Instalar**
> 1. Entrá a GitHub → el repositorio de Batea → Actions → la corrida «Armar Batea para Windows (prueba)» → bajá el archivo `batea-windows-prueba-…` (es un zip). Necesitás haber iniciado sesión en GitHub.
> 2. Clic derecho en el zip → Propiedades → tildá «Desbloquear» → Aceptar. Después «Extraer todo…» en una carpeta tuya (por ejemplo `Documentos\Batea`). No la pongas en `Archivos de programa`.
> 3. Abrí `Batea.exe`. Si Windows muestra «Windows protegió su PC»: «Más información» → «Ejecutar de todas formas». Si falta WebView2, Batea te lo va a decir con un link: instalalo y volvé a abrir.
>
> **2. Primeros pasos**
> 4. La ventana abre. Anotá si algo se ve cortado o con letras raras.
> 5. Agregá una carpeta de música (arrastrándola a la ventana o con el selector de carpetas). Esperá a que termine de buscar.
> 6. Poné play a un **MP3**. Saltá a la mitad de la barra y volvé a mirar: ¿suena donde marca el cabezal? ¿La onda coincide con lo que oís (el bombo cae en la línea)?
> 7. Poné play a un **AIFF**. Tiene que tardar uno o dos segundos y sonar. Probá también uno **WAV** y un **FLAC** si tenés.
> 8. Si tenés archivos `.m4a`, probá uno e anotá si suena o muestra el aviso «No se pudo reproducir este archivo».
>
> **3. Discos**
> 9. Si usás un disco USB con música: conectalo, que Batea lo vea, y poné play a un tema de ahí.
> 10. Sacalo, y en «Administración de discos» de Windows cambiale la letra (por ejemplo de D: a F:). Volvé a conectarlo y abrí Batea: tiene que aparecer un aviso «Tu disco … ahora está en F:» y los temas tienen que seguir sonando.
>
> **4. rekordbox**
> 11. Con rekordbox cerrado, importá tu librería desde Batea. Anotá si pide cerrar rekordbox o si falla.
> 12. Exportá una caja a rekordbox (XML), abrí rekordbox, cargá el XML (Preferencias → Avanzado → rekordbox xml) y comprobá que los temas se cargan, que los cues quedan en su lugar (sobre el bombo) y que las rutas no están en rojo.
>
> **5. Traktor y Serato**
> 13. Exportá la misma caja a Traktor, importá el archivo en Traktor y comprobá que aparece la playlist y que los temas cargan.
> 14. Exportá a M3U y arrastrá/abrí ese archivo en Serato: ¿carga los temas? Si tenés Serato, abrí también «Batea → Fuentes → Serato» y comprobá que ve tu librería.
>
> **6. Ahora suena**
> 15. Prendé «Saber qué suena», poné un tema en rekordbox, Traktor o Serato y mirá si Batea lo marca.
>
> **7. Cerrar**
> 16. Cerrá la ventana de Batea. Abrí el Administrador de tareas (Ctrl + Mayús + Esc) y fijate que no quede ningún «Batea» en segundo plano.
>
> **Qué mandar**: el archivo `Batea.log` (se abre pegando `%LOCALAPPDATA%\Batea\Logs` en la barra de dirección del Explorador), la versión de Windows, la versión de cada programa (rekordbox, Traktor, Serato) y una lista de lo que anduvo y lo que no. Capturas de pantalla ayudan.

---

## 6. Pasos

Cada paso es uno o pocos commits en la rama `windows` (se sube a `windows-ci` para correr CI, como hasta ahora). Antes de cada paso se escribe la prueba y se ve fallar, después se arregla.

| # | Paso | Verificación (Mac / Windows CI / PC real) |
|---|---|---|
| 0 | Traer `origin/main` a `windows` (merge). Resolver conflictos; subir a `windows-ci` sin la landing. | Mac: `unittest discover` y `test_packaging` verdes. CI: `tests-windows.yml` verde; `tests.yml` corre en la rama. |
| 1 | Job `audio-windows` en `tests-windows.yml`: script de prueba que arma archivos de ejemplo (WAV 16/24/float, AIFF 16/24, FLAC, OGG, MP3 de cada clase, AAC y ALAC con PyAV) y los carga en Edge real; imprime la tabla. Sin cambios en la app. | CI: la tabla confirma 1.2 y entrega las medidas de 2.3. PC: nada. |
| 2 | `/api/tracks/{id}/audio`: conversión de AIFF a WAV con caché en Windows. Pruebas: respuesta idéntica en Mac; conversión exacta (mismas muestras, mismo `frames`); `Range` correcto; dos pedidos a la vez convierten una sola vez; límite de caché. El job del paso 1 vuelve a cargar el AIFF desde la ruta real en Edge y comprueba que suena. | Mac: pruebas con `ES_WINDOWS` parchado. CI: Edge reproduce el AIFF. PC: puntos 6 y 7 de la lista. |
| 3 | `timeline.py`: tabla de Windows (según las medidas del paso 1), recorte negativo en `_load`, versión propia de desfase. Pruebas de Mac sin cambios y pruebas nuevas de Windows con cabeceras sintéticas. | Mac: `test_timeline` igual que antes. CI: el job mide Chromium contra la tabla. PC: rekordbox de Windows (2.3). |
| 4 | Arranque en Windows: aviso de WebView2, instancia única, `selftest` a archivo, `links.APP_BUNDLE` en Windows, `EXPORT_DIR` con la carpeta Música. | Mac: pruebas parchadas (`test_windows_startup.py`). CI: pruebas del paso. PC: puntos 3 y 16. |
| 5 | `scripts/make_windows.sh`, `check_bundle.py` con `.exe`, workflow `build-windows.yml`, selftest de Windows, arranque en modo servidor del exe. | Mac: `test_packaging` ampliado (rama `.exe`, simulada con un archivo falso) y Mac `check_bundle` sin cambios. CI: el build pasa, `check_bundle` y `--selftest` salen en 0, el exe sirve `/` y `/api/status`. PC: instalar y abrir. |
| 6 | Documentar en `docs/windows.md` (qué se confirmó, qué sigue como `A VERIFICAR`) y entregar la lista del punto 5. | Revisión. |
| 7 | (Solo si se decide) PyAV para `.m4a`: convertir a WAV y que `analysis._load` pueda leer M4A en Windows. | CI: tabla de formatos con M4A/ALAC. PC: punto 8. |

**Paso 2, hecho** (rama `windows`). `backend/batea/audio_win.py` y la rama de `audio()` en `api.py`, tal como en 1.3 (opción A): solo `ES_WINDOWS` y `.aif/.aiff`, WAV con `soundfile` del mismo subtipo, caché `cache/audio-win/<id>-<mtime_ns>-<tamaño>.wav`, candado por archivo, `.part` + `plataforma.reemplazar`, límite de 2 GB por uso reciente (al agregar y al arrancar). Errores: 500 con el motivo. Subtipos sin igual en WAV (8 bit, u-law) pasan a 16 bit.
`.m4a`/ALAC siguen sin soporte en Windows (decisión del usuario). Pruebas en `tests/test_audio_aiff_windows.py`; el job `audio-windows` suma `scripts/windows/aiff_backend_windows.py` (backend real + Edge). Detalle y resultado de CI en `docs/windows.md`, «Etapa 3, paso 2».

**Paso 3, hecho** (rama `windows`). `timeline.py` tiene la tabla de Windows (`_trim_windows`, `mp3_offset_ms`, `offset_version`, `OFFSET_VERSION_WINDOWS` = 102) elegida por llamada con `plataforma.ES_WINDOWS`; Mac conserva sus constantes y resultados. `analysis._load` agrega ceros al principio cuando el recorte es negativo (`timeline.recortar`).
Valores: recorte de libsndfile contra Edge = `(529 si no hay cuadro) − _decoder_lag(h)`, más 1152 en VBRI (**A VERIFICAR**: el archivo medido era sintético); `rb_offset_ms` = definición 1 (sin `_decoder_lag`). Tabla completa y qué falta en el PC (rekordbox de Windows, latencia de salida) en `docs/windows.md`, «Etapa 3, paso 3».
Pruebas: `tests/test_timeline.py` sin cambios de expectativa y `tests/test_timeline_windows.py`. El job `audio-windows` suma `scripts/windows/grilla_windows.py`: el recorte de Batea deja el MP3 decodificado con soundfile en la misma muestra que Edge (corrida 50084356833: diferencia 0 en las 18 variantes, VBRI incluido).

**Paso 4, hecho** (rama `windows`). `backend/batea/arranque_win.py` (aviso de WebView2, mutex de instancia única, Job Object), `selftest.run` con salida a archivo sin consola, `runtime.bundle_root` y `config.export_dir`, tal como en 3.3, 3.5 y 4. Mac sin cambios (se prueba en `tests/test_windows_arranque.py`).
Hallazgo de CI (job `huerfanos-windows`, `scripts/windows/huerfanos_windows.py`, corrida 50087820953): sin nada más, matar a Batea en pleno análisis **deja vivo** al proceso de análisis. Por eso se agregó el Job Object con `KILL_ON_JOB_CLOSE` al arrancar (corrida 50091443066: el hijo desaparece en 2 s; detalle en `docs/windows.md`, «Etapa 3, paso 4»). Además `main()` llama a `multiprocessing.freeze_support()`, que el exe empaquetado necesita para los procesos de análisis (paso 5).
El aviso de WebView2 ofrece abrir la página de descarga (Sí/No); el plan decía solo mostrar el link. No se probó en un Windows sin WebView2.

**Paso 5, hecho** (rama `windows`). `scripts/make_windows.sh`, `scripts/windows/batea.iss`, `scripts/windows/probar_instalador.py`, `.github/workflows/build-windows.yml`, la rama `.exe` de `scripts/check_bundle.py` y las comprobaciones de Windows del `--selftest`. **Cambia respecto de 3.8**: por decisión del usuario el formato de la versión 0.6.0 en Windows es un instalador `.exe` de Inno Setup (sin firma, rotulado beta, por usuario, `batea://` registrado, desinstalador que deja los datos), no solo un zip; la carpeta `Batea\` sale como segundo artefacto y los nombres son `batea-windows-instalador-<corrida>` y `batea-windows-carpeta-<corrida>` (no `batea-windows-prueba-…`). Sin UPX. Detalle, pasos de CI y resultado en `docs/windows.md`, «Etapa 3, paso 5». La rama `windows-ci` se arma con la misma receta de siempre, salvo que además de `tests-windows.yml` conserva `build-windows.yml` (archivo nuevo que `main` no tiene).

Orden: 0 → 1 → (2, 3, 4 en paralelo posible, pero se hacen de a uno) → 5 → 6.

Cosas que **solo** se ven en el PC y no se pueden simular: rekordbox, Traktor y Serato aceptando los archivos exportados (`Location` con la letra sin codificar, `VOLUME="D:"`, M3U con `D:\`); carpeta de la librería nueva de Serato (tres lugares posibles en `docs/windows.md`); `rekordbox.exe` y demás nombres de proceso; `master.db` abierta por rekordbox con `FILE_SHARE_*`; cambio de letra de un disco real; oído (latencia de salida y sincronía); Defender y SmartScreen.

---

## 7. Riesgos, de más a menos importante

1. **Base vieja de la rama (alto).** Sin el paso 0 el build vuelve a salir sin el lector de rekordbox. Mitigación: paso 0 y `check_bundle` en el build (falla si falta algo).
2. **El empaquetado de pywebview/pythonnet en Windows (alto).** Es lo que más suele romperse con PyInstaller: DLL de .NET faltantes y el motor de IE de respaldo. Mitigación: `--collect-all` de `webview`, `pythonnet`, `clr_loader`, selftest que carga `edgechromium`, y el aviso de WebView2.
3. **La grilla no coincide en Windows (medio).** La hipótesis «Chromium = FFmpeg» puede fallar en `decodeAudioData` o en la versión de WebView2 del PC; y rekordbox de Windows puede descartar distinto. Mitigación: medir en CI, ver en el PC con tres MP3, y dejar los valores de Mac intactos.
4. **Antivirus / SmartScreen (medio).** Falsos positivos de PyInstaller y el aviso de «editor desconocido». Mitigación: onedir, instrucción de «Desbloquear» y de «Permitir». La firma se hace en una etapa posterior.
5. **Procesos huérfanos al cerrar (medio).** Ver sección 4.
6. **`.m4a` no suena ni se analiza (medio, depende de tu librería).** Pregunta 1.
7. **Tamaño de la carpeta y tiempo del build (bajo).** Estimación sin medir: unos 300-500 MB sin comprimir por numba, scipy y scikit-learn; 10-20 minutos de build. Se mide en la primera corrida.
8. **Latencia de salida de Windows (bajo-medio).** El cabezal puede quedar corrido unos ms contra lo que se oye. No es un bloqueo para la prueba; se anota.
9. **Dos instancias o hijos sin mutex (bajo).** Cubierto por el mutex mínimo.
10. **Dependencias de CI nuevas (bajo).** PyAV y Playwright solo se instalan en el job de pruebas de CI, no en el build, y nada de eso llega al exe.
11. **`windows-ci` y `release.yml`**: `origin/windows-ci` contiene una copia de `release.yml` (Mac) con disparo manual; nunca se ejecuta desde ahí, y el workflow nuevo no lo toca.

---

## Medidas del paso 1 (CI)

Corrida 50078727593 de «Pruebas en Windows» (rama `windows-ci`, job `audio-windows`, artefacto `audio-windows-50078727593`; el log y las tablas completas están en el resumen del job). Script: `scripts/windows/audio_windows.py`. No cambia nada de la app.

Entorno: Windows Server 2025 (`windows-latest`), **Microsoft Edge 159.0.4402.55** real (headless, Playwright 1.66.0 con `channel="msedge"`), FFmpeg 9.0.2 (el de `imageio-ffmpeg` 0.8.2, build `essentials` de gyan.dev), libsndfile 1.2.2 (el de `soundfile` 0.14.0). Las herramientas de pip van fijadas en el workflow; Edge es el que trae el runner. Cada archivo dura 3 s y tiene una ráfaga de ruido de 5 ms que empieza en la muestra 1,000 s exacta (44100 u 48000). El desfase es la posición de la ráfaga decodificada menos la original, por correlación (a la muestra); positivo = más tarde. ALAC y M4A sin pérdida **no se probaron**: el usuario decidió que no tienen soporte en Windows.

### Formatos en Edge

| Formato | `canPlayType` | `<audio>` carga y suena | `decodeAudioData` (`AudioContext` y `OfflineAudioContext`) | Muestras decodificadas (original 132300) |
|---|---|---|---|---|
| WAV 16 bit, 24 bit y float 32 | `maybe` | sí | sí | 132300 |
| **AIFF 16 y 24 bit** | `''` | **no** (`NotSupportedError: no supported source`) | **no** | — |
| FLAC | `probably` | sí | sí | 132300 |
| OGG Vorbis | `maybe` | sí | sí | 132172 (−128: recorte del final de Vorbis; el inicio no se mueve) |
| AAC en `.m4a` | `maybe` | sí | sí | 132300 |
| MP3 (las 18 variantes de abajo) | `probably` | sí | sí | 132300 si traen cuadro con tag de encoder; 133632 (44,1 kHz) o 145152 (48 kHz) si no |

Confirma 1.2: solo AIFF falla. «Suena» quiere decir que `currentTime` pasó de 0,3 s con el elemento silenciado y sin placa de sonido (la corrida es headless). `decodeAudioData` anda también sobre un `AudioContext` real sin dispositivo.

### Desfases de los MP3

Los números son los mismos a 44,1 y 48 kHz (en muestras nativas). Ms: ×1000/44100 (44,1 kHz) o ×1000/48000.

| Clase (cómo se armó) | FFmpeg | libsndfile | **Edge** | Edge − FFmpeg | recorte libsndfile→Edge | `_decoder_lag` (Mac) |
|---|---|---|---|---|---|---|
| Sin cuadro Xing/Info (LAME vía FFmpeg, `-write_xing 0`) | +1105 | +1105 | **+1105** | 0 | 0 | 529 |
| Info sin encoder (campo de encoder en cero) | +1105 | +576 | **+1105** | 0 | −529 | 529 |
| Info `LAME` (libsndfile/LAME 3.100, retardo 576) | 0 | 0 | **0** | 0 | 0 | 0 |
| Info `Lame` en minúscula (mismo archivo con el tag cambiado) | +1105 | 0 | **+1105** | 0 | −1105 | 1105 |
| Info `Lavc` (CBR 192 que escribe FFmpeg) | 0 | 0 | **0** | 0 | 0 | 0 |
| Info `Lavf` (el mismo con el tag cambiado) | 0 | 0 | **0** | 0 | 0 | 0 |
| Xing `Lavc` (VBR q2 que escribe FFmpeg) | 0 | 0 | **0** | 0 | 0 | 0 |
| VBRI (**sintético**, armado a mano) | +1105 | +2257 | **+1105** | 0 | +1152 | 0 |

«Recorte libsndfile→Edge» = muestras que hay que sacar del principio de lo que decodifica libsndfile (el decodificador del backend en Windows) para llevarlo a la línea de Edge; negativo = agregar ceros al principio.

En ms (44,1 kHz): +1105 = 25,06 ms; +576 = 13,06 ms; −529 = −12,00 ms; −1105 = −25,06 ms; +1152 = 26,12 ms. A 48 kHz: 23,02; 12,00; −11,02; −23,02; 24,00 ms. El cruce del 50 % del pico da lo mismo con unas pocas muestras de ruido (+4 a +6).

### Qué dicen

- **La hipótesis de 2.2 se confirma: en este Edge, `decodeAudioData` ubica el audio exactamente donde lo ubica FFmpeg** (Edge − FFmpeg = 0 muestras en las 18 variantes, a 44,1 y 48 kHz). La línea de Chromium es la de Essentia, `X(h) = _decoder_lag(h)`, y en Windows valen los números «viejos» de `OFFSET_VERSION` 1 para `rb_offset_ms`. Falta ver rekordbox de Windows (2.3).
- **El recorte de libsndfile coincide con la fórmula del plan** `(529 si no hay cuadro, 0 si hay) − _decoder_lag(h)` en todas las clases reales: 0 (sin cuadro), −529 (Info sin encoder), 0 (`LAME`, `Lavc`, `Lavf`) y −1105 (`Lame` en minúscula, ceros al principio). El recorte negativo hace falta, como se preveía.
- **La excepción es VBRI**: la fórmula da 0 y se midió +1152. libsndfile (mpg123) no descarta el cuadro VBRI y lo decodifica como un cuadro de silencio; FFmpeg y Edge sí lo descartan. Hay que sumar 1152 al recorte de VBRI en la tabla de Windows. Cuidado: el archivo VBRI es sintético (cuadro con el tag `VBRI` en el byte 36, sin TOC); el comportamiento de FFmpeg y de libsndfile es coherente con uno real, pero conviene confirmarlo con un MP3 de Fraunhofer si aparece uno en la librería.
- **Los 529 de más del decodificador no aparecen en libsndfile** cuando no hay cuadro (libsndfile también llega +1105): por eso el recorte de «sin cuadro» da 0 y no −529.
- Lo demás (WAV, FLAC, OGG, AAC `.m4a`) queda en 0 muestras en Edge, FFmpeg y libsndfile (libsndfile no lee `.m4a`). No hace falta ningún ajuste de línea de tiempo para esos formatos.
- Tenerlo en cuenta: el tag `Lavc` de FFmpeg 9 deja un MP3 sin desfase (0), igual que `LAME`; los archivos de las bibliotecas reales pueden venir de otras versiones del encoder.

### Limitaciones de la medición

- Es Edge del runner (159), no el WebView2 Runtime del PC del usuario; comparten motor, pero las versiones pueden diferir.
- El «FFmpeg» es el `ffmpeg` de línea de comandos de `imageio-ffmpeg`, no el que trae Essentia en Mac. El `lag Mac` de la tabla sale del código de `timeline.py` (medido en Mac), no se volvió a medir acá.
- Sin placa de sonido: no se mide latencia de salida (WASAPI), solo decodificación y el avance del `<audio>`.
- Un solo encoder LAME «real» (el de libsndfile); las clases `Lame` y `Lavf` son el mismo archivo con el tag cambiado a mano, y la VBRI es sintética.

## Textos de Windows

En Windows la interfaz no nombra la Mac; en Mac no cambia ninguna letra.

- **Módulo único**: `frontend/src/plataforma.ts`. Detecta Windows con `navigator.userAgent` (WebView2 trae «Windows») y exporta las palabras (Mac/PC, Finder/Explorador, atajos). Las funciones son puras y reciben la plataforma, así `frontend/tests/plataforma.test.mjs` cubre las dos.
- **Textos**: «Mostrar en Finder» → «Mostrar en el Explorador»; «esta/tu/la Mac» → «PC»; «Toda la PC y los discos» sin la frase de permiso de macOS; el aviso de permiso de macOS de la pantalla de carga no sale en Windows; «Tu Mac» de la ilustración de bienvenida → «Tu PC».
- **Atajos**: guardar `⌘S` → `Ctrl+S`; deshacer `⌘Z` → `Ctrl+Z`; volver `⌘[` → `Alt+←`.
- **Decisión del atajo «Volver»**: en Windows es **Alt+←** (el de los navegadores y el Explorador), porque `⌘[` no existe allí y Ctrl+[ no es costumbre. En Mac sigue siendo `⌘[` sin cambios. Los demás atajos (editor de cues, `⌘A` de las cajas, deshacer del set) ya aceptaban `ctrlKey`.
- **Motor**: los mensajes de `audio_export.py`, `export.py` y `api.py` eligen la palabra con `plataforma.ES_WINDOWS` en cada llamada. `agents.py` («mové Batea a Aplicaciones») no puede salir en Windows: `runtime.translocated()` busca `AppTranslocation` en la ruta del ejecutable, algo que solo existe en macOS. Pruebas: `backend/tests/test_windows_textos.py`.
- **Voseo**: en `Welcome.tsx` pasaron a neutro (en las dos plataformas) «lo haces», «acepta», «cuando se lo pides» y «Elígela».

## Preguntas para el usuario

1. **¿Tenés archivos `.m4a` (sobre todo ALAC / Apple Lossless) en tu librería, o solo MP3, WAV, AIFF y FLAC?** Si los hay, hay que agregar un decodificador (PyAV, +30 MB) para que suenen y se analicen en Windows; si no, se queda afuera por ahora.
2. **¿Te sirve la prueba como carpeta comprimida (zip) que se abre con doble clic, sin instalador?** El instalador con acceso directo y desinstalar viene después.
3. **¿Qué Windows tiene el PC de prueba (10 u 11) y qué versiones tenés de rekordbox (6 o 7), Traktor y Serato (DJ Pro o Lite)?** Define qué rutas de la lista de `A VERIFICAR` se prueban primero.
4. **¿Está bien traer `main` a la rama `windows` ahora (59 commits de funciones nuevas, sin la landing)?** Es necesario para que el build incluya el arreglo de 0.5.1.
