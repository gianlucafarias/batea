# Plan: «Crear set» desde una batea

Estado: PLAN, sin código. Fecha: 2026-11-27.

## Qué pide el usuario

Un botón «Crear set» en una batea que:

1. Toma el orden que le dio el usuario a la batea (orden propio de la caja / `crate_order` / secuencia real de una sesión del historial), nunca el orden de una columna de la lista.
2. Para cada par seguido A→B usa la mezcla guardada en «Probar la mezcla» si existe (`mix_settings`, par dirigido). Si no existe, el programa la arma solo a partir de cues, intro/outro y grilla.
3. Reproduce la batea entera como un set continuo.
4. Tiene una interfaz nueva donde se ve cómo avanza el set y se puede retroceder, editar una mezcla, marcar dónde entra el próximo tema, cambiar el largo en compases, etc.

## Lo que hay hoy (medido en el código y en una copia de la base real)

- **Mezclas guardadas**: tabla `mix_settings(a, b, data)` con `SavedMix` (`mixBar` compás de A donde entra B, `startBar` compás de B desde donde arranca, `nudge` fase en s, `style` bass|blend|cut, `length` compases, `automation` 7 curvas (crossfader + EQ 3 bandas por deck, en compases desde la entrada), `tune` tempo/tono/sync). En la librería real hay **15 mezclas guardadas**. Endpoints `GET/PUT /api/mixes/{a}/{b}`; `POST /api/set/transitions` ya dice por par si hay mezcla guardada.
- **Motor de mezcla**: `mixlab/useMixAudio.ts` = 2 decks fijos, Web Audio, cada tema decodificado entero (~150 MB por tema de 7 min), estirado sin cambiar el tono con WSOLA en un worker (`stretch.ts`, factor fijo por tema), EQ con biquads, curvas evaluadas por frame. `model.ts` tiene `makeTiming`, `defaultEntry`, `playbackRate` (½/2× incluidos).
- **Cues reales**: 6.392 temas tienen cues de rekordbox, pero **el 93 % tiene un solo memory cue y está en el compás 0** (el «primer beat» automático). Casi nadie tiene cues de entrada/salida marcados; los comentarios de cue son casi todos nombres sueltos («GUAYA», «ACÀ CAMBIAR», «ENTRA EN ESTE»: muy pocos). Cues propios de Batea (`user_cues`): 1 tema.
- **Estructura analizada**: `intro_bars` / `outro_bars` / `breaks` existen en el 98,5 % de los temas (salen de las curvas ANLZ o del análisis propio). Mediana de outro ≈ 8 compases, intro ≈ 16. No hay frases de rekordbox (PSSI): 0 de 200 temas muestreados las tienen.
- **Grilla**: `/api/tracks/{id}/grid` (ANLZ de rekordbox o grilla propia del editor de cues). Los temas locales sin grilla tienen downbeats aproximados.
- **Orden**: `crate_tracks.position` (cajas propias), `crate_order` (playlists de rekordbox reordenadas en Batea), `session_plays` (sesiones del historial, con repeticiones). `SetChart` ya lee este orden real.

Conclusión práctica: en esta librería la «mezcla automática según cues» va a depender sobre todo de **intro/outro + grilla + la banda de graves de la waveform**, no de cues. Los cues se usan cuando existen (y con nombre reconocible tienen prioridad), pero no alcanzan solos.

## Cómo lo hacen otros (investigación corta)

- **Mixxx 2.3+**: cada tema tiene sección de intro (inicio/fin) y de outro (inicio/fin). El Auto DJ compara el outro del saliente con el intro del entrante y por defecto usa el más corto como duración del fundido; modos «Full Intro + Outro» y «Fade at outro start». Fuente: mixxx.org/news/2020-07-09-intro-outro-sections, github.com/mixxxdj/mixxx/pull/2103.
- **djay (Automix AI)**: detecta intro/outro con un modelo entrenado con sets reales, calcula el largo del fundido y aplica EQ/filtros; respeta marcadores de inicio/fin si el usuario los puso. Tempo: «Sync» (BPM constante en todo el set) o «Sync + Tempo blend» (el tempo se va acomodando de un tema al otro). Fuente: help.algoriddim.com/user-manual/djay-pro-mac/mixing-basics/automix.

Tomamos de ahí: secciones intro/outro como base, «la más corta manda», respetar marcas del usuario por encima de todo, y dos formas de manejar el tempo.

## Propuesta

### 1. Entrada

- Botón **«Crear set»** en la barra de la batea (al lado de «Ver gráfico»), y en el menú de la tarjeta.
- Vale para cajas propias, playlists de rekordbox y sesiones del historial (recrear una fecha que tocaste). El orden se edita solo donde hoy ya se puede reordenar; en las demás aparece «Hacer una copia editable», como en el gráfico.

### 2. La mezcla de cada par (prioridad)

1. **Guardada** (`mix_settings` A→B): se usa tal cual (entrada, arranque, fase, curvas, estilo, largo).
2. **Editada en este set** (lo que el usuario toque en el set se guarda en `mix_settings`, así el laboratorio y el set comparten las mezclas).
3. **Automática**: se calcula al abrir el set, no se guarda sola (se guarda si el usuario la toca o aprieta «Fijar»).

Cada transición muestra de dónde salió: «Guardada», «Editada», «Automática · confianza alta/media/baja» con el porqué en una línea («outro de 32 c, intro de 16 c, tonos vecinos»).

### 3. Mezcla automática (algoritmo, en `backend/batea/automix.py`, con tests)

Entradas por tema: grilla (downbeats), duración, intro/outro en compases, breaks, banda de graves por compás (de la waveform que ya existe), cues (rekordbox, propios), BPM, tono.

