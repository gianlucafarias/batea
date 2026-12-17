# Plan: Batea en Windows, etapa 2 (rutas y discos)

Fecha: 2026-12-14. Rama `windows` (worktree `batea-windows`). Solo es un plan: no se tocó código.
Todas las referencias `archivo:línea` son de `backend/batea/` salvo que diga `frontend/src/` o `backend/tests/`.

## 0. Resumen en diez líneas

1. Hoy casi todo el código que maneja rutas asume el modelo de macOS: raíz `/`, discos externos en `/Volumes/<nombre>`, separador `/`,
   nombres que pueden venir descompuestos (NFD). Eso está repartido en unos 15 módulos del backend y 5 componentes del frontend (apéndice A).
2. Recomendación para guardar rutas: **en la base, siempre con `/` y la letra de unidad en mayúscula** (`D:/Música/Techno/x.mp3`).
   Es la misma forma que rekordbox guarda en Windows, y hace que casi todo el código existente (que corta por `/`) siga funcionando.
   Las rutas nativas (`D:\...`) solo se usan al hablar con el sistema: abrir, mostrar en el Explorador, escribir un M3U.
3. Para **comparar** rutas en Windows: se compara una clave (`NFC` + minúsculas + `/`), pero **la ruta que se guarda y se usa para abrir el archivo
   es la que devolvió el sistema, sin convertir a NFC**. En macOS la conversión a NFC es inofensiva; en Windows puede hacer que el archivo no se encuentre.
4. Identidad de disco: la letra sigue siendo parte de la ruta (como hace rekordbox), pero Batea **recuerda por cada letra el número de serie y la etiqueta del volumen**
   (una tabla nueva, solo en Windows). Con eso puede: mostrar el nombre del disco aunque esté desconectado (como hoy con `/Volumes/<nombre>`),
   distinguir «disco desconectado» de «otro disco ocupó esa letra», y detectar «es el mismo SSD con otra letra».
5. Qué hacer cuando el mismo SSD aparece con otra letra es una **decisión de producto** (pregunta 1): el plan propone primero avisar y después, en un paso aparte, ofrecer un botón que corrija la letra.
6. «Disco externo» en Windows = cualquier letra que no sea la del sistema, ni CD/DVD ni disco RAM. No se confía en `DRIVE_REMOVABLE`, porque los SSD USB suelen declararse `DRIVE_FIXED`.
7. Exportación: rekordbox XML `file://localhost/D:/Música/x.mp3` (con los dos puntos de la letra **sin** codificar), Traktor `VOLUME="D:"` y `DIR="/:Música/:"`, M3U con rutas absolutas nativas (`D:\...`).
8. Garantía para Mac: un módulo nuevo `rutas.py` con funciones puras; en Mac cada función devuelve exactamente lo que devolvía el código anterior;
   antes de tocar nada se agregan pruebas que fijan las salidas actuales (paso 0); no se migra ni se reescribe ninguna fila de la base de un Mac.
9. Son **12 pasos** (0 a 11), cada uno un commit o pocos. Los 14 tests saltados se reactivan de a grupos, en los pasos 5, 7, 8 y 9.
10. Fuera de alcance, explícito: pasar una biblioteca de Batea de un Mac a un PC.

---

## 1. Inventario de lo que asume rutas POSIX

El detalle línea por línea está en el **Apéndice A**. Resumen por grupo:

| Grupo | Qué asume | Qué falla en Windows | Dónde (resumen) |
|---|---|---|---|
| G1. Discos externos = `/Volumes/<nombre>` | Un disco es la carpeta `/Volumes/X`; el nombre del disco es el tercer pedazo de la ruta | No existe `/Volumes`; nunca se detecta un disco, nunca se marca «desconectado», el árbol de carpetas queda vacío | `api_helpers.py:165,291,297-301,329`; `folders.py:22-25,99`; `discover.py:104-111`; `setplan.py:153`; `export_traktor.py:22-56`; `sources/traktor.py:54-56`; `sources/serato.py:77,80`; frontend `FoundMusic.tsx`, `TrackPanel.tsx:56` |
| G2. Raíz `/` y partir/unir con `/` | `startswith("/")`, `split("/")`, `"/".join`, `rstrip("/")`, `Path("/")` como raíz | Las rutas `D:\x` no empiezan con `/`; `os.walk`/`os.path.join` devuelven `\`, la base (rekordbox) guarda `/`: la misma canción queda como dos temas distintos | `folders.py:83-86`; `discover.py:419,508,517,523`; `api_helpers.py:149`; `links.py:50,67`; `sources/serato.py:139-144,355,364,374`; `nowplaying_serato.py:74-75,125`; `anlz.py:67` |
| G3. Comparar y buscar rutas en la base | `WHERE path=?`, `LIKE path||'/%'`, `substr(path,1,n)=?`, `canon_path` | En Windows `D:/x` ≠ `d:\X` aunque sea el mismo archivo; `LIKE` solo ignora mayúsculas en ASCII | `db.py:327-329`; `api_helpers.py:181-186`; `discover.py:266,340,392-393,422,432,517,524`; `nowplaying.py:107-112`; `analysis.py:552,638`; `api.py:614`; `sources/importer.py:113-134,247`; `cues.py:78,93`; `rbsync.py:170,203` |
| G4. Normalización Unicode (NFC/NFD) | macOS guarda NFD; Batea pasa todo a NFC al buscar; comparar `exists()` con cualquiera de las dos formas funciona porque APFS ignora la forma | NTFS y exFAT **no** ignoran la forma: un archivo con nombre NFD no se abre con el nombre NFC. Hoy `discover._n` convierte a NFC lo que guarda | `discover.py:62-63,266-267,345`; `nowplaying.py:107`; `api_helpers.py:154`; `sources/traktor.py:62,73-74`; `sources/serato.py:318-328,450` |
| G5. Mayúsculas/minúsculas | `casefold()` solo en `canon_path`; el resto compara exacto | Windows es insensible a mayúsculas: `D:/Music` y `d:/music` son lo mismo | ver G3 |
| G6. URL `file://` y formatos de otros programas | `file://localhost` + ruta POSIX; Traktor `/:` + volumen por nombre | Rekordbox Windows: `file://localhost/D:/...`; el `quote(path, safe="/")` convierte `D:` en `D%3A` y rekordbox no lo encuentra | `export_rekordbox.py:30-31`; `cues.py:93`; `export_traktor.py:48-56`; `sources/traktor.py:48-62,70` |
| G7. Rutas del sistema/del programa | prefijos `/Applications/`, `/PIONEER` | `/PIONEER/...` son rutas relativas **dentro** de la carpeta de rekordbox (sirven igual en Windows, ver 3.6); los prefijos del sistema ya tienen versión Windows desde la etapa 1 | `nowplaying.py:31`; `nowplaying_traktor.py:19,48`; `anlz.py:67`; `api.py:1066-1067` |
| G8. Frontend | Parte rutas con `/`, busca `/Volumes/` y `/Users/`, compara `'Tu Mac'` | Con rutas `D:/...` no hay disco, no hay «Tu Mac», y las rutas que entrega el selector de carpetas (`D:\...`) no se parten | `FoundMusic.tsx:9-20,45,61,100`; `TrackPanel.tsx:56`; `Welcome.tsx:169`; `FolderTree.tsx:27`; `links.ts:23` |

### Lo que NO es problema (comprobado)

- `anlz.resolve_dir` (`anlz.py:67`) y la carátula (`api.py:1066-1067`): `/PIONEER/USBANLZ/...` y `/PIONEER/Artwork/...` son rutas **relativas a `RB_SHARE`**,
  no a un disco. `config.RB_SHARE / "PIONEER/..."` funciona igual en Windows. Solo hace falta una prueba para confirmarlo.
- `plataforma.py` ya resuelve `RB_DIR`, procesos, `revelar` y `abrir`. `revelar` hace `Path(str(ruta))` (`plataforma.py:142`), que en Windows convierte `D:/x` a `D:\x`;
  el Explorador necesita las barras invertidas con `/select,`.
