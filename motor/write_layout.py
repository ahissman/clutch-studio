# -*- coding: utf-8 -*-
"""write_layout.py — renderiza um corte com layout "Prisma" (fase E).

Uso: write_layout.py <video> <layout.json> <saida.mp4> <inicio_s> <fim_s> [formato=9:16]

Layouts (do layout.json gerado pelo layout_cena.py):
  foco   — 1 recorte seguindo o rosto (qualquer formato; para 9:16 o produto usa
           detect_face/write_crop — este script cobre 1:1, 4:5 e layout forçado)
  duplo  — 2 pessoas empilhadas (cada metade segue o próprio rosto)
  jogo   — webcam em cima (32 % da altura) + gameplay embaixo, fundo desfocado
  tela   — tela compartilhada em cima (até 62 % da altura) + apresentador embaixo
  16:9   — quadro inteiro, sem recorte (contain sobre fundo desfocado)
  centro  — Clutch Studio: a gameplay com zoom preenchendo a tela, seguindo a ação (trajetorias.movimento)
  dividido — Clutch Studio: gameplay INTEIRA em cima + zoom da ação embaixo
  inteiro — Clutch Studio: a gameplay INTEIRA no 9:16 (sem zoom), fundo desfocado em cima e embaixo
Mesma qualidade do write_crop.py do produto: Lanczos + x264 preset slow CRF 18 via
pipe, áudio do trecho (atrim). Progresso em progress_<id>.txt; resultado = arquivo + exit 0.
"""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

FORMATOS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}


def erro(msg, code=1):
    sys.stderr.write("ERRO write_layout: " + msg + "\n")
    sys.exit(code)


if len(sys.argv) < 6:
    erro("uso: write_layout.py <video> <layout.json> <saida.mp4> <inicio> <fim> [formato]")
video_path, layout_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
start_s, end_s = float(sys.argv[4]), float(sys.argv[5])
formato = sys.argv[6] if len(sys.argv) > 6 else "9:16"
if formato not in FORMATOS:
    erro("formato desconhecido: " + formato)
W, H = FORMATOS[formato]
if not os.path.exists(video_path):
    erro("video nao encontrado: " + video_path)
if not os.path.exists(layout_path):
    erro("layout nao encontrado: " + layout_path + " -- o layout_cena.py rodou?")
with open(layout_path, "r", encoding="utf-8") as f:
    lay = json.load(f)
if lay.get("formato") != "layout-v1":
    erro("layout.json em formato invalido")
layout = lay.get("layout") or "foco"
regioes = lay.get("regioes") or {}
traj = lay.get("trajetorias") or {}
# 1 = o segundo elemento do layout dividido está em cena neste frame (janela do
# conteúdo / webcam no canto / as 2 pessoas). 0 = aquele trecho vira foco cheio.
janela = lay.get("janela") or None

base_dir = os.path.dirname(video_path)
video_name = os.path.splitext(os.path.basename(video_path))[0].replace("video_", "")
progress_path = os.path.join(base_dir, f"progress_{video_name}.txt")


def progresso(txt):
    try:
        with open(progress_path, "w") as f:
            f.write(txt + "\n")
    except OSError:
        pass


cap = cv2.VideoCapture(video_path)
if not cap.isOpened():
    erro("nao consegui abrir o video: " + video_path)
fps = cap.get(cv2.CAP_PROP_FPS)
if not fps or fps <= 0 or fps > 240:
    fps = float(lay.get("fps") or 30.0)
fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
n_frames = int(round((end_s - start_s) * fps))
if n_frames <= 0:
    cap.release()
    erro("trecho vazio")


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def recorte(frame, cx, cy, tw, th, zoom=1.0):
    """Recorte com aspecto tw:th centrado em (cx, cy) normalizados, o maior que couber
    (× zoom), redimensionado a (tw, th) com Lanczos."""
    h, w = frame.shape[:2]
    aspect = tw / float(th)
    ch = min(h, w / aspect) / zoom
    cw = ch * aspect
    x0 = int(clamp(cx * w - cw / 2, 0, w - cw))
    y0 = int(clamp(cy * h - ch / 2, 0, h - ch))
    return cv2.resize(frame[y0:y0 + int(ch), x0:x0 + int(cw)], (tw, th), interpolation=cv2.INTER_LANCZOS4)


