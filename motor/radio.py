# -*- coding: utf-8 -*-
"""radio.py — Clutch Studio Etapa 7: acha trechos com MÚSICA (rádio do carro) no som do jogo.

Uso: radio.py <video> <inicio_s> <fim_s> <faixa_jogo(1..n)> <saida.json>

Por quê: música de rádio do GTA dentro do Short pode gerar reivindicação de Content ID. Com o som do jogo
numa faixa separada (OBS), o app abaixa/silencia só esses trechos e deixa a sua voz intacta.

Como (só numpy; o ffmpeg decodifica): janelas de 3 s a cada 1 s.
  batida   — o "ataque" do som (fluxo espectral) se repete num ritmo de música (70–180 BPM)?
Calibrado no vídeo de teste: som do jogo sozinho ≤ 0,30; o mesmo trecho com uma música por cima 0,6–0,8.
(Uma 2ª medida, "harmonia", foi testada e descartada: rock deu MENOS que o ruído do jogo — fica só no json.)
Música = batida ≥ 0,5 por ≥ 5 s seguidos. Conservador de propósito: na dúvida, NÃO é rádio. EXPERIMENTAL.
Saída: {"formato": "radio-v1", "trechos": [[ini, fim], ...] (s a partir do início do corte),
        "batida": [...], "harmonia": [...]} (1 valor por segundo, para calibrar)."""
import json
import subprocess
import sys

import numpy as np

SR = 16000
N_FFT = 2048
HOP = 512
DT = HOP / SR
JANELA_S = 3.0
LIMIAR_BATIDA = 0.50
MIN_TRECHO_S = 5.0
FLAGS = 0x08000000 if sys.platform == "win32" else 0


def erro(msg):
    sys.stderr.write("ERRO radio: " + msg + "\n")
    sys.exit(1)


def ler(video, ini, fim, faixa):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(ini), "-t", str(fim - ini), "-i", video,
                        "-map", f"0:a:{faixa - 1}", "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"],
                       capture_output=True, creationflags=FLAGS)
    return np.frombuffer(r.stdout, dtype="<f4")


def espectro(x):
    n = 1 + (len(x) - N_FFT) // HOP
    if n < 10:
        return None
    jan = np.hanning(N_FFT).astype("float32")
    quadros = np.lib.stride_tricks.as_strided(x, shape=(n, N_FFT), strides=(x.strides[0] * HOP, x.strides[0]))
    return np.abs(np.fft.rfft(quadros * jan, axis=1)).astype("float32")


def medir(mag):
    freqs = np.fft.rfftfreq(N_FFT, 1.0 / SR)
    log = np.log1p(mag * 100.0)
    fluxo = np.maximum(0.0, np.diff(log[:, freqs < 8000], axis=0)).sum(axis=1)
    fluxo = np.concatenate([[0.0], fluxo])
    banda = log[:, (freqs > 150) & (freqs < 5000)]
    banda = banda - banda.mean(axis=1, keepdims=True)                 # tira o "volume" e o ruído largo
    norma = np.linalg.norm(banda, axis=1) + 1e-6
    passo = max(1, int(round(0.25 / DT)))
    sim = np.zeros(len(banda))
    sim[:-passo] = (banda[:-passo] * banda[passo:]).sum(axis=1) / (norma[:-passo] * norma[passo:])
    energia = mag.sum(axis=1)
    w = int(round(JANELA_S / DT))
    lag0, lag1 = int(60.0 / 180 / DT), int(60.0 / 70 / DT) + 1
    batida, harmonia, tempos = [], [], []
    for a in range(0, max(1, len(fluxo) - w + 1), int(round(1.0 / DT))):
        f = fluxo[a:a + w] - fluxo[a:a + w].mean()
        ac = np.correlate(f, f, mode="full")[len(f) - 1:]
        bat = float(ac[lag0:lag1].max() / ac[0]) if ac[0] > 1e-9 and lag1 < len(ac) else 0.0
        silencio = energia[a:a + w].mean() < 1e-3
        batida.append(0.0 if silencio else max(0.0, bat))
        harmonia.append(0.0 if silencio else float(np.median(sim[a:a + w - passo])))
        tempos.append(a * DT)
    return np.asarray(tempos), np.asarray(batida), np.asarray(harmonia)


def trechos(tempos, batida, harmonia, dur):
    b = np.asarray(batida)
    if len(b) >= 3:                                         # mediana de 3: um pico isolado não vira música
        b = np.median(np.stack([np.r_[b[:1], b[:-1]], b, np.r_[b[1:], b[-1:]]]), axis=0)
    musica = b >= LIMIAR_BATIDA
    saida, ini = [], None
    for t, m in zip(tempos, musica):
        if m and ini is None:
            ini = t
        elif not m and ini is not None:
            if t + JANELA_S - ini >= MIN_TRECHO_S:
                saida.append([round(ini, 2), round(min(dur, t - 1.0 + JANELA_S), 2)])
            ini = None
    if ini is not None and dur - ini >= MIN_TRECHO_S:
        saida.append([round(ini, 2), round(dur, 2)])
    return saida


def main():
    if len(sys.argv) < 6:
        erro("uso: radio.py <video> <inicio> <fim> <faixa_jogo> <saida.json>")
    video, ini, fim, faixa, saida = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
    x = ler(video, ini, fim, faixa)
    mag = espectro(x) if len(x) > N_FFT * 4 else None
    if mag is None:
        res = {"formato": "radio-v1", "trechos": [], "batida": [], "harmonia": []}
    else:
        tempos, bat, har = medir(mag)
        res = {"formato": "radio-v1", "trechos": trechos(tempos, bat, har, fim - ini),
               "batida": [round(float(v), 3) for v in bat], "harmonia": [round(float(v), 3) for v in har]}
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(res, f)
    print(f"RADIO_OK - {len(res['trechos'])} trecho(s) com musica")


if __name__ == "__main__":
    main()
