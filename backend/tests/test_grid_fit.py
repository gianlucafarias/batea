"""La fase de la grilla propia: la línea va en el INICIO del ataque del bombo (como rekordbox con un bombo limpio).

La fase sale de un perfil de energía promediado sobre los beats (ver analysis.py): el ataque empieza donde ese perfil sube el 20 %
del tramo entre su base y su pico. En un bombo sintético de ataque seco cae a ~0 ms; con una rampa de ataque más lenta cae adentro
de la rampa (el 20 % de la subida). Lo que se exige es que el desfase sea el mismo para cualquier fase y tempo (dispersión
<= 4 ms) y que caiga entre el inicio y el final de la rampa.
"""
import unittest

import numpy as np

from batea import analysis as A


def kick(sr, attack=0.0005, dur=0.28):
    t = np.arange(int(sr * dur)) / sr
    x = np.sin(2 * np.pi * np.cumsum(45 + 110 * np.exp(-t * 40)) / sr) * np.exp(-t * 12)
    n = max(1, int(attack * sr))
    x[:n] *= np.linspace(0, 1, n)
    return x


def train(bpm, t0, sr=44100, secs=30.0, attack=0.0005, hats=True, seed=0):
    rng = np.random.default_rng(seed)
    y = np.zeros(int(sr * secs) + sr)
    per = 60.0 / bpm
    k = kick(sr, attack)
    beats = t0 + per * np.arange(int((secs - t0) / per) - 1)
    for b in beats:
        i = int(round(b * sr))
        y[i:i + len(k)] += k
        if hats:
            j = int(round((b + per / 2) * sr))
            y[j:j + 400] += rng.standard_normal(400) * np.exp(-np.arange(400) / 80) * 0.15
    return y[:int(sr * secs)], beats


def fit(y44, bpm):
    return fit_bpm(y44, bpm)[:2]


def fit_bpm(y44, bpm):
    import librosa
    y = librosa.resample(y44, orig_sr=44100, target_sr=A.SR, res_type="soxr_hq")
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=A.HOP))
    fr = librosa.fft_frequencies(sr=A.SR, n_fft=2048)
    lo = np.sqrt((S[fr < 200] ** 2).sum(0))
    onset = librosa.onset.onset_strength(y=y, sr=A.SR, hop_length=A.HOP, aggregate=np.median)
    return A._fit_grid_bpm(onset, lo, bpm, len(y) / A.SR, y44, 44100)


