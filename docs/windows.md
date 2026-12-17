# Batea en Windows

Estado del port a Windows. Este documento se actualiza en cada etapa.

## Qué se hizo

### Etapa 1a (ya en la rama)
- `backend/batea/plataforma.py`: todo lo que depende del sistema operativo salió de los módulos y se juntó ahí
  (carpetas por defecto, abrir y mostrar en el Finder, procesos, archivos abiertos, prioridad, rutas de Claude y Cursor, detección de la app de rekordbox).
  En macOS el comportamiento es el mismo de antes.

### Etapa 1b (esta)
- Implementaciones de Windows en `plataforma.py`, elegidas con `ES_WINDOWS`. psutil se importa solo en Windows y solo al usarlo.
  - Carpetas: datos en `%APPDATA%\Batea`, logs en `%LOCALAPPDATA%\Batea\Logs`, rekordbox en `%APPDATA%\Pioneer\rekordbox`,
    configuración de Claude en `%APPDATA%\Claude\claude_desktop_config.json`. Las variables `BATEA_*` siguen ganando.
  - `revelar` usa `explorer /select,<ruta>` (carpetas: `explorer <carpeta>`), `abrir` usa `os.startfile`, `abrir_app` lanza el .exe que se le pase.
  - `procesos(..., programa="rekordbox" | "serato" | "traktor")`: en macOS ignora `programa` y llama a pgrep con los mismos argumentos de antes;
    en Windows busca por nombre de proceso con psutil y devuelve la misma forma (código 0 o 1 y un pid por línea).
  - `rutas_abiertas(pids)`: lista de rutas. macOS lee la salida de lsof como antes; Windows usa `Process.open_files()`.
  - `pid_vivo` usa `psutil.pid_exists` (en Windows `os.kill(pid, 0)` termina el proceso), `bajar_prioridad` usa `BELOW_NORMAL_PRIORITY_CLASS`.
  - `reemplazar(tmp, destino)`: en macOS es `Path.replace`; en Windows reintenta unas veces si otro programa tiene el archivo abierto.
- Arranque: en Windows no se usa AppKit, no se lanza la barra de menús, no se borra el caché de WebKit y el actualizador queda apagado
  (`/api/update` informa que no se puede instalar y que hay que bajar la versión del sitio web; `must_update` nunca bloquea).
  `selftest` no pide `objc`, `AppKit`, `Foundation` ni `batea.menubar` fuera de macOS.
- Todos los `open()`, `read_text()` y `write_text()` de texto llevan `encoding="utf-8"`.
- `agents.test()` lee la respuesta del servidor MCP con un hilo en Windows (selectors no funciona con pipes).
- `discover.py` también saltea `Windows`, `Program Files`, `Program Files (x86)`, `ProgramData`, `AppData`, `$Recycle.Bin` y `System Volume Information` (solo en Windows).
- `rbsync.copiar`: si rekordbox tiene `master.db` abierta, copia con `CreateFileW` compartiendo lectura, escritura y borrado; si tampoco así se puede,
  avisa: «rekordbox tiene la base abierta: hay que cerrarlo y sincronizar de nuevo».
- `backend/requirements-windows.in` y `.github/workflows/tests-windows.yml` (rama `windows-ci` o ejecución manual).

### Etapa 2, bloque B (rutas)
- `backend/batea/rutas.py`: funciones puras que guardan y comparan rutas (`guardar`, `clave`, `partir_raiz`, `raiz_disco`, `nativa`). Plan y decisiones: `docs/windows-etapa2.md`.
- Toda ruta que entra a la base pasa por `rutas.guardar`: en Windows queda `D:/Música/x.mp3`; en macOS no cambia nada.

### Etapa 2, bloque C (discos y árbol de carpetas)
- `plataforma.discos()` lista los discos conectados (`Disco(raiz, letra, etiqueta, serie, tipo, es_sistema)`). Windows: `GetLogicalDrives`, `GetDriveTypeW` y `GetVolumeInformationW` con `ctypes`
  (con `SetErrorMode(SEM_FAILCRITICALERRORS)`: un lector vacío no muestra «Inserte un disco»). La raíz es siempre `D:/`. Las unidades de red se listan pero no se les pregunta nada y no entran en la búsqueda automática.
  macOS: la misma lista de `/Volumes` de siempre (el código pasó de `discover.py` a `plataforma.py` sin cambios).
- `backend/batea/discos.py` y la tabla `discos(serie, etiqueta, letra, visto)` (solo en Windows) reconocen cada disco por su número de serie.
  Si el mismo disco vuelve con otra letra, Batea corrige sus rutas solo, sin preguntar: ver «Bloque C: cambio de letra automático» en `docs/windows-etapa2.md`.
