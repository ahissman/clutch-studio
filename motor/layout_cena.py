# -*- coding: utf-8 -*-
"""layout_cena.py — análise da CENA de um corte para os layouts "Prisma" (ClipOS fase E).

Uso: layout_cena.py <video> <inicio_s> <fim_s> <saida.json> [layout|auto] [amostras_por_s=4] [caixa=x,y,w,h]

Amostra o trecho (4×/s, altura 720) com a rede YuNet (yunet_comum.py) e uma grade
4×4 de variação temporal e textura, decide o layout com studio/layouts.py (a MESMA
regra que sugere o layout na aba Candidatos) — ou usa o layout forçado — e gera as
trajetórias SUAVES (zona morta + perseguição com velocidade limitada, como o
detect_face.py do produto) de cada rosto que o layout precisa.

Saída (dado por ARQUIVO, regra do produto): <saida.json>
  {"formato": "layout-v1", "layout", "confianca", "motivo", "alternativas", "regioes",
   "frame": {"w","h"}, "fps", "n_frames", "trajetorias": {"<track>": {"cx":[...], "cy":[...]}}}
Progresso em progress_<id>.txt ao lado do vídeo. Os scripts do produto
(detect_face.py / write_crop.py) NÃO são tocados: este é um caminho novo.
"""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))          # raiz do app: importa studio.layouts (stdlib puro)
import yunet_comum as yc  # noqa: E402
from studio import layouts  # noqa: E402

DEAD_FRAC = 0.06      # zona morta: 6 % da largura do recorte (normalizado à largura do frame)
K_PERSEGUE = 0.15
VMAX_CROP_S = 1.2     # larguras de recorte por segundo


def erro(msg, code=1):
    sys.stderr.write("ERRO layout_cena: " + msg + "\n")
    sys.exit(code)


if len(sys.argv) < 5:
    erro("uso: layout_cena.py <video> <inicio> <fim> <saida.json> [layout|auto] [amostras_por_s]")
video = sys.argv[1]
ini, fim = float(sys.argv[2]), float(sys.argv[3])
saida_path = sys.argv[4]
forcar = sys.argv[5].strip().lower() if len(sys.argv) > 5 else "auto"
fps_a = float(sys.argv[6]) if len(sys.argv) > 6 else 4.0
caixa = None
if len(sys.argv) > 7 and sys.argv[7].strip():
    try:
        partes = [float(v) for v in sys.argv[7].replace(";", ",").split(",")]
        if len(partes) == 4 and partes[2] > 0.02 and partes[3] > 0.02:
            caixa = [max(0.0, min(1.0, v)) for v in partes]
    except ValueError:
        caixa = None
if forcar not in layouts.LAYOUTS:
    forcar = None
if not os.path.exists(video):
    erro("video nao encontrado: " + video)
base_dir = os.path.dirname(video)
video_name = os.path.splitext(os.path.basename(video))[0].replace("video_", "")
progress_path = os.path.join(base_dir, f"progress_{video_name}.txt")


def progresso(txt):
    try:
        with open(progress_path, "w") as f:
            f.write(txt + "\n")
    except OSError:
        pass


def sondar(video):
    pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                         "stream=width,height,r_frame_rate", "-of", "csv=p=0", video], capture_output=True, timeout=60)
    partes = pr.stdout.decode("ascii", "replace").strip().split(",")
    w0, h0 = int(partes[0]), int(partes[1])
    num, _, den = partes[2].partition("/")
    fps = float(num) / float(den or 1)
    if not fps or fps <= 0 or fps > 240:
        fps = 30.0
    return w0, h0, fps


try:
    w0, h0, fps_v = sondar(video)
except Exception as e:
    erro("ffprobe falhou: " + str(e))
if h0 > 720:
    H = 720
    W = int(round(w0 * 720.0 / h0 / 2.0)) * 2
else:
    H, W = h0 - (h0 % 2), w0 - (w0 % 2)
FRAME_BYTES = W * H * 3

detector = yc.criar_detector(W, H)
if detector is None:
    sys.stderr.write("AVISO layout_cena: YuNet indisponivel - layout cai para foco central\n")


