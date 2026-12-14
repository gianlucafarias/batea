#!/usr/bin/env python3
"""Limpia temas locales duplicados (misma ruta, source='local') que dejaron dos búsquedas simultáneas.

    python3 scripts/dedupe_local_tracks.py RUTA/batea.db            # simulacro: solo cuenta y muestra, no toca nada
    python3 scripts/dedupe_local_tracks.py RUTA/batea.db --apply    # hace la copia de seguridad y limpia de verdad

Por cada ruta repetida se conserva el tema con más datos tuyos (puntuación, energía, notas, etiquetas tuyas, cajas,
cues, grilla, relaciones, historial…), después el que tiene análisis y, si empatan, el de id más bajo. Lo que tenía el
otro tema (etiquetas, cajas, cues, relaciones, lo que muestra «Encontrados»…) pasa al que queda cuando a este le falta;
si el que queda ya lo tenía, se descarta el repetido. Al final se borra el tema repetido.

El simulacro trabaja sobre una copia en memoria: la base original no se escribe. Con --apply conviene cerrar Batea.
Solo usa la biblioteca estándar.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

# Columnas del análisis propio: si el tema que queda no está analizado y el repetido sí, se copian.
ANALYSIS_COLS = ("analyzed", "bpm", "key", "key_raw", "key_source", "key_ver", "energy_raw", "energy_auto", "energy_fine",
                 "intro_bars", "outro_bars", "breaks", "analysis_ver", "rb_offset_ms", "rb_offset_ver", "duration",
                 "artwork", "bitrate")
# Listas por tema sin clave única: se pasan solo si al que queda no le queda ninguna (mezclar dos listas las rompe).
WHOLE_LISTS = {"rb_cues", "user_cues", "rb_xml_tempo", "rb_xml_marks"}


def n(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def table_cols(c, table: str) -> list[str]:
    return [r[1] for r in c.execute(f'PRAGMA table_info("{table}")')]


def track_refs(c) -> list[tuple[str, str]]:
    """(tabla, columna) que apuntan a tracks(id): las claves foráneas del esquema y found_files.ref_id (sin clave)."""
    refs = []
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
        for fk in c.execute(f'PRAGMA foreign_key_list("{t}")').fetchall():
            if fk[2] == "tracks":
                refs.append((t, fk[3]))
    if "found_files" in {t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
        refs.append(("found_files", "ref_id"))
    return refs


def has_table(c, table: str) -> bool:
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def scores(c, tid: int, refs: list[tuple[str, str]]) -> tuple[int, int]:
    """(datos tuyos, datos de análisis) del tema: se compara en ese orden."""
    r = c.execute("SELECT rating, energy, notes, reviewed, meta_user, play_count, analyzed, energy_raw, bpm, key FROM tracks WHERE id=?",
                  (tid,)).fetchone()
    user = sum([bool(r["rating"]), r["energy"] is not None, bool(r["notes"]), r["reviewed"] is not None,
                bool(r["meta_user"]), bool(r["play_count"])])
    analysis = sum([r["analyzed"] is not None, r["energy_raw"] is not None, r["bpm"] is not None, r["key"] is not None])
    for t, col in refs:
        if t in ("found_files", "track_quality", "track_sources"):
            continue
        where = f'"{col}"=?' + (" AND source='user'" if t == "track_tags" else "")
        count = c.execute(f'SELECT COUNT(*) FROM "{t}" WHERE {where}', (tid,)).fetchone()[0]
        user += count
    if has_table(c, "track_quality"):
        analysis += c.execute("SELECT COUNT(*) FROM track_quality WHERE track_id=?", (tid,)).fetchone()[0]
    return user, analysis


def duplicate_groups(c) -> list[list[int]]:
    by_path: dict[str, list[int]] = {}
    for r in c.execute("SELECT id, path FROM tracks WHERE source='local' AND path IS NOT NULL ORDER BY id"):
        by_path.setdefault(n(r["path"]), []).append(r["id"])
    return [ids for ids in by_path.values() if len(ids) > 1]


def merge(c, keep: int, drop: int, refs: list[tuple[str, str]], log: list[str]) -> None:
    """Pasa lo del tema repetido al que queda (cuando a este le falta) y borra el repetido."""
    for t, col in refs:
        if t == "relations":
            continue  # abajo, con su propia regla
        if t in WHOLE_LISTS:
            if c.execute(f'SELECT 1 FROM "{t}" WHERE "{col}"=?', (keep,)).fetchone():
                moved = 0
            else:
                moved = c.execute(f'UPDATE "{t}" SET "{col}"=? WHERE "{col}"=?', (keep, drop)).rowcount
        else:  # OR IGNORE: lo que el que queda ya tenía (misma clave) no se pisa
            moved = c.execute(f'UPDATE OR IGNORE "{t}" SET "{col}"=? WHERE "{col}"=?', (keep, drop)).rowcount
        left = c.execute(f'SELECT COUNT(*) FROM "{t}" WHERE "{col}"=?', (drop,)).fetchone()[0]
        if moved or left:
            log.append(f"    {t}.{col}: {moved} pasan al tema {keep}" + (f", {left} se descartan (ya los tenía)" if left else ""))

    if has_table(c, "relations"):
        moved = dropped = 0
        for r in c.execute("SELECT id, a, b, kind, source FROM relations WHERE a=? OR b=?", (drop, drop)).fetchall():
            a, b = (keep if r["a"] == drop else r["a"]), (keep if r["b"] == drop else r["b"])
            if a == b:
                dropped += 1
                continue
            if r["kind"] != "history" and a > b:
                a, b = b, a  # las relaciones simétricas se guardan con a<b
            if c.execute("SELECT 1 FROM relations WHERE a=? AND b=? AND kind=? AND source=? AND id!=?",
                         (a, b, r["kind"], r["source"], r["id"])).fetchone():
                dropped += 1
                continue
            c.execute("UPDATE relations SET a=?, b=? WHERE id=?", (a, b, r["id"]))
            moved += 1
        if moved or dropped:
            log.append(f"    relations: {moved} pasan al tema {keep}, {dropped} se descartan (ya existían o unían a los dos repetidos)")
    if has_table(c, "mix_settings"):
        c.execute("DELETE FROM mix_settings WHERE a=b")

    cols = [x for x in ANALYSIS_COLS if x in table_cols(c, "tracks")]
    if cols and c.execute("SELECT analyzed FROM tracks WHERE id=?", (keep,)).fetchone()[0] is None \
            and c.execute("SELECT analyzed FROM tracks WHERE id=?", (drop,)).fetchone()[0] is not None:
        c.execute("UPDATE tracks SET " + ", ".join(f'"{x}"=(SELECT "{x}" FROM tracks WHERE id=?)' for x in cols) + " WHERE id=?",
                  [drop] * len(cols) + [keep])
        log.append(f"    tracks: el análisis del tema {drop} se copia al {keep}")
    c.execute("DELETE FROM tracks WHERE id=?", (drop,))  # con foreign_keys=ON borra en cascada lo que quedó colgando


def clean(c) -> list[str]:
    log: list[str] = []
    refs = track_refs(c)
    groups = duplicate_groups(c)
    log.append(f"{len(groups)} rutas con temas locales repetidos")
    for ids in groups:
        ranked = sorted(ids, key=lambda i: (tuple(-x for x in scores(c, i, refs)), i))
        keep, drops = ranked[0], ranked[1:]
        path = c.execute("SELECT path FROM tracks WHERE id=?", (keep,)).fetchone()[0]
        detail = ", ".join(f"#{i} (tuyos {scores(c, i, refs)[0]}, análisis {scores(c, i, refs)[1]})" for i in ids)
        log.append(f"  {path}\n    conserva #{keep}, borra {', '.join('#' + str(d) for d in drops)} · {detail}")
        for d in drops:
            merge(c, keep, d, refs, log)
    return log


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("db", type=Path, help="ruta de batea.db")
    ap.add_argument("--apply", action="store_true", help="hacer la limpieza de verdad (sin esto es un simulacro)")
    ap.add_argument("--dry-run", action="store_true", help="simulacro (es lo que se hace si no se pide --apply)")
    args = ap.parse_args()
    if args.apply and args.dry_run:
        ap.error("--apply y --dry-run se excluyen")
    if not args.db.is_file():
        print(f"No existe {args.db}", file=sys.stderr)
        return 2

    if not args.apply:
        uri = args.db.resolve().as_uri()
        work = sqlite3.connect(":memory:")  # copia en memoria: la base original no se escribe
        try:
            src = sqlite3.connect(f"{uri}?mode=ro", uri=True)
            src.backup(work)
        except sqlite3.OperationalError:  # base en modo WAL sin -shm: no se puede abrir de solo lectura; se lee tal cual está
            src = sqlite3.connect(f"{uri}?mode=ro&immutable=1", uri=True)
            src.backup(work)
        src.close()
        print(f"SIMULACRO sobre una copia en memoria de {args.db} (no se modifica nada)")
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = args.db.with_name(f"{args.db.stem}.antes-de-limpiar-{stamp}{args.db.suffix}")
        src = sqlite3.connect(args.db, timeout=30)  # consistente aunque haya un -wal pendiente
        dst = sqlite3.connect(backup)
        src.backup(dst)
        dst.close()
        src.close()
        print(f"Copia de seguridad: {backup}")
        work = sqlite3.connect(args.db, timeout=30)
    work.row_factory = sqlite3.Row
    work.execute("PRAGMA foreign_keys = ON")
    try:
        work.execute("BEGIN IMMEDIATE")
        log = clean(work)
        print("\n".join(log))
        if args.apply:
            work.commit()
            print("Listo.")
        else:
            work.rollback()
            print("Simulacro: no se cambió nada. Para limpiar de verdad, repetí con --apply.")
    except Exception:
        work.rollback()
        raise
    finally:
        work.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