1. **Punto de arranque de B** (`startBar`): cue con nombre de entrada («in», «entra», «empezá», «mix in»…) → si no, hot cue A / memory cue si no está en el compás 0 → si no, compás 0 de la grilla.
2. **Salida de A**: cue con nombre de salida («out», «cambiar», «mix out», «hasta acá»…) → si no, inicio del outro (`duración − outro_bars`) → si el outro es muy corto (< 8 c), el último cambio de frase de 16 c antes del final que no caiga en un break.
3. **Largo**: el más corto entre outro de A e intro de B (como Mixxx), redondeado a 8/16/32, mínimo 8, máximo 64. Para techno el valor por defecto si faltan datos es 16.
4. **Alinear**: el final del intro de B cae sobre el final de la mezcla, y todo en frase: `mixBar` múltiplo de 8 contado desde el primer downbeat de A.
5. **Estilo**: si B entra con graves fuertes en el intro (banda baja) o A sale con graves → «Cambio de graves». Si los dos entran/salen sin graves (solo percusión) → «Fundido». Si la diferencia de BPM pasa la tolerancia (≈ 6 %, sin contar ½/2×) o no hay grilla confiable → «Corte» en cambio de frase, marcado como «revisar».
6. **Tonos chocados**: no se toca el tono solo; se acorta la mezcla a 8 c y se marca «tonos chocan».
7. **Confianza**: alta (grilla de rekordbox + intro/outro ≥ 8 c + BPM y tono bien), media, baja (grilla aproximada, sin intro/outro, salto de BPM). La baja se pinta distinto en la línea de tiempo.

Las curvas salen de `automation.preset(style, bars)`, igual que el laboratorio.

### 4. Tempo del set (decisión del usuario)

El laboratorio pone B al tempo de A. En una cadena de 20 temas eso deja todo el set al BPM del primer tema. Opciones:

- **A. Cada tema a su BPM (propuesta por defecto)**: durante la mezcla B va al tempo de A; cuando A termina, B vuelve a su BPM de a poco en N compases (16 por defecto). Es lo que hace un DJ que sube de 138 a 145 en la noche. Se puede hacer con el WSOLA actual renderizando cada tema con una curva de tempo (estirado con factor variable, sin streaming), así que no hace falta otro motor.
- **B. Un BPM para todo el set**: todos los temas estirados a un BPM elegido. Más simple, ya funciona con el estirado de factor fijo. Se ve como «Tempo del set: 140».
- **C. Como lo armé en el laboratorio**: usa el `tune` guardado de cada mezcla; donde no hay, cae en A.

Siempre con master tempo (regla del proyecto: ningún cambio de tempo cambia el tono, salvo que el usuario apague «Master tempo»).

### 5. Motor (frontend)

- `SetEngine` nuevo (no se toca el `useMixAudio` del laboratorio salvo para sacar funciones comunes a `mixlab/model.ts` / `automation.ts`). Reloj único del set: cada tema tiene inicio y fin en segundos del set, calculados encadenando las transiciones.
- Dos canales (como deck 1/2) que se alternan: el saliente y el entrante; reutiliza la cadena EQ + nivel del laboratorio.
- **Memoria (Mac de 8 GB)**: nunca más de 2–3 temas decodificados. Ventana = tema actual + siguiente (se prepara apenas arranca el actual). Al retroceder o saltar lejos se decodifica de nuevo (1–3 s con «Preparando…»). Se guarda solo el buffer estirado, el original se suelta. Límite duro: ~600 MB de audio en memoria.
- Saltar a cualquier punto del set: buscar en qué tema cae, preparar ese y el siguiente, arrancar.

### 6. Interfaz nueva (vista completa «Set», no un popup)

```
┌───────────────────────────────────────────────────────────────────────┐
│ ← Batea «COSO BCN»   Set · 14 temas · 1:32:10   Tempo: cada tema ▾   │
├───────────────────────────────────────────────────────────────────────┤
│ LÍNEA DEL SET (todo el set, zoom con rueda)                           │
│ [ 1 ███████]                                                          │
│          [▓▓ 2 ██████████]          ▓▓ = zona de mezcla               │
│                       [▓▓ 3 ████████]   verde guardada / ámbar auto   │
│                  ▲ cabezal                rojo = revisar              │
├───────────────────────────────────────────────────────────────────────┤
│ AHORA (zoom ±16 c alrededor del cabezal, grilla y cues)               │
│  Saliente  2 · Artista – Tema   140 BPM 8A   ████████▒▒▒▒             │
│  Entrante  3 · Artista – Tema   140→142      ░░░░▒▒▒▒████             │
│  curvas de la transición (crossfader / graves) como en el lab         │
├───────────────────────────────────────────────────────────────────────┤
│ ⏮ mezcla ant.  ◀ 8c  ▶ / ❚❚  8c ▶  mezcla sig. ⏭   ⟳ repetir mezcla │
│ 32:14 / 1:32:10      próxima mezcla en 24 c                          │
├───────────────────────────────────────────────────────────────────────┤
│ TRANSICIÓN 2 → 3   Automática · confianza media (outro 8c, intro 32c) │
│ Entra en c. 96 de A · arranca en c. 0 de B · [8][16][32][64] compases │
│ Estilo [Graves][Fundido][Corte]   [Que entre acá (M)] [Editar mezcla] │
│ [Fijar como mezcla]  [Volver a automática]                            │
└───────────────────────────────────────────────────────────────────────┘
```

