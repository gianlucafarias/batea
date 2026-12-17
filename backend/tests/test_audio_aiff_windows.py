"""AIFF → WAV en Windows (docs/windows-etapa3.md, paso 2). `plataforma.ES_WINDOWS` se parcha: corre igual en Mac y en Windows.

Los archivos son AIFF generados con muestras inventadas. La ruta se prueba con `TestClient` (sin arrancar el servidor ni leer la biblioteca real).
"""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient

from batea import audio_win, config, db, plataforma

with tempfile.TemporaryDirectory() as _tmp, patch.object(config, "DB_PATH", Path(_tmp) / "batea.db"), patch.object(config, "ensure_dirs"):
    db.init()
    with patch.object(db, "init"):          # el módulo abre la base al importarse (igual que test_quality_api)
        from batea import api

RATE = 44100


def muestras(subtipo: str, frames: int = 20000, canales: int = 2, semilla: int = 1) -> np.ndarray:
    """Muestras ya en el tipo con el que se escriben y se leen: así la comparación es exacta."""
    rng = np.random.default_rng(semilla)
    if subtipo == "PCM_16":
        return rng.integers(-2 ** 15, 2 ** 15, (frames, canales), dtype=np.int64).astype(np.int16)
    if subtipo == "PCM_24":
        return (rng.integers(-2 ** 23, 2 ** 23, (frames, canales), dtype=np.int64) << 8).astype(np.int32)
    if subtipo == "PCM_32":
        return rng.integers(-2 ** 31, 2 ** 31, (frames, canales), dtype=np.int64).astype(np.int32)
    return rng.uniform(-1, 1, (frames, canales)).astype(np.float32)        # FLOAT


DTYPE = {"PCM_16": "int16", "PCM_24": "int32", "PCM_32": "int32", "FLOAT": "float32"}


def escribir_aiff(path: Path, subtipo: str, **kw) -> np.ndarray:
    x = muestras(subtipo, **kw)
    sf.write(str(path), x, RATE, format="AIFF", subtype=subtipo)
    return x


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "CACHE_DIR", self.root / "cache"))
        self.enterContext(patch.object(plataforma, "ES_WINDOWS", True))
        self.src = self.root / "musica"
        self.src.mkdir()
        self.rutas: dict[int, str] = {}
        self.enterContext(patch.object(api, "_real_path", lambda tid: self.rutas.get(tid)))
        self.client = TestClient(api.app)

    def pista(self, tid: int, nombre: str, subtipo: str = "PCM_16", **kw) -> np.ndarray:
        p = self.src / nombre
        x = escribir_aiff(p, subtipo, **kw)
        self.rutas[tid] = str(p)
        return x

    def get(self, tid: int, **headers):
        return self.client.get(f"/api/tracks/{tid}/audio", headers=headers)

    def cache(self) -> list[Path]:
        return sorted(audio_win.carpeta().glob("*")) if audio_win.carpeta().is_dir() else []


