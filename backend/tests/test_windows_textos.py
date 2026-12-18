"""Textos de Windows: los mensajes del motor que nombran la Mac, el Finder o el Explorador.

Corre en macOS parchando `plataforma.ES_WINDOWS`. Cada mensaje se prueba en las dos plataformas: en Mac sigue idéntico."""
import tempfile
import unittest
from pathlib import Path
from subprocess import CalledProcessError
from unittest.mock import patch

from fastapi import HTTPException

from batea import api, audio_export, export, plataforma


class TextosTests(unittest.TestCase):
    def reveal_error(self, windows: bool) -> str:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "mix.wav"
            f.write_bytes(b"x")
            with patch.dict(audio_export._finished, {"job1": f}, clear=True), \
                    patch.object(plataforma, "ES_WINDOWS", windows), \
                    patch.object(plataforma, "revelar", side_effect=CalledProcessError(1, "x")):
                with self.assertRaises(HTTPException) as cm:
                    audio_export.reveal("job1")
        self.assertEqual(cm.exception.status_code, 500)
        return cm.exception.detail

    def test_mostrar_archivo_exportado(self):
        self.assertEqual(self.reveal_error(False), "No pude mostrar el archivo en Finder.")
        self.assertEqual(self.reveal_error(True), "No pude mostrar el archivo en el Explorador.")

    def razon(self, windows: bool) -> str:
        with patch.object(plataforma, "ES_WINDOWS", windows):
            ts = {t["id"]: t for t in export.targets([])}
        return ts["rekordbox"]["reason"]

    def test_destino_de_exportacion_no_encontrado(self):
        self.assertEqual(self.razon(False), "No encontré rekordbox en esta Mac")
        self.assertEqual(self.razon(True), "No encontré rekordbox en esta PC")

    def refresh_error(self, windows: bool) -> str:
        with patch.object(plataforma, "ES_WINDOWS", windows), patch.object(api.rbsync, "rekordbox_available", return_value=False):
            with self.assertRaises(HTTPException) as cm:
                api.refresh_cues()
        self.assertEqual(cm.exception.status_code, 404)
        return cm.exception.detail

    def test_actualizar_cues_sin_rekordbox(self):
        self.assertEqual(self.refresh_error(False), "No encontré rekordbox en esta Mac")
        self.assertEqual(self.refresh_error(True), "No encontré rekordbox en esta PC")

    def test_translocacion_es_solo_de_mac(self):
        """El aviso de «mové Batea a Aplicaciones» no puede salir en Windows: la ruta del exe nunca lleva AppTranslocation."""
        from batea import runtime
        with patch.object(runtime.sys, "executable", r"C:\Users\x\AppData\Local\Batea\Batea.exe"):
            self.assertFalse(runtime.translocated())


if __name__ == "__main__":
    unittest.main()