- **Línea del set**: cada tema es un bloque con su waveform; la zona de mezcla se superpone y se pinta según de dónde salió (guardada / automática / revisar). Click = ir ahí. Arrastrar un bloque = reordenar (solo donde se puede).
- **Ahora**: los dos temas que suenan, alineados en compases, con grilla, cues y las curvas de la transición en curso.
- **Transporte**: play/pausa, ±8 compases, mezcla anterior/siguiente (salta a 8 c antes de la mezcla), repetir la mezcla actual en loop para escucharla varias veces.
- **Panel de la transición**: largo en compases (chips), estilo, «Que entre acá» (tecla M: mientras suena A, el próximo tema entra en el compás más cercano; con Shift, en el próximo cambio de frase de 8 c), mover entrada ±1 compás / ±1 frase, «Editar mezcla» abre el laboratorio actual con A y B y el tempo que trae A en el set; al volver, el set se recalcula.
- Atajos: espacio, ←/→ compases, ⇧←/⇧→ mezcla anterior/siguiente, M que entre acá, E editar, L repetir mezcla, 1–4 largo.
- Se reutilizan los estilos actuales (motion, hover que se desliza, naranja del menú), y el `SetChart` puede mostrarse como franja de energía debajo de la línea del set.

### 7. Guardado

- Las transiciones viven en `mix_settings` (compartidas con el laboratorio). Nada nuevo en la base para eso.
- Tabla nueva solo para lo propio del set: `set_prefs(crate_id PK, data JSON)` con modo de tempo, BPM fijo, último punto escuchado. Migración aditiva.

## Fases

1. **Backend**: `automix.py` + `GET /api/set/{crate_id}/plan` (orden real, por par: guardada o automática con razones y confianza, datos de grilla/intro/outro/graves). Tests con temas sintéticos.
2. **Motor**: `SetEngine` con ventana de 2 temas, reloj del set, saltos, curvas; tempo modo B (fijo) primero porque usa el estirado actual, después modo A (curva de tempo).
3. **Vista Set**: línea del set, «Ahora», transporte, panel de transición.
4. **Edición**: que entre acá, largo, estilo, fijar/volver a automática, abrir el laboratorio y volver.
5. **Después (no ahora)**: exportar el set a un archivo de audio, paso del tour, herramienta MCP «ver_set», exportar el orden a rekordbox.

Pruebas: backend con unittest; frontend headless (puppeteer + copia de la base en :8766), sin abrir ventanas. Lo que no se puede verificar sin ventana real (audio en WKWebView) se dice.

## Pros y contras

Pros
- Reusa casi todo: mezclas guardadas, curvas, EQ, estirado, grilla, orden real, gráfico del set.
- Las mezclas se comparten entre laboratorio y set: armar el set también arma mezclas reutilizables.
- Funciona aunque no haya cues (que es el caso real de esta librería).

Contras / riesgos
- **Memoria**: es la parte más delicada en la Mac de 8 GB. Si la ventana de 2 temas no alcanza, hay que bajar a estirar por bloques.
- **Calidad de la mezcla automática**: con outro mediano de 8 c y sin frases de rekordbox, va a errar en temas con estructura rara; fuera del techno (cumbia, reggaetón, saltos de BPM grandes) va a caer mucho en «Corte». Por eso la confianza visible y «revisar».
- **Modo de tempo A** (volver al BPM propio) necesita estirado con factor variable: nuevo y hay que probarlo de oído.
- El audio real en WKWebView no se puede verificar headless.
- Es una vista grande: varias tandas de trabajo.

## Alternativas

- **Solo escuchar las mezclas** (sin set continuo): reproduce de cada par los 16 c antes, la mezcla y 16 c después, y salta al siguiente. Mucho más barato y liviano en memoria; sirve para revisar rápido. Se puede ofrecer como un modo dentro de la vista Set («Solo las mezclas»).
- **Renderizar el set entero a un archivo y reproducirlo**: tiempos perfectos y reproducción simple, pero cada edición obliga a re-renderizar y una hora en WAV ocupa ~600 MB (el disco está casi lleno). Descartado como forma principal; queda como «Exportar set» más adelante.

## Decisiones para el usuario

1. Modo de tempo por defecto: A (cada tema a su BPM, propuesta), B (un BPM fijo) o C (como en el laboratorio).
2. ¿Las mezclas automáticas se guardan solas o solo cuando las tocás / «Fijar»? (propuesta: solo al tocar).
3. «Que entre acá»: ¿al compás más cercano (propuesta) o al próximo cambio de frase?
4. ¿Crear set también en playlists de rekordbox y sesiones del historial, o solo en cajas propias?
5. ¿Arrancamos por todo el plan o por la alternativa «Solo las mezclas» primero?

## Revisiones (2026-11-27, Codex gpt-6.2-sol + Sonnet 5.5, solo lectura)

Coinciden en:
- Tempo: empezar con BPM fijo (modo B); la vuelta al BPM propio (modo A) después, cuando el WSOLA con factor variable esté probado. Sacar el modo C: el `tune` guardado supone que A va a su propio tempo.
- Una mezcla automática nunca pisa una guardada; se guarda solo con «Fijar» y se confirma al reemplazar una existente.
- «Que entre acá» al compás más cercano, con aviso y deshacer.
- El orden tiene que salir de una sola función del backend, sin filtros ni universo, con un id por aparición (las sesiones repiten temas; hoy `/api/set/transitions` y `PUT /api/mixes` rechazan A→A y la copia de una sesión pierde repeticiones).
- `/api/set/transitions` solo dice si hay mezcla guardada: el endpoint del plan tiene que devolver la mezcla entera.
- Teclas: `M` y espacio ya son globales (App.tsx:114-126); la vista Set necesita su propia bandera. Esc para salir y qué pasa con la música al salir.
- Faltan estados: tema offline o sin grilla, preparación lenta, B no listo a tiempo, caja vacía o de 1 tema.
- No dibujar 20 waveforms: franja fina para el set entero + zoom de lo que suena. Reordenar en la lista o el gráfico, no en la línea.

