# Crear set — contrato de la etapa 1 (backend ↔ frontend)

Decisiones del usuario (2026-11-27): las propuestas del plan (`plan-crear-set.md`) con los cambios de las revisiones.
- Etapa 1 = backend (orden real + mezcla automática + endpoint del plan) + vista Set en modo «Escuchar las mezclas» (cada transición con unos compases antes y después, una tras otra, con el motor de 2 decks del laboratorio).
- Etapa 2 (después de que el usuario escuche la 1) = set continuo con BPM fijo.
- Las mezclas automáticas NO se guardan solas: se guardan con «Fijar» (y al editar en el laboratorio). Nunca pisan una guardada sin confirmar.
- «Que entre acá» = compás más cercano; con Shift, próximo cambio de frase (8 c).
- Bateas: cajas propias (`user`), playlists (`playlist`) y sesiones del historial (`session`, con repeticiones vía `session_plays`). Otras (carpetas, inteligentes) → 400.

## Endpoints nuevos

### `GET /api/set/{crate_id}/plan`

Orden real, sin filtros de universo ni de búsqueda: `user` → `crate_tracks.position`; `playlist` → `crate_order` si existe, si no `crate_tracks.position`; `session` → `session_plays.position` (incluye repeticiones). Temas ocultos se incluyen igual (es el orden del usuario). Máximo 300 apariciones (si hay más, se cortan y `truncated: true`).

```jsonc
{
  "crate": { "id": 12, "name": "COSO BCN", "kind": "user", "editable": true },
  "truncated": false,
  "items": [
    {
      "occ": 0,                 // índice de aparición (0..n-1); identifica la posición, no el tema
      "track_id": 18017,
      "title": "…", "artist": "…",
      "bpm": 140.0, "key": "8A", "duration": 402.1,
      "online": true,           // el archivo existe (misma lógica que el resto: real_path/mark_online)
      "grid": "rekordbox",      // rekordbox | user | analysis | bpm | none  (de dónde salen los compases)
      "bars": 233,              // cantidad de downbeats de esa grilla
      "intro_bars": 16, "outro_bars": 8
    }
  ],
  "transitions": [
    {
      "i": 0,                   // de items[i] a items[i+1]
      "a": 18017, "b": 18236,
      "source": "saved",        // saved | auto | skip
      "mix": { /* saved: el JSON guardado tal cual (SavedMix); auto: ver abajo; skip: null */ },
      "confidence": "alta",     // alta | media | baja | null (saved/skip → null)
      "reasons": ["outro de 16 c", "intro de 32 c", "tonos vecinos"],
      "warnings": [],           // textos cortos en español, ej. "Salto de BPM de 6 %", "Tonos chocan", "Grilla aproximada", "Outro corto (8 c)", "Marcaste este par para evitar"
      "skip_reason": null       // same_track | offline | no_grid | null
    }
  ]
}
```

`mix` para `source: "auto"`: `{ "v": 1, "mixBar": 96, "startBar": 0, "nudge": 0, "style": "bass", "length": 16, "custom": false, "automation": null }`.
`automation: null` = el frontend la arma con `preset(style, length)` de `mixlab/automation.ts` (no se duplica la lógica de curvas en Python).

Índices de compás (`mixBar` en A, `startBar` en B) son índices en el array `downbeats` que devuelve `GET /api/tracks/{id}/grid` para ese tema. El backend usa la MISMA función que ese endpoint (refactor a un helper compartido, sin cambiar su respuesta).

### `DELETE /api/mixes/{a}/{b}`

Borra la mezcla guardada del par dirigido («Volver a automática»). `{ "ok": true, "deleted": bool }`.

(`GET/PUT /api/mixes/{a}/{b}` siguen igual. `PUT` con a == b sigue rechazado: un tema repetido seguido es `skip` con `same_track`.)

## Mezcla automática (`backend/batea/automix.py`, función pura + tests)

Por par A→B con grilla, intro/outro, cues efectivas (`cues.effective`), BPM, tono, y relación «avoid»:

1. `startBar` de B: cue con nombre de entrada (normalizado sin tildes/mayúsculas: «in», «mix in», «entra», «empeza», «empezá», «start», «inicio») → si no, 0.
2. Salida de A: cue con nombre de salida («out», «mix out», «cambiar», «cambio», «hasta aca», «salida», «sacalo») → si no, inicio del outro `bars − outro_bars`; los hot cues sin nombre NO cuentan (pueden ser un drop).
3. `length`: el más corto entre outro de A e intro de B, redondeado hacia abajo a 16/32 (64 si ambos ≥ 64), mínimo 16. Si el outro de A < 8 c (SHORT_OUTRO) → igual 16 y warning «Outro corto (N c)». Si falta intro/outro → 16 y confianza baja.
4. `mixBar` = punto de salida, alineado a frase: múltiplo de 8 contado desde el downbeat 0, y `mixBar + length ≤ bars de A` (si no entra, se corre hacia atrás de a 8).
5. `style`: «bass» por defecto (techno). «blend» si el tramo de mezcla de A y el intro de B tienen pocos graves (si hay dato de banda baja por compás; si no, no se intenta). «cut» si |ΔBPM| > 4 % (contando ½/2× como equivalentes) o una de las dos grillas es `bpm`/`none` → warning «Revisar: …».
6. Tonos que chocan (no misma/vecina/relativa en Camelot): `length` 16 igual, warning «Tonos chocan»; sin cambio de tono.
7. Confianza: alta = grilla rekordbox/user en las dos + intro y outro ≥ 16 + BPM ≤ 4 % + tonos compatibles o sin dato; baja = alguna grilla `analysis`/`bpm`/`none`, o sin intro/outro, o cut por BPM; media = el resto.
8. Par marcado «avoid» → warning «Marcaste este par para evitar».

## Frontend (vista Set)

- Botón «Crear set» en la barra de la batea (`CrateView`, al lado de «Ver gráfico») solo para `user`/`playlist`/`session`. Store: `setView: number | null` (crate id), `openSet(id)`, `closeSet()`.
- Vista a pantalla completa (como MixLab): franja fina del set entero (bloques por tema proporcionales a la duración, zonas de mezcla coloreadas por `source`: guardada / automática / revisar / salteada), lista de transiciones, panel de la transición seleccionada, transporte.
- «Escuchar las mezclas»: reproduce la transición seleccionada desde 16 c antes de `mixBar` hasta 16 c después del fin de la mezcla, y sigue sola con la próxima (salteando `skip`). Usa el motor del laboratorio (`useMixAudio`); como mucho 2–3 temas decodificados a la vez.
- Panel: «Entra en c. X de A», «Arranca en c. Y de B», ±1 compás / ±1 frase para cada uno, chips 16/32/64 (+8 con aviso), estilo Graves/Fundido/Corte, «Que entre acá» (M), «Editar mezcla» (pausa, abre MixLab con A y B y, si es automática, con esa mezcla como punto de partida), «Fijar» (PUT), «Volver a automática» (DELETE, solo si hay guardada), deshacer local (⌘Z) de las ediciones no fijadas. Confirmar antes de sobrescribir una guardada.
- Estados: sin audio / sin grilla / tema repetido → la transición se muestra salteada con el motivo; preparando audio; caja con < 2 temas.
- Teclas: con la vista Set abierta, App.tsx no maneja M ni Espacio (bandera igual que `st.mix`). Dentro: Espacio play/pausa, ←/→ igual que en MixLab, ⇧←/⇧→ transición anterior/siguiente, M que entre acá (⇧M frase), Enter editar mezcla, ⌘Z deshacer, Esc salir (para el audio).