- `FileCheck` (`api_helpers.py:157-174`) ya compara nombres con `_name_key` (NFC + minúsculas) y no con `==`: sirve tal cual en Windows una vez resuelto el disco.
- `os.path.normcase` en `discover._under` (`discover.py:135-138`) ya es correcto en Windows (convierte `/` en `\` y a minúsculas), pero **no** unifica NFC/NFD (comprobado: `ntpath.normcase` no normaliza Unicode).

---

## 2. Qué hace hoy `db.canon_path` (punto de partida)

`db.py:327-329`: `unicodedata.normalize("NFC", p).casefold()` (o `None` si no hay ruta).
Lo usan `rbsync.py:170,203`, `cues.py:78,93`, `sources/importer.py:113-134,247` y `sources/serato.py:25` (como `_path_id`).
Resuelve NFC/NFD y mayúsculas, pero **no** separadores ni la raíz. Comprobado con Python en Mac:

- `ntpath.normcase("D:/Música/X.mp3")` da `d:\música\x.mp3` (cambia `/` por `\`), pero con una `ú` descompuesta (NFD) **no** coincide con la compuesta.
- `canon_path("D:\\Música\\x.mp3") != canon_path("D:/Música/x.mp3")`: hoy la misma canción de Traktor (`D:\...`) y de rekordbox (`D:/...`) no se cruzan.
- Un `Location` de rekordbox XML, tras `unquote(...replace("file://localhost",""))` (`cues.py:93`), en Windows queda `/D:/Música/x.mp3` (con barra inicial): nunca coincide.

La función se reutiliza como base de la «clave» de Windows (sección 3.1); en Mac queda sin cambios.

---

## 3. Decisiones de diseño

### 3.1 Cómo se guardan las rutas de Windows y cómo se comparan

**Opciones**

| | A. Nativa (`D:\Música\x.mp3`) | B. Con `/` (`D:/Música/x.mp3`) | C. Clave en columna nueva (`path_key`) además de B |
|---|---|---|---|
| Coincide con rekordbox | No | Sí (rekordbox guarda `D:/Music/Track.mp3`, ver fuentes) | Sí |
| Código que corta por `/` (`folders.py`, `discover.py`, `dir:`, frontend) | Hay que reescribir todo | Funciona casi tal cual | Igual que B |
| Abrir archivos con `open`/`os.path.exists` | Directo | Python en Windows acepta `/` | Igual que B |
| Mostrar en el Explorador / M3U | Directo | Convertir en el borde (`Path(...)`) | Igual que B |
| Comparar insensible a mayúsculas/Unicode en SQL | Hay que idear algo | Hay que idear algo | Índice rápido, pero **cambia el esquema** de todas las bases, también las de Mac |

**Recomendación: B**, con estas reglas (todas en un módulo nuevo `rutas.py`, ver sección 5):

1. `rutas.guardar(ruta)` en Windows: `\` → `/`, letra de unidad en mayúscula, sin barra final (salvo raíz), `//servidor/recurso/...` para rutas de red.
   **No** cambia mayúsculas del resto, **no** normaliza Unicode (se guarda lo que devolvió el sistema; rekordbox guarda lo suyo y no se toca).
2. `rutas.clave(ruta)` (solo para comparar): `guardar` + `unicodedata.normalize("NFC")` + `casefold()`. En Mac es exactamente `db.canon_path` de hoy.
3. Comparaciones en Python (diccionarios `by_path`, `known`): usar `clave`. Es lo que ya hace `canon_path` en importadores.
4. Comparaciones **en SQL** (`WHERE path=?`, `substr(path,1,n)=?`, `LIKE`): en Windows se registra en la conexión una función SQLite `batea_clave(path)`
   (en `db.connect`, `db.py:286-290`) y las consultas usan `batea_clave(path)` en lugar de `path`. En Mac el texto de la consulta no cambia.
   Ninguna de esas consultas usa hoy un índice (`substr`, `LIKE '%…'` con prefijo variable), así que no se pierde velocidad. Se evita la columna nueva (opción C) para no tocar el esquema de Mac.
5. El texto de la consulta lo arma un helper `rutas.sql(col)` que devuelve `col` en Mac y `batea_clave(col)` en Windows. Así hay un solo lugar con la condición.

**Por qué no A**: obliga a reescribir `folders.py`, `discover.py`, los ids `dir:`, los links `batea://carpeta/…` y el frontend, y las rutas de rekordbox (con `/`) igual habría que convertirlas.

**Por qué no C ahora**: es más limpia pero cambia el esquema de todas las bases (también las de Mac) y exige rellenar la columna. Si más adelante el rendimiento lo pide (bibliotecas de decenas de miles de temas), se agrega en una etapa aparte.

**Sobre Unicode al guardar** (importante, ver 3.4): lo que hoy hace `discover._n` (NFC al guardar) **solo se mantiene en Mac**. En Windows se guarda tal cual.

**Detalles que hay que cuidar**

- `os.path.dirname("D:/a.mp3")` devuelve `D:/` (con barra) pero `os.path.dirname("D:/x/a.mp3")` devuelve `D:/x`. `folders.py` usa la raíz `D:` (sin barra) para armar `acc += "/" + part` y para `dir_prefix`.
  Se define: raíz de disco **guardada** = `D:` y, para tocar el disco, siempre `D:/`.
- **Peligro**: `os.path.isdir("D:")`, `os.listdir("D:")` o `Path("D:")` NO son la raíz del disco D sino «la carpeta actual en D». Toda comprobación de disco debe usar `D:/`. Hay que poner una prueba que lo fije.
- `Path(...).as_posix()` convierte `\\servidor\recurso\a.mp3` en `//servidor/recurso/a.mp3` (comprobado). Las rutas de red (UNC) se guardan así.
- Límite de 260 caracteres: no se resuelve en esta etapa (ver riesgos).

### 3.2 Identidad del disco en Windows

**Cómo lo hace Mac hoy**: el nombre de la carpeta bajo `/Volumes` **es** la identidad y es parte de la ruta (`/Volumes/MUSICA/...`). Si el disco se desconecta, la ruta sigue diciendo qué disco era
(`api_helpers.py:297-301`, `folders.py:22-25`, `setplan.py:153`, frontend `TrackPanel.tsx:56`). Si dos discos se llaman igual, macOS agrega « 1» y Batea los confunde: es un límite existente que Windows también tendría con letras.

**Qué hacen los otros programas en Windows**

- rekordbox: la ruta incluye la letra (`D:/Music/Track.mp3`); no guarda identidad de disco. Si la letra cambia, hay que «relocalizar». Fuente: [pyrekordbox #194](https://github.com/dylanljones/pyrekordbox/issues/194) (el mantenedor dice que rekordbox funciona con ambas barras).
- Traktor: `VOLUME` guarda la letra con dos puntos (`F:`), y la clave de la playlist es `F:/:Music/…`. Fuente: [hilo de DJ TechTools](https://forum.djtechtools.com/showthread.php?t=96413) (convierte `VOLUME="MUSIC"` de Mac a `VOLUME="F:"`). Es de Traktor 3.2; **A VERIFICAR** con Traktor 4 en Windows.
  Qué pone Traktor en `VOLUMEID` en Windows: **no se pudo determinar** (la fuente solo confirma que en Mac es el nombre del volumen).
- Serato: la carpeta `_Serato_` está en la raíz de cada disco y las rutas de las cajas son **relativas a ese disco, sin letra** (`Music/a.mp3` significa `E:\Music\a.mp3`). Fuentes: [serato-tools #55](https://github.com/bvandrc/serato-tools/issues/55) y [foro de Serato](https://serato.com/forum/discussion/1497653). Es el único de los tres que no se rompe al cambiar la letra.

**Opciones**

| | Solo letra | Letra + etiqueta | Letra + número de serie (+ etiqueta) | GUID del volumen |
|---|---|---|---|---|
| Parecido a rekordbox/Traktor | Sí | Sí | Sí | No |
| Detecta «otro disco usa esa letra» | No | A medias (etiquetas repetidas: «Disco local», «USB DRIVE») | Sí | Sí |
| Detecta «mismo SSD con otra letra» | No | A medias | Sí | Sí |
| Funciona sin registro de Windows | Sí | Sí | Sí | No (el GUID es de **ese PC**, `GetVolumeNameForVolumeMountPointW`) |
| Se conserva al llevar el SSD a otro PC | — | Sí | Sí (está en el sistema de archivos) | No |
| Cambia con un formateo | — | Sí | Sí (cambia) | Sí |

**Recomendación: letra + número de serie + etiqueta.**

- La ruta sigue con la letra (compatible con los tres programas y con todo el código de cortar por `/`).
- Tabla nueva `discos(serie TEXT PRIMARY KEY, etiqueta TEXT, letra TEXT, sistema_archivos TEXT, visto TEXT)` **creada solo en Windows**
  (en Mac la base no cambia). La llena el mismo hilo que hoy vigila discos (`discover.watch`, `discover.py:552-587`) y se actualiza al abrir la app.
- Se obtiene con `GetVolumeInformationW` (etiqueta, serie, sistema de archivos) y `GetDriveTypeW`; ver 3.3.
- Usos:
  1. **Nombre del disco**: en el árbol de carpetas, la raíz `D:` se muestra como la etiqueta recordada (`Techno SSD`, o `Disco D:` si no tiene). Sirve también si el disco está desconectado (hoy en Mac sale del nombre en la ruta).
  2. **Estado «desconectado»**: la letra no existe → desconectado (igual que hoy). La letra existe pero el número de serie es otro que el recordado → **también** desconectado, con el texto «esa letra ahora es otro disco».
  3. **Misma serie con otra letra**: se detecta («tu disco Techno SSD ahora es F:, antes era D:»). Qué hacer con eso es la pregunta 1.
- No se reescribe ninguna ruta de la base de forma automática.

**Cómo se vuelve a encontrar un tema cuya letra cambió** (de menor a mayor alcance):

- **Paso 4 (obligatorio)**: Batea solo informa. El árbol y los temas aparecen como desconectados y el aviso dice dónde está ahora el disco.
- **Paso 11 (opcional, solo si la pregunta 1 lo aprueba)**: botón «Usar F: en lugar de D:» que reemplaza el prefijo de letra en `tracks.path`, `found_files.path` e `ignored_folders.path`,
  después de hacer `db.backup()` (`db.py:306-324`) y sin tocar nada que no empiece con `D:/`. Hay que contemplar que una sincronización de rekordbox vuelve a escribir `D:/...` en los temas de rekordbox
  (`rbsync.py:179`): el botón es útil solo si rekordbox también se relocalizó. Por eso va aparte y con aviso.
- Sin el botón, un cambio de letra produce **temas duplicados** al importar Serato (que sí se adapta a la letra nueva): `sources/importer.py:113-134` busca por ruta y no encuentra el tema viejo.
  Es un riesgo conocido (sección 8).

### 3.3 Qué discos cuentan como «externos»

Hoy en Mac (`discover.roots`, `discover.py:101-120`): casa + todo lo que haya en `/Volumes` salvo el arranque, Time Machine, instaladores `.dmg` y `com.apple*`. Es decir, **todo menos lo del sistema**.

**Recomendación para Windows (mismo criterio)**: casa del usuario + cada letra que cumpla todo esto:

- No es la del sistema (`%SystemDrive%`, normalmente `C:`).
- `GetDriveTypeW` no es `DRIVE_CDROM` ni `DRIVE_RAMDISK` ni `DRIVE_NO_ROOT_DIR`.
- Se puede leer (`GetVolumeInformationW` responde; esto filtra lectores de tarjetas vacíos).
- `DRIVE_REMOTE` (unidades de red): se **listan** como discos, pero **no entran** en la búsqueda automática de música ni en la vigilancia que se dispara al conectar un disco (pueden tardar muchos segundos en responder cuando el servidor no está). Se buscan solo si la persona las elige a mano. Es una decisión a confirmar (pregunta 4).

Por qué no filtrar por `DRIVE_REMOVABLE`: la mayoría de los SSD USB declaran `DRIVE_FIXED`. Un disco interno secundario (`D:` fijo, muy común en PC) también es un lugar válido para música;
Mac lo trataría igual si estuviera montado en `/Volumes`.

Otros puntos:

- Conviene listar letras con `os.listdrives()` (Python 3.12 en Windows, ya es la versión fijada) o `GetLogicalDrives`. No hacen lectura del disco.
- Para saber si una letra está presente sin esperar a un disco lento se usa la máscara de `GetLogicalDrives`; solo después se llama a `os.path.isdir("D:/")`.
- Hay que fijar `SetErrorMode(SEM_FAILCRITICALERRORS)` en el proceso, para que Windows no muestre un cuadro «Inserte un disco» al consultar un lector vacío.
- **Raíz del sistema**: igual que en Mac (donde `_root`, `folders.py:20-27`, ignora todo lo que no sea casa o `/Volumes`), en la letra del sistema solo se muestra la carpeta del usuario. Si alguien tiene música en `C:\Música`, hoy no aparecería en el árbol (pregunta 5).
- OneDrive: `Path.home() / "Music"` puede estar redirigida a `OneDrive\Música`, y los archivos «solo en línea» se descargan al leerlos. Para el recorrido hay que **saltar archivos con el atributo de «no está en el disco»** (`FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS`). Se anota como riesgo (sección 8) y se resuelve en el paso 5.

### 3.4 Unicode: NFD de macOS contra NFC de Windows

Hechos:

- APFS/HFS+ ignoran la forma de normalización al abrir: `os.path.exists` funciona con NFC o NFD. NTFS y exFAT **no**: el nombre debe coincidir en puntos de código.
  Por eso el código actual (`discover._n` convierte a NFC y guarda eso) funciona en Mac y no en Windows si el nombre real del archivo está en NFD.
- Un SSD exFAT que se escribió desde una Mac puede traer nombres en NFD o NFC según el programa. **No se pudo determinar** cuál; se resuelve con una prueba en CI (abajo) y con el SSD real del usuario.

Reglas propuestas:

1. En Windows, la ruta guardada y la usada para abrir archivos es **la que devolvió el sistema** (de `os.walk`, de `listdir`, de rekordbox) tal cual.
2. La normalización NFC solo vive en `rutas.clave()` (para comparar).
3. Cuando una ruta que viene de otro programa (Traktor, Serato, XML de rekordbox) debe convertirse en archivo real, se prueban las formas NFC y NFD con `exists` (como ya hacen `sources/traktor.py:58-62` y `sources/serato.py:318-328`) y se devuelve la que existe; si ninguna, NFC. Esto ya existe y se conserva.
4. `FileCheck` ya compara por `_name_key` (`api_helpers.py:152-154`): se conserva.
5. Prueba en CI (windows-latest): crear en una carpeta temporal dos archivos con el mismo nombre, uno NFC y otro NFD, y comprobar que `discover` los guarda con el nombre real, que el segundo se detecta como duplicado de nombre y que `is_online` es verdadero para ambos. Con esto la parte NFC/NFD queda probada sin necesidad del SSD.

### 3.5 Formatos de exportación en Windows

**rekordbox XML** (`export_rekordbox.py:30-31`; lectura en `cues.py:93`)

- Forma de `Location` en Windows: `file://localhost/D:/Música/Techno/x.mp3`. La letra va con los dos puntos **sin codificar**; el resto se codifica como porcentaje (espacios, acentos, corchetes).
  Fuentes: [PR de euphoria](https://github.com/lvndry/euphoria/pull/8) (reporta que `C%3A` no se resuelve), [reklawdbox, referencia de XML](https://reklawdbox.com/reference/xml-export/), y el ejemplo `REKORDBOX_LOCATION_PREFIX: 'file://localhost/C:/'` de [rekordbox-spotify-sync](https://github.com/tomjaimz/rekordbox-spotify-sync/blob/master/config.js.sample).
  Importante: rekordbox solo carga el tema si el `Location` coincide con la ruta real; no hay una especificación oficial de Pioneer, así que **A VERIFICAR con una importación real**.
- Hoy `quote(path, safe="/")` produce `D%3A/...` (los dos puntos se codifican). En Windows: `"file://localhost/" + quote(ruta, safe="/:")`. En Mac queda como está.
- Lectura (`cues.py:93`): después de `unquote(...)` hay que quitar la barra inicial si lo que sigue es `X:`. Se hace dentro de `rutas.desde_location()`; en Mac devuelve lo mismo que hoy.

**Traktor NML** (`export_traktor.py:48-56`; lectura en `sources/traktor.py:48-62,70`)

- Mac hoy: `VOLUME` = nombre del disco, `DIR` = `/:Carpeta/:Sub/:`, `FILE` = nombre, con `:` reemplazado por `//` dentro de los nombres, clave de la playlist = `VOLUME + DIR + FILE`.
- Windows (hilo de DJ TechTools; ejemplo `F:/:Music/`): `VOLUME="D:"`, `DIR="/:Música/:Techno/:"`, `FILE="x.mp3"`, y clave `D:/:Música/:Techno/:x.mp3`.
  Los nombres de archivo de Windows no pueden llevar `:`, así que `_esc` casi no actúa.
  `VOLUMEID`: el código actual escribe el mismo valor que `VOLUME`; en Windows se mantiene igual (**A VERIFICAR**: no se pudo confirmar qué escribe Traktor).
- Rutas de red: no hay una forma conocida en NML; se exportan igual que una letra y quedan **A VERIFICAR / no soportadas** en esta etapa.
- Lectura: `VOLUME` que coincide con `^[A-Za-z]:$` es una letra: la raíz es `D:/`. No se llama a `os.path.realpath(... ) == "/"` (esa parte del arranque solo se necesita en Mac).
  `boot_volume_name()` (`export_traktor.py:21-43`) no se usa en Windows: no existe el disco de arranque como nombre.

**M3U / M3U8** (`export_m3u.py:22`)

- Hoy escribe `t["path"]` tal cual en el archivo. Batea **solo escribe rutas absolutas**, nunca relativas. En Windows se escribe la ruta nativa (`D:\Música\x.mp3`), que es la que usan por convención los programas de Windows.
  Codificación UTF-8 con extensión `.m3u8`: ya está así (`export_m3u.py:41`).
- Las rutas relativas quedan fuera de esta etapa.
- Serato lee M3U arrastrados (`export_m3u.py:1-4`): **A VERIFICAR** que Serato en Windows acepte la ruta nativa (se espera que sí).

### 3.6 Garantía de que nada cambia para Mac

1. **Módulo nuevo `backend/batea/rutas.py` con dos familias de funciones**: `_posix_*` (el código actual, movido tal cual) y `_windows_*` (puras, escritas sobre `ntpath`/`PureWindowsPath`, sin tocar el disco).
   Una función pública (`rutas.guardar`, `rutas.clave`, `rutas.raiz_disco`, …) elige la familia según `plataforma.ES_WINDOWS`, **consultado en cada llamada** (no al importar) para poder probarlas en Mac con un parche.
2. **Paso 0, antes de cualquier cambio**: pruebas de caracterización en Mac que fijan las salidas actuales con datos concretos (lista de rutas de ejemplo con acentos NFD, `/Volumes/...`, casa, espacios):
   `folders._root`, `folders.tree`, `export_traktor.split_location`, `export_rekordbox._location`, `sources.traktor.location_to_path` (con `/Volumes` simulado), `api_helpers.is_online/_volume_mounted/FileCheck`,
   `discover.roots`, `db.canon_path`, `setplan._disk_of`. Se confirma que pasan **antes** de refactorizar y **después** de cada paso.
3. **Prueba de equivalencia**: para cada helper nuevo, una prueba que recorre un conjunto de rutas Mac y exige `helper(ruta) == expresión_anterior(ruta)` (la expresión anterior se copia en la prueba).
4. **Ninguna migración ni reescritura de filas** en Mac. La tabla `discos` y la función SQL se crean solo si `ES_WINDOWS`. `db.init` y el esquema quedan iguales en Mac.
5. **Comparación con una copia de la base real** (nunca la base viva): con una copia de la base del usuario, correr `folders.tree` y `mark_online` antes y después del refactor y comparar el JSON. Es una consulta liviana; no abre la app ni lanza trabajos.
6. La rama no se fusiona con `main` hasta que el usuario lo decida (regla ya vigente: solo se empuja `windows-ci`).

---

## 4. Pasos

Cada paso es un commit (o 2-3 pequeños) con sus pruebas. Después de cada uno: correr toda la suite en Mac y empujar `windows-ci` para correrla en windows-latest.

**Paso 0. Red de seguridad en Mac.** Pruebas de caracterización del punto 3.6.2. Sin cambios de código.
→ verifica: pasan en Mac y en Windows-CI (las que dependen de `/Volumes` se limitan a Mac con `skipUnless`).

**Paso 1. Módulo `rutas.py` con las funciones puras.** `guardar`, `clave`, `partir_raiz` (disco + resto), `raiz_disco(ruta)` (devuelve `D:` o `/Volumes/X`, o `None`), `nativa`, `desde_location`, `a_location`, `a_nml`/`desde_nml`.
Pruebas: tabla de casos con `PureWindowsPath`/`ntpath` ejecutables en Mac (barras mezcladas, letra en minúscula, UNC, `D:` sin barra, NFD, raíz) y la prueba de equivalencia Mac del 3.6.3.
→ verifica: nadie usa todavía el módulo.

**Paso 2. Clave de comparación y SQL.** `db.canon_path` pasa a llamar a `rutas.clave`. En Windows `db.connect` registra `batea_clave`. `rutas.sql(col)`.
Se reemplazan las comparaciones SQL del grupo G3 (`api_helpers.py:181-186`, `discover.py:266,340,392,422,432,517,524`, `nowplaying.py:107-112`, `analysis.py:552,638`, `api.py:614`) por la forma con `rutas.sql`. En Mac el texto de la consulta es idéntico.
→ verifica: prueba en Mac que el SQL generado es idéntico al anterior; prueba con la función registrada en un SQLite en memoria con rutas `D:/A` y `d:\a`.

**Paso 3. Entrada de rutas (un solo punto de normalización).** Todo lo que entra a la base pasa por `rutas.guardar`: `discover._n` (`discover.py:62-63`, solo la parte de separadores/letra en Windows; la conversión NFC queda solo en Mac),
`os.walk` (`discover.py:163-170`), rutas elegidas en el selector o arrastradas (`main.py:36-57`, `api.py:158,238,316,1347`), `rbsync.py:179,195`, `sources/importer.py:60-61,121-134,247`, `sources/traktor.py` y `sources/serato.py` (que ya devuelven rutas completas).
→ verifica: prueba Windows-CI de la sección 3.4.5 (NFC/NFD reales) y prueba en Mac con `PureWindowsPath` de que una ruta `D:\x` y la misma de rekordbox `D:/x` dan el mismo tema.

**Paso 4. Discos (lectura del sistema).** `plataforma.discos()` devuelve una lista de `Disco(raiz, etiqueta, serie, tipo, es_sistema, presente)`. Mac: la lista que hoy arma `discover.roots` (mismo resultado).
Windows: `os.listdrives()` + `GetDriveTypeW` + `GetVolumeInformationW` con `ctypes` (importado solo en Windows), con `SetErrorMode`. Tabla `discos` y su actualización (solo Windows).
Se reemplazan los usos de `/Volumes` del grupo G1 que se refieren a «¿está presente el disco?»: `api_helpers._volume_mounted/is_online/FileCheck.exists/mark_online` (`api_helpers.py:165,291-301,329`) pasan por `rutas.raiz_disco` y `plataforma.disco_presente(raiz)`.
Estado nuevo: «la letra ahora es otro disco» (serie distinta).
→ verifica: pruebas en Mac con `plataforma.discos` simulado (disco presente, ausente, otra serie, letra nueva); en Windows-CI la lista real tiene al menos `C:` y `is_online("C:/Windows")` es verdadero.

**Paso 5. Árbol de carpetas y búsqueda de música.** `folders._root` (`folders.py:20-27`) usa `rutas.partir_raiz` y la etiqueta del disco; el nombre «Tu Mac» sale de `plataforma.nombre_equipo()` (en Mac sigue siendo `"Tu Mac"`).
`discover.roots/volumes` (`discover.py:101-123`) usa `plataforma.discos()`; `discover.watch` (`discover.py:552-587`) detecta discos nuevos por la lista y no por `/Volumes`.
`discover.folders/ignore/unignore` y `FoundFolder.roots` (`discover.py:483-523`) pasan por `rutas`. Saltar archivos de OneDrive «solo en línea».
**Se reactivan 4 pruebas**: `test_folders_tree.MovedFilesTest` (las 4 de `dir:`, `backend/tests/test_folders_tree.py:71,92,117,135`).
→ verifica: esas 4 en Windows-CI; en Mac, pruebas con discos simulados que comparan el árbol contra el golden del paso 0.

**Paso 6. rekordbox: lectura y exportación.** `export_rekordbox._location` (`export_rekordbox.py:30-31`) y `cues.import_rb_xml` (`cues.py:93`) por `rutas.a_location` / `rutas.desde_location`. Prueba de ida y vuelta (exportar, leer el XML, obtener el mismo tema).
Prueba de que `/PIONEER/...` se resuelve igual (`anlz.py:67`, `api.py:1066-1067`).
→ verifica: pruebas en Mac con `PureWindowsPath`; en Windows-CI la ida y vuelta real.

**Paso 7. Traktor: lectura, exportación y «en vivo».** `sources/traktor.py:48-74` y `export_traktor.py:21-60` con letras; `nowplaying_traktor.py:19,48,101` (prefijos y separador).
**Se reactiva 1 prueba**: `test_export.NmlTests.test_boot_volume_file_comes_back_identical` (`backend/tests/test_export.py:154`), reescrita para que en Windows compruebe `VOLUME="C:"` en lugar de `boot_volume_name()`.
→ verifica: ida y vuelta NML en Mac (con `PureWindowsPath`) y en Windows-CI.

**Paso 8. Serato: lectura y «en vivo».** `sources/serato.py:77-80,139-144,318-328,355-374,450` y `nowplaying_serato.py:74-75,125`: la raíz de cada biblioteca es la letra de su disco (`D:/`) y no `/`; la lista de bibliotecas sale de `plataforma.discos()` (carpeta `_Serato_` en cada raíz) y no de `iterdir()` de `/Volumes`.
`_Library.volume` (`serato.py:51-52`) devuelve la letra y no `root.name`.
**Se reactivan 9 pruebas**: `test_serato` (5: `backend/tests/test_serato.py:112,134,192,242,260`) y `test_nowplaying` (4: `backend/tests/test_nowplaying.py:78,100,111,122`). Las que usan el modelo de discos
(`manual_file_directory_and_custom_mounts`) se adaptan: el parámetro `volumes=` de `SeratoSource` ya existe y se reutiliza para pasar un directorio con carpetas «A:», «B:» simuladas.
→ verifica: las 9 en Windows-CI. Aviso: la forma exacta de las rutas de `location.sqlite` de Serato 4/5 en Windows **no se pudo determinar** (hace falta una base real: sección 9).

**Paso 9. Resto de exportaciones y utilidades.** `export_m3u.py:22` (ruta nativa en Windows), `export_common.py:81` (`count_missing`, ya sirve), `setplan._disk_of` (`setplan.py:150-155`, nombre del disco por etiqueta),
`links.py:50,62-68` (ids `dir:D:/…`: la ruta `D:/...` no empieza con `/`, así que hoy `parse` le antepone una barra), `api_helpers.dir_prefix/crate_track_ids` (`api_helpers.py:148-149,353`), `api.folder_refresh` (`api.py:361`: `Path.is_absolute()` ya sirve con `D:/`; se agrega prueba), `audio_export._target` (`audio_export.py:121-124`), `ai_tools.py:62,248`, `recommend.py:125`.
→ verifica: pruebas puras en Mac y en Windows-CI. Con esto los 14 tests quedan reactivados salvo cambios de los pasos 5, 7 y 8.

**Paso 10. Frontend.** Un helper `frontend/src/rutas.ts` (`partes`, `topOf`, `esDisco`, `nombreDisco`, `esCasa`) que reconoce las dos formas: `/Volumes/X/...`, `/Users/x/...` (idéntico a hoy) y `D:/...`, `C:/Users/x/...`.
Se usa en `FoundMusic.tsx:9-20,45,61,100`, `TrackPanel.tsx:56`, `Welcome.tsx:169` (dividir con `/[\\/]/` porque el selector de carpetas devuelve `D:\...`), `FolderTree.tsx:27` y `links.ts:23`.
El texto «Tu Mac» (y su ícono, `FoundMusic.tsx:45`) se decide por un campo que manda el backend (por ejemplo `root: "casa"`), no por comparar el texto. Los textos que dicen «Mac» quedan para la etapa de textos.
Pruebas: `frontend/tests/*.test.mjs` (hay un estilo de pruebas con `.mjs`): tabla de rutas Mac y Windows con el resultado esperado de cada función.
→ verifica: las pruebas del frontend y `npm run build`; ninguna prueba existente cambia.

**Paso 11 (opcional, depende de la pregunta 1). Corregir la letra de un disco.** Botón y endpoint que reemplaza el prefijo de letra con copia de seguridad previa (3.2). Se hace al final y solo si el usuario lo aprueba.
→ verifica: prueba con una base temporal; se comprueba que `tracks`, `found_files` e `ignored_folders` cambian y que ninguna otra tabla se toca.

### Bucle de CI

1. Cambios en la rama `windows`; la suite completa en Mac (`unittest`, ya existente) debe pasar.
2. Empujar solo a `windows-ci` (el flujo `.github/workflows/tests-windows.yml` corre en `windows-latest`, Python 3.12). Nunca a `windows` ni a `main`. Esto ya está autorizado por el usuario con la cuenta personal de `gh`.
3. Mirar el resultado; corregir; repetir. Cada paso termina con la suite verde en ambos sistemas y el contador de «saltadas» bajando según lo indicado.
4. Al terminar, actualizar `docs/windows.md` (sección «Qué falta» y lista de pruebas saltadas).

---

## 5. Archivos nuevos y cambiados (visión general)

- Nuevo: `backend/batea/rutas.py`, `backend/tests/test_rutas.py` (puras, corren en Mac), `backend/tests/test_rutas_windows.py` (solo Windows-CI), `frontend/src/rutas.ts` y su prueba.
- Cambia: `plataforma.py` (discos, nombre del equipo), `db.py` (función SQL y `canon_path`), `api_helpers.py`, `folders.py`, `discover.py`, `export_*.py`, `cues.py`, `sources/traktor.py`, `sources/serato.py`, `sources/importer.py`, `nowplaying*.py`, `links.py`, `setplan.py`, frontend (5 archivos).
- No cambia: `anlz.py`, `/PIONEER/...` (solo se prueba), formato de la base en Mac.

---

## 6. Fuera de alcance (etapas posteriores)

- Reproducción de AIFF en WebView2 y `timeline.py` (desfases de MP3): etapa aparte, como dice `docs/windows.md`.
- Instalador, firma, actualizador, ícono de la bandeja, textos de la interfaz que dicen Mac/Finder/dmg (pero **sí** el campo que decide qué ícono de disco se muestra, para no depender del texto).
- Rutas de más de 260 caracteres (prefijo `\\?\`) y nombres reservados de Windows (`CON`, `NUL`, punto o espacio final).
- Rutas relativas en M3U y rutas de red (UNC) en Traktor.
- **Llevar una biblioteca de Batea de un Mac a un PC**: se recomienda declararlo **explícitamente fuera de alcance**. Las filas de la base de un Mac tienen rutas `/Volumes/...` o `/Users/...` que en Windows nunca existirán;
  convertirlas exigiría adivinar qué disco es cuál. Camino previsto: instalar en el PC, sincronizar rekordbox (que ya trae sus rutas con letra) y volver a buscar la música. Lo que se pierde es lo que el usuario hizo solo en Batea (etiquetas, relaciones, cajas propias).
  Si luego se necesita, será una etapa propia («mover biblioteca») con un asistente de reemplazo de prefijos (`/Volumes/MUSICA` por `D:`). Pregunta 2.
- Las pruebas contra programas reales (rekordbox, Traktor, Serato en Windows): la lista de verificación va en `docs/windows.md`.

---

## 7. Preguntas para el usuario (decisiones de producto)

1. **El mismo SSD aparece con otra letra** (antes `D:`, hoy `F:`). ¿Qué prefiere?
   a) Que Batea solo avise («tu disco Techno SSD ahora está en F:») y los temas sigan figurando como desconectados hasta que se arregle la letra en rekordbox o en Windows.
   b) Lo anterior, más un botón «Usar F: en lugar de D:» que corrige las rutas en Batea (con copia de seguridad), sabiendo que si rekordbox sigue con `D:` la próxima sincronización las vuelve a poner.
   c) Que lo haga solo sin preguntar (no se recomienda: puede mezclar discos).
2. **Pasar la biblioteca de un Mac a un PC.** ¿Se necesita? Si sí, es una etapa aparte; la recomendación es dejarlo fuera por ahora.
3. **¿Cómo se debe llamar cada disco?** Con la etiqueta del disco («Techno SSD (D:)»), solo la letra («Disco D:»), o etiqueta y letra. La recomendación es etiqueta con la letra entre paréntesis.
4. **Unidades de red** (por ejemplo `Z:` mapeada): ¿entran en la búsqueda automática de música? La recomendación es que no; que solo se busquen si la persona las elige.
5. **Música en la letra del sistema fuera de la carpeta del usuario** (por ejemplo `C:\Música` o `C:\DJ`): en Mac eso hoy no se muestra. ¿Se muestra en Windows como «Disco C:» o se mantiene la misma regla que en Mac?
6. **Carpeta Música sincronizada con OneDrive.** Los archivos «solo en línea» se pueden descargar al leerlos. ¿Se saltan siempre (recomendado) o se avisa y se deja elegir?

---

## 8. Riesgos (el más importante primero)

1. **Normalización Unicode en Windows.** Guardar el nombre en NFC cuando el archivo real está en NFD hace que el tema aparezca como faltante. Es el riesgo con más probabilidad de afectar al SSD real (escrito desde Mac).
   Mitigación: regla de 3.4 (guardar lo que devolvió el sistema) y la prueba de CI con archivos NFC y NFD.
2. **Regresiones en Mac.** Se toca código compartido (folders, discover, importadores). Mitigación: paso 0, pruebas de equivalencia, comparación contra una copia de la base real, ninguna migración. Las funciones que no cambian en Mac se dejan como están; el refactor es solo la entrada a `rutas`.
3. **Duplicados por cambio de letra**: Serato (que depende del disco, no de la letra) y rekordbox (que depende de la letra) dejan de coincidir cuando cambia la letra; el importador crea temas nuevos. Mitigación parcial: tabla `discos` + aviso; solución completa en el paso 11.
4. **Rutas de Serato 4/5 en Windows sin confirmar.** No hay una fuente que muestre el contenido real de `location.sqlite` y `history_entry.portable_id` en Windows. `sources/serato.py:355` supone que las rutas empiezan con `/`.
   Mitigación: conseguir una biblioteca real de Windows (o pedirla al usuario) antes del paso 8; mientras, las 9 pruebas se escriben con datos sintéticos y quedan marcadas «A VERIFICAR».
5. **Formato de exportación a rekordbox/Traktor no verificado con los programas reales.** No hay especificación oficial; se basa en fuentes de la comunidad. Mitigación: lista de verificación manual en `docs/windows.md` (importar un XML y un NML de prueba con 2-3 temas en cada programa).
6. **Unidad de red desconectada o lector vacío**: una consulta puede bloquear la app varios segundos o mostrar un cuadro de Windows. Mitigación: `SetErrorMode`, comprobar presencia con la máscara de `GetLogicalDrives` antes de tocar el disco, y no incluir unidades de red en la búsqueda automática.
7. **`D:` sin barra** se interpreta como carpeta actual. Mitigación: pruebas que fijen que ninguna comprobación se hace con `D:` solo.
8. **Comparación en SQL** (`batea_clave`): si falta usarla en alguna consulta, el tema duplicado aparece solo en Windows. Mitigación: lista de consultas del apéndice A y una prueba que busca en el código `WHERE path=` / `substr(path` / `path LIKE` que no pase por `rutas.sql`.
   Error ya existente que no se corrige aquí: `LIKE path||'/%'` trata `_` y `%` del nombre de carpeta como comodines (`discover.py:340,517,524`; pasa también en Mac).
9. **OneDrive «solo en línea»** y rutas largas (más de 260 caracteres): comportamiento a probar en un PC real.
10. **Rendimiento**: la función SQL se ejecuta fila por fila sobre `tracks` (unas decenas de miles de filas). Se espera que sea comparable al `substr` actual; se mide en Windows-CI con una base sintética de 50.000 filas.
11. **Mayúsculas de NTFS contra `casefold()`**: NTFS usa su propia tabla, que difiere en casos raros (`ß`). Sirve solo para comparar; el error posible (dos archivos distintos con la misma clave) es muy improbable.

---

## 9. Lo que no se pudo determinar

- Qué escribe Traktor en `VOLUMEID` en Windows, y si Traktor 4 sigue usando `VOLUME="D:"` (la fuente es de Traktor 3.2).
- Qué rutas guarda Serato 4/5 en `location.sqlite` / `history_entry` en Windows.
- Si los nombres de archivo de un SSD exFAT escrito desde Mac vienen en NFD o NFC cuando se leen desde Windows (se resuelve con una prueba, no con una suposición).
- Si rekordbox acepta una ruta de red (UNC) en `Location`.
- Si Windows 10/11 ofrece un nombre de etiqueta en blanco para los SSD de fábrica (se usa el respaldo «Disco D:»).

---

## Apéndice A. Inventario línea por línea

Formato: archivo:línea · qué hace · qué falla en Windows · paso que lo resuelve.

### A.1 Discos externos y `/Volumes` (G1)

| Ubicación | Qué hace | Qué falla en Windows | Paso |
|---|---|---|---|
| `api_helpers.py:157-174` (`FileCheck.exists`, línea 165) | Si la ruta empieza con `/Volumes/` y el disco no está, da el archivo por presente | Nunca entra: un disco `D:` desconectado se ve como «archivo faltante» | 4 |
| `api_helpers.py:289-291` (`_volume_mounted`) | `os.path.isdir("/Volumes/X")` con caché | No existe; con `D:` sin barra sería carpeta actual | 4 |
| `api_helpers.py:294-301` (`is_online`) | Parte la ruta en 3 pedazos para sacar el disco | Idem | 4 |
| `api_helpers.py:329` (`mark_online`) | Idem para copias en otros discos | Idem | 4 |
| `folders.py:20-27` (`_root`) | `/Volumes/X` es raíz con nombre X; casa = «Tu Mac» | No hay raíces de disco ni casa (`C:\Users\x` ≠ `HOME + "/"`) | 5 |
| `folders.py:99` | Marca `off` si `/Volumes/` y no montado | Idem | 5 |
| `discover.py:101-120` (`roots`) | Lista `/Volumes` salvo arranque, Time Machine, instaladores | Lista vacía | 5 |
| `discover.py:123` (`volumes`) | Conjunto de discos para detectar conexiones | Idem (la vigilancia nunca despierta) | 5 |
| `discover.py:34-50,60-80` (`readonly_images`, `_installer_volumes`) | `hdiutil` de macOS | No aplica (queda solo en Mac) | 5 |
| `setplan.py:150-155` (`_disk_of`) | Nombre del disco = tercer pedazo si empieza con `/Volumes/` | Siempre `None` | 9 |
| `export_traktor.py:21-43` (`boot_volume_name`) | Disco de arranque por `/Volumes` y `diskutil` | Sin sentido en Windows | 7 |
| `export_traktor.py:46-57` (`split_location`) | `/Volumes/X/...` → `VOLUME=X` | Una ruta `D:/x` no tiene `Volumes` | 7 |
| `sources/traktor.py:53-62` | `VOLUME` → `/Volumes/<VOLUME>`; compara con `/` | `VOLUME="D:"` debe dar `D:/` | 7 |
| `sources/serato.py:77` | `volumes = /Volumes` | No existe | 8 |
| `sources/serato.py:80,139-144` | Raíz de las bibliotecas del arranque = `Path("/")` | La raíz es la letra del disco del usuario (`C:/`) | 8 |
| `sources/serato.py:51-52` (`_Library.volume`) | `root.name` | `Path("D:/").name == ""` → no hay volumen | 8 |
| `frontend/src/components/FoundMusic.tsx:9-20,45,61` | `/Volumes/`, `/Users/`, «Tu Mac», ícono | Ninguna ruta de Windows coincide | 10 |
| `frontend/src/components/TrackPanel.tsx:56` | `/Volumes/` → nombre del disco | Siempre «No encuentro el archivo» | 10 |

### A.2 Separador `/` y raíz `/` (G2)

| Ubicación | Qué hace | Qué falla | Paso |
|---|---|---|---|
| `folders.py:83-86` | `d[len(raiz):].strip("/").split("/")`, `acc += "/" + part` | Con `D:/` funciona si el almacenamiento es con `/`; con `\` no | 3, 5 |
| `folders.py:22-25` | `d.split("/")` | Idem | 5 |
| `discover.py:163-170` | `os.walk` + `os.path.join` | Devuelven `\` | 3 |
| `discover.py:419` | `str(folder).rstrip("/") + "/"` como prefijo | Con `\` no coincide | 3 |
| `discover.py:508,523` | `folder.rstrip("/")` | Idem | 3 |
| `discover.py:340,517,524` | `LIKE path||'/%'` | Letras/mayúsculas | 2 |
| `api_helpers.py:148-149` (`dir_prefix`) | `crate[4:].rstrip("/") + "/"` | La raíz `D:/` se convertiría en `D:` + `/` correcto; con `\` no | 9 |
| `api_helpers.py:353` | `os.path.basename(crate[4:].rstrip("/"))` | `basename` en Windows acepta `/`; con `D:` solo da vacío | 9 |
| `links.py:50,62-68` | `batea://carpeta/` + ruta; si no empieza con `/` se le antepone | `D:/x` pasa a `/D:/x` | 9 |
| `ai_tools.py:62,248` | `basename/dirname`, `rstrip("/")` | Menor | 9 |
| `recommend.py:125-126` | `os.path.dirname(...)` como contexto de carpeta | Ruta con `\` y con `/` darían carpetas distintas | 3 |
| `anlz.py:67` | `anlz_path.lstrip("/")` | Correcto (ruta relativa a `share`) | solo prueba |
| `api.py:361` | `Path(body.folder).is_absolute()` y `".." in parts` | Correcto con `D:/` | 9 (prueba) |
| `sources/serato.py:318-328` (`_audio_path`) | `root / decoded`, `os.path.normpath` | Devuelve `\` y mezcla con `/` | 3, 8 |
| `sources/serato.py:355,364,374` | `path.startswith("/")`, `Path("/")`, `"/" in filename` | Raíz y formato de ruta de Serato en Windows | 8 |
| `nowplaying_serato.py:74-75,125` | Idem | Idem | 8 |
| `nowplaying_traktor.py:48` | `lower_path.split("/")[:-1]` | Con `\` no encuentra `traktor factory content` | 7 |
| `export_traktor.py:49,56` | `path.split("/")`; `"/:" + …` | Barra invertida | 7 |
| `sources/traktor.py:48-49,70,249` | `strip("/")`, `"/".join`, `split("/:")`, `split("/")` | Formato NML en sí es correcto (usa `/:`), pero el resultado debe convertirse a `D:/...` | 7 |
| `audio_export.py:121-124` | Nombre inválido si lleva `/:\0`; carpeta absoluta | Windows tiene más caracteres prohibidos (`\ * ? " < > |`); con `D:\...` ya sirve `is_absolute` | 9 |
| `frontend/src/components/FoundMusic.tsx:100` | `f.folder.slice(...).split('/')` | OK con `/`; no con `\` | 10 |
| `frontend/src/components/FolderTree.tsx:27` | `path.split('/').pop()` | OK con `/` | 10 |
| `frontend/src/components/Welcome.tsx:169` | `path.split('/')` sobre la ruta que devuelve el selector nativo | El selector devuelve `D:\...`: muestra la ruta entera | 10 |
| `frontend/src/links.ts:23` | `dir:` + valor | Valor `D:/…` | 10 |

### A.3 Comparar y buscar rutas (G3, G5)

| Ubicación | Qué hace | Paso |
|---|---|---|
| `db.py:327-329` | `canon_path` (NFC + `casefold`) | 2 |
| `db.py:286-290` | Conexión SQLite (donde se registra la función) | 2 |
| `rbsync.py:170,203` | `by_path` por `canon_path` (rekordbox ↔ otros) | 2 |
| `cues.py:78,93` | Idem; `Location` del XML | 2, 6 |
| `sources/importer.py:113-134,247` | Cruce por `canon_path` entre programas y sesiones | 2 |
| `sources/serato.py:25,450` | `_path_id`, `_portable_key` | 8 |
| `api_helpers.py:181-186` | `substr(path,1,n)=prefijo` en `tracks` y `found_files` | 2 |
| `discover.py:266` | `path IN (ruta, NFC, NFD)` | 2 |
| `discover.py:345` | `known = {_n(path)…}` | 3 |
| `discover.py:392-393,422,432` | `UPDATE/DELETE … WHERE path=?` | 2 |
| `nowplaying.py:107-112` | `path=?` con NFC/NFD | 2 |
| `analysis.py:552,638` | `WHERE path=?` | 2 |
| `api.py:614` | `path IN (…)` | 2 |
| `nowplaying_traktor.py:101` | Lee `path` de `tracks` (solo texto; el cruce es por título) | — |

### A.4 Unicode (G4)

| Ubicación | Qué hace | Paso |
|---|---|---|
| `discover.py:62-63` (`_n`) | NFC; se usa al guardar en la base (`discover.py:163,170,345,419`) | 3 (en Windows solo separadores y letra) |
| `discover.py:266-267` | Busca NFC y NFD | 2 |
| `api_helpers.py:152-154`, `FileCheck` | `_name_key` NFC + minúsculas | se conserva |
| `nowplaying.py:107` | Prueba NFC y NFD de lo que reporta rekordbox | 2 |
| `sources/traktor.py:62,73-74` | Prueba NFC/NFD con `exists` | se conserva |
| `sources/serato.py:318-328` | Idem | se conserva |

### A.5 URL `file://`, XML, M3U (G6)

| Ubicación | Qué hace | Paso |
|---|---|---|
| `export_rekordbox.py:30-31` | `"file://localhost" + quote(path, safe="/")` | 6 |
| `cues.py:93` | `unquote(Location.replace("file://localhost", ""))` | 6 |
| `sources/serato.py:61-68` (`_uri_path`) | `file:` + `urlsplit`; `unquote(uri.path)` | 8 (`/D:/x` → `D:/x`) |
| `nowplaying_serato.py:65` | `copy.absolute().as_uri()` (arreglado en etapa 1) | ya hecho |
| `export_m3u.py:22` | Escribe `t["path"]` | 9 |
| `export_traktor.py:62-68` (`_entry`) | `LOCATION DIR FILE VOLUME VOLUMEID` | 7 |

### A.6 Prefijos y rutas de programas (G7)

| Ubicación | Qué hace | Paso |
|---|---|---|
| `nowplaying.py:31-34` | Prefijos del sistema ignorados | ya hecho (etapa 1); revisar `/` vs `\` en `startswith` |
| `nowplaying_traktor.py:19` | `prefijos_sistema()` ya trae versión Windows | ya hecho; falta el separador (ver A.2) |
| `api.py:1066-1067`, `anlz.py:67`, `rbsync.py:179,193` | `/PIONEER/…` | solo prueba (paso 6) |

---

## Apéndice B. Los 14 tests saltados y en qué paso vuelven

| Prueba | Archivo | Paso |
|---|---|---|
| `MovedFilesTest`: `local_track_moved`, `rekordbox_copy_row`, `deleted_file`, `unicode_names` (4) | `backend/tests/test_folders_tree.py:71,92,117,135` | 5 |
| `serato3_session_file` y 3 `serato4_*` (4) | `backend/tests/test_nowplaying.py:78,100,111,122` | 8 |
| `legacy_snapshot_tracks_crates_rules_and_history`, `sqlite_snapshot_includes_wal_assets…` (2) | `backend/tests/test_serato.py:112,134` | 8 |
| `manual_file_directory_and_custom_mounts`, `merges_partial_migration_and_preserves_distinct_repeats`, `reads_legacy_sessions_even_if_only_modern_database_remains` (3) | `backend/tests/test_serato.py:192,242,260` | 8 |
| `NmlTests.test_boot_volume_file_comes_back_identical` (1) | `backend/tests/test_export.py:154` | 7 |

Total: 4 + 4 + 2 + 3 + 1 = 14.

## Apéndice C. Fuentes usadas

- pyrekordbox, issue 194 (rekordbox guarda `D:/Music/Track.mp3`, con ambas barras aceptadas): https://github.com/dylanljones/pyrekordbox/issues/194
- Formato `Location` de rekordbox XML en Windows (`file://localhost/C:/…`, dos puntos sin codificar): https://github.com/lvndry/euphoria/pull/8 , https://reklawdbox.com/reference/xml-export/ , https://github.com/tomjaimz/rekordbox-spotify-sync/blob/master/config.js.sample
- Traktor en Windows (`VOLUME="F:"`, clave `F:/:Music/…`): https://forum.djtechtools.com/showthread.php?t=96413 (Traktor 3.2)
- Traktor, rutas relativas al volumen: https://github.com/juanmartin/universal-dj-usb/pull/9
- Serato, rutas relativas a la raíz del disco y sin letra: https://github.com/bvandrc/serato-tools/issues/55 , https://serato.com/forum/discussion/1497653
- Comprobaciones hechas con Python 3.12 en Mac: `ntpath.normcase` no unifica NFC/NFD; `PureWindowsPath.as_posix()` de una ruta UNC da `//servidor/recurso/…`; `os.listdrives` solo existe en Windows.

---

## Correcciones de la revisión y decisiones del usuario

Estas cuatro reglas ganan sobre lo que dice el plan de arriba.

1. **No se envuelven las columnas de ruta en una función SQL.** `db.py` tiene `idx_tracks_path ON tracks(path)`: `WHERE path=?` y `path IN (...)` usan el índice,
   y `batea_clave(path)=?` recorrería toda la tabla (cuadrático en los bucles de búsqueda y análisis). Todas las consultas `WHERE path=?` quedan con el mismo texto.
   En Windows la corrección sale de guardar **una sola forma** de cada ruta (punto 2), así que las búsquedas exactas aciertan. Solo si una ruta llega de afuera en otra forma
   se compara en Python con `rutas.clave`, después de que falle la búsqueda indexada, y solo en Windows. No se registran funciones SQL ni se agregan columnas o tablas
   (el esquema de Mac no cambia; la tabla `discos` de Windows viene después, en el bloque C). Esto reemplaza a `rutas.sql` y `batea_clave` del paso 2 y de la sección 3.1.
2. **Forma guardada en Windows:** `D:/Música/x.mp3`: barras `/`, letra de unidad en mayúscula, sin barra final y sin prefijo `\\?\`. Las rutas de red se guardan `//servidor/recurso/...`.
   Unicode en Windows: se guarda exactamente lo que devolvió el sistema, sin pasar a NFC ni a NFD, porque NTFS y exFAT distinguen las dos formas.
   En Mac todo sigue igual que hoy (por ejemplo `discover._n` pasa a NFC).
3. **Las letras de unidad nunca se escriben a mano en el código.** Batea reconocerá los discos por su número de serie y se adaptará solo a los cambios de letra (bloque C).
   Nada del bloque B supone una letra fija.
4. **`D:` sin barra significa «la carpeta actual en D» en Windows.** Cualquier función que devuelva la raíz de un disco para tocar el disco devuelve `D:/` (`rutas.raiz_disco`).

---

## Bloque C: cambio de letra automático

Decisión del usuario (reemplaza el «solo avisar» de 3.2 y el paso 11): Batea se adapta solo a cualquier disco; las letras nunca las escribimos nosotros.
Si el mismo SSD (mismo número de serie) vuelve con otra letra, Batea arregla su librería sin botón y sin preguntar. Todo esto es solo Windows; en Mac no corre nada de esto.

**Qué hay**
- `plataforma.discos()` → `Disco(raiz, letra, etiqueta, serie, tipo, es_sistema)`. Windows: `GetLogicalDrives` + `GetDriveTypeW` + `GetVolumeInformationW` (ctypes, solo en Windows) con `SetErrorMode(SEM_FAILCRITICALERRORS)`.
  `raiz` siempre `D:/`. Se listan los discos fijos, extraíbles y de red que responden; CD, discos RAM y letras sin raíz no. Los de red no se consultan (pueden tardar) ni entran en la búsqueda automática ni en la vigilancia.
  Externo = todo menos `%SystemDrive%`. Mac: la lista de `/Volumes` de antes (`discover.roots/volumes` salen de ahí, mismo resultado).
- Tabla `discos(serie PK, etiqueta, letra, visto)`, creada solo en Windows (`db.init` → `discos.crear_tabla`). `letra` es la letra bajo la que están las rutas de ese disco en la base.
  Un disco nuevo se anota con su letra de hoy. `leer()` la actualiza al abrir la app (`api.py`) y en cada vuelta del hilo `discover.watch`. `discover.volumes()` en Windows cuenta (letra, serie): cambiar un disco por otro en la misma letra es un cambio.
- Presencia (`api_helpers._volume_mounted` → `discos.presente`): la letra existe (máscara de `GetLogicalDrives`, sin tocar el disco) y, si la letra está en `discos`, el número de serie de hoy es uno de los que la tienen; si no, desconectado.
  Si dos discos recuerdan la misma letra (uno desconectado y otro nuevo), manda el que está conectado: los archivos del desconectado se ven como «falta el archivo» hasta que vuelva (límite de que las rutas lleven la letra).

**La corrección (`discos.corregir`, hilo de `watch`)**
- Cuando un serie recordado con `letra = D:` está hoy en `F:`, hace `db.backup()` (una por disco) y reescribe `D:/…` por `F:/…` en `tracks.path`, `found_files.path` e `ignored_folders.path`,
  pero solo si el archivo o carpeta existe en `F:` (así no se mezclan con las filas de otro disco que tuvo la `D:`) y no existe ya otra fila con esa ruta (no se funde nada ni salta la restricción de unicidad).
  Lo que no está en `F:` queda como estaba. También acompaña `track_quality.path` de esos temas: ese campo se compara con la ruta del tema, y si no cambiara se volvería a medir la calidad de todo el disco.
- Después pone `discos.letra = F:`, limpia el caché de presencia, lo escribe en el log (`Batea.log`) y guarda en `meta` la clave `discos_ultima_correccion` (JSON: `etiqueta`, `de`, `a`, `filas`, `fecha`) para que la pantalla (bloque F) pueda decir «Tu disco X ahora es F:».
- Un solo arreglo a la vez (un candado) y nunca con una importación de rekordbox en curso (`jobs.running("sync")`, la misma regla de `watch`): queda para la vuelta siguiente.
- No se tocan, a propósito: `anlz_dir` y `artwork` (carpetas de datos de rekordbox y la caché de Batea, no están en el disco que se movió) y `track_sources.path_raw` (copia de la ruta tal como la guarda cada programa; se compara con lo que ese programa manda).
- Dos discos que se intercambian las letras se arreglan uno detrás del otro con la misma regla (se reescribe solo lo que existe en la letra nueva).

**Letras viejas que llegan de afuera (`discos.guardar` = `rutas.guardar` + `discos.alinear`)**
- rekordbox o Traktor pueden seguir mandando `D:/x` cuando el disco ya está en `F:`. En las mismas entradas de siempre (`discover._n`, `sources/base.py`, `rbsync.py`, `nowplaying`, `analysis._store`, `main.py`)
  la ruta se guarda como `F:/x` si `D:` no tiene ese disco (no está o tiene otro), el disco que recordaba la `D:` está hoy en `F:`, `F:/x` existe y `D:/x` no.
- Para que siga valiendo después de corregir, la letra vieja queda en `meta` (`discos_viejas`: letra → serie). El mapa vive en memoria (`discos._viejas`); sin letras viejas activas `alinear` devuelve la ruta sin hacer nada.
- `rutas.py` sigue puro y las consultas `WHERE path=?` no cambian (el índice `idx_tracks_path` sigue sirviendo).

---

## Bloque D: rekordbox y Traktor

Pasos 6 y 7 del plan. En macOS todo da lo mismo que antes (pruebas de equivalencia que copian la expresión anterior y los tests de caracterización del bloque A, sin tocar).

**`rutas.py` (funciones puras, el sistema se consulta en cada llamada)**
- `a_location(ruta)` / `desde_location(location)`: Windows `file://localhost/D:/M%C3%BAsica/x.mp3` (`quote(..., safe="/:")`; ruta de red: `file://localhost//servidor/recurso/...`, A VERIFICAR). Al leer se quita la barra delante de `X:`.
- `a_nml(ruta)` -> `(VOLUME, DIR, FILE)`; `desde_nml(volume, relativa)`. Windows: `D:`, `/:Música/:Techno/:`, `x.mp3`. VOLUME `None` quiere decir «disco de arranque» (solo macOS).
- `bajo(base, ruta)` y `es_pioneer(ruta)`: las rutas `/PIONEER/...` de rekordbox contra su carpeta de datos (en Windows también acepta `\`).

**Dónde se usa**
- `export_rekordbox._location` -> `rutas.a_location`. `cues.import_rb_xml` -> `canon_path(discos.guardar(rutas.desde_location(...)))`: la letra vieja de un XML pasa a la de hoy.
- `export_traktor.split_location` -> `rutas.a_nml`; `build` no llama a `boot_volume_name()` en Windows. `sources.traktor.location_to_path` en Windows devuelve `D:/...` sin tocar el disco (la lógica de `/Volumes` y de arranque queda para macOS);
  la ruta sale por `discos.guardar` en `SrcTrack`, como las demás. Un `VOLUME` que no es una letra (un NML hecho en una Mac) se lee en Windows como en macOS.
- `sources.traktor._traktor_folders` usa `plataforma.carpeta_documentos()` (macOS: `~/Documents`; Windows: registro, `User Shell Folders\Personal`, y si falla `%USERPROFILE%\Documents`).
- `nowplaying_traktor._open_audio_files`: en Windows compara con los prefijos del sistema en forma nativa (`\`) y devuelve las rutas con `discos.guardar`.
- `anlz.resolve_dir` y `/api/tracks/{id}/artwork`: `rutas.bajo(config.RB_SHARE, ...)` y `rutas.es_pioneer`.

**Pruebas:** `tests/test_rekordbox_traktor_windows.py` y `NmlTests.test_boot_volume_file_comes_back_identical` (vuelve; quedan 9 saltadas, de Serato).

**Sin comprobar (A VERIFICAR, solo un PC con rekordbox y Traktor):** que rekordbox acepte `Location` con la letra sin codificar y las rutas de red; que Traktor acepte `VOLUME="D:"`/`VOLUMEID="D:"`; rutas de red en NML (no soportadas);
la carpeta Documentos real de Traktor; `/PIONEER/...` y `share` en Windows; prefijos del sistema fijos en `C:\` (`plataforma.prefijos_sistema`).

---

## Bloque F: exportaciones, links e interfaz

Pasos 9 y 10 del plan, más el aviso del cambio de letra del bloque C. En macOS todo da lo mismo que antes (pruebas que copian la expresión anterior; los golden del bloque A no se tocaron).

**Backend (paso 9)**
- `export_m3u.render` escribe `rutas.nativa(path)`: en Windows `D:\Música\x.mp3` (UTF-8, `.m3u8`); en macOS la ruta tal cual.
- `export_common.count_missing` ya sirve con `D:/` (`os.path.exists`); se agregó prueba.
- `setplan._disk_of`: en Windows `Etiqueta (D:)` (`discos.nombre`); el disco del sistema da `None`, y una ruta sin letra se lee como en macOS. macOS: la expresión de siempre.
- `links.parse`: en Windows una ruta que empieza con `D:` ya es completa y no se le antepone `/`. `crate_url` no cambia (la barra doble de Mac, fijada por el bloque A).
- `api_helpers.dir_prefix`: en Windows guarda la ruta (`rutas.guardar`) antes de armar el prefijo (`dir:D:\x\` pasa a `D:/x/`). `crate_track_ids` saca el nombre de la caja del prefijo (misma expresión en macOS).
- `api.folder_refresh`: `Path.is_absolute()` ya sirve con `D:/` (y rechaza `D:` y `\x`); prueba solo en Windows, más la de rutas relativas y `..` en todos.
- `audio_export._target`: en Windows también rechaza `\ * ? " < > |`, caracteres de control y nombres que terminan en punto. macOS: igual que antes.
- `ai_tools._folder`, `ai_tools` (`dir:` -> nombre) y `recommend` (contexto de carpeta) usan `os.path.dirname/basename`, que con `D:/...` dan lo correcto en Windows: no se tocaron; hay prueba.

**Interfaz (paso 10)**
- `frontend/src/rutas.ts`: `partes`, `topOf`, `esCasa`, `esDisco`, `nombreDisco`, `nombreCarpeta`, `nombreElegida` (selector de carpetas: `D:\...` se parte con `/[\\/]/`; una ruta que no empieza con letra o `\\` solo con `/`) y `rutaDeLink`.
  Las rutas de Mac dan lo mismo que el código anterior (`frontend/tests/rutas.test.mjs` copia las expresiones de antes y las compara).
- Se usa en `FoundMusic.tsx`, `TrackPanel.tsx`, `Welcome.tsx`, `FolderTree.tsx` y `links.ts`.
- «Tu Mac» / «Tu PC»: `/api/discover` manda `equipo` (`plataforma.nombre_equipo()`); el ícono de la computadora sale de `esCasa(ruta)`, no de comparar el texto.
  El árbol (`folders.tree`) no cambió: el golden de Mac fija `root: true`, y el árbol no necesita saber cuál es la carpeta personal.
- En Windows el disco aparece como `D:` en la lista de música encontrada y en «D: no está conectado» (la etiqueta del disco solo se ve en el árbol y en los sets).

**Aviso del cambio de letra**
- `discos.aviso()` lee `meta.discos_ultima_correccion` y, si no se había visto, la devuelve y guarda `discos_aviso_visto`. `GET /api/discos/aviso` -> `{"aviso": null | {etiqueta, de, a, filas, fecha, texto}}`.
- La interfaz lo pregunta en el mismo ciclo de 4 s que ya revisa trabajos y links, y lo muestra como un aviso normal (`toast`): «Tu disco «Techno SSD» ahora está en F:. Batea actualizó 12 temas.» (sin etiqueta: «Tu disco ahora está en F:...»; con una sola fila: «1 tema»).
- En macOS `aviso()` devuelve `None` sin mirar la base.

**Pruebas:** `backend/tests/test_exportaciones_windows.py`, `frontend/tests/rutas.test.mjs`, y la expectativa de `test_export.M3uTests` ahora usa `rutas.nativa` (en Windows el M3U lleva `\`). En Windows CI, el M3U de archivos reales trae las rutas nativas y los archivos existen.
Siguen saltadas 9 pruebas, todas de Serato (bloque E).

---

## Bloque E: Serato

Paso 8 del plan, y el último de la etapa 2. En macOS todo da lo mismo que antes (pruebas que copian la expresión anterior; los golden del bloque A y sus fixtures no se tocaron).

**Qué se confirmó y qué no** (detalle y fuentes en `docs/windows.md`, «Suposiciones sin comprobar»)
- Confirmado: la `_Serato_` del disco del sistema está en la carpeta Música del usuario y Serato crea otra en la raíz de cada disco externo ([ayuda de Serato](https://support.serato.com/hc/en-us/articles/204022904));
  las rutas de las cajas son relativas a la raíz de su disco y sin letra ([serato-tools #55](https://github.com/bvandrc/serato-tools/issues/55)).
- A VERIFICAR: dónde está `master.sqlite` de Serato DJ Pro 4/5 en Windows (tres lugares posibles), qué barra usan las rutas, la forma de `location.sqlite` / `history_entry` / `connection.database_uri` y las sesiones del historial.

**Código**
- `plataforma.carpeta_musica()` (registro `My Music`, como `carpeta_documentos`) y `plataforma.serato_soportes()` (lugares de la librería nueva; en macOS uno solo).
- `SeratoSource`: `music` (carpeta Música) y `boot` (la raíz del sistema; en Windows, el disco de la carpeta Música). `_unidades()` da (raíz, carpeta) de cada disco: en Windows sale de `plataforma.discos()` (sin los de red) y con `volumes=` es un directorio con una carpeta por letra (`Z` es `Z:`);
  en macOS son los `/Volumes` de siempre. Con una carpeta indicada a mano (`BATEA_SERATO_DIR`) la raíz es la del disco donde está la carpeta.
- `_audio_path` en Windows (`_audio_path_windows`): relativa -> `<raíz>/<ruta>` con `/` y `\`, `normpath`, y sale por `discos.guardar`; sin NFC ni NFD. `_uri_path`: `file:///D:/x` -> `D:/x`. `_Library.volume`: la letra.
  `_volume_roots(db, boot)` recibe la raíz del sistema (antes `/`) y acepta rutas con letra. `nowplaying_serato` usa lo mismo (`boot`, `_file_reference`, `SeratoSource().music`).
- Cambia el resultado en macOS: nada. `_MUSIC` (`Music/_Serato_`) sigue para reconocer la carpeta personal a partir de una ruta indicada; `home / _MUSIC` es ahora `music / "_Serato_"`, que en macOS es lo mismo.

**Pruebas**: las 9 vuelven (ver `docs/windows.md`); `tests/test_serato_windows.py` agrega las tablas de rutas, la letra vieja, bibliotecas del sistema y externas, equivalencia con macOS y una biblioteca mínima con archivos reales.
Las `fixtures/serato/build.py` aceptan la `database_uri` y la ruta del disco externo como parámetros (los valores de macOS son los de antes).
