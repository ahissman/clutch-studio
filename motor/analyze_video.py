# -*- coding: utf-8 -*-
"""analyze_video.py — sinais de VÍDEO para o score de viralidade (fase A).

Uso: analyze_video.py <pasta> <videoId> [amostras_por_s=2]
Frames vêm de um pipe do ffmpeg (fps reduzido, altura 720 — decodificar 1 h de
1440p com cap.grab() sequencial é 3–4× mais lento). Grava
<pasta>/sinais_video_<videoId>.json com arrays por amostra:
  corte      — 1 na troca de cena (mesmo thumb 48×27 / limiar 22 do detect_face.py)
  rostos     — nº de rostos detectados (YuNet)
  rostoMax   — altura do maior rosto ÷ altura do frame (0–1; close = alto)
  sorriso    — proxy de sorriso do maior rosto: largura da boca ÷ distância dos olhos
  boca       — atividade da boca do maior rosto (fala) — mesmo cálculo do detect_face
  movimento  — deslocamento do centro do maior rosto entre amostras (÷ largura)
  falante    — índice (por x) do rosto com maior atividade de boca, -1 sem sinal
  Clutch Studio (Etapa 3b) — sinais da TELA inteira, para gameplay sem webcam:
  movTela    — quanto a imagem toda se mexe (fluxo óptico Farneback num quadro 160×90, em pixels
               desse quadro). Perseguição/tiroteio/câmera girando = alto; menu/mapa/pausa = perto de 0
  luz        — brilho médio do quadro (0–255)
  clarao     — 0–1: o quadro ficou bem mais claro que os 2 s anteriores (explosão, tiro, flash)
Só OpenCV + numpy (já no venv). Progresso em progress_<videoId>.txt.
"""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yunet_comum as yc  # noqa: E402

SCENE_CUT_DIFF = 22.0
ASSOC_DIST = 150


def erro(msg, code=1):
    sys.stderr.write("ERRO analyze_video: " + msg + "\n")
    sys.exit(code)


if len(sys.argv) < 3:
    erro("uso: analyze_video.py <pasta> <videoId> [amostras_por_s]")
pasta, vid = sys.argv[1], sys.argv[2]
fps_amostra = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
video = os.path.join(pasta, f"video_{vid}.mp4")
if not os.path.exists(video):
    erro("video nao encontrado: " + video)
progress_path = os.path.join(pasta, f"progress_{vid}.txt")
saida_path = os.path.join(pasta, f"sinais_video_{vid}.json")


def progresso(txt):
    try:
        with open(progress_path, "w") as f:
            f.write(txt + "\n")
    except OSError:
        pass


# dimensões originais (ffprobe) -> tamanho do frame reduzido (altura 720, largura par)
try:
    pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                         "stream=width,height", "-of", "csv=p=0", video], capture_output=True, timeout=60)
    w0, h0 = [int(v) for v in pr.stdout.decode("ascii", "replace").strip().split(",")[:2]]
except Exception as e:
    erro("ffprobe falhou: " + str(e))
if h0 > 720:
    H = 720
    W = int(round(w0 * 720.0 / h0 / 2.0)) * 2
else:
    H, W = h0 - (h0 % 2), w0 - (w0 % 2)
FRAME_BYTES = W * H * 3


