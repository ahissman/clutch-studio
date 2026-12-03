# -*- coding: utf-8 -*-
"""analyze_audio.py — sinais de ÁUDIO para o score de viralidade (ClipOS fase A).

Uso: analyze_audio.py <pasta> <videoId> [voz=N] [jogo=M]
Lê <pasta>/video_<videoId>.mp4 pelo pipe do ffmpeg (PCM 16 kHz mono, nada de wav
de 1 h no disco) e grava <pasta>/sinais_audio_<videoId>.json com arrays por
frame de 0,5 s.

GameClipOS (Etapa 3a): com `voz=N jogo=M` (números de faixa 1-based, como no OBS)
os sinais de voz saem SÓ da faixa do microfone e os de jogo SÓ da faixa do jogo.
Sem eles, tudo sai da 1ª faixa (vídeo com áudio misturado).
Sinais de voz:
  rms    — energia (loudness) do frame
  pico   — valor absoluto máximo
  zcr    — taxa de cruzamentos por zero (chiado/consoantes)
  flat   — flatness espectral 80–4000 Hz (0 = tom puro/voz, 1 = ruído)
  pitch  — F0 mediana dos subframes vozeados (Hz) ou 0
  voz    — fração de subframes vozeados (0–1)
  riso   — heurística de risada: modulação 3–8 Hz do envelope + voz + energia (0–1)
  grito  — fala muito mais alta que a sua fala normal (0–1)
Sinais do jogo:
  jogo    — energia (rms) do som do jogo
  impacto — estouro repentino no som do jogo: explosão, tiro, batida (0–1)
Só numpy. Progresso em progress_<videoId>.txt (regra do produto: dado por ARQUIVO).
"""
import json
import os
import subprocess
import sys

import numpy as np

SR = 16000
HOP = 0.5                     # s por frame de saída
N = int(SR * HOP)             # 8000 amostras
SUB = 400                     # 25 ms
SUB_HOP = 200                 # 12,5 ms
LAG_MIN, LAG_MAX = SR // 400, SR // 60     # 60–400 Hz
ENV_HOP = 320                 # envelope a 50 Hz (20 ms)
JANELA_ENV = 100              # 2 s de envelope para a modulação


def erro(msg, code=1):
    sys.stderr.write("ERRO analyze_audio: " + msg + "\n")
    sys.exit(code)


if len(sys.argv) < 3:
    erro("uso: analyze_audio.py <pasta> <videoId> [voz=N] [jogo=M]")
pasta, vid = sys.argv[1], sys.argv[2]
opcoes = dict(a.split("=", 1) for a in sys.argv[3:] if "=" in a)
FAIXA_VOZ = int(opcoes.get("voz") or 0)     # 0 = sem faixa separada (usa a 1ª)
FAIXA_JOGO = int(opcoes.get("jogo") or 0)
video = os.path.join(pasta, f"video_{vid}.mp4")
if not os.path.exists(video):
    erro("video nao encontrado: " + video)
progress_path = os.path.join(pasta, f"progress_{vid}.txt")
saida_path = os.path.join(pasta, f"sinais_audio_{vid}.json")


def progresso(txt):
    try:
        with open(progress_path, "w") as f:
            f.write(txt + "\n")
    except OSError:
        pass


def cmd_faixa(faixa):
    mapa = ["-map", f"0:a:{faixa - 1}"] if faixa else []
    return ["ffmpeg", "-v", "error", "-i", video, *mapa, "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "pipe:1"]


cmd = cmd_faixa(FAIXA_VOZ)
try:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10 ** 7)
except FileNotFoundError:
    erro("ffmpeg nao encontrado no PATH")

hann_sub = np.hanning(SUB).astype("float32")
hann = np.hanning(N).astype("float32")
freqs = np.fft.rfftfreq(N, 1.0 / SR)
banda = (freqs >= 80) & (freqs <= 4000)
rms_l, pico_l, zcr_l, flat_l, pitch_l, voz_l, mod_l = [], [], [], [], [], [], []
env_buf = np.zeros(JANELA_ENV, dtype="float32")
frames = 0
progresso("analisando audio...")


def pitch_subframe(x):
    """(vozeado?, f0) por autocorrelação normalizada num subframe de 25 ms."""
    x = x - x.mean()
    e = float(np.dot(x, x))
    if e < 1e-6:
        return False, 0.0
    ac = np.correlate(x, x, mode="full")[SUB - 1:]
    ac = ac / (ac[0] + 1e-9)
    seg = ac[LAG_MIN:LAG_MAX]
    if seg.size == 0:
        return False, 0.0
    k = int(np.argmax(seg))
    if seg[k] < 0.5:
        return False, 0.0
    return True, SR / float(LAG_MIN + k)


