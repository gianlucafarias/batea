# Puntuación de calidad

Cada tema recibe una nota de 0 a 10 que responde una pregunta: **¿este archivo va a sonar bien y cargar en el equipo de un club?** El código está en `backend/batea/quality.py`. Las reglas están en `score()`; si cambian, hay que subir `SCORE_VERSION` y las notas guardadas se recalculan al abrir la app sin volver a escuchar nada.

## Dos pasos

1. **Ficha** (`inspect`). Lee solo el encabezado del archivo: formato, bitrate, frecuencia de muestreo, bits, canales, VBR y si un WAV es de punto flotante o usa WAVE_EXTENSIBLE. Tarda milisegundos y da una nota **provisional**.
2. **Escucha** (`measure`). Decodifica el archivo a su resolución original, en bloques de 10 s y hasta 20 minutos. Mide:
   - el **corte de agudos**, para encontrar MP3 inflados a WAV/FLAC o MP3 de 320 que salieron de uno de 128;
   - el **volumen integrado** en LUFS y el rango (LRA), según ITU-R BS.1770-4 / EBU R128;
   - el **pico real** (true peak, sobremuestreo ×4);
   - la **saturación**: tramos de 3 o más muestras seguidas en el techo;
   - la **correlación de los graves** por debajo de 120 Hz, para detectar graves en contrafase;
   - si es mono, el desbalance entre canales y el corrimiento de continua (DC).

   Tarda de 2 a 5 segundos por tema y usa la misma fila que el análisis (de a un tema, con prioridad baja). En archivos más largos, el informe indica que se midieron los primeros 20 minutos.

«Analizar» calcula BPM, tono y energía. Para escuchar la calidad, usá «⋯ Más → Revisar calidad» en una caja, «Calidad» en la selección múltiple o «Escucharlo» en la ficha de un tema. También podés activar «Escuchar la calidad después de analizar» en Ajustes → Preferencias. El ajuste viene desactivado.

## Cómo se arma la nota

**Base: de dónde viene el sonido.**

| Fuente | Base |
|---|---|
| WAV / AIFF / FLAC / ALAC sin pérdida | 10 |
| MP3 320 | 8,8 |
| MP3 256 | 8,3 |
| MP3 192 | 7,0 |
| MP3 160 | 6,2 |
| MP3 128 | 5,5 |
| MP3 96 | 4,0 |
| MP3 64 | 2,5 |

Los valores intermedios se interpolan. El AAC cuenta como un MP3 de 1,25 veces su bitrate (AAC 256 ≈ MP3 320). Si al escucharlo el corte de agudos delata un origen peor, manda el origen:

- un WAV o FLAC con pared en 16,8 kHz vale como un MP3 de 128 (5,5);
- un "MP3 320" con pared en 16,9 kHz es un 128 recodificado (5,5).

**Tope: lo que no carga en un CDJ.**

| Caso | Nota máxima |
|---|---|
| OGG, Opus, WMA, APE y otros formatos que los CDJ no leen | 3 |
| WAV de 32 bits flotante, o audio de más de 24 bits | 4 |
| Más de 96 kHz | 4 |
| Muestreo por debajo de 32 kHz | 2,5 |
| Muestreo de 32 a 44,1 kHz | 4 |

**Descuentos.**

| Problema | Descuento |
|---|---|
| Graves en contrafase (correlación < 0) | −1,5 |
| Saturación de más de 3000 tramos por minuto | −1,0 |
| Saturación de 600 a 3000 tramos por minuto | −0,6 |
| Saturación de 100 a 600 tramos por minuto | −0,3 |
| Volumen por debajo de −14 LUFS | −0,6 |
| Volumen entre −14 y −11,5 LUFS | −0,25 |
| Volumen por encima de −5 LUFS (master aplastado) | −0,3 |
| Graves muy abiertos (correlación < 0,5) | −0,5 |
| 88,2 o 96 kHz: solo cargan en CDJ-3000 y 2000NXS2 | −0,3 |
| Pico real por encima de +3 dBTP | −0,2 |
| WAVE_EXTENSIBLE | −0,2 |
| ALAC | −0,2 |
| Desbalance entre canales de más de 3 dB | −0,3 |
| DC | −0,2 |
| FLAC: no carga en CDJ-2000NXS, 900NXS ni XDJ-1000 | −0,1 |

**Niveles.**

| Nota | Nivel |
|---|---|
| 9 o más | Lista para el club |
| 7,5 a 9 | Bien |
| 6 a 7,5 | Aceptable |
| 4 a 6 | Floja |
| Menos de 4 | Mala |

El atajo «Calidad floja» muestra los temas con nota menor a 6.

## De dónde salen los umbrales

### Formatos que carga cada CDJ