def grade16(img):
    h, w = img.shape[:2]
    out = []
    for r in range(4):
        for c in range(4):
            b = img[r * h // 4:(r + 1) * h // 4, c * w // 4:(c + 1) * w // 4]
            out.append(round(float(b.mean()), 1) if b.size else 0.0)
    return out


progresso("analisando a cena...")
cmd = ["ffmpeg", "-v", "error", "-ss", str(ini), "-to", str(fim), "-i", video, "-vf", f"fps={fps_a},scale={W}:{H}",
       "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]
proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10 ** 7)
amostras = []
peq_ant = None
n = 0
while True:
    dados = proc.stdout.read(FRAME_BYTES)
    if len(dados) < FRAME_BYTES:
        break
    frame = np.frombuffer(dados, dtype="uint8").reshape((H, W, 3))
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    peq = cv2.resize(gray, (128, 72), interpolation=cv2.INTER_AREA).astype("int16")
    var = grade16(abs(peq - peq_ant).astype("uint8")) if peq_ant is not None else [0.0] * 16
    peq_ant = peq
    tex = grade16(np.abs(cv2.Laplacian(peq.astype("uint8"), cv2.CV_16S, ksize=3)).astype("uint8"))
    faces = []
    if detector is not None:
        _, det = detector.detect(frame)
        if det is not None:
            for f in det:
                if f[2] <= 0 or f[3] <= 0:
                    continue
                faces.append([(f[0] + f[2] / 2.0) / W, (f[1] + f[3] / 2.0) / H, f[2] / W, f[3] / H])
    faces.sort(key=lambda f: -f[2])
    amostras.append({"faces": faces[:4], "var": var, "tex": tex})
    n += 1
    if n % 40 == 0:
        progresso(f"cena: {n / fps_a:.0f}s de {fim - ini:.0f}s analisados")
proc.stdout.close()
proc.wait()

decisao = layouts.decidir(amostras, forcar=forcar, caixa=caixa)
layout = decisao["layout"]
n_frames = max(1, int(round((fim - ini) * fps_v)))


def suavizar(alvos, largura_recorte):
    """alvos por amostra (0–1, None = sem dado) → posição por frame do vídeo, suave."""
    # preenche buracos segurando o último valor
    seq, ultimo = [], None
    for a in alvos:
        if a is not None:
            ultimo = a
        seq.append(ultimo)
    primeiro = next((a for a in seq if a is not None), 0.5)
    seq = [a if a is not None else primeiro for a in seq]
    dead = DEAD_FRAC * largura_recorte
    vmax_f = VMAX_CROP_S * largura_recorte / fps_v
    pos = float(seq[0])
    movendo = False
    saida = []
    for f in range(n_frames):
        t = f / fps_v
        alvo = float(seq[min(len(seq) - 1, int(t * fps_a))])
        desvio = alvo - pos
        if movendo:
            if abs(desvio) < 0.002:
                movendo = False
            else:
                pos += max(-vmax_f, min(desvio * K_PERSEGUE, vmax_f))
        elif abs(desvio) > dead:
            movendo = True
            pos += max(-vmax_f, min(desvio * K_PERSEGUE, vmax_f))
        saida.append(round(max(0.0, min(1.0, pos)), 4))
    return saida


def alvos_do_track(tid):
    """(cx por amostra, cy por amostra) do track — None quando o rosto sumiu."""
    tr = next((t for t in decisao["_tracks"] if t["id"] == tid), None)
    if tr is None:
        return [None] * len(amostras), [None] * len(amostras)
    cx, cy = [None] * len(amostras), [None] * len(amostras)
    for k, i in enumerate(tr["_idx"]):
        cx[i], cy[i] = tr["_cx"][k], tr["_cy"][k]
    return cx, cy


def alvos_maior_rosto(amostras):
    """(cx, cy) do MAIOR rosto de cada amostra — alvo natural do foco em tela cheia.
    Serve para os trechos em que a divisão cai: ali o rosto normalmente é outro track
    (a câmera trocou de enquadramento), então seguir "o maior" é mais confiável."""
    cx, cy = [], []
    for a in amostras:
        faces = [f for f in (a.get("faces") or []) if len(f) >= 4]
        if not faces:
            cx.append(None)
            cy.append(None)
            continue
        f = max(faces, key=lambda g: float(g[3]))
        cx.append(float(f[0]))
        cy.append(float(f[1]))
    return cx, cy


def por_frame(por_amostra):
    """Sinal por amostra → sinal por frame do vídeo."""
    return [por_amostra[min(len(por_amostra) - 1, int((f / fps_v) * fps_a))] for f in range(n_frames)]


trajetorias = {}
regioes = decisao["regioes"] or {}
precisa = []
if layout in ("foco", "tela", "react") and regioes.get("track") is not None:
    precisa = [regioes["track"]]
elif layout == "duplo":
    precisa = list(regioes.get("tracks") or [])
elif layout == "jogo":
    precisa = []          # webcam é um retângulo fixo
if layout in ("tela", "react") and not precisa:
    # sem rosto fora da janela: a faixa de baixo fica no centro do que sobrou
    trajetorias["centro"] = {"cx": [0.5] * n_frames, "cy": [0.5] * n_frames}
if layout == "foco" and not precisa:
    # sem rosto estável: mantém o centro (mesmo fallback do produto)
    trajetorias["centro"] = {"cx": [0.5] * n_frames, "cy": [0.5] * n_frames}
for tid in precisa:
    cx_a, cy_a = alvos_do_track(tid)
    # largura do recorte (normalizada) por layout: foco 9:16 ≈ h*9/16/w; duplo ≈ h*(9/8)/w
    larg = (h0 * 9.0 / 16.0) / w0 if layout != "duplo" else min(1.0, (h0 * 1.125) / w0)
    trajetorias[str(tid)] = {"cx": suavizar(cx_a, larg), "cy": suavizar(cy_a, larg * 0.5)}

# ---- a divisão da tela só vale enquanto o SEGUNDO elemento está em cena:
#      react/tela = a janela do conteúdo · jogo = a webcam no canto · duplo = a 2ª pessoa.
#      Quando ele some, aquele trecho vira foco em tela cheia (`janela` = 0 no frame).
janela_frames = None
por_amostra, rotulo, dono_track = None, "", None
if layout in ("react", "tela") and regioes.get("conteudo"):
    por_amostra = layouts.presenca_janela(regioes["conteudo"], amostras, fps_a)
    rotulo, dono_track = "janela do conteúdo", regioes.get("track")
elif layout == "jogo" and regioes.get("cam"):
    por_amostra = layouts.presenca_cam(regioes["cam"], amostras, fps_a)
    rotulo = "webcam no canto"          # em tela cheia o rosto vira outro track: usa o maior
elif layout == "duplo":
    tids = list(regioes.get("tracks") or [])
    presencas = []
    for tid in tids[:2]:
        tr = next((t for t in decisao["_tracks"] if t["id"] == tid), None)
        presencas.append(layouts.presenca_track(tr, len(amostras), fps_a))
    if len(presencas) == 2:
        # os dois na cena = divide; só um = tela cheia de quem ficou
        por_amostra = [1 if (a and b) else 0 for a, b in zip(*presencas)]
        rotulo = "as 2 pessoas"
        # quem sobra em cada trecho pode ser qualquer um dos dois: segue o maior rosto
if por_amostra:
    janela_frames = por_frame(por_amostra)
    vivos = sum(janela_frames)
    progresso(f"{rotulo} em cena em {vivos * 100 // max(1, len(janela_frames))}% do corte")
    if vivos < len(janela_frames):
        # trecho sem o segundo elemento: precisa de uma trajetória para o foco cheio
        if dono_track is not None:
            cx_a, cy_a = alvos_do_track(dono_track)
        else:
            cx_a, cy_a = alvos_maior_rosto(amostras)
        larg = (h0 * 9.0 / 16.0) / w0
        trajetorias["cheio"] = {"cx": suavizar(cx_a, larg), "cy": suavizar(cy_a, larg * 0.5)}

saida = {
    "formato": "layout-v1", "layout": layout, "confianca": decisao["confianca"], "motivo": decisao["motivo"],
    "janela": janela_frames,
    "alternativas": decisao["alternativas"], "regioes": regioes, "forcado": bool(forcar),
    "frame": {"w": w0, "h": h0}, "fps": fps_v, "n_frames": n_frames, "amostras": len(amostras),
    "tracks": decisao["tracks"], "trajetorias": trajetorias,
}
with open(saida_path, "w", encoding="utf-8") as f:
    json.dump(saida, f)
progresso(f"cena: layout {layout} ({decisao['confianca']:.0%}) — {decisao['motivo']}")
print(json.dumps({"layout": layout, "confianca": decisao["confianca"], "amostras": len(amostras)}))
