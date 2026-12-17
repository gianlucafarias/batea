"""Prueba de humo sin ventanas: `Batea --selftest` (o `python -m batea.main --selftest`).

Comprueba que la app empaquetada trae todo lo que necesita: interfaz, librerías nativas, análisis de
audio en un proceso aparte, el servidor MCP de los agentes y que arranca sin rekordbox. No abre ventanas,
no busca música en el disco ni toca tu biblioteca: pensado para correr con BATEA_HOME y BATEA_RB_DIR
apuntando a carpetas vacías (lo hace scripts/make_dist.sh).
"""
from __future__ import annotations

import os
import platform
import sys
import tempfile
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path


def _tone_wav(path: Path) -> None:
    """20 s de un acorde de Do mayor con pulso de 124 BPM: Camelot esperado 8B (Do mayor)."""
    import numpy as np
    import soundfile as sf

    sr = 44100
    t = np.arange(sr * 20) / sr
    chord = sum(np.sin(2 * np.pi * f * t) for f in (130.81, 164.81, 196.0, 261.63, 329.63, 392.0))
    pulse = (np.sin(2 * np.pi * (124 / 60) * t) > 0.6).astype(float) * 0.6 + 0.4
    sf.write(str(path), (chord * pulse / 8).astype("float32"), sr)


# ------------------------------------------------------------------ solo Windows (etapa 3, paso 5)
def _modulos_windows() -> str:
    """Los módulos que solo se usan en Windows viajan en el exe (psutil y los de Windows de batea)."""
    import importlib

    mods = ["psutil", "batea.arranque_win", "batea.audio_win", "batea.discos", "batea.rutas", "batea.plataforma"]
    for m in mods:
        importlib.import_module(m)
    return ", ".join(m.removeprefix("batea.") for m in mods)


def _webview_edge() -> str:
    """Carga el motor de WebView2 de pywebview (pythonnet y los DLL de .NET) sin abrir ninguna ventana."""
    from webview.platforms import edgechromium  # noqa: F401

    return "edgechromium carga, sin abrir ventana"


def _webview2_runtime() -> str:
    """Informa si el runtime de WebView2 figura en el registro. No falla: el equipo de prueba puede no tenerlo."""
    from . import arranque_win

    version = arranque_win.webview2_version()
    return f"runtime {version}" if version else "el runtime no figura en el registro (solo informa)"


def _sqlcipher_cifrada(tmp: Path) -> str:
    """Crea, cierra y reabre una base cifrada: prueba el DLL de cifrado, no solo el import."""
    from sqlcipher3 import dbapi2 as sqlcipher

    ruta = tmp / "cifrada.db"
    c = sqlcipher.connect(str(ruta))
    c.execute("PRAGMA key = 'clave-de-prueba'")
    c.execute("CREATE TABLE t(x)")
    c.execute("INSERT INTO t VALUES (42)")
    c.commit()
    c.close()
    assert not ruta.read_bytes().startswith(b"SQLite format 3"), "la base no quedó cifrada"
    c = sqlcipher.connect(str(ruta))
    try:
        c.execute("PRAGMA key = 'clave-de-prueba'")
        assert c.execute("SELECT x FROM t").fetchone()[0] == 42, "no leyó lo que escribió"
    finally:
        c.close()
    c = sqlcipher.connect(str(ruta))
    try:
        c.execute("PRAGMA key = 'otra-clave'")
        try:
            c.execute("SELECT x FROM t").fetchone()
        except sqlcipher.DatabaseError:
            pass
        else:
            raise AssertionError("abrió la base con una clave equivocada")
    finally:
        c.close()
    return f"SQLCipher {sqlcipher.sqlite_version}: cifra, abre con la clave y rechaza otra"


def _aiff_a_wav(tmp: Path) -> str:
    """Convierte un AIFF generado a WAV con `audio_win` y comprueba la cabecera, la duración y las muestras."""
    import numpy as np
    import soundfile as sf

    from . import audio_win

    sr, n = 44100, 44100
    muestras = (0.3 * np.sin(2 * np.pi * 440 * np.arange(n) / sr) * 32767).astype("int16")
    aiff = tmp / "prueba.aiff"
    sf.write(str(aiff), muestras, sr, format="AIFF", subtype="PCM_16")
    wav = audio_win.wav_de(1, aiff)
    cabecera = wav.read_bytes()[:12]
    assert cabecera[:4] == b"RIFF" and cabecera[8:12] == b"WAVE", cabecera
    info = sf.info(str(wav))
    assert info.frames == n and info.samplerate == sr, (info.frames, info.samplerate)
    leidas, _ = sf.read(str(wav), dtype="int16")
    assert np.array_equal(leidas, muestras), "las muestras cambiaron en la conversión"
    return f"AIFF 16 bit → WAV, {info.frames} muestras iguales"