class FitGridTests(unittest.TestCase):
    def offsets(self, attack):
        out = []
        rng = np.random.default_rng(7)
        for bpm in (120.0, 128.0, 134.0, 140.0, 150.0):
            t0 = float(rng.uniform(0, 60 / bpm))
            y, beats = train(bpm, t0, attack=attack, seed=int(bpm))
            got, _ = fit(y, bpm)
            per = 60 / bpm
            err = ((got[:20] - beats[:20] + per / 2) % per - per / 2) * 1000
            self.assertLess(err.std(), 0.5, f"bpm {bpm}: la grilla es de tempo fijo")
            out.append(float(err.mean()))
        return out

    def test_el_desfase_no_depende_de_la_fase_ni_del_tempo(self):
        for attack in (0.0005, 0.004, 0.010):
            o = self.offsets(attack)
            self.assertLess(max(o) - min(o), 4.0, f"ataque {attack}: {o}")
            self.assertTrue(all(-2.0 <= x <= attack * 1000 * 0.5 + 2.0 for x in o), f"ataque {attack}: {o}")

    def test_bombo_en_cero_y_con_contratiempos(self):
        for bpm, t0 in ((128.0, 0.0), (124.0, 0.2371)):
            y, beats = train(bpm, t0)
            got, _ = fit(y, bpm)
            self.assertTrue(abs(got[0] - beats[0]) < 0.003 or abs(got[0] - beats[0]) > 0.4)   # (a 0 s puede caer antes de 0)
            self.assertTrue(all(np.diff(got) > 0))

    def test_bajo_de_contratiempo_mas_fuerte_que_el_bombo(self):
        # el bajo del contratiempo (senoide de 55 Hz, ataque de 40 ms, sostenido) pega más fuerte en graves que el bombo
        sr, bpm, t0, secs = 44100, 128.0, 0.2, 30.0
        per = 60 / bpm
        y, beats = train(bpm, t0, secs=secs, hats=False)
        y *= 0.35                                           # bombo más bajo que el bajo
        n = int(0.28 * sr)
        tt = np.arange(n) / sr
        bass = np.sin(2 * np.pi * 55 * tt) * np.minimum(1, tt / 0.04) * np.exp(-tt * 5) * 1.0
        for b in beats:
            i = int(round((b + per / 2) * sr))
            y[i:i + n] += bass[:len(y) - i]
        got, _ = fit(y, bpm)
        err = ((got[:20] - beats[:20] + per / 2) % per - per / 2) * 1000
        self.assertLess(abs(err.mean()), 15.0, f"la grilla quedó a {err.mean():+.1f} ms del bombo (media corchea = {per * 500:.0f})")

    def test_sin_audio_es_la_fase_vieja_con_la_constante(self):
        y, _ = train(128.0, 0.1)
        import librosa
        y22 = librosa.resample(y, orig_sr=44100, target_sr=A.SR)
        S = np.abs(librosa.stft(y22, n_fft=2048, hop_length=A.HOP))
        lo = np.sqrt((S[librosa.fft_frequencies(sr=A.SR, n_fft=2048) < 200] ** 2).sum(0))
        a, _ = A._fit_grid(lo, lo, 128.0, 30.0)
        b, _ = A._fit_grid(lo, lo, 128.0, 30.0, y, 44100)
        self.assertLess(abs(a[0] - b[0]), 0.03)

    def test_bombo_con_clic_y_cuerpo_grave_retrasado(self):
        # el caso de house/techno que la fase vieja (pico de graves - 12,5 ms) dejaba ~15 ms tarde: un clic seco y, 4 ms después, el
        # cuerpo grave (ruido < 120 Hz con ataque de 15 ms, distinto en cada beat para que el promedio no tenga el rizo de un seno puro).
        # La línea tiene que caer en el clic, no en el cuerpo.
        from scipy.signal import butter, sosfilt
        sr, bpm, secs = 44100, 124.0, 30.0
        per = 60 / bpm
        for t0 in (0.1731, 0.3):
            rng = np.random.default_rng(3)
            y = np.zeros(int(sr * secs))
            beats = t0 + per * np.arange(int((secs - t0) / per) - 1)
            nc, nb = int(0.012 * sr), int(0.25 * sr)
            tb = np.arange(nb) / sr
            env = np.minimum(1, tb / 0.015) * np.exp(-tb * 9)
            for b in beats:
                i = int(round(b * sr))
                y[i:i + nc] += rng.standard_normal(nc) * np.exp(-np.arange(nc) / (0.003 * sr)) * 2.0
                body = sosfilt(butter(2, 120, fs=sr, output="sos"), rng.standard_normal(nb)) * 14 * env
                j = i + int(0.004 * sr)
                y[j:j + nb] += body[:len(y) - j]
            got, _ = fit(y, bpm)
            err = ((got[:20] - beats[:20] + per / 2) % per - per / 2) * 1000
            self.assertLess(abs(err.mean()), 3.0, f"t0 {t0}: la grilla quedó a {err.mean():+.1f} ms del clic")
            self.assertLess(err.std(), 0.5)

    def test_tempo_con_decimales_no_se_corre_en_un_tema_largo(self):
        # 124,02 BPM de verdad, pero el detector grueso entrega 124: sin afinar, a los 6 min la grilla se corre ~46 ms
        bpm, t0 = 124.02, 0.1731
        y, beats = train(bpm, t0, secs=360.0, seed=5)
        got, _, fitted = fit_bpm(y, 124.0)
        self.assertAlmostEqual(fitted, bpm, delta=0.011)
        per = 60 / fitted
        err = ((got[-20:] - beats[-20:] + per / 2) % per - per / 2) * 1000          # los últimos 20 beats (a los 6 min)
        self.assertLess(np.abs(err).max(), 2.0, f"fin del tema: {err.round(1)}")
        err0 = ((got[:20] - beats[:20] + per / 2) % per - per / 2) * 1000
        self.assertLess(np.abs(err0).max(), 2.0, f"principio: {err0.round(1)}")

    def test_tempo_entero_sigue_entero(self):
        y, beats = train(128.0, 0.2, secs=240.0, seed=6)
        got, _, fitted = fit_bpm(y, 128.0)
        self.assertEqual(round(fitted, 2), 128.0)
        self.assertEqual(f"{round(fitted, 2):.2f}", "128.00")

    def test_sin_audio_cae_en_la_fase_gruesa(self):
        self.assertEqual(A.OLD_TO_RB, -0.030)


if __name__ == "__main__":
    unittest.main()