- Presencia (`is_online`, `FileCheck`, `mark_online`): en Windows la letra tiene que existir y, si Batea recuerda qué disco la usa, el número de serie tiene que coincidir. macOS: la lógica de `/Volumes` de siempre.
- El árbol de carpetas muestra los discos como `Etiqueta (D:)` (`Disco (D:)` sin etiqueta; desconectados, con la etiqueta recordada) y la carpeta personal como `Tu PC` (en Mac sigue `Tu Mac`).
  En el disco del sistema solo se muestra la carpeta personal.
- La búsqueda de música saltea los archivos de OneDrive «solo en línea» (no los descarga) y detecta discos nuevos con la lista de `plataforma.discos()`.
- Pruebas: `tests/test_discos.py` (discos simulados con carpetas temporales, equivalencia con macOS y pruebas con discos reales solo en Windows).
  Vuelven las 4 de `test_folders_tree.MovedFilesTest`. Siguen saltadas 10 pruebas (bloques de rekordbox, Traktor y Serato); con el bloque D quedan 9 (todas de Serato).

### Etapa 2, bloque D (rekordbox y Traktor)
- `rutas.a_location` / `rutas.desde_location`: el `Location` del XML de rekordbox. Windows: `file://localhost/D:/M%C3%BAsica/x.mp3` (los dos puntos de la letra sin codificar, el resto codificado);
  al leer se quita la barra de `/D:` y la ruta entra por `discos.guardar` (una letra vieja pasa a la de hoy). macOS: la misma expresión de antes.
- `rutas.a_nml` / `rutas.desde_nml`: Traktor NML. Windows: `VOLUME="D:"`, `DIR="/:Música/:Techno/:"`, `FILE="x.mp3"`, clave de playlist `D:/:Música/:Techno/:x.mp3`, `VOLUMEID` igual a `VOLUME`.
  Al leer, un `VOLUME` con forma de letra es un disco (`D:/...`); en Windows no se usa el disco de arranque (`boot_volume_name`, `realpath == "/"`). macOS: la lógica de siempre.
- La colección de Traktor se busca en la carpeta Documentos del usuario (`plataforma.carpeta_documentos()`: en Windows se lee del registro, así que sirve con Documentos movida a OneDrive u otro disco).
- Traktor en vivo (`nowplaying_traktor`): en Windows las rutas abiertas (`D:\...` o `\\?\D:\...`) se comparan con los prefijos del sistema con barra invertida y se guardan por `discos.guardar`.
- Archivos de análisis y carátulas de rekordbox (`/PIONEER/...`): `rutas.bajo` / `rutas.es_pioneer` los resuelven contra `config.RB_SHARE`, que sale de `plataforma.carpeta_rekordbox_defecto()`. En macOS da la misma ruta de antes.
- Pruebas: `tests/test_rekordbox_traktor_windows.py` (tablas de Windows, equivalencia con macOS, ida y vuelta, letra vieja con discos simulados, y pruebas con archivos reales solo en Windows).
  Vuelve `test_export.NmlTests.test_boot_volume_file_comes_back_identical` (en Windows comprueba que `VOLUME` sea la unidad de la carpeta temporal).

### Etapa 2, bloque F (exportaciones, links e interfaz)
- M3U8 con rutas nativas (`D:\Música\x.mp3`), `setplan._disk_of` por etiqueta (`Etiqueta (D:)`), links `batea://carpeta/D:/...`, `dir_prefix`, nombre del audio exportado con las reglas de Windows.
- `frontend/src/rutas.ts` reconoce `/Volumes/X`, `/Users/x`, `D:/...` y `C:/Users/x`; lo usan `FoundMusic`, `TrackPanel`, `Welcome`, `FolderTree` y `links.ts`. `/api/discover` manda `equipo` («Tu Mac» o «Tu PC»).
- Aviso «Tu disco «X» ahora está en F:. Batea actualizó N temas.» (`GET /api/discos/aviso`, una sola vez, como aviso normal de la interfaz). En Mac nunca aparece.
- Pruebas: `tests/test_exportaciones_windows.py` y `frontend/tests/rutas.test.mjs`. Siguen saltadas 9 pruebas (todas de Serato, bloque E).

### Etapa 2, bloque E (Serato)
- Con esto termina la etapa 2: no queda ninguna prueba saltada por «etapa 2». Las 9 de Serato (`test_serato`: 5, `test_nowplaying`: `serato3_session_file` y las 3 `serato4_*`) vuelven.
- Las rutas de Serato son relativas a la raíz del disco y sin letra (`Music/a.mp3` en `E:` es `E:/Music/a.mp3`). La raíz de cada biblioteca es la letra de su disco:
  la `_Serato_` de la carpeta Música (`plataforma.carpeta_musica()`, del registro `User Shell Folders\My Music`, con `%USERPROFILE%\Music` si falla) tiene como raíz el disco de esa carpeta, y la `_Serato_` de la raíz de cada disco de `plataforma.discos()` (menos los de red) tiene como raíz ese disco.