def _discos() -> str:
    from . import plataforma

    lista = plataforma.discos()
    return f"{len(lista)} disco(s): " + ", ".join(d.raiz for d in lista)


def _checks_windows(tmp: Path) -> list[tuple[str, object]]:
    return [
        ("Windows: módulos propios y psutil", _modulos_windows),
        ("Windows: ventana de WebView2 (pythonnet, sin abrir ventana)", _webview_edge),
        ("Windows: runtime de WebView2 (informa, no falla)", _webview2_runtime),
        ("Windows: base SQLCipher de ejemplo", lambda: _sqlcipher_cifrada(tmp)),
        ("Windows: AIFF a WAV (audio_win)", lambda: _aiff_a_wav(tmp)),
        ("Windows: lista de discos", _discos),
    ]


def run() -> int:
    """Corre la prueba. Un exe de Windows sin consola (`--windowed`) no tiene stdout: el informe va a un archivo
    (`BATEA_SELFTEST_LOG` o `%LOCALAPPDATA%\\Batea\\Logs\\selftest.log`) y el código de salida es el mismo."""
    from . import plataforma

    if sys.stdout is not None or not plataforma.ES_WINDOWS:
        return _run()
    import contextlib

    log = Path(os.environ.get("BATEA_SELFTEST_LOG") or plataforma.carpeta_logs() / "selftest.log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8", buffering=1) as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
        return _run()


