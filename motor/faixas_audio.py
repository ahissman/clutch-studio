# -*- coding: utf-8 -*-
"""faixas_audio.py — descobre qual faixa de áudio é a VOZ, qual é o JOGO e qual é a MISTURA
(Clutch Studio, Etapa 3a).

Uso: faixas_audio.py <video> [segundos=600]
Imprime um JSON:
  {"total": 4, "faixas": [{"n": 1, "db": -36.2, "silencio": 0.26, "voz": 0.25, "corr": 0.98}, ...],
   "voz": 2, "jogo": 3, "mix": 1, "modo": "separado" | "misturado", "motivo": "..."}
(números de faixa 1-based, como o OBS mostra; `voz`/`jogo`/`mix` = null quando não há)

Regra (medida em gravações reais do OBS com 4 faixas):
  - faixa muda (média < -70 dB) é ignorada;
  - MISTURA = a faixa cujo volume acompanha a SOMA das outras (correlação ≥ 0,9);
  - VOZ = entre as que sobram, a com mais silêncio entre os sons + mais trechos vozeados
    (ninguém fala o tempo todo; o jogo faz som contínuo);
  - JOGO = a mais alta das que sobram.
Lê só os primeiros `segundos` de cada faixa (rápido mesmo em vídeo de horas). Só numpy.
"""
import json
import subprocess
import sys

import numpy as np

SR = 16000
N = SR // 2                      # frames de 0,5 s
FLAGS = 0x08000000 if sys.platform == "win32" else 0


def erro(msg, code=1):
    sys.stderr.write("ERRO faixas_audio: " + msg + "\n")
    sys.exit(code)


def contar_faixas(video):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", video], capture_output=True, text=True, creationflags=FLAGS)
    return len(r.stdout.split())


def ler(video, t, segundos):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-map", f"0:a:{t}", "-ac", "1", "-ar", str(SR),
                        "-t", str(segundos), "-f", "s16le", "pipe:1"], capture_output=True, creationflags=FLAGS)
    x = np.frombuffer(r.stdout, dtype="<i2").astype("float32") / 32768.0
    n = len(x) // N
    return x[:n * N].reshape(n, N) if n else np.zeros((0, N), dtype="float32")


def fracao_vozeada(frames):
    """Fração de subframes de 25 ms com periodicidade de voz (60–400 Hz)."""
    vozeados = total = 0
    for f in frames[::2]:
        if np.sqrt(np.mean(f * f)) < 0.004:
            continue
        for i in range(0, N - 400, 800):
            s = f[i:i + 400] - f[i:i + 400].mean()
            e = float(np.dot(s, s))
            if e < 1e-6:
                continue
            total += 1
            ac = np.correlate(s, s, "full")[399:] / (e + 1e-9)
            if ac[40:266].max() > 0.5:
                vozeados += 1
    return vozeados / max(1, total)


def main():
    if len(sys.argv) < 2:
        erro("uso: faixas_audio.py <video> [segundos]")
    video = sys.argv[1]
    segundos = int(sys.argv[2]) if len(sys.argv) > 2 else 600
    total = contar_faixas(video)
    if total == 0:
        erro("o vídeo não tem nenhuma faixa de áudio")
    faixas, envs = [], {}
    for t in range(total):
        fr = ler(video, t, segundos)
        rms = np.sqrt(np.mean(fr * fr, axis=1)) if len(fr) else np.zeros(1)
        db = float(20 * np.log10(np.mean(rms) + 1e-9))
        silencio = float(np.mean(rms < 0.15 * np.percentile(rms, 90))) if db > -70 else 1.0
        faixas.append({"n": t + 1, "db": round(db, 1), "silencio": round(silencio, 2),
                       "voz": round(fracao_vozeada(fr), 2) if db > -70 else 0.0, "corr": None})
        if db > -70:
            envs[t] = rms

    vivas = sorted(envs)
    saida = {"total": total, "faixas": faixas, "voz": None, "jogo": None, "mix": None}
    if len(vivas) <= 1:
        saida.update(modo="misturado", motivo="só uma faixa com som — voz e jogo estão juntos")
        if vivas:
            saida["mix"] = vivas[0] + 1
        print(json.dumps(saida, ensure_ascii=False))
        return

    n = min(len(envs[t]) for t in vivas)
    mix = None
    if len(vivas) >= 3:
        for t in vivas:
            outros = sum(envs[o][:n] for o in vivas if o != t)
            c = float(np.corrcoef(envs[t][:n], outros)[0, 1]) if np.std(outros) > 0 and np.std(envs[t][:n]) > 0 else 0.0
            faixas[t]["corr"] = round(c, 2)
        melhor = max(vivas, key=lambda t: faixas[t]["corr"] or 0)
        if (faixas[melhor]["corr"] or 0) >= 0.9:
            mix = melhor
    resto = [t for t in vivas if t != mix]
    voz = max(resto, key=lambda t: faixas[t]["silencio"] + faixas[t]["voz"])
    jogos = [t for t in resto if t != voz]
    jogo = max(jogos, key=lambda t: faixas[t]["db"]) if jogos else None
    if jogo is None:   # 2 faixas e uma é a mistura: não dá para separar o jogo
        saida.update(modo="misturado", mix=(mix + 1) if mix is not None else voz + 1,
                     motivo="não achei uma faixa só do jogo")
    else:
        saida.update(modo="separado", voz=voz + 1, jogo=jogo + 1, mix=(mix + 1) if mix is not None else None,
                     motivo=f"voz = faixa {voz + 1} (mais pausas e fala), jogo = faixa {jogo + 1}"
                            + (f", mistura = faixa {mix + 1}" if mix is not None else ""))
    print(json.dumps(saida, ensure_ascii=False))


if __name__ == "__main__":
    main()