- `_Library.volume` devuelve la letra (`D:`); el disco de la carpeta Música no se cuenta como «otro disco» en el aviso «también en el disco...».
- Las rutas aceptan `/` y `\`, `file:///D:/x` pasa a `D:/x`, no se convierte a NFC ni a NFD, y todas salen por `discos.guardar` (una letra vieja pasa a la de hoy).
- La librería nueva (4/5) se busca en tres carpetas (`plataforma.serato_soportes()`, la primera que exista); en macOS sigue siendo una sola.
- Pruebas: `tests/test_serato_windows.py`; las 9 vuelven con discos simulados (`Z:` e `Y:`, inventadas, redirigidas a carpetas temporales) y en macOS se repiten con la forma de Windows forzada
  (`SeratoSourceWindowsForzadoTests`, `NowPlayingWindowsForzadoTests`). Las pruebas de macOS no cambian de expectativa.
- Límite conocido: los ids de las cajas incluyen la raíz de la biblioteca (`sqlite:D:\:...`), así que si el disco cambia de letra las cajas de ese disco se ven como nuevas. Los temas no (la ruta pasa por `discos.guardar`).

### Etapa 3, paso 2 (AIFF)
- Edge (el motor de WebView2) no reproduce AIFF; MP3, WAV, FLAC, OGG y AAC sí (medido en CI, ver `docs/windows-etapa3.md`).
  En Windows, `GET /api/tracks/{id}/audio` convierte los `.aif`/`.aiff` a WAV con `soundfile` (`backend/batea/audio_win.py`) y sirve la copia con el mismo `FileResponse` (con `Range`).
  Las muestras y el subtipo (16, 24, 32 bit o float) quedan iguales. En Mac y para los demás formatos la ruta es la de siempre.
- Caché: `cache/audio-win/<id>-<fecha>-<tamaño>.wav` dentro de la carpeta de datos (`%APPDATA%\Batea\cache\audio-win`). Límite de 2 GB: al agregar un archivo y al arrancar se borran los menos usados.
  Un AIFF de 7 minutos ocupa unos 74 MB (16 bit) o 111 MB (24 bit); la primera vez tarda uno o dos segundos y después sale de la caché. Es seguro borrar esa carpeta.
- Si la conversión falla, la ruta contesta 500 («No se pudo convertir el AIFF para reproducirlo…») y el reproductor muestra «No se pudo reproducir este archivo».
- `.m4a` / ALAC: sin soporte en Windows (no se reproduce ni se analiza). Es una decisión del usuario; agregarlo costaría PyAV (unos 30 MB).
- CI: el job `audio-windows` levanta el backend con una base temporal y dos AIFF y comprueba en Edge real que cargan, suenan, saltan de posición y decodifican igual (`scripts/windows/aiff_backend_windows.py`).
- Pruebas: `tests/test_audio_aiff_windows.py` (con `ES_WINDOWS` parchado, corre también en Mac).
- Confirmado en CI (corrida 50081732057, Edge 159.0.4402.55, Windows Server 2025): por la ruta real del backend, el AIFF de 16 y el de 24 bit llegan como WAV con las mismas muestras, `Range` exacto,
  y Edge los carga en `<audio>`, suena, salta a los 2 s y sigue, y `decodeAudioData` entrega 132300 muestras con la ráfaga en la misma muestra que el original. La conversión de un archivo de 3 s tarda menos de 0,1 s.

### Etapa 3, paso 3 (grilla y línea de tiempo de los MP3)
- En Windows la línea de tiempo de Batea es la de Edge/WebView2. Medido en Edge real (159), `decodeAudioData` deja el MP3 en la misma muestra que FFmpeg en las 18 variantes (44,1 y 48 kHz): ver «Medidas del paso 1» en `docs/windows-etapa3.md`.
  `timeline.py` conserva sin cambios las constantes y resultados de Mac y suma la tabla de Windows, elegida en cada llamada con `plataforma.ES_WINDOWS` (`_trim_windows`, `mp3_offset_ms`, `offset_version`). Las funciones públicas mantienen su firma.
- Tabla de Windows. Recorte de lo que decodifica el backend (libsndfile, `decoder="librosa"`) para llevarlo a la línea de Edge, en muestras nativas (negativo = agregar ceros al principio; `analysis._load` lo hace con `timeline.recortar`):

  | Clase de MP3 | Recorte | `rb_offset_ms` (rekordbox − Batea) |
  |---|---|---|
  | sin cuadro Xing/Info | 0 | 0 |
  | Info sin encoder | −529 | 1152 muestras (26,1 ms a 44,1 kHz) |
  | Info `LAME` | 0 | 1152 + retardo + 529 (51,2 ms con retardo 576) |
  | Info `Lame` (minúscula) | −1105 (retardo 576 + 529) | 1152 |
  | `Lavc`, `Lavf` (Info o Xing) | 0 | 1152 |
  | VBRI | **+1152** (A VERIFICAR) | 1152 |

  Fórmula del recorte: `(529 si no hay cuadro) − _decoder_lag(h) (+1152 si es VBRI)`. Con Essentia (que no existe en Windows) el recorte sería 0: ya está en la línea de Edge. El `rb_offset_ms` de Windows es la definición 1 (la de antes de AudioToolbox): rekordbox no descarta nada y Edge descarta lo mismo que FFmpeg, así que no lleva el término `_decoder_lag`. FLAC, WAV, AIFF y AAC: 0 en todo.
