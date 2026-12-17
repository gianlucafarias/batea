"""Paso 3 de la etapa 3 de Windows: ¿el recorte de MP3 de Batea deja el audio del backend donde lo deja Edge?

Se corre en el job `audio-windows` (windows-latest) DESPUÉS de `audio_windows.py`, que deja en `resultados-audio/` los MP3 de cada clase
y dónde cae la ráfaga de ruido en Edge (`resultados.json`). Acá, por cada MP3:
  1. se decodifica con soundfile (libsndfile), igual que `analysis._load` en Windows (sin Essentia);
  2. se aplica el recorte real de Batea (`timeline.decode_trim_samples(..., "librosa")` y `timeline.recortar`), a la tasa nativa del archivo;
  3. se mide dónde cae la ráfaga y se resta lo que midió Edge.
La diferencia tiene que ser 0 muestras. El MP3 VBRI es sintético (A VERIFICAR): se informa, pero no hace fallar el job.

    python scripts/windows/grilla_windows.py --salida resultados-audio
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_windows as aw  # noqa: E402  (mismas funciones de medición que el paso 1)
from batea import plataforma, timeline  # noqa: E402


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", default="resultados-audio", help="carpeta que dejó audio_windows.py")
    out = Path(ap.parse_args().salida)
    data = json.loads((out / "resultados.json").read_text(encoding="utf-8"))

    L = ["# Grilla de MP3 en Windows: recorte de Batea contra Edge", "",
         f"`plataforma.ES_WINDOWS` = {plataforma.ES_WINDOWS}; `timeline.offset_version()` = {timeline.offset_version()}; libsndfile `{sf.__libsndfile_version__}`.",
         "Posición de la ráfaga tras decodificar con soundfile y aplicar el recorte de Batea, menos la posición en Edge (muestras nativas; 0 = coincide).",
         "", "| Clase | recorte de Batea | Batea (ráfaga) | Edge (ráfaga) | diferencia | |", "|---|---|---|---|---|---|"]
    filas, fallos = [], []
    if not plataforma.ES_WINDOWS:
        fallos.append("no corre en Windows: `timeline` usaría la tabla de Mac")
    for m in data["mp3"]:
        clase, sr, edge = m["clase"], m["sr"], m["edge"]
        if edge is None:
            fallos.append(f"{clase}: Edge no midió este archivo")
            continue
        path = out / "muestras" / data["archivos"][clase]["archivo"]
        trim = timeline.decode_trim_samples(str(path), sr, "librosa")
        y = timeline.recortar(sf.read(str(path), dtype="float32", always_2d=True)[0][:, 0], trim)
        batea = aw.lag_samples(aw.window(y, int(round(aw.BURST_S * sr))), sr)["corr"]
        dif = batea - edge
        sintetico = "VBRI" in clase
        marca = "OK" if dif == 0 else ("A VERIFICAR (VBRI sintético)" if sintetico else "FALLA")
        if dif and not sintetico:
            fallos.append(f"{clase}: la ráfaga cae {dif:+d} muestras respecto de Edge")
        L.append(f"| {clase} | {trim:+d} | {batea:+d} | {edge:+d} | {dif:+d} | {marca} |")
        filas.append({"clase": clase, "sr": sr, "recorte": trim, "batea": batea, "edge": edge, "diferencia": dif})
    if not filas:
        fallos.append("no hay ningún MP3 para comparar")
    L += ["", "Resultado: " + ("TODO COINCIDE" if not fallos else "FALLA: " + "; ".join(fallos))]
    (out / "grilla.md").write_text("\n".join(L), encoding="utf-8")
    (out / "grilla.json").write_text(json.dumps({"filas": filas, "fallos": fallos}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("\n".join(L))
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