Codex agrega (motor):
- Memoria: 2 buffers listos ≈ 308 MiB, pero preparar el siguiente con el código actual puede llegar a ~690 MiB de pico (original + copia + mono + salida). Serializar la preparación, limitar bytes en vuelo y medir en WKWebView.
- Programar fuentes y curvas por adelantado en Web Audio (hoy EQ y niveles van por requestAnimationFrame).
- Validar la cadena: B→C no puede empezar antes de que A se haya ido. `fadeEnd` se calcula pero el motor no lo usa.
- Los datos de estructura son más pobres: `breaks` es un conteo, intro/outro son estimaciones de densidad y `waveform.low` es una proporción por columna.
- Un hot cue A genérico puede ser un drop, no una entrada.
- Mezcla guardada en el set: conservar compases y curvas, pasar `nudge` a tiempo del set, recalcular la velocidad de B con sync.

Sonnet agrega (DJ):
- Un mínimo de 8 compases es corto para cambiar graves en techno: 16 por defecto y avisar si el outro dura menos.
- Tolerancia de BPM 3–4 % en vez de 6 %.
- Con tonos chocados, cortar los graves rápido.

Difieren en la primera fase: Sonnet propone «Solo las mezclas» primero, para probar de oído la mezcla automática sin motor nuevo. Codex propone un set continuo A→B→C con BPM fijo, y usar «Solo las mezclas» como prueba interna.

---

# Etapa 2: set continuo, adelantar en cualquier parte, duración y exportar audio (PLAN, 2026-11-27)

Pedido del usuario tras probar la etapa 1: «la reproducción no es intuitiva, no se puede adelantar; en cualquier parte que se toca debería adelantarse el track o la mezcla. Mostrar duración completa y exportar a audio (mp3, wav, aiff, etc)».

Hoy (etapa 1) cada transición es un reproductor aparte (`SetPlayer` monta `useMixAudio` para un par), con pausa entre mezclas y una barrita que solo cubre ±16 c de la mezcla. No existe un «tiempo del set», así que no hay dónde tocar para saltar ni una duración total real.

## 1. Motor continuo (`components/set/setEngine.ts`, clase sin React)

- **Un solo AudioContext para todo el set**, creado con el primer Play (gesto del usuario). Resuelve también el riesgo de WKWebView: avanzar sin gesto.
- **Tiempo del set**: con BPM fijo S, cada tema va a velocidad `S / bpm` (con ½/2× como en `playbackRate`), estirado sin cambiar el tono (WSOLA actual, factor fijo). Se encadena así: el compás `mixBar` de A (en tiempo del set) coincide con `startBar` de B (+ `nudge`). Resultado: cada aparición tiene `inicio` y `fin` en segundos del set, más un mapa ida y vuelta entre segundos del set y segundos del tema. **Duración total = fin del último tema.**
- **BPM del set**: por defecto la mediana de los BPM del set, redondeada; se cambia en la cabecera (−/+ y escribir). Un tema que tenga que moverse más de ±8 % se marca («muy estirado»).
- **Ventana de memoria**: suenan como mucho 2 temas, y se prepara 1 más (el siguiente). La preparación va de a uno (decodificar → estirar → soltar el original). Al saltar lejos se preparan los temas de ese punto («Preparando…» 1–3 s) y se sueltan los demás. Hay un tope de bytes en vuelo.
- **Curvas programadas**: crossfader y EQ de cada transición se compilan a eventos de `AudioParam` (rampas por punto, y la ley del crossfader muestreada) en vez de actualizarse por frame. **Las mismas curvas sirven para reproducir y para exportar, así suena igual.**
- **Tono guardado** (`tune.keyB`): se respeta el del par donde entra el tema; el `keyA` de una mezcla guardada solo se aplica si es el primer tema. El tempo guardado se ignora en modo BPM fijo, y la UI lo avisa en esa mezcla.
- **Repetidos seguidos / sin audio**: el tema repetido suena una vez sola y el tema sin audio se saltea (la mezcla queda entre el anterior y el siguiente, recalculada automática). Se avisa en la lista.
- **Limitador suave en el master** (DynamicsCompressor, umbral −1 dB, ratio alto, ataque corto), igual en vivo y al exportar, para que el cambio de graves no sature.

## 2. Interfaz: tocar en cualquier parte

- **Línea del set (arriba)**: los temas como bloques ubicados en tiempo real del set (se solapan en las mezclas), con la forma de la waveform en baja resolución (una sola tira con el color de cada tema, no 20 waveforms detalladas). **Click o arrastre en cualquier punto = el set salta ahí.** Al pasar el mouse se ve «32:14 · Tema X» y en las mezclas «Mezcla 7 → 8».
- **«Ahora» (centro)**: waveform detallada de lo que suena (el saliente arriba, el entrante abajo durante una mezcla), con grilla, cues, zona de mezcla y cabezal fijo en el medio. **Click en cualquier parte = salta ahí**; la rueda y el arrastre mueven como en el laboratorio.
- **Lista de transiciones**: click en una fila = salta a 16 c antes de esa mezcla y la selecciona. El panel de la derecha sigue la mezcla más cercana al cabezal salvo que la hayas elegido a mano.
- **Transporte**: play/pausa, −16/−4/+4/+16 compases, mezcla anterior/siguiente, **tiempo transcurrido / duración total** (ej. `32:14 / 1:32:10`), tiempo que falta para la próxima mezcla, BPM del set.
- **Modo «Solo las mezclas»** (lo de la etapa 1) queda como un interruptor: cuando termina una mezcla salta a 16 c antes de la próxima.
- Las ediciones (entrada, largo, estilo, «Que entre acá») recalculan los tiempos siguientes sin cortar el audio que suena. El cabezal queda anclado al tema y compás actuales.

## 3. Exportar a audio

- **Botón «Exportar audio»** en la cabecera del set → diálogo:
  - Formatos: **WAV**, **AIFF** (16 o 24 bit), **FLAC**, **MP3 320 kbps** y, opcional, **AAC/M4A 256 kbps**.
  - Frecuencia de muestreo 44,1 kHz (por defecto) o 48 kHz.
  - Rango: set entero, o desde/hasta un tema.
  - Opción **«Lista de temas con tiempos»** (.txt al lado, formato `00:00 Artista – Título`, útil para SoundCloud/Mixcloud) y .cue opcional.