- Cómo se usan estos números: el `rb_offset_ms` es el desfase entre la grilla, los cues y el waveform de rekordbox y los de Batea (`to_batea_s`/`to_rekordbox_s`, `cues.effective`, XML de rekordbox, `anlz.shift_curves`); el recorte alinea el audio que analiza el backend con el que suena en la app. Los dos usan la misma tabla.
- Versión del desfase: Windows guarda `rb_offset_ver` = 102 (`OFFSET_VERSION_WINDOWS`) y Mac sigue en 2, así que una base copiada de una plataforma a la otra recalcula los desfases en vez de creérselos. `ANALYSIS_VERSION` no se tocó.
- Pruebas: `tests/test_timeline.py` sin cambios de expectativa (solo fuerza el modo Mac con `ES_WINDOWS=False` para que valga también en el runner de Windows) y `tests/test_timeline_windows.py` (una cabecera sintética por clase, el relleno con ceros de `analysis._load`, la versión propia y la migración).
- CI: `scripts/windows/grilla_windows.py` (job `audio-windows`) decodifica cada MP3 con soundfile, aplica el recorte real de Batea y compara dónde cae la ráfaga con lo que midió Edge: la diferencia es 0 muestras. Resultado (corrida 50084356833, Edge 159, libsndfile 1.2.2, 44,1 y 48 kHz): diferencia 0 muestras en las 9 clases, VBRI incluido; la ráfaga cae en +1105 (sin cuadro, Info sin encoder, `Lame`, VBRI) o en 0 (`LAME`, `Lavc`, `Lavf`), igual que en Edge.
- **Falta el PC real** (`A VERIFICAR`):
  - Que **rekordbox de Windows** descarte lo mismo que el de Mac: los `rb_offset_ms` salen de medidas en rekordbox para Mac. Prueba: exportar un XML con cues en 3 MP3 (`LAME`, sin tag, `Lavf`), importarlo y ver si el cue cae sobre el bombo.
  - La **latencia de salida** (WASAPI): el cabezal descuenta `AudioContext.outputLatency` (`bufferPlayer.ts`), que hoy está ajustado a CoreAudio. Prueba de oído con un bombo claro.
  - El archivo **VBRI** de la medición es sintético: el +1152 sale de él. Conviene confirmarlo con un MP3 de Fraunhofer real.
  - La versión de WebView2 del PC (el runner usa Edge 159).