while True:
    dados = proc.stdout.read(N * 2)
    if len(dados) < N * 2:
        break
    x = np.frombuffer(dados, dtype="<i2").astype("float32") / 32768.0
    rms = float(np.sqrt(np.mean(x * x)))
    pico = float(np.max(np.abs(x)))
    zcr = float(np.mean(np.abs(np.diff(np.sign(x))) > 0))
    spec = np.abs(np.fft.rfft(x * hann)) ** 2
    sb = spec[banda] + 1e-12
    flat = float(np.exp(np.mean(np.log(sb))) / np.mean(sb))
    # pitch / vozeamento em subframes de 25 ms (só quando há energia)
    pitches, vozeados, total = [], 0, 0
    if rms > 0.004:
        for i in range(0, N - SUB, SUB_HOP):
            total += 1
            v, f0 = pitch_subframe(x[i:i + SUB] * hann_sub)
            if v:
                vozeados += 1
                pitches.append(f0)
    voz = (vozeados / total) if total else 0.0
    pitch = float(np.median(pitches)) if pitches else 0.0
    # envelope a 50 Hz e modulação 3–8 Hz (sílabas rápidas/repetitivas = risada)
    env = np.sqrt(np.mean(x[: (N // ENV_HOP) * ENV_HOP].reshape(-1, ENV_HOP) ** 2, axis=1))
    env_buf = np.concatenate([env_buf[len(env):], env.astype("float32")])
    e = env_buf - env_buf.mean()
    if np.abs(e).sum() > 1e-6:
        espec_env = np.abs(np.fft.rfft(e * np.hanning(JANELA_ENV))) ** 2
        f_env = np.fft.rfftfreq(JANELA_ENV, 1.0 / 50.0)
        mod = float(espec_env[(f_env >= 3) & (f_env <= 8)].sum() / (espec_env[1:].sum() + 1e-12))
    else:
        mod = 0.0
    rms_l.append(rms); pico_l.append(pico); zcr_l.append(zcr); flat_l.append(flat)
    pitch_l.append(pitch); voz_l.append(voz); mod_l.append(mod)
    frames += 1
    if frames % 240 == 0:
        progresso(f"audio: {frames * HOP / 60:.1f} min analisados")
proc.stdout.close()
proc.wait()

if frames == 0:
    erro("nenhum audio lido (video sem trilha de audio?)")

rms_a = np.array(rms_l)
mod_a = np.array(mod_l)
voz_a = np.array(voz_l)
med = float(np.median(rms_a)) or 1e-6
# risada: modulação silábica 3–8 Hz sustentada (≥ 2,5 s), vozeada e mais forte que a fala
# média — fala rápida também modula, por isso o limiar alto e a suavização longa
riso = np.clip((mod_a - 0.24) / 0.30, 0, 1) * np.clip(voz_a / 0.5, 0, 1) * np.clip((rms_a / (med * 1.5)) - 0.3, 0, 1)
riso = np.convolve(riso, np.ones(5) / 5.0, mode="same")

# grito: bem mais alto que a SUA fala normal (mediana dos frames com voz), e vozeado ou estourado
pico_a = np.array(pico_l)
com_voz = rms_a[voz_a > 0.2]
med_voz = float(np.median(com_voz)) if com_voz.size else med
# calibrado num clipe real: um "PORRA!" gritado deu 2,5× a fala normal → 0,64
grito = np.clip((rms_a / (med_voz + 1e-9) - 1.6) / 1.4, 0, 1) * ((voz_a > 0.15) | (pico_a > 0.5))

# ---- som do JOGO: faixa própria (OBS com faixas separadas) ou a mesma faixa misturada
if FAIXA_JOGO:
    progresso("analisando o som do jogo...")
    jogo_l = []
    p2 = subprocess.Popen(cmd_faixa(FAIXA_JOGO), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10 ** 7)
    while len(jogo_l) < frames:
        dados = p2.stdout.read(N * 2)
        if len(dados) < N * 2:
            break
        x = np.frombuffer(dados, dtype="<i2").astype("float32") / 32768.0
        jogo_l.append(float(np.sqrt(np.mean(x * x))))
    p2.stdout.close()
    p2.wait()
    jogo_a = np.zeros(frames)
    jogo_a[:len(jogo_l)] = jogo_l
else:
    jogo_a = rms_a.copy()
# impacto: o som do jogo estoura de repente (≥ ~2× os 4 s anteriores) e é forte para o vídeo
base = np.array([np.median(jogo_a[max(0, i - 8):i]) if i else jogo_a[0] for i in range(frames)])
med_jogo = float(np.median(jogo_a)) or 1e-6
impacto = np.clip((jogo_a / (base + 1e-6) - 1.8) / 2.5, 0, 1) * np.clip(jogo_a / (med_jogo * 1.2), 0, 1)

saida = {
    "hop": HOP, "n": frames, "sr": SR,
    "rms": [round(float(v), 5) for v in rms_a],
    "pico": [round(float(v), 4) for v in pico_l],
    "zcr": [round(float(v), 4) for v in zcr_l],
    "flat": [round(float(v), 4) for v in flat_l],
    "pitch": [round(float(v), 1) for v in pitch_l],
    "voz": [round(float(v), 3) for v in voz_l],
    "riso": [round(float(v), 3) for v in riso],
    "grito": [round(float(v), 3) for v in grito],
    "jogo": [round(float(v), 5) for v in jogo_a],
    "impacto": [round(float(v), 3) for v in impacto],
    "faixas": {"voz": FAIXA_VOZ or None, "jogo": FAIXA_JOGO or None,
               "modo": "separado" if (FAIXA_VOZ and FAIXA_JOGO) else "misturado"},
}
with open(saida_path, "w", encoding="utf-8") as f:
    json.dump(saida, f)
progresso(f"audio concluido: {frames * HOP / 60:.1f} min, {frames} frames")
print(json.dumps({"arquivo": saida_path, "frames": frames}))