- **Render**: en el frontend con `OfflineAudioContext`, usando EXACTAMENTE el motor de reproducción (mismas curvas, EQ, estirado y limitador). Va por tramos (un tema + su mezcla de salida) para no tener el set entero en memoria. Cada tramo tiene un pre-roll que se descarta, así el estado de los filtros no hace clicks en los cortes, y los cortes caen donde suena un solo tema con EQ plana.
- **Escritura**: cada tramo se manda en bloques al backend (`POST /api/set/export/{job}/chunk`), que escribe de corrido con `soundfile` (libsndfile 1.2.2 ya en el proyecto escribe WAV/AIFF/FLAC/MP3). No queda un WAV temporal gigante: se escribe directo el formato final. AAC/M4A se hace al final con `afconvert` (viene con macOS) desde un WAV temporal; es el único formato que ocupa espacio extra.
- **Dónde**: `~/Music/Batea/Sets/<Batea> <fecha>.<ext>` + botón «Mostrar en Finder». Etiquetas: título = nombre de la batea, artista = el que elija el usuario (por defecto vacío).
- **Progreso**: «Exportando… 34 % · tema 7 de 20», con Cancelar (borra el archivo a medias). Mientras exporta no se reproduce (un trabajo pesado a la vez). Antes de empezar se revisa el espacio libre: se estima el tamaño y se avisa si no entra.
- Temas sin audio: se listan antes de exportar («se van a saltear»).

## Fases

1. Motor continuo + tiempo del set + duración total (tests de la cuenta del tiempo del set en TS, sin audio).
2. UI de tocar en cualquier parte (línea del set, «Ahora» clickeable, lista que salta, transporte con tiempos).
3. Exportar (diálogo, render por tramos, endpoint de escritura, formatos, lista de temas, progreso/cancelar).

## Pros, contras y riesgos

- Pro: una sola forma de sonar (lo que escuchás es lo que se exporta). Reusa estirado, curvas y EQ.
- Riesgo: **memoria** en la Mac de 8 GB (dos temas sonando + uno preparándose ≈ 450–700 MB de pico). Se mide en Chrome sin ventana; en WKWebView no se puede medir sin abrir la app.
- Riesgo: **pasar las curvas a eventos de AudioParam** cambia cómo se aplica la automatización respecto al laboratorio (hoy va por frame). El laboratorio no se toca, pero el set podría sonar levemente distinto del lab en los bordes de las curvas.
- Riesgo: **MP3 en la app empaquetada**: hay que confirmar que el libsndfile que mete PyInstaller (arm64 e Intel) trae el codificador MP3 (agregar a `check_bundle.py`).
- Riesgo: el BPM fijo estira mucho los temas lejos de la mediana. Es la decisión de la etapa 1; la vuelta al BPM propio sigue para después.
- Contra: es trabajo grande (3 fases). El export de una hora tarda aprox. 1–3 min y usa bastante CPU.

## Decisiones para el usuario

1. BPM del set por defecto: **mediana del set** (propuesta), el del primer tema, o lo elegís siempre.
2. Click en una fila de la lista: **salta a 16 c antes de la mezcla** (propuesta) o solo la selecciona.
3. Formatos: WAV/AIFF/FLAC/MP3 320 seguro. ¿Sumamos AAC/M4A?
4. Limitador suave en el master (vivo y export): **sí** (propuesta) o sonido crudo.
5. Lista de temas con tiempos al lado del audio: **sí** (propuesta).

## Revisiones de la etapa 2 (Sonnet ×2; Codex sin cuota)

UX:
- Regla del panel: sigue al cabezal mientras suena; si elegís una mezcla a mano queda «Fijado · Seguir»; al editar se ancla solo.
- Click (salta) distinto de arrastre (scrub, más de 4 px; salta al soltar).
- Saltar lejos: el cabezal se mueve al instante, «Preparando…» en el transporte, reanuda solo si estaba sonando; el último click gana, sin cola.
- La línea del set necesita marcas de mezcla clickeables más anchas que su duración real y zoom (+/−, rueda, «acercar a la mezcla actual»).
- Atajos: Inicio/Fin y `,`/`.` mezcla anterior/siguiente; ayuda con los atajos.
- Editar mientras suena: lo que ya suena queda fijo; la edición se aplica al rearmar, avisando.
- Export:
  - reusar el ExportDialog;
  - nombre y carpeta elegibles;
  - perfiles «Para subir / Para el auto / Para masterizar»;
  - tamaño y duración estimados;
  - avisar que todo va al BPM del set y listar los temas muy estirados;
  - Play bloqueado con mensaje mientras exporta;
  - sin AAC ni .cue en la primera versión.

Motor/export:
- `nudge` / `speedA` en tiempo del set; BPM efectivo de cada tema = ajuste lineal de sus downbeats, no `g.bpm`; elección ½/1/2 por tema respecto de S.
- Si un tema salteado rompe un par guardado, ese par nuevo se recalcula con automix.
- Memoria real: ~1 GB con dos temas sonando estirados. Bajar copias: soltar el original tras el slice, `mono` al vuelo en el WSOLA, no estirar si el factor es <0,5 %, preparar solo la región usada. Medir.
- 3 strips de canal rotando (no 2).
- Curvas a eventos: insertar el quiebre exacto de la ley «bass»; muestrear «blend» cada 1/8 c con rampas lineales; saltos duros con rampa de 5–10 ms. Seek/edición: calcular el valor del modelo en t0, `cancelScheduledValues` + `setValueAtTime` + reprogramar (Safari no tiene `cancelAndHoldAtTime`).
- Export: cortar por tiempo fijo (30–60 s) con pre-roll; decodificar y estirar a la frecuencia de exportación (no re-muestrear lineal); dither TPDF en 16 bit.
- MP3 CBR 320 con soundfile 0.14 vía `sf_command` (SFC_SET_BITRATE_MODE + SFC_SET_COMPRESSION_LEVEL antes del primer write; API privada → test). Probado: incremental OK, ~326 kbps.
- DynamicsCompressor no sirve como limitador (makeup gain, pre-delay, colorea): usar un AudioWorklet limitador con lookahead (igual en vivo y export) o 3 dB de headroom fijo.
- El lame del dylib arm64 está; Intel sin verificar → chequeo en `selftest.py`.