class ConversionTests(Base):
    def test_muestras_y_cabecera_exactas(self):
        for tid, subtipo in enumerate(("PCM_16", "PCM_24", "PCM_32", "FLOAT"), 1):
            with self.subTest(subtipo):
                x = self.pista(tid, f"t{tid}.aiff", subtipo)
                r = self.get(tid)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.headers["content-type"], "audio/wav")
                self.assertEqual(r.content[:4], b"RIFF")
                self.assertEqual(r.content[8:12], b"WAVE")
                wav = self.root / f"salida{tid}.wav"
                wav.write_bytes(r.content)
                info = sf.info(str(wav))
                self.assertEqual((info.format, info.subtype, info.frames, info.samplerate, info.channels),
                                 ("WAV", subtipo, len(x), RATE, 2))
                y, _ = sf.read(str(wav), dtype=DTYPE[subtipo], always_2d=True)
                np.testing.assert_array_equal(y, x)

    def test_mono_y_extension_en_mayusculas(self):
        x = self.pista(1, "mono.AIFF", "PCM_16", canales=1)
        r = self.get(1)
        (self.root / "m.wav").write_bytes(r.content)
        y, _ = sf.read(str(self.root / "m.wav"), dtype="int16", always_2d=True)
        np.testing.assert_array_equal(y, x)
        self.assertEqual(sf.info(str(self.root / "m.wav")).channels, 1)

    def test_aif_corto_con_mas_de_un_bloque(self):
        with patch.object(audio_win, "BLOQUE", 1000):
            x = self.pista(1, "a.aif", "PCM_24", frames=5555)
            (self.root / "b.wav").write_bytes(self.get(1).content)
        y, _ = sf.read(str(self.root / "b.wav"), dtype="int32", always_2d=True)
        np.testing.assert_array_equal(y, x)

    def test_range(self):
        self.pista(1, "a.aiff", "PCM_16")
        total = self.get(1).content
        r = self.get(1, Range="bytes=100-199")
        self.assertEqual(r.status_code, 206)
        self.assertEqual(r.content, total[100:200])
        self.assertEqual(r.headers["content-range"], f"bytes 100-199/{len(total)}")
        self.assertEqual(r.headers["content-length"], "100")
        r = self.get(1, Range="bytes=-50")
        self.assertEqual((r.status_code, r.content), (206, total[-50:]))
        r = self.get(1, Range=f"bytes={len(total) - 10}-")
        self.assertEqual((r.status_code, r.content), (206, total[-10:]))
        full = self.get(1)
        self.assertEqual(full.headers["accept-ranges"], "bytes")
        self.assertEqual(int(full.headers["content-length"]), len(total))

    def test_dos_pedidos_a_la_vez_convierten_una_sola_vez(self):
        self.pista(1, "a.aiff", "PCM_16", frames=50000)
        llamadas = []
        real = audio_win._convertir

        def lenta(origen, destino):
            llamadas.append(origen)
            time.sleep(0.3)               # da tiempo a que lleguen los demás pedidos
            real(origen, destino)

        res = []

        def pedir():
            res.append(TestClient(api.app).get("/api/tracks/1/audio"))

        with patch.object(audio_win, "_convertir", lenta):
            hilos = [threading.Thread(target=pedir) for _ in range(4)]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join()
        self.assertEqual(len(llamadas), 1)
        self.assertEqual([r.status_code for r in res], [200] * 4)
        self.assertEqual(len({r.content for r in res}), 1)
        self.assertEqual([p.suffix for p in self.cache()], [".wav"])      # y no queda ningún .part

    def test_el_segundo_pedido_sale_de_la_cache(self):
        self.pista(1, "a.aiff")
        primero = self.get(1).content
        with patch.object(audio_win, "_convertir") as conv:
            self.assertEqual(self.get(1).content, primero)
        conv.assert_not_called()

    def test_archivo_cambiado_se_convierte_de_nuevo(self):
        x1 = self.pista(1, "a.aiff", "PCM_16", semilla=1)
        r1 = self.get(1)
        # mismo nombre, otro contenido y otra fecha
        x2 = self.pista(1, "a.aiff", "PCM_16", semilla=2, frames=21000)
        st = os.stat(self.rutas[1])
        os.utime(self.rutas[1], ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        r2 = self.get(1)
        self.assertNotEqual(r1.content, r2.content)
        (self.root / "n.wav").write_bytes(r2.content)
        y, _ = sf.read(str(self.root / "n.wav"), dtype="int16", always_2d=True)
        np.testing.assert_array_equal(y, x2)
        self.assertEqual(len(self.cache()), 2)
        # solo cambia la fecha (mismo tamaño): también se convierte de nuevo
        st = os.stat(self.rutas[1])
        os.utime(self.rutas[1], ns=(st.st_atime_ns, st.st_mtime_ns + 7_000_000_000))
        self.get(1)
        self.assertEqual(len(self.cache()), 3)
        self.assertEqual(len(x1), 20000)

    def test_otro_tamano_con_la_misma_fecha_se_convierte_de_nuevo(self):
        self.pista(1, "a.aiff", "PCM_16", frames=20000)
        st = os.stat(self.rutas[1])
        self.get(1)
        self.pista(1, "a.aiff", "PCM_16", frames=20001)
        os.utime(self.rutas[1], ns=(st.st_atime_ns, st.st_mtime_ns))
        self.get(1)
        self.assertEqual(len(self.cache()), 2)

    def test_archivo_roto_da_error_claro_y_no_deja_restos(self):
        p = self.src / "roto.aiff"
        p.write_bytes(b"esto no es un AIFF" * 100)
        self.rutas[1] = str(p)
        r = self.get(1)
        self.assertEqual(r.status_code, 500)
        self.assertIn("No se pudo convertir el AIFF", r.json()["detail"])
        self.assertEqual(self.cache(), [])
        # y un pedido posterior vuelve a intentarlo (no se guardó nada)
        r = self.get(1)
        self.assertEqual(r.status_code, 500)


class LimiteTests(Base):
    def test_se_borran_los_menos_usados(self):
        for tid in (1, 2, 3):
            self.pista(tid, f"t{tid}.aiff", "PCM_16", frames=30000)
        self.get(1)
        self.get(2)
        wavs = {int(p.name.split("-")[0]): p for p in self.cache()}
        tam = wavs[1].stat().st_size
        os.utime(wavs[1], (1000, 1000))
        os.utime(wavs[2], (2000, 2000))
        with patch.object(audio_win, "LIMITE_BYTES", tam * 2 + tam // 2):
            self.get(1)                      # usar 1 lo vuelve el más reciente
            self.get(3)                      # entra 3: sobra uno y es el 2
        self.assertEqual(sorted(int(p.name.split("-")[0]) for p in self.cache()), [1, 3])

    def test_el_archivo_recien_agregado_se_conserva_aunque_solo_exceda_el_limite(self):
        self.pista(1, "a.aiff", frames=30000)
        with patch.object(audio_win, "LIMITE_BYTES", 10):
            r = self.get(1)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.cache()), 1)

    def test_el_total_nunca_pasa_del_limite(self):
        for tid in range(1, 6):
            self.pista(tid, f"t{tid}.aiff", "PCM_16", frames=30000, semilla=tid)
        self.get(1)
        tam = self.cache()[0].stat().st_size
        with patch.object(audio_win, "LIMITE_BYTES", tam * 3):
            for tid in range(1, 6):
                self.get(tid)
                self.assertLessEqual(sum(p.stat().st_size for p in self.cache()), tam * 3)
        self.assertEqual(len(self.cache()), 3)

    def test_al_arrancar_se_limpia(self):
        for tid in (1, 2, 3):
            self.pista(tid, f"t{tid}.aiff", frames=30000)
            self.get(tid)
        d = audio_win.carpeta()
        (d / "9-1-1.wav.part").write_bytes(b"resto")
        wavs = sorted(d.glob("*.wav"))
        for i, p in enumerate(wavs):
            os.utime(p, (1000 + i, 1000 + i))
        with patch.object(audio_win, "LIMITE_BYTES", wavs[0].stat().st_size * 2 + 10):
            audio_win.al_arrancar()
        self.assertEqual(sorted(d.glob("*.part")), [])
        self.assertEqual([p.name for p in sorted(d.glob("*.wav"))], [p.name for p in wavs[1:]])

    def test_al_arrancar_sin_carpeta_no_hace_nada(self):
        audio_win.al_arrancar()
        self.assertFalse(audio_win.carpeta().exists())