def recorte_rect(frame, rect, tw, th):
    """Retângulo normalizado (x, y, w, h) ajustado ao aspecto tw:th em volta do centro dele."""
    h, w = frame.shape[:2]
    x, y, rw, rh = rect
    cx, cy = x + rw / 2.0, y + rh / 2.0
    aspect = tw / float(th)
    # cresce o retângulo até o aspecto certo (nunca encolhe abaixo do rosto)
    pw, ph = rw * w, rh * h
    if pw / ph < aspect:
        pw = ph * aspect
    else:
        ph = pw / aspect
    pw, ph = min(pw, w), min(ph, h)
    if pw / ph < aspect - 1e-6:
        ph = pw / aspect
    else:
        pw = ph * aspect
    x0 = int(clamp(cx * w - pw / 2, 0, w - pw))
    y0 = int(clamp(cy * h - ph / 2, 0, h - ph))
    return cv2.resize(frame[y0:y0 + int(ph), x0:x0 + int(pw)], (tw, th), interpolation=cv2.INTER_LANCZOS4)


def recorte_cam(frame, tr, cam, tw, th):
    """Webcam preenchendo o tile: rosto com ~52 % da altura, recorte encostado na borda
    do quadro/da cam para mostrar o mínimo de jogo em volta."""
    h, w = frame.shape[:2]
    aspect = tw / float(th)
    cx, cy = float(tr.get("cx") or 0.5) * w, float(tr.get("cy") or 0.5) * h
    face_h = max(8.0, float(tr.get("h") or 0.2) * h)
    ch = clamp(face_h / 0.52, 0.2 * h, h)
    cw = ch * aspect
    if cw > w:
        cw = w
        ch = cw / aspect
    cam_x0, cam_y0 = (cam[0] * w, cam[1] * h) if cam else (0, 0)
    cam_x1, cam_y1 = ((cam[0] + cam[2]) * w, (cam[1] + cam[3]) * h) if cam else (w, h)
    if cx < w / 2:
        x0 = clamp(cx - cw / 2, 0, max(0, cam_x1 - cw))
    else:
        x0 = clamp(cx - cw / 2, min(w - cw, cam_x0), w - cw)
    if cy < h / 2:
        y0 = clamp(cy - 0.42 * ch, 0, max(0, cam_y1 - ch))
    else:
        y0 = clamp(cy - 0.42 * ch, min(h - ch, cam_y0), h - ch)
    x0, y0 = int(x0), int(y0)
    return cv2.resize(frame[y0:y0 + int(ch), x0:x0 + int(cw)], (tw, th), interpolation=cv2.INTER_LANCZOS4)


def recorte_fixo(frame, rect, tw, th):
    """Quadro marcado à mão (x, y, w, h normalizados): respeita a LARGURA e o centro
    escolhidos; só acerta a altura para o aspecto tw:th (caso o formato tenha mudado)."""
    h, w = frame.shape[:2]
    x, y, rw, rh = rect
    cx, cy = (x + rw / 2.0) * w, (y + rh / 2.0) * h
    aspect = tw / float(th)
    pw = clamp(rw * w, 8, w)
    ph = pw / aspect
    if ph > h:
        ph = h
        pw = ph * aspect
    x0 = int(clamp(cx - pw / 2, 0, w - pw))
    y0 = int(clamp(cy - ph / 2, 0, h - ph))
    return cv2.resize(frame[y0:y0 + int(ph), x0:x0 + int(pw)], (tw, th), interpolation=cv2.INTER_LANCZOS4)


def recorte_jogo(frame, cam, tw, th):
    """Jogo cobrindo o tile (altura inteira do quadro), deslocado para fora da webcam
    quando couber — assim o canto da cam não aparece duplicado embaixo."""
    h, w = frame.shape[:2]
    aspect = tw / float(th)
    ch = h
    cw = min(w, ch * aspect)
    if cw < ch * aspect:                     # quadro mais estreito que o tile: reduz a altura
        ch = cw / aspect
    x0 = (w - cw) / 2.0
    cx_cam = (cam[0] + cam[2] / 2.0) if cam else 0.5
    cam_x0, cam_x1 = (cam[0] * w, (cam[0] + cam[2]) * w) if cam else (0, 0)
    if cam and cam[2] < 0.6:
        if cx_cam < 0.5 and w - cam_x1 >= cw:        # cam à esquerda: empurra o recorte para a direita
            x0 = max(x0, cam_x1)
        elif cx_cam >= 0.5 and cam_x0 >= cw:         # cam à direita: empurra para a esquerda
            x0 = min(x0, cam_x0 - cw)
    x0 = int(clamp(x0, 0, w - cw))
    y0 = int(clamp((h - ch) / 2.0, 0, h - ch))
    return cv2.resize(frame[y0:y0 + int(ch), x0:x0 + int(cw)], (tw, th), interpolation=cv2.INTER_LANCZOS4)