---

## Etapa 2 — API del motor (fase 1, hecha 2026-11-27)

Código: `frontend/src/components/set/{setTime,setCurves,setLimiter,setEngine}.ts`. Pruebas sin audio: `node scripts/set-tests/settime.test.mjs` (17 pruebas: encadenado, nudge/velocidad, ½/2, ajuste lineal de downbeats, saltados, aviso de más de 5 BPM, mapas ida y vuelta, duración total, curvas contra `automation.evaluate`, limitador, y que `stretch.ts` sea idéntico bit a bit al de antes).

**Unidades.** «Segundos del set» = reloj de la reproducción (0 = inicio del primer tema). Los compases de las curvas y del largo de la mezcla son compases del set a S BPM (`240/S` s). `mixBar`/`startBar` siguen siendo índices de downbeats. `nudge` va en segundos del tema A y se convierte con `/speedA`.

**setTime.ts (puro).** `buildTimeline({ items, transitions, grids, bpm, mixFor? })` → `SetTimeline { apps, mixes, skipped, total, bpm, barSec, stretched }`. Por aparición: `speed = S / (bpmEfectivo · m)` con m ∈ {½,1,2}, `semis` (tono: `keyB` del par donde entra; `keyA` solo del primero), `stretch = speed / 2^(semis/12)`, `stretchWarn` si |bpm·m − S| > 5 BPM, `setStart/setEnd/trackStart/trackEnd`. Por mezcla: `origin` ('saved'|'auto'|'fallback'), `start/cue/len/end` en segundos del set, `tempoIgnored` (la mezcla guardada traía tempo propio, se ignora en BPM fijo), `keyAIgnored`, `skippedBetween`, `issues`. Saltados: `same_track` (suena una vez), `offline`, `no_grid`; el par nuevo se arma con `mixFor` o con `fallbackMix` (origin 'fallback' → la interfaz lo marca «Revisar»). Ayudas: `defaultSetBpm` (mediana redondeada a 0,5), `setToTrack/trackToSet`, `appsAt`, `currentApp`, `mixNear`.

**SetEngine (setEngine.ts, clase sin React).** `load(tl)`, `play()` (llamar desde un gesto), `pause()`, `seek(t)` (el último gana, cancela la preparación en curso, sigue sonando si sonaba), `getTime()`, `setBpm(S)`, `updateTimeline(tl, hard?)` (lo que suena queda fijo; lo futuro se reprograma), `prefetch()`, `on(fn)` → baja, `getState()`, `dispose()`. Estado: `status`, `preparing`, `ready`, `late`, `blocked`, `limiter`, `bytes`, `loaded`, `failed`, `message`, `ctxState`. Detalle completo en la cabecera del archivo.

**Decisiones.** Un solo `AudioContext`; 3 canales rotando `index % 3`; master → limitador (AudioWorklet con lookahead de 5 ms, techo −1 dBFS, release 80 ms, sin ganancia de compensación) → salida; `limiter: false` en las opciones lo apaga. Ventana: ≤ 2 suenan + 1 se prepara; preparación serializada (bajar → decodificar → cortar la región usada → WSOLA en worker → soltar el original); no se estira si |factor − 1| < 0,5 %. Curvas como eventos de AudioParam (`setCurves.ts`): quiebre exacto de la ley «graves», «fundido» muestreado cada 1/8 de compás, saltos duros como rampa de 8 ms, y en seek/edición valor del modelo en t0 + `cancelScheduledValues` + reprogramar (sin `cancelAndHoldAtTime`).

**Para exportar.** `createSetGraph`, `attachLimiter`, `armAppearance`, `compileStrip` y `scheduleParam` aceptan un `OfflineAudioContext` y un `ctxOf(t)` propio: mismo grafo y misma programación que en vivo (probado: ver abajo).

**Medido (Chrome headless, copia de la base, sesión HISTORY 2026-07-04).** Un solo AudioContext; sin huecos al cruzar mezclas ni tras saltos largos; pico 0,891 (−1 dBFS) con el limitador; preparar y arrancar tras un salto lejos ≈ 2 s; audio en memoria 140–390 MB con 2–3 temas estirados; renderer ≈ 650 MB de pico. Render offline de 12 s alrededor de una mezcla con el mismo grafo: sin huecos, pico ≤ techo. Sin verificar: audio real en WKWebView (AudioWorklet y Blob URL allí), y de oído.

---

# Etapa 2b: rediseño de la vista Set (PLAN, 2026-11-27)

Feedback del usuario con captura marcada:
- Sobra: la línea de resumen («7 temas · 24 min · 5 guardadas…»), la fila de marcas numeradas debajo de la línea del set, el espectro «Ahora», el panel derecho (tarjetas A/B, «Entra en / Arranca en»), los botones −16/−4/+4/+16/‹Mezcla/Mezcla› y la lista de transiciones tal como está.
- Quiere:
  - los dos temas enfrentados, estilo rekordbox, con carátula y BPM;
  - debajo, un mixer como el de «Probar la mezcla» (crossfader + EQ) que se mueva solo siguiendo la automatización guardada;
  - click en una mezcla → abre «Probar la mezcla», y al guardar se actualiza el set;
  - poder agregar o cambiar temas;
  - tonalidades claras;
  - ver el gráfico.