class TodoLoDemasIgualTests(Base):
    """Lo que no es AIFF en Windows, y todo en Mac, sale por el mismo `FileResponse` de siempre."""

    @staticmethod
    def respuesta_de_antes(ruta: str, mt: str):
        """La ruta como era antes del cambio."""
        app = FastAPI()

        @app.get("/a")
        def a():
            return FileResponse(ruta, media_type=mt)
        return TestClient(app).get("/a")

    def comparar(self, tid: int, mt: str):
        ahora = self.get(tid)
        antes = self.respuesta_de_antes(self.rutas[tid], mt)
        self.assertEqual(ahora.status_code, 200)
        self.assertEqual(ahora.content, antes.content)
        self.assertEqual(ahora.content, Path(self.rutas[tid]).read_bytes())
        for h in ("content-type", "content-length", "accept-ranges", "etag", "last-modified"):
            self.assertEqual(ahora.headers.get(h), antes.headers.get(h), h)
        self.assertEqual(ahora.headers["content-type"].split(";")[0], mt)
        self.assertEqual(self.get(tid, Range="bytes=10-29").content, antes.content[10:30])
        self.assertEqual(self.cache(), [])

    def test_mac_aiff_igual_que_antes(self):
        with patch.object(plataforma, "ES_WINDOWS", False), patch.object(audio_win, "_convertir") as conv:
            self.pista(1, "a.aiff")
            self.pista(2, "b.AIF", "PCM_24")
            self.comparar(1, "audio/aiff")
            self.comparar(2, "audio/aiff")
        conv.assert_not_called()

    def test_windows_otros_formatos_igual_que_antes(self):
        casos = {"a.wav": "audio/wav", "b.mp3": "audio/mpeg", "c.flac": "audio/flac", "d.ogg": "audio/ogg", "e.m4a": "audio/mp4"}
        with patch.object(audio_win, "_convertir") as conv:
            for tid, (nombre, mt) in enumerate(casos.items(), 1):
                p = self.src / nombre
                p.write_bytes(os.urandom(5000))
                self.rutas[tid] = str(p)
                self.comparar(tid, mt)
        conv.assert_not_called()

    def test_sin_ruta_sigue_siendo_404(self):
        self.assertEqual(self.get(99).status_code, 404)


if __name__ == "__main__":
    unittest.main()