def recorte_dentro(frame, rect, tw, th):
    """Maior recorte com aspecto tw:th CONTIDO na caixa (nunca invade o que está fora
    dela — no react, a faixa de cima não pode pegar pedaço do apresentador)."""
    h, w = frame.shape[:2]
    x, y, rw, rh = rect
    x0p, y0p = clamp(x * w, 0, w - 2), clamp(y * h, 0, h - 2)
    pw, ph = clamp(rw * w, 2, w - x0p), clamp(rh * h, 2, h - y0p)
    aspect = tw / float(th)
    if pw / ph > aspect:          # caixa mais larga que o tile: corta as laterais
        nw, nh = ph * aspect, ph
    else:                          # caixa mais alta: corta topo/base
        nw, nh = pw, pw / aspect
    cx, cy = x0p + pw / 2.0, y0p + ph / 2.0
    ax0 = int(clamp(cx - nw / 2, x0p, x0p + pw - nw))
    ay0 = int(clamp(cy - nh / 2, y0p, y0p + ph - nh))
    return cv2.resize(frame[ay0:ay0 + int(nh), ax0:ax0 + int(nw)], (tw, th), interpolation=cv2.INTER_LANCZOS4)


def regiao_livre(caixa, minimo=0.22):
    """Maior faixa do quadro que NÃO é a janela do conteúdo (esquerda, direita, acima
    ou abaixo dela) — é onde o apresentador está. None = usar o quadro inteiro."""
    if not caixa:
        return None
    x, y, w, h = caixa
    op = [("esq", (0.0, 0.0, x, 1.0)), ("dir", (x + w, 0.0, 1.0 - (x + w), 1.0)),
          ("cima", (0.0, 0.0, 1.0, y)), ("baixo", (0.0, y + h, 1.0, 1.0 - (y + h)))]
    cand = [(r[2] * r[3], r) for _, r in op if r[2] >= minimo and r[3] >= minimo]
    if not cand:
        return None
    return max(cand)[1]


def recorte_livre(frame, caixa, cx, cy, tw, th, zoom=1.0):
    """Recorte da pessoa restrito à área fora da janela do conteúdo (sem repetir o
    conteúdo na faixa de baixo)."""
    sub = regiao_livre(caixa)
    if not sub:
        return recorte(frame, cx, cy, tw, th, zoom)
    h, w = frame.shape[:2]
    sx0, sy0 = int(clamp(sub[0] * w, 0, w - 2)), int(clamp(sub[1] * h, 0, h - 2))
    sx1, sy1 = int(clamp((sub[0] + sub[2]) * w, sx0 + 2, w)), int(clamp((sub[1] + sub[3]) * h, sy0 + 2, h))
    pedaco = frame[sy0:sy1, sx0:sx1]
    ph, pw = pedaco.shape[:2]
    rcx = clamp((cx * w - sx0) / float(pw), 0.0, 1.0)
    rcy = clamp((cy * h - sy0) / float(ph), 0.0, 1.0)
    return recorte(pedaco, rcx, rcy, tw, th, zoom)