## Diseño propuesto

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ PROMO SET 28/11                      BPM del set − 143 +   [Gráfico]   ✕     │
├──────────────────────────────────────────────────────────────────────────────┤
│ LÍNEA DEL SET (igual que hoy, sin la fila de números; las mezclas se ven     │
│ como el solape de los bloques; click = saltar, arrastrar = recorrer)         │
├──────────────────────────────────┬───────────────────────────────────────────┤
│ DECK 1  (sale)                   │ DECK 2  (entra)                            │
│ [carát]  Titulo                  │ [carát]  Titulo                            │
│          Artista                 │          Artista                           │
│ 144 → 143 BPM  ·  3A Fm (badge)  │ 143 → 143 BPM  ·  11A F#m (badge)           │
│ ▁▂▅▇▇▆▅▃▂ (overview + cabezal)   │ ▁▂▅▇▇▆▅▃▂                                  │
│ −1:12 restante                   │ 2:14 transcurrido                          │
├──────────────────────────────────┴───────────────────────────────────────────┤
│ MIXER (solo mirar, se mueve con la automatización)                           │
│  EQ 1: AGU MED GRA   [ crossfader ●────── ]   EQ 2: AGU MED GRA               │
│  Mezcla 2 → 3 · Graves · 16 c · Guardada   ·  «Tonos: 3A → 11A chocan»        │
├──────────────────────────────────────────────────────────────────────────────┤
│ LISTA DEL SET (un renglón por TEMA, no por transición)  o  GRÁFICO (toggle)  │
│  1 [c] KUSS – Obsessed           142  4A Fm   E7   0:00   ⋯                  │
│      ╰ mezcla · Graves 16 c · Guardada ✓            (click → Probar mezcla)  │
│  2 [c] Josh Heywood – Trigger    144  3A      E8   2:14   ⋯                  │
│      ╰ mezcla · Automática · revisar: tonos chocan                            │
│  …                                                     [+ Agregar tema]       │
├──────────────────────────────────────────────────────────────────────────────┤
│ ▶  24:00 / 24:09     Solo las mezclas   Limitador   ?                        │
└──────────────────────────────────────────────────────────────────────────────┘
```

- **Decks**: el que suena solo ocupa su lado y el otro muestra el próximo tema («Siguiente», atenuado). Durante la mezcla están los dos. Los lados se alternan como en rekordbox (deck 1 / deck 2), no siempre «sale arriba».
  - Cada deck muestra:
    - carátula;
    - título y artista;
    - BPM original → BPM del set, con «muy estirado» si pasa los 5 BPM;
    - tono en la notación elegida en Ajustes (Camelot / clásica / Open Key) con el color de la rueda;
    - overview de la waveform con el cabezal;
    - tiempo transcurrido y restante.
  - Click en el overview del deck = saltar dentro de ese tema.
- **Tonalidades claras**: badge de color + texto en la notación del usuario, y en el mixer y en cada mezcla de la lista la relación («misma», «vecina», «relativa», «+2 arriesgada», «chocan»), igual que el gráfico (setAnalysis).
- **Mixer**: reusa `DeckEQ` y el crossfader de `mixlab/Controls.tsx` en modo solo lectura, animados con los valores que el motor está aplicando (los mismos eventos de automatización). Fuera de una mezcla quedan en el centro o planos. Muestra el nombre de la mezcla en curso y su estilo, largo y origen.
- **Lista por tema**:
  - Columnas: n.º, carátula chica, título, artista, BPM, tono, energía, hora de entrada en el set y menú ⋯.
  - Entre renglón y renglón va el **conector de la mezcla**: estilo, largo, guardada/automática y avisos. **Click en el conector = abre «Probar la mezcla»** con ese par y la mezcla del set; al guardar en el laboratorio, el set se recalcula y sigue desde el mismo punto. Click en un renglón = saltar al inicio de ese tema en el set.
  - Menú ⋯ del tema: Reemplazar (sugerencias de `setinsights.suggest_between` + buscar en la librería), Quitar del set, Insertar tema después (puente sugerido o búsqueda), Abrir en la batea.
  - Arrastrar renglones para reordenar.
  - «+ Agregar tema» al final.
  - Editar el orden solo en cajas propias, como hoy: en playlists de rekordbox y sesiones aparece «Hacer una copia editable» (ya existe en el gráfico).
- **Gráfico**: el botón «Gráfico» cambia la lista por el `SetChart` existente (energía/BPM/tono, problemas por pasada, «Tema puente», «Reemplazar»), con el cabezal del set encima. Click en el gráfico = saltar.
- **Transporte**: play/pausa, tiempo / total, «Solo las mezclas», «Limitador», «?». Se van los botones de compases y de mezcla: quedan en el teclado (flechas, `,` `.`) y en la ayuda.
- **Se va**: línea de resumen, fila de números, «Ahora», panel derecho entero (entrada/arranque, largo y estilo se editan en «Probar la mezcla»). «Que entre acá» (M) queda como tecla.

## Backend nuevo

(Corrección tras la revisión: las carátulas YA existen — `GET /api/tracks/{id}/artwork?size=s|m|l`, `tracks.artwork` desde ImagePath de rekordbox y la embebida vía analysis.py, componente `Sleeve` en bits.tsx. No hace falta backend nuevo; solo verificar los temas locales.)

- ~~**Carátulas**~~: `GET /api/tracks/{id}/artwork?size=…`.
  - Origen: la imagen que guarda rekordbox (`djmdContent.ImagePath` en la copia de master.db) o, si no, la que viene dentro del archivo (mutagen: ID3 APIC, FLAC/OGG pictures, MP4 `covr`).
  - Se cachea en `APP_DIR/cache/artwork/` en tamaño chico (64 y 256 px) y se sirve con Cache-Control. Si no hay carátula, el frontend pone un cuadrado con las iniciales y el color del tono.
- **Editar el set**: insertar, quitar y reemplazar usan los endpoints de cajas que ya existen (orden propio, `PUT /api/crates/{id}/order`, agregar y quitar temas). Hay que verificar cuáles existen.

## Fases

1. Backend de carátulas (+ tests).
2. Decks + mixer en vivo + transporte limpio (sacar lo marcado).
3. Lista por tema con conectores de mezcla → «Probar la mezcla» y vuelta al set.
4. Agregar / quitar / reemplazar / reordenar + gráfico.

## Revisión de la etapa 2b (Sonnet)
- Carátulas ya existen (Sleeve, /artwork, tracks.artwork). Badge de tono: `KeyBadge` de bits.tsx.
- Mixer: `DeckEQ` reutilizable; exportar `Crossfader` de Controls.tsx; el motor no expone valores: evaluar las curvas compiladas en rAF con `getTime()`, escribir por refs/CSS (sin re-render a 60 fps).
- SetChart reutilizable con props nuevas de cabezal y seek (tope 150 temas).
- Editar el set: endpoints existentes (`POST /api/crates/{cid}/tracks`, `PUT …/order`, `DELETE …/tracks/{tid}`, `POST …/duplicate`) + `POST /api/set/suggest`; copiar `CrateView.insertAt/replaceAt`.
- Abrir/guardar en el laboratorio ya recarga el set y vuelve al mismo punto.
- Riesgos: lados de los decks, click en renglón vs conector (el conector tiene que parecer un botón), altura a 1280×800.
- Orden: limpiar → lista por tema con conectores → decks → mixer → editar el set → gráfico.

## Decisión del usuario (2026-11-27): propuesta A «Cabina»
Maqueta: `propuesta-a.html` / `.png` (copia en `docs/maquetas/crear-set-a.*`).
- Dos decks enfrentados en los costados (carátula, título, artista, BPM original → BPM del set, tono con color, overview con cabezal, transcurrido/restante). **Lado fijo: el que sale a la izquierda, el que entra a la derecha** (respuesta del usuario). Fuera de una mezcla: izquierda = el que suena, derecha = «Siguiente» atenuado.
- Mixer vertical en la columna del medio, solo lectura: EQ por canal (AGU/MED/GRA), vúmetros, crossfader, y la línea «Automatización: Graves · 16 c · Guardada». Se mueve con la automatización que aplica el motor.
- Debajo, la lista por tema con conectores de mezcla (botones) → «Probar la mezcla»; al guardar, el set se recalcula y sigue en el mismo punto.
- Menú ⋯: Reemplazar… / Insertar después… / Quitar del set / Abrir en la batea. «+ Agregar tema» al final.
- Botón «Gráfico» en la cabecera: cambia la lista por el gráfico (como la maqueta B-gráfico) con cabezal y click = saltar.
- Transporte: play/pausa, tiempo / total, «Solo las mezclas», «Limitador», «?».
- Se sacan las rayitas verdes debajo de la línea del set, la línea de resumen, la fila de números, «Ahora» y el panel derecho.
- Riesgo de la A: altura a 1280×800 → la cabina tiene que ser compacta y la lista scrollea sola (no la página).

## Exportar también desde «Probar la mezcla» (pedido 2026-11-28, plan, sin código)
Pedido: «en probar mezcla también quiero exportarla».

Cómo: el mismo exportador del set (ver «3. Exportar a audio» y sus revisiones), usado con un set de 2 temas. Una sola pieza para los dos:
- Render en el frontend con `OfflineAudioContext` usando el grafo del motor del set (`createSetGraph`, `compileStrip`, limitador), a la frecuencia de exportación, por tramos con pre-roll.
- Escritura en el backend por bloques (`POST /api/export/{job}/chunk`, soundfile; MP3 CBR 320 vía `sf_command`; dither TPDF en 16 bit), con cancelar (borra el archivo a medias) y control de espacio libre.
- Diálogo común: formato WAV / AIFF / FLAC / MP3 320, limitador (sí por defecto), nombre y carpeta.

Qué se lleva del laboratorio al render:
- La automatización que está en el editor en ese momento (guardada o no), compases de entrada y arranque, largo, estilo y nudge.
- Tempo: BPM de la mezcla = BPM de A × tempo de A; B sincronizado. Corrimiento de tono de A y B (semitonos), con master tempo como en el set.
- Si el usuario tiene master tempo apagado (modo vinilo): hace falta una bandera por tema en el motor (sin estirar, solo playbackRate). Cambio chico en `setTime`/`setEngine` con test.
- Si B NO está en sync: los temas se desfasan; se exporta con B sincronizado y se avisa.

Rango (decisión del usuario): la mezcla con 16 c antes y 16 c después (propuesta), los dos temas enteros, o compases elegidos.
Archivo por defecto: `~/Music/Batea/Mezclas/<Artista A – Título A> → <Artista B – Título B>.<ext>`.

Fases: 1) backend de escritura + tests (formatos, MP3 320, cancelar); 2) renderer offline común + test de que el render coincide con las curvas; 3) diálogo + botón en «Probar la mezcla»; 4) botón en el Set con lista de temas .txt.
Riesgos: memoria (dos temas decodificados + estirados ≈ 300–500 MB por mezcla; el set va por tramos); MP3 en la app empaquetada (agregar a check_bundle/selftest); el laboratorio aplica las curvas por frame y el render por eventos de AudioParam → puede haber diferencias mínimas en los bordes de las curvas.

Decisión del usuario (2026-11-28): en «Probar la mezcla» se exportan **los dos temas enteros mezclados** (A desde el principio, la mezcla, B hasta el final). **Se hace también el export del set completo** ahora. Resto del plan como está.
