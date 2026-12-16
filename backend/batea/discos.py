"""Discos de Windows: Batea reconoce cada disco por su número de serie y se adapta solo a los cambios de letra.

Las rutas de la base llevan la letra (`D:/Música/x.mp3`, como rekordbox), pero la letra no identifica al disco: el mismo SSD
puede volver como `F:` y otro disco puede ocupar la `D:`. La tabla `discos` (solo en Windows) recuerda por cada serie su etiqueta
y la letra bajo la que están sus rutas en la base. Cuando el mismo disco aparece con otra letra, `corregir` reescribe esas rutas
(sin preguntar, con copia de seguridad antes) y `alinear` hace que lo que todavía llegue con la letra vieja desde rekordbox o Traktor entre con la nueva.

En macOS no hace nada: no hay tabla, `presente` no se usa y `alinear` devuelve la ruta tal cual.
Importa `db` y `jobs` recién al usarlos para poder importarse desde cualquier módulo que guarda rutas.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
from datetime import datetime

from . import plataforma, rutas

TABLA = """
CREATE TABLE IF NOT EXISTS discos (
    serie TEXT PRIMARY KEY,
    etiqueta TEXT,
    letra TEXT,         -- letra bajo la que están las rutas de este disco en la base
    visto TEXT
)
"""
_CORRIGEN = (("tracks", "path"), ("found_files", "path"), ("ignored_folders", "path"))

_lock = threading.Lock()            # una corrección a la vez
_recordadas: dict[str, set[str]] = {}      # letra -> series recordadas con esa letra
_etiquetas: dict[str, str] = {}            # letra -> etiqueta recordada (sirve con el disco desconectado)
_sistema: set[str] = set()                 # letras de discos del sistema
_viejas: dict[str, str] = {}               # letra vieja -> letra donde está hoy el disco que la tenía
_montados: set[str] = set()                # series conectadas la última vez que se leyó


def _existe(ruta: str) -> bool:
    return os.path.exists(ruta)


def crear_tabla(c) -> None:
    if plataforma.ES_WINDOWS:
        c.execute(TABLA)


def _hoy() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ---------------------------------------------------------------- lo que sabe Batea de cada disco
def presente(raiz: str) -> bool:
    """¿Está conectado el disco de esta raíz (`D:/`)? Windows: la letra existe y, si Batea recuerda qué disco la usa,
    el número de serie coincide («esa letra ahora es otro disco» cuenta como desconectado)."""
    letra = raiz[:2].upper()
    if letra[1:] != ":":            # ruta de red \\servidor\recurso
        return os.path.isdir(raiz)
    if letra not in plataforma.letras_montadas():
        return False
    series = _recordadas.get(letra)
    return not series or plataforma.serie_de(letra) in series


def etiqueta(letra: str) -> str:
    return _etiquetas.get(letra.upper(), "")


def nombre(letra: str) -> str:
    """`Etiqueta (D:)`, o `Disco (D:)` si no tiene etiqueta. Con el disco desconectado, la etiqueta recordada."""
    letra = letra.upper()
    return f"{etiqueta(letra) or 'Disco'} ({letra})"


def es_sistema(letra: str) -> bool:
    return letra.upper() in _sistema


# ---------------------------------------------------------------- rutas con la letra vieja
def alinear(ruta):
    """Si la ruta llega con la letra de un disco que hoy está en otra letra (rekordbox todavía no se enteró), la misma ruta con la letra nueva.

    Solo si el archivo existe en la letra nueva y no en la vieja. En cualquier otro caso la ruta queda como llegó."""
    if not ruta or not _viejas or not plataforma.ES_WINDOWS:
        return ruta
    nueva = _viejas.get(ruta[:2])
    if nueva is None or ruta[2:3] != "/":
        return ruta
    candidata = nueva + ruta[2:]
    return candidata if not _existe(ruta) and _existe(candidata) else ruta


def guardar(ruta):
    """`rutas.guardar` más `alinear`: la forma en que entra a la base una ruta que viene de afuera."""
    return alinear(rutas.guardar(ruta))


# ---------------------------------------------------------------- actualizar
def _filas(c) -> list:
    return c.execute("SELECT serie, etiqueta, letra, visto FROM discos ORDER BY visto, serie").fetchall()


def _publicar(filas, montados: dict[str, plataforma.Disco], viejas: dict[str, str], sistema: set[str]) -> bool:
    """Deja en memoria lo que usan `presente`, `nombre` y `alinear`. True si algo cambió."""
    global _recordadas, _etiquetas, _sistema, _viejas, _montados
    recordadas: dict[str, set[str]] = {}
    etiquetas: dict[str, str] = {}
    letra_de = {}
    for f in filas:         # ordenadas por `visto`: si dos discos recuerdan la misma letra, gana la etiqueta del más reciente
        recordadas.setdefault(f["letra"], set()).add(f["serie"])
        etiquetas[f["letra"]] = f["etiqueta"] or ""
        letra_de[f["serie"]] = f["letra"]
    for d in montados.values():
        if d.etiqueta:
            etiquetas[d.letra] = d.etiqueta
    nuevas: dict[str, str] = {}
    for letra, serie in [*viejas.items(), *((l, s) for s, l in letra_de.items())]:     # discos que hoy están en otra letra
        d = montados.get(serie)
        if d is not None and d.letra != letra:
            nuevas.setdefault(letra, d.letra)
    estado = (recordadas, etiquetas, sistema, nuevas, set(montados))
    cambio = estado != (_recordadas, _etiquetas, _sistema, _viejas, _montados)
    _recordadas, _etiquetas, _sistema, _viejas, _montados = estado
    return cambio


def leer() -> bool:
    """Windows: pone al día la tabla `discos` con los discos conectados (los nuevos se anotan con su letra de hoy)
    y deja en memoria lo que usa el resto. No toca ninguna ruta. True si algo cambió desde la última vez."""
    if not plataforma.ES_WINDOWS:
        return False
    from . import db

    lista = plataforma.discos()
    montados = {d.serie: d for d in lista if d.serie}
    with db.conn() as c:
        crear_tabla(c)
        conocidas = {f["serie"]: f for f in _filas(c)}
        hoy = _hoy()
        for serie, d in montados.items():
            f = conocidas.get(serie)
            if f is None:
                c.execute("INSERT INTO discos(serie, etiqueta, letra, visto) VALUES (?,?,?,?)", (serie, d.etiqueta, d.letra, hoy))
            elif (f["etiqueta"] or "") != d.etiqueta or f["visto"] != hoy:
                c.execute("UPDATE discos SET etiqueta=?, visto=? WHERE serie=?", (d.etiqueta, hoy, serie))
        viejas = json.loads(db.get_meta(c, "discos_viejas") or "{}")
        filas = _filas(c)
    sistema = {d.letra for d in lista if d.es_sistema}
    cambio = _publicar(filas, montados, viejas, sistema)
    if cambio:
        from .api_helpers import reset_online_cache
        reset_online_cache()
    return cambio


def _reescribir(c, vieja: str, nueva: str) -> int:
    """Cambia `D:/` por `F:/` en las rutas de la base que existen en la letra nueva (así no se mezclan con las de otro disco que
    tuvo la `D:`) y no chocan con otra fila. `track_quality.path` acompaña a su tema: si no, la nota de calidad se volvería a medir."""
    cambiadas = 0
    for tabla, col in _CORRIGEN:
        try:
            filas = [r[0] for r in c.execute(f"SELECT {col} FROM {tabla} WHERE {col} >= ? AND {col} < ?", (vieja + "/", vieja + "0"))]
        except sqlite3.OperationalError:      # las tablas de la búsqueda de música se crean la primera vez que se usa
            continue
        for ruta in filas:
            destino = nueva + ruta[2:]
            if not _existe(destino) or c.execute(f"SELECT 1 FROM {tabla} WHERE {col}=?", (destino,)).fetchone():
                continue
            if tabla == "tracks":
                c.execute("UPDATE track_quality SET path=? WHERE path=? AND track_id IN (SELECT id FROM tracks WHERE path=?)", (destino, ruta, ruta))
            c.execute(f"UPDATE {tabla} SET {col}=? WHERE {col}=?", (destino, ruta))
            cambiadas += 1
    return cambiadas


def corregir() -> int:
    """Windows: cada disco recordado con la letra D: que hoy está en F: (y D: no tiene ese disco) pasa a F:. Devuelve cuántas filas cambió.

    Hace copia de seguridad antes, de a un disco por vez, y no corre con una importación de rekordbox en curso (queda para la próxima vuelta)."""
    if not plataforma.ES_WINDOWS:
        return 0
    from . import db, jobs

    if jobs.running("sync") or not _lock.acquire(blocking=False):
        return 0
    try:
        total = 0
        montados = {d.serie: d for d in plataforma.discos() if d.serie}
        with db.conn() as c:
            pendientes = [(f["serie"], f["etiqueta"], f["letra"], montados[f["serie"]].letra)
                          for f in _filas(c) if f["serie"] in montados and montados[f["serie"]].letra != f["letra"]]
        for serie, etiqueta_, vieja, nueva in pendientes:
            db.backup(min_hours=0)
            with db.conn() as c:
                n = _reescribir(c, vieja, nueva)
                c.execute("UPDATE discos SET letra=? WHERE serie=?", (nueva, serie))
                viejas = json.loads(db.get_meta(c, "discos_viejas") or "{}")
                viejas[vieja] = serie
                viejas.pop(nueva, None)
                db.set_meta(c, "discos_viejas", json.dumps(viejas))
                db.set_meta(c, "discos_ultima_correccion", json.dumps(
                    {"etiqueta": etiqueta_ or "", "de": vieja, "a": nueva, "filas": n, "fecha": datetime.now().isoformat(timespec="seconds")}))
            print(f"Batea: el disco «{etiqueta_ or serie}» pasó de {vieja} a {nueva}; {n} rutas actualizadas", file=sys.stderr)
            total += n
        if pendientes:
            leer()
        return total
    finally:
        _lock.release()


def aviso() -> dict | None:
    """Windows: la última corrección de letra, una sola vez (después de devolverla queda marcada como vista). Sin corrección nueva: None.

    `texto` es lo que muestra la pantalla. macOS: nunca hay registro, así que siempre es None."""
    if not plataforma.ES_WINDOWS:
        return None
    from . import db

    with db.conn() as c:
        crudo = db.get_meta(c, "discos_ultima_correccion")
        if not crudo or db.get_meta(c, "discos_aviso_visto") == crudo:
            return None
        db.set_meta(c, "discos_aviso_visto", crudo)
    r = json.loads(crudo)
    disco = f"Tu disco «{r['etiqueta']}»" if r.get("etiqueta") else "Tu disco"
    filas = r.get("filas", 0)
    r["texto"] = f"{disco} ahora está en {r['a']}. Batea actualizó {filas} {'tema' if filas == 1 else 'temas'}."
    return r


def actualizar() -> None:
    """Un ciclo: anota los discos conectados y corrige las letras que cambiaron. Corre en el hilo que vigila los discos."""
    if plataforma.ES_WINDOWS:
        try:
            leer()
            corregir()
        except Exception as e:  # noqa: BLE001  (un disco raro no debe parar el hilo que vigila)
            print(f"Batea: no pude revisar los discos ({e})", file=sys.stderr)