Fuente: tabla armada desde los manuales de Pioneer DJ ([joeselway/Pioneer-DJ-File-Formats](https://github.com/joeselway/Pioneer-DJ-File-Formats)), más la [ficha del CDJ-3000](https://www.pioneerdj.com/en-us/product/player/cdj-3000/white/specifications/) y el [manual del CDJ-2000NXS2](https://manualslib.com/manual/1196325/Pioneer-Cdj-2000nxs2.html?page=7).

| Equipo | MP3 / AAC | WAV / AIFF | FLAC | ALAC |
|---|---|---|---|---|
| CDJ-3000 y CDJ-2000NXS2 | sí | hasta 96 kHz / 24 bits | hasta 96 kHz / 24 bits | hasta 96 kHz / 24 bits |
| CDJ-2000NXS, CDJ-900NXS, XDJ-1000 | sí | hasta 48 kHz / 24 bits | no | no |
| XDJ-1000MK2 | sí | hasta 48 kHz / 24 bits | hasta 48 kHz / 24 bits | hasta 48 kHz / 24 bits |
| XDJ-XZ, XDJ-RX3 | sí | hasta 48 kHz / 24 bits | hasta 48 kHz / 24 bits | no |

- AAC: hasta 48 kHz / 16 bits en todos.
- Algunos WAV con encabezado WAVE_EXTENSIBLE (típico de descargas hi-res, como las de Bandcamp) fallan en CDJ con firmware anterior a 2022.

### Corte de agudos y bitrate

Los codificadores con pérdida tiran todo lo que está arriba de una frecuencia que depende del bitrate. La tabla `freq_map` del código de LAME ([lame.c](https://github.com/lameproject/lame/blob/master/libmp3lame/lame.c)) da: 96 kbps → 15,1 kHz, 128 → 17 kHz, 160 → 17,5 kHz, 192 → 18,6 kHz, 256 → 19,7 kHz y 320 → 20,5 kHz. Es la misma idea que usa [Fakin' The Funk](https://www.digitaldjtips.com/exclusive-fakin-the-funk-app-weeds-out-crap-music-files/), la herramienta de DJ para encontrar archivos inflados.

La medición sobre 51 archivos reales de la librería dio:

| Bitrate | Corte medido |
|---|---|
| 128 | 16,1 a 16,9 kHz |
| 192 | 19,0 a 19,1 kHz |
| 256 | 19,6 kHz |
| 320 | 20,2 a 20,6 kHz |

Arriba de 20,8 kHz la pared suele ser el filtro de un cambio de frecuencia de muestreo (48 → 44,1 kHz), no un MP3, así que no se acusa al archivo. En esa misma muestra aparecieron:

- un FLAC y un WAV de 24 bits que venían de un MP3 de 320;
- dos AAC de video con corte en 16 kHz;
- un MP3 marcado como 256 y tres marcados como 192 que eran de 128.

La caída natural de los agudos de un master es de pocos dB por kHz. El codificador, en cambio, corta 40 a 80 dB de golpe. Por eso se exige una pared de 22 dB o más en 1 kHz que no se recupere después, y además una de dos condiciones: que sea de 30 dB o más, o que no quede sonido arriba. Es una detección fuerte pero no infalible: un master con un filtro brick-wall propio podría parecer un MP3.

### MP3 320 frente a WAV en un club

El consenso entre DJs ([DJ TechTools](https://djtechtools.com/2012/09/26/a-djs-guide-to-audio-files-and-bitrates/), [Digital DJ Tips](https://www.digitaldjtips.com/questions-ok-play-large-venues-itunes-downloads/), [foros](https://forum.djtechtools.com/t/mp3-wav-or-iff-can-you-really-hear-the-difference-in-a-club-discuss/71099)):

- un 320 casi no se distingue de un WAV en un club;
- un 192 se puede notar en equipos grandes;
- un 128 se nota (agudos ásperos, menos definición en el bombo).

Es más opinión que ensayo controlado, por eso la distancia entre 320 (8,8) y sin pérdida (10) es chica.

### Volumen

El techno para club se masteriza alrededor de −6 a −8 LUFS integrados ([Native Instruments / Nihil Young](https://blog.native-instruments.com/mastering-with-nihil-young/), [Sweetwater](https://www.sweetwater.com/insync/loudness-standards-lufs-peaks-and-streaming-limits)). El análisis de temas dance de [iZotope](https://www.izotope.com/en/learn/dance-electronic-analysis) va de −6 a −11 LUFS. En la muestra, la mayoría quedó entre −7 y −11.

Un tema de −14 o menos (masters viejos, versiones para streaming) obliga a subir mucho el trim y se nota el salto al mezclar. No es mala calidad en sí: por eso descuenta poco.

### Pico real

Se recomienda −1 dBTP de techo, pero casi todo el techno y casi todo MP3 decodificado pasa de 0 dBTP: en la muestra, de +0,3 a +5. Solo se marca arriba de +3.

### Saturación

Tramos de 3 o más muestras seguidas en el techo, el mismo criterio que la herramienta "Find Clipping" de [Audacity](https://manual.audacityteam.org/man/find_clipping.html). Algunos masters de techno usan clipper a propósito, así que descuenta como mucho 1 punto.

### Graves y fase

Casi todos los sistemas de club suman los graves en mono. Graves estéreo o en contrafase por debajo de ~120 Hz se cancelan entre subs ([guía de mezcla](https://blog.imseankim.com/?p=4510), [Audioholics](https://www.audioholics.com/room-acoustics/stereo-bass)). En la muestra, todos los temas dieron correlación de graves de 0,72 o más.

## Verificación

- `backend/tests/test_quality.py` prueba con señales conocidas:
  - un seno de 1 kHz a −23 dBFS da −23,0 LUFS (EBU Tech 3341, caso 1);
  - el ruido de banda completa no da corte;
  - una pared en 16,5 kHz da "inflado";
  - un bajo en contrafase da correlación negativa;
  - la saturación se cuenta y el pico real queda arriba del pico de muestra.
- El LUFS coincide con el `LoudnessEBUR128` de Essentia con ±0,13 LU en archivos reales.