def _run() -> int:
    from . import config, plataforma, runtime

    fails: list[str] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn()
            print(f"  ok     {name}" + (f"  ({detail})" if detail else ""), flush=True)
        except Exception as e:  # noqa: BLE001
            fails.append(name)
            print(f"  FALLA  {name}: {type(e).__name__}: {e}", flush=True)
            traceback.print_exc()

    info = runtime.build_info()
    print(f"Batea selftest · versión {info['version']} (huella {str(info['fingerprint'])[:12]}) · empaquetada={runtime.frozen()}"
          f" · python {sys.version.split()[0]} · {platform.machine()}")
    for var in ("BATEA_HOME", "BATEA_RB_DIR"):
        if not os.environ.get(var):
            print(f"  ATENCIÓN: {var} no está definida: se usaría tu carpeta real. Abortando.")
            return 2

    def interface() -> str:
        idx = config.FRONTEND_DIST / "index.html"
        assert idx.exists(), f"falta {idx}"
        assert any((config.FRONTEND_DIST / "assets").iterdir()), "assets vacío"
        return str(config.FRONTEND_DIST)

    check("interfaz compilada", interface)

    def imports() -> str:
        import importlib

        mac = sys.platform == "darwin"     # el puente nativo y el ícono de la barra de menús son solo de macOS
        mods = ["numpy", "scipy", "sklearn", "numba", "librosa", "soundfile", "mutagen", "sqlcipher3", "pyrekordbox", "fastapi", "uvicorn", "mcp", "webview",
                *(["objc", "AppKit", "Foundation"] if mac else []), "batea.api", *(["batea.menubar"] if mac else []),
                "batea.links", "batea.mcp_server", "batea.keyfill", "batea.discover", "batea.nowplaying", "batea.export"]
        for m in mods:
            importlib.import_module(m)
        try:                       # Essentia es opcional: la versión para Intel no la trae
            importlib.import_module("essentia.standard")
            extra = " + essentia"
        except ImportError:
            extra = ", sin essentia (tonalidad con librosa)"
        return f"{len(mods)} módulos{extra}"

    check("librerías y módulos", imports)

    tmp = Path(tempfile.mkdtemp(prefix="batea-selftest-"))
    def mp3_encoder() -> str:
        from .audio_export import check_mp3

        with tempfile.TemporaryDirectory(dir=tmp) as folder:
            bitrate = check_mp3(Path(folder) / "prueba.mp3")
        return f"CBR {round(bitrate / 1000)} kbps"

    check("codificador MP3", mp3_encoder)

    wav = tmp / "acorde.wav"
    _tone_wav(wav)

    def analysis() -> str:
        from . import analysis as an

        with ProcessPoolExecutor(max_workers=1, initializer=an.low_priority) as pool:
            res = pool.submit(an.analyze_file, str(wav)).result(timeout=180)
        assert res["duration"] > 19, res["duration"]
        assert res["waveform"], "sin waveform"
        return f"bpm {res['bpm']}, tono {res['key']}, {res['duration']:.0f} s"

    check("análisis de audio en proceso aparte (librosa/numba)", analysis)

    def keyfill() -> str:
        from . import keyfill as kf

        with ProcessPoolExecutor(max_workers=1) as pool:
            key, strength, err = pool.submit(kf._safe, str(wav)).result(timeout=120)
        assert err is None, err
        assert key, "sin tonalidad"
        return f"{key} · {strength:.2f}"

    check("detector de tonalidad", keyfill)

    def rekordbox_missing() -> str:
        from . import api

        st = api.status()
        assert st["rekordbox_found"] is False, "debería no encontrar rekordbox en la carpeta vacía"
        return "arranca y avisa que no hay rekordbox"

    check("base propia y arranque sin rekordbox", rekordbox_missing)

    def mcp() -> str:
        from . import agents

        r = agents.test()
        assert r["ok"], r["message"]
        return r["message"]

    check("servidor MCP para agentes (proceso aparte)", mcp)

    def links() -> str:
        from . import links as lk

        assert lk.parse("batea://tema/123"), "no entiende batea://"
        return str(lk.APP_BUNDLE)

    check("links batea://", links)

    def updates_rules() -> str:
        """Bloquea solo si se sabe que la versión es menor que la mínima; sin datos, o con versiones raras, abre."""
        from . import updates

        data = {"version": "9.0.0", "min_version": "0.5.0"}
        assert updates.evaluate(data, "0.4.9")["must_update"] == updates.enforced(), "0.4.9 debería quedar por debajo de 0.5.0"
        assert not updates.evaluate(data, "0.5.0")["must_update"] and not updates.evaluate(data, "0.10.0")["must_update"]
        assert updates.evaluate(data, "0.5.0")["update_available"]
        assert not updates.evaluate(None, "0.1.0")["must_update"], "sin datos no se bloquea"
        assert not updates.evaluate(data, "dev")["must_update"] and not updates.evaluate(data, "?")["must_update"]
        assert updates.open_target().startswith(updates.ALLOWED_PREFIX)
        return f"bloqueo {'activo' if updates.enforced() else 'apagado (desarrollo)'}"

    check("actualización obligatoria (reglas)", updates_rules)

    def ask_first() -> str:
        """Una instalación nueva no busca música ni importa nada sola: espera a que la persona lo permita."""
        import time

        from . import db, discover

        db.init()
        with db.conn() as c:
            assert discover.auto_enabled(c) is False, "una instalación nueva no debería buscar sola"
        calls: list[int] = []
        real_start, real_volumes = discover.start, discover.volumes
        discover.start = lambda *a, **k: calls.append(1)     # simulada: no recorre tu disco
        discover.volumes = lambda: set()
        try:
            discover._watch_started = False
            discover.watch(delay=0.05, every=3600)
            time.sleep(4)
            assert not calls, "buscó música sin que nadie lo pidiera"
            discover.set_auto(True)                          # la persona lo permitió
            deadline = time.time() + 10
            while not calls and time.time() < deadline:
                time.sleep(0.1)
            assert calls, "permitida la búsqueda automática, no arrancó"
        finally:
            discover.start, discover.volumes = real_start, real_volumes
            discover.set_auto(False)
        return "no busca nada hasta que se le permite; después sí"

    check("primera vez: no arranca nada sin preguntar", ask_first)

    def local_import() -> str:
        """Una Mac sin rekordbox: traer una carpeta a mano. El artista y el título salen del nombre del archivo."""
        import time

        import numpy as np
        import soundfile as sf

        from . import db, discover, jobs

        db.init()
        folder = tmp / "Mi Musica"
        folder.mkdir()
        sr = 8000
        t = np.arange(sr * 130) / sr
        sf.write(str(folder / "Artista Uno - Tema Dos.wav"), (0.2 * np.sin(2 * np.pi * 220 * t)).astype("float32"), sr)
        job = discover.start([str(folder)])
        deadline = time.time() + 90
        while time.time() < deadline:
            j = next((x for x in jobs.list_jobs() if x["id"] == job.id), None)
            if j and j["status"] != "running":
                break
            time.sleep(0.5)
        with db.conn() as c:
            row = c.execute("SELECT title, artist, source FROM tracks WHERE source='local'").fetchone()
        assert row is not None, "no trajo el tema"
        assert (row["artist"], row["title"]) == ("Artista Uno", "Tema Dos"), dict(row)
        return "trae la carpeta y separa artista y título del nombre"

    check("sin rekordbox: traer una carpeta a mano", local_import)

    def sources_empty() -> str:
        """Sin rekordbox ni Traktor en esta Mac: la detección no explota y todo figura como no encontrado."""
        from . import db
        from .sources import registry

        db.init()
        old = os.environ.get("BATEA_TRAKTOR_DIR")
        os.environ["BATEA_TRAKTOR_DIR"] = str(tmp / "sin-traktor")      # nunca la carpeta real
        try:
            registry.forget()
            found = {s["kind"]: s for s in registry.detect_all()}
        finally:
            registry.forget()
            if old is None:
                os.environ.pop("BATEA_TRAKTOR_DIR", None)
            else:
                os.environ["BATEA_TRAKTOR_DIR"] = old
        assert {"rekordbox", "traktor", "serato"} <= set(found), list(found)
        assert not any(s["found"] for s in found.values()), found
        return "rekordbox, Traktor y Serato: no encontrados, sin errores"

    check("fuentes: detección sin programas", sources_empty)

    def dynamic_modules() -> str:
        """Los módulos que se cargan con importlib (lectores de cada programa, "sonando ahora" de Traktor) viajan en la app.

        PyInstaller no los ve al seguir los imports: de 0.3.0 a 0.5.0 la app salió sin el lector de rekordbox y nadie
        podía sincronizar (se veía "rekordbox no está en esta Mac"). Esta prueba lo detecta en la app empaquetada.
        """
        import importlib

        from .sources import registry

        mods = [spec[0] for spec in registry.ADAPTERS.values()] + ["batea.nowplaying_traktor"]
        for m in mods:
            importlib.import_module(m)
        for kind in registry.ADAPTERS:
            with registry.adapter(kind) as a:
                assert a is not None, f"el lector de {kind} no carga"
        return ", ".join(m.removeprefix("batea.") for m in mods)

    check("módulos que se cargan aparte (lector de rekordbox y otros)", dynamic_modules)

    def import_synthetic() -> str:
        """Importar un volcado sintético de Traktor en una base temporal: temas, caja, sesión, transición y resync."""
        import sqlite3

        from . import db
        from .jobs import Job
        from .sources import importer
        from .sources.base import Cue, SourceDump, SrcCrate, SrcPlay, SrcSession, SrcTrack

        c = sqlite3.connect(":memory:")
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        c.executescript(db.SCHEMA)
        for table, col, decl in db.MIGRATIONS:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}") if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")} else None
        c.execute("INSERT INTO tracks(rb_id, path, title, bpm, key, source) VALUES ('1', '/m/Uno.mp3', 'Uno', 130, '8A', 'rekordbox')")

        def dump(full: bool) -> SourceDump:
            tracks = [SrcTrack("a", "/M/UNO.mp3", title="Uno TK", bpm=128, key_camelot="9A", cues=[Cue("hot", 1000)]),
                      SrcTrack("b", "/m/dos.mp3", title="Dos", bpm=140, key_camelot="1A")]
            if not full:
                return SourceDump("traktor", tracks=tracks[:1])
            return SourceDump(
                "traktor", tracks=tracks, crates=[SrcCrate("p", "Lista", "playlist", track_ext_ids=["b", "a"])],
                sessions=[SrcSession("s", "Noche", "2026-05-01T22:00:00", [SrcPlay("a", 1), SrcPlay("b", 2), SrcPlay(None, 3)])])

        st = importer.import_dump(c, dump(True), Job("t", "t", "t"))
        q = lambda sql: [tuple(r) for r in c.execute(sql)]  # noqa: E731
        assert q("SELECT bpm, source FROM tracks WHERE rb_id='1'") == [(130.0, "rekordbox")], "pisó el BPM de rekordbox"
        assert q("SELECT COUNT(*) FROM tracks") == [(2,)] and st["nuevos"] == 1 and st["reproducciones sin tema"] == 1, st
        assert q("SELECT COUNT(*) FROM track_sources WHERE source='traktor'") == [(2,)]
        assert q("SELECT ct.position FROM crate_tracks ct JOIN crates c ON c.id=ct.crate_id WHERE c.rb_id='traktor:p' ORDER BY ct.position") == [(0,), (1,)]
        assert q("SELECT source, kind FROM relations") == [("history:traktor", "history")]
        assert q("SELECT COUNT(*) FROM crates WHERE kind='session' AND source='traktor'") == [(1,)]
        importer.import_dump(c, dump(False), Job("t", "t", "t"))
        assert q("SELECT COUNT(*) FROM track_sources WHERE source='traktor'") == [(1,)], "no borró lo que ya no viene"
        assert q("SELECT COUNT(*) FROM crates") == [(0,)] and q("SELECT COUNT(*) FROM relations") == [(0,)]
        assert q("SELECT source FROM tracks WHERE title='Dos'") == [("local",)]
        c.close()
        return "temas, caja, sesión, transición history:traktor y resync"

    check("fuentes: importar un volcado sintético", import_synthetic)

    if plataforma.ES_WINDOWS:                    # lo que solo existe en el exe de Windows
        for name, fn in _checks_windows(tmp):
            check(name, fn)

    print("\nRESULTADO:", "todo bien" if not fails else f"fallaron {len(fails)}: {', '.join(fails)}")
    return 0 if not fails else 1
