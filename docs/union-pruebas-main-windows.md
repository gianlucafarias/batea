# Unión de Batea Pruebas, main y Windows

Todo el trabajo queda en una sola rama (`windows`), para armar con ella la versión de Mac y la de Windows.

Regla general: en la interfaz, los textos y el diseño gana Batea Pruebas (la interfaz simple que ya aprobaste).
De main entra todo lo publicado que Pruebas no tenía: 0.5.1, el armado de instaladores en GitHub Actions y sus pruebas.
No se tocó ninguna versión: `VERSION`, `MIN_VERSION` y `update.json` son los de main (0.5.1).

## Archivos que chocaron, uno por uno

### Versiones, documentos y flujos de trabajo
- `VERSION`, `MIN_VERSION`, `update.json`: los de main (0.5.1). Pruebas tenía 0.5.0.
- `CHANGELOG.md`: el de main (con 0.5.1) y, arriba, la sección «Sin publicar» de Pruebas.
- `README.md`: el texto de main (en el párrafo «Gráfico de la caja» dice «Ver gráfico»; en la interfaz nueva el botón es solo el ícono del gráfico).
- `RELEASING.md`: el de main (incluye la revisión con `check_bundle.py` de cada `.dmg`).
- `.github/workflows/release.yml`: el de main (corre las pruebas antes de armar, Python 3.12).
- `.github/workflows/tests.yml`: nuevo, de main. `tests-windows.yml` sigue igual.

### Backend
- `analysis.py`: gana Pruebas (análisis versión 5 con la línea de tiempo y wave2). Del BPM nuevo de main (`tempo.py`) ya estaba todo en Pruebas.
- `api.py`: gana Pruebas. Main agregaba «reanalizar los de la versión vieja» de una vez; Pruebas lo reemplazó por el reanálisis de a poco (`/api/analyze/gradual`). Lo demás de 0.5.0 (gráfico, estadísticas de sesiones, temas puente) ya estaba.
- `db.py`: gana Pruebas. Escala de energía 5 (la de main era 3, así que quien venga de 0.5.x se migra solo) y las columnas de la línea de tiempo.
- `features.py`: gana Pruebas, la misma razón que `db.py` (energía continua 1 a 10).
- `rbsync.py`: gana Pruebas; solo cambiaba un comentario sobre la energía.
- `tests/test_set_chart.py`: gana Pruebas, que tiene las mismas pruebas de main y algunas más.
- Entran sin choque, de main: `nowplaying.py` y `sources/registry.py` (avisan en el registro si un lector no carga), `selftest.py` (prueba de los módulos que se cargan aparte), `tests/test_packaging.py`, `scripts/check_bundle.py` y `scripts/make_dist.sh` (con `PYTHONPATH` y los `--hidden-import`).

### Interfaz (frontend)
- `App.tsx`, `Sidebar.tsx`, `Home.tsx`, `Welcome.tsx`, `WelcomeArt.tsx`, `Tour.tsx`, `Tagger.tsx`, `Prefs.tsx`, `bits.tsx`, `CamelotWheel.tsx`, `MapView.tsx`, `store.ts`, `types.ts`: gana Pruebas (cabeceras con chips, íconos, tarjeta de errores, «Toda la colección» arriba, textos sin voseo).
- `CrateView.tsx`, `SetChart.tsx`, `SessionsStats.tsx`, `setAnalysis.ts`: gana Pruebas (vistas como control segmentado, gráfico con avisos más legibles, tema puente y reemplazo con ícono). Es la misma función de main, más nueva.
- `MixLab.tsx`, `mixlab/useMixAudio.ts`, `mixlab/stretch.ts`: gana Pruebas. El master tempo, el tempo y tono por bandeja y «Sync» de main ya estaban, con el cambio de B sin sync que sale en el primer commit de esta rama.
- `Inbox.tsx`: gana Pruebas (reanálisis de a poco en vez del botón «Mejoramos el análisis de BPM»; el texto largo sobre el tono se acortó).
- `api.ts`: gana Pruebas (trae calidad y reanálisis gradual; no usa `reanalyzeOutdated` ni `analyzeFound`).
- `styles.css`: gana Pruebas, y se conserva `.rec-hint` de main.
- `TrackPanel.tsx`: gana Pruebas, pero se agrega de main la línea «BPM: … · Tono: …» (de dónde sale cada dato) y el texto de ayuda sobre las sugerencias, que Pruebas no tenía.

## Cosas de main que Pruebas ya tenía de otra forma
- Gráfico de la caja, estadísticas de sesiones, master tempo, BPM nuevo, tonalidad Camelot/clásica/Open Key, recorrido guiado: todo estaba en Pruebas, más nuevo.
- Reanalizar los temas de la versión vieja: Pruebas lo hace de a poco (`gradual`).
- El tono estimado con el detector anterior se recalcula (`key_ver`): está en las dos.

## Reglas de Windows aplicadas al código que viene de main
- `tests/test_packaging.py` abría archivos de texto sin `encoding`; ahora todo es UTF-8, también los procesos que lanza.
- El resto del código nuevo de main (`nowplaying.py`, `registry.py`, `selftest.py`, `check_bundle.py`) no usa rutas ni llamadas propias de un sistema.

## Pruebas doradas de Mac
Ninguna cambió: `test_mac_caracterizacion.py` y `fixtures/mac/` pasan igual que antes de la unión.
