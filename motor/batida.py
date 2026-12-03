# -*- coding: utf-8 -*-
"""batida.py — mede a BATIDA de uma música (Clutch Studio, Música parte 3).

Uso: batida.py <musica> <saida.json>
Grava:
  {"duracao": 213.4, "bpm": 128.0, "clareza": 0.41, "batidas": [0.47, 0.94, ...],
   "drop": 61.9, "dropForca": 0.72, "energia": [...0–1 a cada 0,5 s...]}
  bpm      — andamento (60–180)
  clareza  — 0–1: quão marcada é a batida (eletrônica/funk/trap ≈ 1; lo-fi/piano ≈ 0,4). ≥ 0,6 = marcada
  batidas  — instantes (s) de cada batida
  drop     — onde a música "explode" (maior subida de energia), já encaixado numa batida
Só numpy (ffmpeg decodifica). Sem librosa.
"""
import json
import subprocess
import sys

import numpy as np

SR = 22050
N_FFT = 2048
HOP = 512
DT = HOP / SR                                     # ~23 ms por quadro
FLAGS = 0x08000000 if sys.platform == "win32" else 0


def erro(msg):
    sys.stderr.write("ERRO batida: " + msg + "\n")
    sys.exit(1)


def ler(caminho):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", caminho, "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"],
                       capture_output=True, creationflags=FLAGS)
    x = np.frombuffer(r.stdout, dtype="<f4")
    if len(x) < SR * 3:
        erro("não consegui ler o áudio (ou a música tem menos de 3 s)")
    return x


def envelope_ataques(x):
    """Força dos ataques (spectral flux em escala log) por quadro de ~23 ms."""
    n = 1 + (len(x) - N_FFT) // HOP
    janela = np.hanning(N_FFT).astype("float32")
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n)[:, None]
    env = np.zeros(n, dtype="float32")
    rms = np.zeros(n, dtype="float32")
    ant = None
    for a in range(0, n, 2048):                   # em blocos (música de 5 min não estoura a memória)
        quadros = x[idx[a:a + 2048]]
        rms[a:a + len(quadros)] = np.sqrt(np.mean(quadros * quadros, axis=1))
        S = np.log1p(10.0 * np.abs(np.fft.rfft(quadros * janela, axis=1)))
        prev = np.vstack([ant[None, :] if ant is not None else S[:1], S[:-1]])
        env[a:a + len(quadros)] = np.maximum(0.0, S - prev).sum(axis=1)
        ant = S[-1]
    media = np.convolve(env, np.ones(16) / 16, mode="same")   # tira a "tendência" (~0,4 s)
    env = np.maximum(0.0, env - media)
    return env / (env.max() + 1e-9), rms


def andamento(env):
    """(bpm, clareza) pela autocorrelação do envelope (até 120 s)."""
    e = env[: int(120 / DT)]
    e = e - e.mean()
    ac = np.correlate(e, e, mode="full")[len(e) - 1:]
    ac = ac / (ac[0] + 1e-9)
    melhor, bpm_m, val_m = -1.0, 120.0, 0.0
    for bpm in np.arange(60.0, 180.5, 0.5):
        lag = 60.0 / bpm / DT
        l0 = int(lag)
        v = ac[l0] * (1 - (lag - l0)) + ac[l0 + 1] * (lag - l0)
        # preferência suave por 90–150 BPM (evita escolher metade/dobro do andamento)
        peso = np.exp(-0.5 * (np.log2(bpm / 120.0) / 0.9) ** 2)
        if v * peso > melhor:
            melhor, bpm_m, val_m = v * peso, float(bpm), float(v)
    # clareza = o pico da batida se destaca do "normal" da autocorrelação (mediana entre 60 e 180 BPM)?
    # Calibrado em músicas de teste: bateria marcada ≈ 1,0–1,1; acordes calmos sem percussão ≈ 0,4.
    faixa = ac[int(60 / 180 / DT):int(60 / 60 / DT) + 1]
    return bpm_m, float(np.clip(val_m - np.median(faixa), 0.0, 1.0))


def batidas(env, bpm):
    """Grade de batidas: a fase que soma mais ataques."""
    per = 60.0 / bpm / DT
    melhor_f, melhor_s = 0.0, -1.0
    for f in np.arange(0.0, per, 0.5):
        pos = np.round(np.arange(f, len(env) - 1, per)).astype(int)
        s = float(env[pos].sum())
        if s > melhor_s:
            melhor_f, melhor_s = f, s
    return [round(float(p * DT), 3) for p in np.arange(melhor_f, len(env) - 1, per)]


def achar_drop(rms, grade, duracao, x=None):
    """Maior subida de energia (4 s depois vs 4 s antes), encaixada na batida mais próxima."""
    passo = int(0.5 / DT)
    energia = np.array([rms[k:k + passo].mean() for k in range(0, len(rms), passo)])
    energia = energia / (energia.max() + 1e-9)
    w = 8                                          # 8 × 0,5 s = 4 s
    melhor_t, melhor_v = 0.0, 0.0
    for k in range(w, len(energia) - w):
        t = k * 0.5
        if t < 4.0 or t > duracao - 8.0:
            continue
        v = energia[k:k + w].mean() - energia[k - w:k].mean()
        if v > melhor_v:
            melhor_t, melhor_v = t, float(v)
    # refina na própria onda (blocos de 5 ms): o 1º instante em que o volume passa da metade do caminho
    # entre o "antes" e o "depois" do drop. (O quadro de 93 ms da análise borra o instante em ~0,1 s.)
    if x is not None:
        bloco = int(0.005 * SR)
        a, b = max(0, int((melhor_t - 1.5) * SR)), min(len(x), int((melhor_t + 1.5) * SR))
        seg = x[a:b][: (b - a) // bloco * bloco].reshape(-1, bloco)
        if len(seg) > 40:
            env5 = np.sqrt((seg * seg).mean(axis=1))
            env5 = np.convolve(env5, np.ones(4) / 4, mode="same")
            meio = len(env5) // 2
            antes = float(np.median(env5[: max(1, meio - 60)]))
            depois = float(np.percentile(env5[meio:], 90))
            if depois > antes * 1.5:
                acima = np.nonzero(env5 > antes + 0.5 * (depois - antes))[0]
                if len(acima):
                    melhor_t = (a + int(acima[0]) * bloco) / SR
    # encaixa na batida só se ela estiver bem perto (senão confia no instante medido)
    if grade:
        perto = min(grade, key=lambda b: abs(b - melhor_t))
        if abs(perto - melhor_t) <= 0.04:
            melhor_t = perto
    return round(melhor_t, 3), round(float(np.clip(melhor_v * 2.5, 0.0, 1.0)), 3), \
        [round(float(v), 3) for v in energia]


def main():
    if len(sys.argv) < 3:
        erro("uso: batida.py <musica> <saida.json>")
    x = ler(sys.argv[1])
    duracao = len(x) / SR
    env, rms = envelope_ataques(x)
    bpm, clareza = andamento(env)
    grade = batidas(env, bpm)
    drop, forca, energia = achar_drop(rms, grade, duracao, x)
    saida = {"duracao": round(duracao, 2), "bpm": bpm, "clareza": round(clareza, 3), "batidas": grade,
             "drop": drop, "dropForca": forca, "energia": energia}
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(saida, f)
    print(json.dumps({k: saida[k] for k in ("duracao", "bpm", "clareza", "drop", "dropForca")}))


if __name__ == "__main__":
    main()