### Etapa 3, paso 4 (arranque y cierre)
- **Falta WebView2**: al abrir con ventana, `arranque_win.webview2_instalado` busca el valor `pv` (distinto de vacío y de `0.0.0.0`) en las tres claves que documenta Microsoft: `HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}`, la misma sin `WOW6432Node` y la de `HKCU`. Si no está, un cuadro de Windows explica qué falta, da el link oficial (`https://developer.microsoft.com/microsoft-edge/webview2/`), pregunta si se abre la página y Batea se cierra.
- **Una sola Batea**: mutex con nombre `Local\Batea-instancia-unica` (`CreateMutexW`, ctypes). Si ya existe: «Batea ya está abierta.» y se cierra. Traer la ventana existente al frente queda para después. `--server` (desarrollo y CI), `--selftest`, `--version` y `--run-module` no pasan por esto.
- **Selftest sin consola**: con `sys.stdout` en `None` (exe `--windowed`), `--selftest` escribe a `%LOCALAPPDATA%\Batea\Logs\selftest.log` o al archivo de `BATEA_SELFTEST_LOG`; el código de salida es el de siempre.
- **Links**: en el exe empaquetado `runtime.bundle_root()` y `links.APP_BUNDLE` son `sys.executable` (antes caían en `~/Applications/Batea.app`). Registrar `batea://` en el registro queda para el instalador.
- **Exportaciones**: `config.EXPORT_DIR` sale de `plataforma.carpeta_musica() / "Batea"`: respeta una carpeta Música movida a OneDrive. En Mac es `~/Music/Batea`, como siempre.
- **Procesos de análisis sueltos**: `analysis.py` y `keyfill.py` usan `ProcessPoolExecutor` (en Windows, `spawn`). Medido en CI (corrida 50087820953, `huerfanos_windows.py`): al matar el proceso principal en pleno análisis, **el proceso de análisis seguía vivo** pasados 20 s. Por eso Batea se mete al arrancar en un Job Object con `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (`arranque_win.matar_hijos_al_salir`, ctypes); los hijos lo heredan y Windows los mata cuando Batea termina, por cierre normal o a la fuerza. No frena el arranque si falla.
  Resultado con el Job Object (corrida 50091443066, Windows Server 2025, Python 3.12.10): con un tema en análisis y un proceso hijo vivo, se mata al principal y el hijo desaparece en 2 s. Los cuatro jobs en verde.
- `main()` llama a `multiprocessing.freeze_support()` primero: en el exe empaquetado de Windows los procesos de análisis se relanzan con `Batea.exe --multiprocessing-fork …` y sin eso abrirían otra Batea. En Mac y sin empaquetar no hace nada.
- Pruebas: `tests/test_windows_arranque.py` (registro y ctypes falsos, `ES_WINDOWS` parchado; incluye que en Mac nada cambia). CI: job `huerfanos-windows` de `tests-windows.yml`.
- **Falta el PC real** (`A VERIFICAR`): ver el cuadro de WebView2 (hay que desinstalar el runtime en un equipo de prueba), abrir Batea dos veces con el exe, y comprobar en el Administrador de tareas que al cerrar la ventana no queda ningún «Batea» (lo probado en CI es matar el proceso principal sin empaquetar; el exe empaquetado se prueba en el paso 5).

### Etapa 3, paso 5 (instalador de prueba para Windows)
- **Qué se arma**: `scripts/make_windows.sh` (Git Bash en `windows-latest`) corre PyInstaller en modo carpeta (`--onedir --windowed --noupx`: sin compresor de ejecutables, que los antivirus marcan) y deja `build/windows/carpeta/Batea/Batea.exe`. Después, con Inno Setup 6.7.1 y `scripts/windows/batea.iss`, arma `Batea-Setup-<VERSION>-beta.exe`. La versión sale del archivo `VERSION` y va en el exe y en el instalador. No firma ni publica nada.
- **Qué comprueba el build** (corta si algo falla): `check_bundle.py` sobre `Batea.exe` (todo módulo de `backend/batea` tiene que estar dentro) y `Batea.exe --selftest`, que en Windows suma: `webview.platforms.edgechromium` (pythonnet y .NET, sin abrir ventana), una base SQLCipher de ejemplo, un AIFF generado convertido con `audio_win`, `plataforma.discos()` y el runtime de WebView2 (solo informa).
- **El instalador**: por usuario en `%LOCALAPPDATA%\Programs\Batea`, sin administrador ni aviso de UAC. Acceso directo en el menú Inicio y uno opcional en el escritorio (viene desmarcado). Registra `batea://` en `HKCU\Software\Classes\batea` con `"…\Batea.exe" --run-module batea.links "%1"`, el mismo punto de entrada del applet de Mac. En español. No instala nada más que Batea (WebView2 no va incluido: si falta, Batea lo avisa al abrir). Si Batea está abierta (mutex `Local\Batea-instancia-unica`), el instalador y el desinstalador piden cerrarla.
- **Desinstalar** quita la carpeta del programa, los accesos directos y la clave `batea://`. No toca los datos (`%APPDATA%\Batea`) ni el registro de errores (`%LOCALAPPDATA%\Batea\Logs`).
- **Workflow** `.github/workflows/build-windows.yml`: solo en la rama `windows-ci`, cuando el mensaje del commit lleva `[build-windows]`, o a mano. Sin secretos, `contents: read`, sin releases ni tags. Después de armar prueba el instalador como lo haría una persona (`scripts/windows/probar_instalador.py`): con Batea abierta no instala; instala en silencio; `check_bundle.py` y `--selftest` sobre el exe instalado; el exe instalado en modo servidor (`/api/status`, `/` y un link `batea://`) sin procesos sueltos al matarlo; la clave `batea://`; desinstala y comprueba que el programa y la clave desaparecen y que los datos quedan. Sube dos artefactos de 14 días: `batea-windows-instalador-<corrida>` (el `.exe`) y `batea-windows-carpeta-<corrida>` (la carpeta `Batea\`); el SHA256 del instalador queda en el resumen de la corrida.
- **Si Defender marca el exe**: hoy se usa el cargador (bootloader) de PyInstaller que viene precompilado. Una opción, si hace falta, es compilarlo desde el código fuente en el build; no se hace por ahora.
- **Resultado de CI** (corrida 50098781285 de «Armar Batea para Windows (prueba)», artefactos `batea-windows-instalador-3` y `batea-windows-carpeta-3`; en paralelo, «Pruebas en Windows» 50098781153 con los cuatro jobs en verde): armado en 6 minutos; la carpeta `Batea\` pesa 332 MB, el instalador 98 MB. `check_bundle.py` y `--selftest` pasan sobre la carpeta recién armada y sobre el exe ya instalado (con las seis comprobaciones de Windows; el runner trae el runtime 158.0.4370.61 de WebView2). Con Batea abierta (mutex) el instalador en silencio se detiene con código 1 y no copia nada. `Batea.exe --server` instalado contesta `/api/status` y `/`, recibe un link `batea://` y, al matarlo, no queda ningún proceso de Batea. El desinstalador quita la carpeta, la clave `batea://` y el acceso directo, y deja una carpeta de datos de prueba, `%APPDATA%\Batea` y `Batea.log` tal como estaban. Dos rondas antes fallaron por errores del script de prueba (ruta del entorno virtual con Git Bash; un exe sin consola abierto con la salida en `NUL` no escribe `Batea.log`, porque Windows toma `NUL` por una terminal), no de la app.

#### Probar el instalador en un PC (para quien lo hace)
1. Bajar el instalador. Con la CLI de GitHub (cuenta con acceso al repositorio): `gh run download <id-de-la-corrida> -R gianlucafarias/batea -n batea-windows-instalador-<numero>`; o en GitHub → Actions → la corrida «Armar Batea para Windows (prueba)» → «Artifacts». El artefacto es un zip con `Batea-Setup-<versión>-beta.exe` adentro; hay que extraerlo.
2. Abrir el instalador. El navegador puede avisar que el archivo no es común: elegir **Conservar**. Después Windows muestra **«Windows protegió tu PC»** (SmartScreen, «editor desconocido»): **Más información** y después **Ejecutar de todos modos**. Pasa porque la versión de prueba no está firmada.
3. Seguir el asistente (en español). No pide administrador. Marcar «Crear un acceso directo en el escritorio» si se quiere. Al final, «Ejecutar Batea».
4. Si Batea muestra un aviso de WebView2, instalarlo desde el link que da y volver a abrir.
5. El registro de errores está en `%LOCALAPPDATA%\Batea\Logs\Batea.log` (pegarlo en la barra de dirección del Explorador). Los datos están en `%APPDATA%\Batea`.
6. Para desinstalar: Configuración → Aplicaciones → Aplicaciones instaladas → Batea → Desinstalar (o `unins000.exe` dentro de `%LOCALAPPDATA%\Programs\Batea`). Los datos y el registro quedan; se pueden borrar a mano.
7. Sin instalar: el artefacto `batea-windows-carpeta-<numero>` trae la carpeta `Batea\`; se extrae y se abre `Batea.exe` (con el mismo aviso de SmartScreen; para evitarlo en cada archivo, clic derecho en el zip → Propiedades → «Desbloquear» antes de extraer).
- **Falta el PC real** (`A VERIFICAR`): que SmartScreen y Defender se comporten como se describe, abrir la ventana de verdad con el exe instalado (en CI solo se prueba el modo servidor y el selftest, sin ventana), el aviso de «cerrar Batea» con la ventana abierta (en CI se prueba con el mutex, en silencio) y que `batea://` abra Batea desde otro programa (en CI se prueba el comando, no el navegador).

## Qué falta

- Etapa 2 terminada (rutas y discos). Lo que sigue sin comprobar en un Windows real está en «Suposiciones sin comprobar».
- Normalización de nombres (NFD): macOS guarda los nombres descompuestos; en Windows hay que revisar qué se compara y cómo.
- `.m4a` ALAC en Windows: no suena ni se analiza (decisión del usuario; ver «Etapa 3, paso 2»). AAC en `.m4a` sí suena.
- `timeline.py`: en Windows ya hay una tabla medida contra Edge (ver «Etapa 3, paso 3»); falta comprobar rekordbox de Windows y la latencia de salida en un PC real.
- Firma del código y actualizador propios (hoy el actualizador está apagado en Windows). El instalador de prueba existe (ver «Etapa 3, paso 5»), sin firma.
- Ícono en la bandeja del sistema (equivale a la barra de menús).
- Textos de la interfaz que nombran Finder, Mac, Aplicaciones, `.dmg`, etc.
- Probar todo en un Windows real. Lo marcado `A VERIFICAR` en `plataforma.py` es una suposición no comprobada.

## Suposiciones sin comprobar (`A VERIFICAR`)

- Nombres de proceso: `rekordbox.exe`, `Serato DJ Pro.exe`, `Serato DJ Lite.exe` y `Traktor*.exe`.
- Carpeta de la librería nueva de Serato (4 y 5): no se pudo confirmar. Se buscan tres lugares, el primero que tenga `master.sqlite`: `%APPDATA%\Serato\Library` (la suposición de siempre, sin fuente),
  `%LOCALAPPDATA%\Serato\Serato DJ\Library` (un mensaje de un usuario en el [foro de Serato](https://serato.com/forum/discussion/2106631), 19 de junio de 2026, sobre Serato 4.x; no oficial) y
  `%LOCALAPPDATA%\Serato\Library` (la guía de Serato para Serato Studio lo nombra así: [support.serato.com](https://support.serato.com/hc/en-us/articles/360000999416-Backing-up-your-Serato-DJ-library-before-using-Serato-Studio); es de Studio, no de DJ Pro).
  Siempre relativos a la carpeta personal, así que una carpeta `AppData` movida no se encontraría.
- Librería vieja de Serato (`database V2`, cajas, historial): la carpeta `_Serato_` de la carpeta Música está confirmada por la ayuda de Serato ([`C:\Users\<usuario>\Music\_Serato_`](https://support.serato.com/hc/en-us/articles/204022904)),
  y que Serato crea otra `_Serato_` en la raíz de cada disco externo del que se agregó música también. Las sesiones (`History\Sessions`) se buscan dentro de esa `_Serato_`, como en Mac: sin fuente propia para Windows.
- Rutas dentro de la librería de Serato en Windows: relativas a la raíz del disco y sin letra está confirmado para las cajas ([serato-tools #55](https://github.com/bvandrc/serato-tools/issues/55): `Music/a.mp3` en `E:` es `E:\Music\a.mp3`),
  pero esa fuente no dice qué barra se usa (se aceptan las dos). Para `location.sqlite`, `master.sqlite` (`location.path`, `connection.database_uri`) e `history_entry.portable_id` en Windows no hay fuente:
  se supone la misma regla, `database_uri` como `file:///D:/_Serato_/Library/location.sqlite` y la raíz de `root.sqlite` igual al disco de la carpeta Música. Hace falta una biblioteca real.
- Que el disco del sistema solo tenga `_Serato_` en la carpeta Música y no también en `C:\`: si hay una en la raíz de `C:\` también se lee.
- Cursor en `%LOCALAPPDATA%\Programs\cursor` y la app de Claude en `%LOCALAPPDATA%\AnthropicClaude`.
- Claude Code en `%USERPROFILE%\.local\bin\claude.exe`, `%APPDATA%\npm\claude.cmd` o en el PATH.
- Prefijos que se ignoran en archivos abiertos de rekordbox y Traktor: `C:\Windows\`, `C:\Program Files\`, `C:\Program Files (x86)\`, `C:\ProgramData\`.
- Que rekordbox cargue un tema cuyo `Location` sea `file://localhost/D:/...` (letra sin codificar). No hay especificación de Pioneer: hay que importar un XML en un rekordbox real.
- Rutas de red en el XML de rekordbox (`file://localhost//servidor/recurso/...`): no se probó; en NML no se soportan (`//` es un `:`).
- Traktor en Windows: que `VOLUME="D:"` con `VOLUMEID="D:"` sea lo que Traktor escribe y acepta al importar una playlist (el código de Mac ya repetía `VOLUME` en `VOLUMEID`).
- Carpeta de la colección de Traktor: `Documents\Native Instruments\Traktor x.y.z\collection.nml`, con Documentos tomada del registro (`User Shell Folders`, valor `Personal`).
- Prefijos del sistema que se ignoran en Traktor en vivo siguen siendo `C:\...` (`plataforma.prefijos_sistema`): con Windows en otra unidad no se filtrarían.
- Que `/PIONEER/...` (rutas de análisis y carátulas) se guarde en Windows con esa misma forma y que `share` esté en `%APPDATA%\Pioneer\rekordbox`.
- Que Serato acepte un M3U8 con rutas `D:\...` (se espera que sí).
- En la lista de música encontrada y en la ficha del tema el disco se nombra por la letra (`D:`), no por la etiqueta.
- Que rekordbox permita leer `master.db` abierta con `FILE_SHARE_*`. Si la abre en modo exclusivo, el aviso de arriba es lo único que se puede hacer.

## pyrekordbox en Windows

Leído del código de pyrekordbox 0.5.0 instalado en el entorno de Mac.

- **Clave de la base**: no se lee de `app.asar` ni de `options.json`. `MasterDatabase` trae la clave de SQLCipher ofuscada en el propio paquete
  (`masterdb/database.py`, constante `BLOB`, que se descifra con `utils.deobfuscate`). Solo hay que pasar `key=` a mano si esa clave dejara de servir.
- **Dónde busca rekordbox**: `pyrekordbox/config.py` hace el escaneo al usar `MasterDatabase`, con estas rutas en Windows:
  - programa: `%ProgramFiles%\rekordbox\rekordbox 7.x.x` (rekordbox 7) o `%ProgramFiles%\Pioneer\rekordbox 6.x.x` (rekordbox 6);
  - datos: `%APPDATA%\Pioneer`, y de ahí `rekordboxAgent\storage\options.json` (clave `db-path`) para ubicar `master.db`.
  - Si algo de eso no existe solo queda registrado en el log y la configuración queda vacía.
  - Batea siempre le pasa `path=` (la copia propia de `master.db`), así que la ruta de `db-path` solo importa para el aviso de «rekordbox está abierto».
- **Proceso de rekordbox**: `utils.get_rekordbox_pid()` usa psutil (por eso psutil es dependencia de pyrekordbox) y compara el nombre sin la extensión `.exe`.
- **Paquete de SQLCipher**: pyrekordbox pide `sqlcipher3-wheels`, que se importa como `sqlcipher3`. En PyPI hay rueda `cp312-win_amd64` de la versión 0.5.7
  (comprobado con `uv pip compile --python-platform windows --python-version 3.12`: resuelve esa rueda). pyrekordbox además trae un comando
  `python -m pyrekordbox install-sqlcipher` para compilarlo a mano en Windows; no hace falta si la rueda sirve.
- **Riesgos**:
  - rekordbox puede tener `master.db` abierta en modo exclusivo en Windows (ver `rbsync.copiar`). Sin probarlo con rekordbox real no se sabe.
  - Que la rueda `sqlcipher3-wheels` abra una base de rekordbox 7 en Windows: a verificar con una base real.
  - Que `masterPlaylists6.xml` y las carpetas `share` estén junto a `master.db` como en macOS.
  - Las rutas de los temas dentro de la base vienen con la forma que use rekordbox en Windows (letra de unidad, barras): ver «Qué falta».

## Dependencias en Windows

- `backend/requirements-windows.in` es lo mismo que `pyproject.toml` sin Essentia y con psutil. No se tocaron `pyproject.toml` ni `uv.lock`.
- pywebview trae `pythonnet` solo en Windows (metadatos de pywebview 6.2.1: `pythonnet; sys_platform == "win32"`); necesita WebView2 instalado en el sistema.
- Essentia no tiene versión para Windows: la tonalidad usa librosa, como en el instalador de Intel.
- Las dependencias se resuelven para Windows con Python 3.12 (`uv pip compile --python-platform windows`). No se probó instalarlas ni ejecutar nada en Windows.

## Primera corrida de las pruebas en Windows (GitHub Actions, windows-latest, Python 3.12)

Resultado de la primera corrida: 269 pruebas, 13 fallas y 21 errores. Lo que se aprendió:

- **Confirmado: instalación e imports.** Las dependencias de `requirements-windows.in` se instalan y todo el backend se importa en Windows.
- **Código de Batea corregido** (errores reales en Windows):
  - `traktor_broadcast`: en Windows `SO_REUSEADDR` deja abrir un puerto que ya está en uso, así que ahí no se usa; y el error de puerto ocupado
    en Windows es `WSAEADDRINUSE` (10048), no `EADDRINUSE`, por lo que el aviso «ya está en uso» nunca salía.
  - `nowplaying_serato`: la base copiada se abría con `file:{ruta}?mode=ro`, que con una ruta de Windows (`C:\...`) no es una URI válida;
    ahora usa `Path.as_uri()` como ya hacía `sources/serato.py`.
  - `agents.test`: si el servidor cae al arrancar, la salida se cierra antes de que `poll()` vea que terminó (pasa en Windows) y se informaba
    «no contestó a tiempo» en vez del error del servidor; ahora espera hasta 2 s a que termine.
- **Pruebas corregidas** (no era Batea): `with sqlite3.connect(...)` no cierra la conexión y Windows no deja borrar el archivo abierto
  (ahora `closing(...)`); el doble de `subprocess` de `test_serato` no traía `CompletedProcess`; `test_plataforma.WindowsTests` comparaba rutas
  como texto con `/` (en Windows `str(Path)` usa `\`) y parcheaba `os.nice`, que no existe en Windows; el M3U comparaba rutas relativas con `/`.
- **Pruebas que se saltan en Windows hasta la etapa 2** (`@unittest.skipIf(sys.platform == "win32", "etapa 2: rutas y discos de Windows")`; las 4 de `test_folders_tree.MovedFilesTest` ya volvieron en el bloque C):
  - `test_nowplaying`: `serato3_session_file` y las 3 `serato4_*` (rutas con `/` raíz y volúmenes `/Volumes`).
  - `test_serato`: `legacy_snapshot_tracks_crates_rules_and_history` y `sqlite_snapshot_includes_wal_assets...` (esperan `"/" + ruta` y nombres NFD).
  - `test_serato`: `manual_file_directory_and_custom_mounts` (no encuentra `Music/_Serato_/database V2` ni las bibliotecas de `Volumes/<disco>`: el modelo de discos es `/Volumes`),
    `merges_partial_migration_and_preserves_distinct_repeats` y `reads_legacy_sessions_even_if_only_modern_database_remains` (el cruce entre la base 3.x y la moderna
    compara rutas con raíz `/`, y en Windows no coinciden los temas).
  - `test_export.NmlTests.test_boot_volume_file_comes_back_identical` (volumen de arranque y formato de ruta del NML).
- **Sin confirmar**: `test_serato.SeratoSourceTests.test_registry_sync_...` pasó en la segunda ejecución en Windows.
