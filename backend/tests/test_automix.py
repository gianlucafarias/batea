"""Reglas de la mezcla automática con grillas y cues sintéticas."""
from dataclasses import replace
import unittest

from batea import automix


def track(**overrides):
    base = automix.MixTrack(list(range(0, 256, 2)), "rekordbox", 120, "8A", 32, 32, [], [])
    return replace(base, **overrides)


class AutoMixTests(unittest.TestCase):
    def test_cues_con_nombre_y_alineacion_a_frase(self):
        a = track(cues=[{"name": " HASTA   ACÁ ", "start_ms": 179500}])
        b = track(cues=[{"name": "Drop", "start_ms": 2000}, {"name": "Empezá ", "start_ms": 17500}])
        result = automix.plan_mix(a, b)
        self.assertEqual(result["mix"], {
            "v": 1, "mixBar": 88, "startBar": 9, "nudge": 0,
            "style": "bass", "length": 32, "custom": False, "automation": None,
        })
        self.assertIn("cue de entrada", result["reasons"])
        self.assertIn("cue de salida", result["reasons"])

    def test_hot_cues_sin_nombre_y_espacio_para_la_mezcla(self):
        a = track(outro_bars=4, cues=[{"kind": "hot", "name": None, "start_ms": 12000}])
        b = track(cues=[{"kind": "hot", "start_ms": 64000}])
        result = automix.plan_mix(a, b)
        self.assertEqual(result["mix"]["startBar"], 0)
        self.assertEqual(result["mix"]["mixBar"], 112)
        self.assertEqual(result["mix"]["length"], 16)
        self.assertIn("Outro corto (4 c)", result["warnings"])
        self.assertEqual(automix.plan_mix(track(outro_bars=8), track())["warnings"], [])
        self.assertEqual(result["confidence"], "media")

        late = track(downbeats=list(range(0, 250, 2)), cues=[{"name": "out", "start_ms": 248000}])
        mix = automix.plan_mix(late, b)["mix"]
        self.assertEqual(mix["mixBar"], 88)
        self.assertLessEqual(mix["mixBar"] + mix["length"], len(late.downbeats))

    def test_largo_redondeado_y_estructura_faltante(self):
        for outro, intro, length in [(96, 64, 64), (63, 64, 32), (17, 32, 16), (0, 32, 16), (64, None, 16), (None, 64, 16)]:
            with self.subTest(outro=outro, intro=intro):
                result = automix.plan_mix(track(outro_bars=outro), track(intro_bars=intro))
                self.assertEqual(result["mix"]["length"], length)
                if outro is None or intro is None:
                    self.assertEqual(result["confidence"], "baja")

        a = track(downbeats=list(range(24)), outro_bars=64)
        mix = automix.plan_mix(a, track(intro_bars=64))["mix"]
        self.assertEqual(mix["length"], 16)
        self.assertLessEqual(mix["mixBar"] + mix["length"], len(a.downbeats))

    def test_bpm_directo_mitad_y_doble_con_el_mismo_umbral(self):
        for bpm in (124.8, 62.4, 249.6, 115.2, 57.6, 230.4):
            with self.subTest(bpm=bpm):
                result = automix.plan_mix(track(), track(bpm=bpm))
                self.assertEqual(result["mix"]["style"], "bass")
                self.assertEqual(result["confidence"], "alta")
        for bpm in (127.2, 63.6, 254.4):
            with self.subTest(bpm=bpm):
                result = automix.plan_mix(track(), track(bpm=bpm))
                self.assertEqual(result["mix"]["style"], "cut")
                self.assertEqual(result["confidence"], "baja")
                self.assertIn("Revisar: salto de BPM de 6 %", result["warnings"])

    def test_tonos_confianza_y_evitar(self):
        for key in ("8A", "9A", "8B", None):
            with self.subTest(key=key):
                result = automix.plan_mix(track(), track(grid="user", key=key))
                self.assertEqual(result["confidence"], "alta")
                self.assertEqual(result["mix"]["length"], 32)
        self.assertEqual(automix.plan_mix(track(key="12A"), track(key="1A"))["confidence"], "alta")
        self.assertEqual(automix.plan_mix(track(bpm=None), track())["confidence"], "media")
        clash = automix.plan_mix(track(), track(key="2A"), avoid=True)
        self.assertEqual(clash["confidence"], "media")
        self.assertEqual(clash["mix"]["length"], 16)
        self.assertEqual(clash["warnings"], ["Tonos chocan", "Marcaste este par para evitar"])

    def test_tono_arriesgado_o_ausente_no_choca(self):
        for key in ("10A", "9B", "Am", "Dm", "xx"):
            with self.subTest(key=key):
                result = automix.plan_mix(track(), track(key=key))
                self.assertNotIn("Tonos chocan", result["warnings"])
        self.assertNotIn("Tonos chocan", automix.plan_mix(track(key=None), track(key="3A"))["warnings"])
        self.assertIn("Tonos chocan", automix.plan_mix(track(key="Am"), track(key="Fm"))["warnings"])

    def test_cue_de_entrada_al_final_y_ventana_de_graves(self):
        b = track(cues=[{"name": "in", "start_ms": 250000}])
        mix = automix.plan_mix(track(), b)["mix"]
        self.assertLessEqual(mix["startBar"] + mix["length"], len(b.downbeats))
        # graves solo en la ventana de la mezcla: un intro largo con graves más allá no cuenta
        low = [0.1] * 32 + [0.9] * 96
        a = track(low_by_bar=low)
        self.assertEqual(automix.plan_mix(a, track(low_by_bar=low, intro_bars=64))["mix"]["style"], "bass")
        quiet = [0.1] * 128
        self.assertEqual(automix.plan_mix(track(low_by_bar=quiet, outro_bars=32), track(low_by_bar=quiet, intro_bars=64))["mix"]["style"], "blend")

    def test_grilla_aproximada_y_graves(self):
        for grid, style in [("analysis", "bass"), ("bpm", "cut"), ("none", "cut")]:
            with self.subTest(grid=grid):
                result = automix.plan_mix(track(), track(grid=grid))
                self.assertEqual(result["confidence"], "baja")
                self.assertEqual(result["mix"]["style"], style)
                self.assertIn("grilla aproximada", result["warnings"][0].lower())

        a = track(low_by_bar=[0.6] * 96 + [0.1] * 32)
        b = track(low_by_bar=[0.1] * 32 + [0.6] * 96)
        self.assertEqual(automix.plan_mix(a, b)["mix"]["style"], "blend")
        self.assertEqual(automix.plan_mix(a, replace(b, low_by_bar=[0.1] * 31))["mix"]["style"], "bass")
        self.assertEqual(automix.plan_mix(a, replace(b, bpm=140))["mix"]["style"], "cut")