def conteudo_inteiro(frame, rect, tw, th):
    """Conteúdo INTEIRO dentro do tile (contain) sobre fundo desfocado do próprio
    conteúdo — usado quando preencher cortaria demais (ex.: vídeo vertical no react)."""
    h, w = frame.shape[:2]
    x, y, rw, rh = rect
    x0, y0 = int(clamp(x * w, 0, w - 2)), int(clamp(y * h, 0, h - 2))
    x1, y1 = int(clamp((x + rw) * w, x0 + 2, w)), int(clamp((y + rh) * h, y0 + 2, h))
    img = frame[y0:y1, x0:x1]
    ih, iw = img.shape[:2]
    esc = min(tw / float(iw), th / float(ih))
    nw, nh = max(1, int(iw * esc)), max(1, int(ih * esc))
    peq = cv2.resize(img, (max(1, tw // 8), max(1, th // 8)), interpolation=cv2.INTER_AREA)
    tile = cv2.resize(cv2.GaussianBlur(peq, (0, 0), 4), (tw, th), interpolation=cv2.INTER_LINEAR)
    tile = (tile.astype("float32") * 0.5).astype("uint8")
    img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
    ox, oy = (tw - nw) // 2, (th - nh) // 2
    tile[oy:oy + nh, ox:ox + nw] = img
    return tile


def fundo(frame):
    """Fundo desfocado e escurecido cobrindo o canvas (calculado em baixa resolução)."""
    peq = recorte(frame, 0.5, 0.5, W // 6, H // 6, zoom=1.0)
    peq = cv2.GaussianBlur(peq, (0, 0), 6)
    peq = (peq.astype("float32") * 0.45).astype("uint8")
    return cv2.resize(peq, (W, H), interpolation=cv2.INTER_LINEAR)


ZOOM_DIVIDIDO = 1.6


def mov_x(f):
    """Centro x do zoom no frame f, pela trajetória do movimento.py (sem ela: centro)."""
    m = traj.get("movimento") or {}
    cx, hop = m.get("cx") or [], float(m.get("hop") or 0.1)
    if not cx:
        return 0.5
    return float(cx[int(clamp(int(f / fps / hop), 0, len(cx) - 1))])


def pos(tid, f):
    t = traj.get(str(tid)) or traj.get("centro") or {}
    cx = t.get("cx") or [0.5]
    cy = t.get("cy") or [0.5]
    k = min(f, len(cx) - 1)
    return float(cx[k]), float(cy[k])


def altura_rosto(tid):
    for t in lay.get("tracks") or []:
        if t.get("id") == tid:
            return float(t.get("h") or 0.0)
    return 0.0


def zoom_para(tid, alvo=0.38, maximo=3.5):
    """Zoom que deixa o rosto com ~`alvo` da altura do tile (rosto pequeno = aproxima)."""
    h = altura_rosto(tid)
    if h <= 0.02:
        return 1.0
    return max(1.0, min(maximo, alvo / h))


def dividido(f):
    """A divisão da tela vale neste frame? 0 = o segundo elemento saiu de cena."""
    return janela is None or bool(janela[min(f, len(janela) - 1)])


def foco_cheio(frame, f, tid=None):
    """Trecho sem o segundo elemento: 1 recorte só, seguindo o rosto que sobrou."""
    t = traj.get("cheio") or traj.get(str(tid)) or traj.get("centro") or {}
    cxs, cys = t.get("cx") or [0.5], t.get("cy") or [0.5]
    k = min(f, len(cxs) - 1)
    return recorte(frame, float(cxs[k]), float(cys[k]), W, H)


def compor(frame, f):
    # 16:9 ou "gameplay inteira": o quadro TODO, sem zoom, sobre o fundo desfocado
    if formato == "16:9" or layout == "inteiro":
        canvas = fundo(frame)
        h, w = frame.shape[:2]
        esc = min(W / w, H / h)
        nw, nh = int(w * esc), int(h * esc)
        img = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
        x0, y0 = (W - nw) // 2, (H - nh) // 2
        canvas[y0:y0 + nh, x0:x0 + nw] = img
        return canvas
    if layout == "centro":
        # gameplay com zoom: preenche a tela, seguindo a ação (movimento.py) sem perder o centro
        return recorte(frame, mov_x(f), 0.5, W, H)
    if layout == "dividido":
        # gameplay INTEIRA em cima (largura toda) + ZOOM da ação embaixo
        h, w = frame.shape[:2]
        ht = int(round(W * h / float(w)))
        ht = int(clamp(ht, H * 0.25, H * 0.6))
        canvas = np.zeros((H, W, 3), dtype="uint8")
        canvas[:ht, :] = cv2.resize(frame, (W, ht), interpolation=cv2.INTER_AREA)
        canvas[ht:ht + 4, :] = 0                                    # filete separando as 2 telas
        canvas[ht + 4:, :] = recorte(frame, mov_x(f), 0.55, W, H - ht - 4, zoom=ZOOM_DIVIDIDO)
        return canvas
    if layout == "duplo":
        tids = regioes.get("tracks") or []
        # uma das duas saiu de cena: empilhar mostraria a mesma pessoa duas vezes
        if len(tids) < 2 or not dividido(f):
            return foco_cheio(frame, f, tids[0] if tids else regioes.get("track"))
        ht = H // 2
        canvas = np.zeros((H, W, 3), dtype="uint8")
        for i, tid in enumerate(tids[:2]):
            cx, cy = pos(tid, f)
            y0 = i * ht
            canvas[y0:y0 + ht, :] = recorte(frame, cx, cy, W, ht, zoom=zoom_para(tid, alvo=0.30, maximo=1.8))
        return canvas
    if layout == "jogo":
        # a webcam virou tela cheia neste trecho: dividir repetiria a mesma pessoa
        if not dividido(f):
            return foco_cheio(frame, f, regioes.get("track"))
        # padrão dos Shorts de gameplay: webcam PREENCHE a faixa de cima (rosto grande, sem
        # jogo ao lado) e o jogo PREENCHE a de baixo (recorte cobrindo, sem barras)
        ht = int(round(H * 0.44))
        hb = H - ht
        canvas = np.zeros((H, W, 3), dtype="uint8")
        tid = regioes.get("track")
        tr = next((t for t in (lay.get("tracks") or []) if t.get("id") == tid), None)
        cam = regioes.get("cam") or [0.0, 0.0, 0.3, 0.3]
        if regioes.get("camManual"):
            canvas[:ht, :] = recorte_fixo(frame, cam, W, ht)
        elif tr:
            canvas[:ht, :] = recorte_cam(frame, tr, cam, W, ht)
        else:
            canvas[:ht, :] = recorte_rect(frame, cam, W, ht)
        canvas[ht:, :] = recorte_jogo(frame, cam, W, hb)
        return canvas
    if layout in ("tela", "react"):
        # a janela saiu de cena neste trecho (apresentador em tela cheia): vira foco
        if not dividido(f):
            return foco_cheio(frame, f, regioes.get("track"))
        # conteúdo (janela do react / tela compartilhada) EM CIMA, pessoa EMBAIXO.
        # A faixa de cima se adapta ao formato do conteúdo: preenche quando o corte é
        # pequeno; mostra inteiro (com fundo) quando preencher mutilaria o conteúdo.
        caixa = regioes.get("conteudo") or regioes.get("tela") or [0.0, 0.0, 0.7, 1.0]
        h, w = frame.shape[:2]
        cw_px, ch_px = max(1.0, caixa[2] * w), max(1.0, caixa[3] * h)
        hs = int(round(W * ch_px / cw_px))                     # altura ideal p/ o conteúdo inteiro
        hs = int(clamp(hs, H * 0.35, H * 0.65))
        canvas = np.zeros((H, W, 3), dtype="uint8")
        alvo_asp = W / float(hs)
        perda = 1.0 - min(1.0, alvo_asp / (cw_px / ch_px)) if (cw_px / ch_px) > alvo_asp else \
                1.0 - min(1.0, (cw_px / ch_px) / alvo_asp)
        if perda <= 0.15:
            canvas[:hs, :] = recorte_dentro(frame, caixa, W, hs)        # preenche, sem sair da janela
        else:
            canvas[:hs, :] = conteudo_inteiro(frame, caixa, W, hs)      # inteiro + fundo
        cx, cy = pos(regioes.get("track"), f)
        canvas[hs:, :] = recorte_livre(frame, caixa, cx, cy, W, H - hs,
                                       zoom=zoom_para(regioes.get("track"), alvo=0.42, maximo=2.2))
        return canvas
    # foco (qualquer formato)
    cx, cy = pos(regioes.get("track"), f)
    return recorte(frame, cx, cy, W, H)


class Leitor:
    """Clutch Studio Etapa 6: lê os quadros do vídeo numa thread (o OpenCV solta o GIL ao decodificar),
    então decodificar o próximo e montar o atual acontecem ao mesmo tempo."""
    def __init__(self, cap, n):
        import queue
        import threading
        self.fila = queue.Queue(maxsize=24)
        self.t = threading.Thread(target=self._rodar, args=(cap, n), daemon=True)
        self.t.start()

    def _rodar(self, cap, n):
        for _ in range(n):
            ok, fr = cap.read()
            if not ok:
                break
            self.fila.put(fr)
        self.fila.put(None)

    def read(self):
        fr = self.fila.get()
        return (fr is not None), fr


class Escritor:
    """Clutch Studio Etapa 6: escreve no ffmpeg numa thread própria — enquanto o ffmpeg codifica um
    quadro, o Python já lê e monta o próximo (antes um esperava o outro)."""
    def __init__(self, destino):
        import queue
        import threading
        self.destino, self.fila, self.falhou = destino, queue.Queue(maxsize=16), False
        self.t = threading.Thread(target=self._rodar, daemon=True)
        self.t.start()

    def _rodar(self):
        while True:
            b = self.fila.get()
            if b is None:
                return
            if self.falhou:
                continue
            try:
                self.destino.write(b)
            except (BrokenPipeError, OSError):
                self.falhou = True

    def escrever(self, b):
        if self.falhou:
            raise BrokenPipeError("ffmpeg fechou")
        self.fila.put(b)

    def fechar(self):
        self.fila.put(None)
        self.t.join()


fps_txt = str(int(fps)) if abs(fps - round(fps)) < 1e-6 else repr(fps)
ffmpeg_err_path = os.path.join(base_dir, f"ffmpeg_err_{video_name}.txt")
cmd = ["ffmpeg", "-y", "-v", "error",
       # Clutch Studio Etapa 6: quadros já em yuv420p (OpenCV converte, metade dos bytes no cano) e áudio
       # pulando direto para o trecho (-ss na entrada; o atrim decodificava desde o começo do vídeo)
       "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{W}x{H}", "-r", fps_txt,
       "-i", "pipe:0", "-ss", str(start_s), "-t", str(end_s - start_s), "-i", video_path,
       "-map", "0:v", "-map", "1:a?",
       "-af", "asetpts=PTS-STARTPTS",
       # Clutch Studio Etapa 6: o app escolhe o encoder (NVENC na RTX ou x264) e passa pelo ambiente
       *(["-vf", os.environ["GAMECLIP_VF"]] if os.environ.get("GAMECLIP_VF") else []),     # legenda no mesmo render
       *(os.environ.get("GAMECLIP_VCODEC") or "-c:v libx264 -preset slow -crf 18").split(), "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest",
       out_path]
try:
    err_file = open(ffmpeg_err_path, "w")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err_file, bufsize=10 ** 7)
except FileNotFoundError:
    cap.release()
    erro("ffmpeg nao encontrado no PATH")

escritor = Escritor(proc.stdin)
progresso(f"renderizando ({layout}, {formato}) 0/{n_frames} frames...")
cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000)
leitor = Leitor(cap, n_frames)
f = 0
falha = False
while f < n_frames:
    ret, frame = leitor.read()
    if not ret:
        break
    try:
        escritor.escrever(cv2.cvtColor(compor(frame, f), cv2.COLOR_BGR2YUV_I420).tobytes())
    except (BrokenPipeError, OSError):
        falha = True
        break
    f += 1
    if f % 150 == 0:
        progresso(f"renderizando ({layout}) {f}/{n_frames} frames...")
cap.release()
escritor.fechar()
falha = falha or escritor.falhou
try:
    proc.stdin.close()
except OSError:
    pass
proc.wait()
err_file.close()
if falha or proc.returncode != 0:
    detalhe = ""
    try:
        with open(ffmpeg_err_path, "r", errors="replace") as ef:
            linhas = [l.strip() for l in ef.readlines() if l.strip()]
        if linhas:
            detalhe = " Detalhe do ffmpeg: " + linhas[-1]
    except OSError:
        pass
    erro("o ffmpeg falhou ao codificar o corte (exit " + str(proc.returncode) + ")." + detalhe)
if f == 0 or not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
    erro("nenhum frame renderizado ou saida vazia")
try:
    os.remove(ffmpeg_err_path)
except OSError:
    pass
progresso(f"corte pronto: {os.path.basename(out_path)} ({f} frames, {layout} {formato})")
print(f"CORTE_OK - {f} frames em {os.path.basename(out_path)} ({layout} {formato})")