def abrir_pipe(hwaccel):
    cmd = ["ffmpeg", "-v", "error"] + (["-hwaccel", "auto"] if hwaccel else []) + \
          ["-i", video, "-vf", f"fps={fps_amostra},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10 ** 7)


detector = yc.criar_detector(W, H)
if detector is None:
    sys.stderr.write("AVISO analyze_video: YuNet indisponivel - sinais de rosto ficam zerados\n")

corte_l, rostos_l, rmax_l, sorr_l, boca_l, mov_l, fal_l = [], [], [], [], [], [], []
faces_l, var_l, tex_l = [], [], []      # fase E: rostos completos + grade 4×4 (variação/textura)
movt_l, luz_l, clarao_l = [], [], []    # Clutch Studio 3b: movimento da tela, brilho, clarão
fluxo_ant = None
peq_ant = None
thumb_ant = None


def grade16(img):
    """Média por bloco de uma grade 4×4 de uma imagem pequena (h×w) → 16 floats."""
    h, w = img.shape[:2]
    saida = []
    for r in range(4):
        for c in range(4):
            bloco = img[r * h // 4:(r + 1) * h // 4, c * w // 4:(c + 1) * w // 4]
            saida.append(round(float(bloco.mean()), 1) if bloco.size else 0.0)
    return saida
tracks = {}          # tid -> {cx, boca, olhos, miss}
prox_tid = 0
cx_ant = None
n = 0
progresso("analisando video...")

proc = abrir_pipe(True)
primeiro = proc.stdout.read(FRAME_BYTES)
if len(primeiro) < FRAME_BYTES:      # hwaccel falhou de cara: refaz por software
    proc.stdout.close(); proc.wait()
    proc = abrir_pipe(False)
    primeiro = proc.stdout.read(FRAME_BYTES)
dados = primeiro
while len(dados) == FRAME_BYTES:
    frame = np.frombuffer(dados, dtype="uint8").reshape((H, W, 3))
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    thumb = cv2.resize(gray, (48, 27), interpolation=cv2.INTER_AREA).astype("int16")
    cortou = thumb_ant is not None and float(abs(thumb - thumb_ant).mean()) > SCENE_CUT_DIFF
    thumb_ant = thumb
    if cortou:
        tracks = {}
    # fase E: variação temporal e textura por bloco 4×4 (imagem 128×72)
    peq = cv2.resize(gray, (128, 72), interpolation=cv2.INTER_AREA).astype("int16")
    var_l.append(grade16(abs(peq - peq_ant).astype("uint8")) if peq_ant is not None else [0.0] * 16)
    peq_ant = peq
    tex_l.append(grade16(np.abs(cv2.Laplacian(peq.astype("uint8"), cv2.CV_16S, ksize=3)).astype("uint8")))
    # Clutch Studio 3b: movimento da tela inteira + clarão. Em gameplay o "corte" dispara a toda hora com a
    # câmera girando rápido (não é troca de cena de verdade), então o fluxo é medido sempre.
    fluxo = cv2.resize(gray, (160, 90), interpolation=cv2.INTER_AREA)
    if fluxo_ant is not None:
        fl = cv2.calcOpticalFlowFarneback(fluxo_ant, fluxo, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        movt_l.append(round(float(np.linalg.norm(fl, axis=2).mean()), 3))
    else:
        movt_l.append(movt_l[-1] if movt_l else 0.0)
    fluxo_ant = fluxo
    luz = float(fluxo.mean())
    antes = luz_l[-int(max(1, fps_amostra * 2)):]
    salto = luz - float(np.median(antes)) if antes else 0.0
    clarao_l.append(round(float(np.clip((salto - 8.0) / 20.0, 0.0, 1.0)), 3))
    luz_l.append(round(luz, 1))
    cands = []
    if detector is not None:
        _, faces = detector.detect(frame)
        if faces is not None:
            for f in faces:
                if f[2] <= 0 or f[3] <= 0:
                    continue
                boca, olhos = yc.patches(gray, f)
                cands.append({"cx": float(f[0] + f[2] / 2.0), "cy": float(f[1] + f[3] / 2.0), "w": float(f[2]),
                              "h": float(f[3]), "sorriso": yc.sorriso(f), "boca": boca, "olhos": olhos, "atv": 0.0})
    cands.sort(key=lambda c: c["w"], reverse=True)
    faces_l.append([[round(c["cx"] / W, 4), round(c["cy"] / H, 4), round(c["w"] / W, 4), round(c["h"] / H, 4)]
                    for c in cands[:4]])
    usados = set()
    for c in cands:
        melhor, melhor_d = None, ASSOC_DIST
        for tid, tr in tracks.items():
            if tid in usados:
                continue
            d = abs(tr["cx"] - c["cx"])
            if d < melhor_d:
                melhor, melhor_d = tid, d
        if melhor is None:
            tracks[prox_tid] = {"cx": c["cx"], "boca": c["boca"], "olhos": c["olhos"], "miss": 0}
            c["tid"] = prox_tid
            prox_tid += 1
        else:
            tr = tracks[melhor]
            db = yc.diff_alinhado(c["boca"], tr["boca"])
            do = yc.diff_alinhado(c["olhos"], tr["olhos"])
            if db is not None and do is not None and tr["miss"] == 0:
                c["atv"] = max(0.0, db - do)
            tr["cx"], tr["boca"], tr["olhos"], tr["miss"] = c["cx"], c["boca"], c["olhos"], 0
            c["tid"] = melhor
            usados.add(melhor)
    vivos = {c["tid"] for c in cands}
    for tid in list(tracks):
        if tid not in vivos:
            tracks[tid]["miss"] += 1
            if tracks[tid]["miss"] > 2:
                del tracks[tid]
    if cands:
        maior = cands[0]
        rmax = maior["h"] / float(H)
        mov = (abs(maior["cx"] - cx_ant) / float(W)) if cx_ant is not None else 0.0
        cx_ant = maior["cx"]
        por_x = sorted(cands, key=lambda c: c["cx"])
        lider = max(cands, key=lambda c: c["atv"])
        falante = por_x.index(lider) if lider["atv"] > 2.0 else -1
        corte_l.append(1 if cortou else 0); rostos_l.append(len(cands)); rmax_l.append(round(rmax, 3))
        sorr_l.append(round(maior["sorriso"], 3)); boca_l.append(round(maior["atv"], 2))
        mov_l.append(round(mov, 4)); fal_l.append(falante)
    else:
        cx_ant = None
        corte_l.append(1 if cortou else 0); rostos_l.append(0); rmax_l.append(0.0)
        sorr_l.append(0.0); boca_l.append(0.0); mov_l.append(0.0); fal_l.append(-1)
    n += 1
    if n % (int(fps_amostra) * 60) == 0:
        progresso(f"video: {n / fps_amostra / 60:.1f} min analisados")
    dados = proc.stdout.read(FRAME_BYTES)
proc.stdout.close()
proc.wait()

if n == 0:
    erro("nenhum frame lido (video corrompido ou ffmpeg sem suporte ao formato)")

saida = {"fps": fps_amostra, "n": n, "largura": W, "altura": H, "detector": "yunet" if detector is not None else "nenhum",
         "corte": corte_l, "rostos": rostos_l, "rostoMax": rmax_l, "sorriso": sorr_l, "boca": boca_l,
         "movimento": mov_l, "falante": fal_l, "faces": faces_l, "var": var_l, "tex": tex_l,
         "movTela": movt_l, "luz": luz_l, "clarao": clarao_l}
with open(saida_path, "w", encoding="utf-8") as f:
    json.dump(saida, f)
progresso(f"video concluido: {n / fps_amostra / 60:.1f} min, {n} amostras")
print(json.dumps({"arquivo": saida_path, "amostras": n}))
