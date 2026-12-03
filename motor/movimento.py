# -*- coding: utf-8 -*-
"""movimento.py — Clutch Studio Etapa 5: ONDE está a ação na gameplay, ao longo do tempo.

Uso: movimento.py <video> <inicio_s> <fim_s> <saida.json> [excluir=x,y,w,h]

Para cada ~0,1 s compara o quadro com o anterior (em baixa resolução) e acha o "centro de massa"
do que se mexe DIFERENTE do cenário — carro, explosão, personagem correndo. O movimento da câmera
(o jogo girando/andando com a câmera) é estimado (fluxo ótico + RANSAC) e descontado: o quadro
anterior é "alinhado" com o atual antes da comparação, então o cenário passando some e sobra o que
anda por conta própria. Um leve peso para o centro (onde o personagem costuma estar em 3ª pessoa).
HUD parado (mapa, vida) não muda e não puxa o recorte. `excluir` = retângulo normalizado ignorado (ex.: webcam).

Depois SUAVIZA, para o recorte não tremer:
  1) média gaussiana de ~1,2 s;
  2) zona morta: só anda quando a ação se afasta > 6 % da largura;
  3) velocidade máxima de 35 % da largura por segundo;
  4) uma suavizada final curta (começa e para sem tranco).

Saída: {"formato": "movimento-v1", "hop": s, "cx": [...], "cy": [...], "atividade": 0..1}
com o tempo contado a partir de <inicio_s>. Coordenadas normalizadas (0..1) do quadro.
"""
import json
import sys

import cv2
import numpy as np

AMOSTRAS_POR_S = 10.0
LARG_PEQ = 320
SIGMA_S = 1.2
ZONA_MORTA = 0.06
VEL_MAX = 0.35          # fração da largura por segundo
SIGMA_FINAL_S = 0.35
CAMERA_GIRANDO = 6.0    # mediana da diferença crua (0–255) acima disso = câmera do jogo em movimento
MARGEM_CENTRO = 0.05    # o centro da tela fica sempre ≥ 5 % para dentro do quadro


def erro(msg, code=1):
    sys.stderr.write("ERRO movimento: " + msg + "\n")
    sys.exit(code)


def suavizar(v, sigma_amostras):
    v = np.asarray(v, dtype="float64")
    if len(v) < 3 or sigma_amostras <= 0.3:
        return v
    r = int(max(1, round(3 * sigma_amostras)))
    x = np.arange(-r, r + 1)
    k = np.exp(-0.5 * (x / sigma_amostras) ** 2)
    k /= k.sum()
    pad = np.pad(v, r, mode="edge")
    return np.convolve(pad, k, mode="valid")


def seguir(alvo, hop):
    """Zona morta + velocidade máxima: o 'cinegrafista' só se mexe quando precisa, e devagar."""
    if not len(alvo):
        return alvo
    passo = VEL_MAX * hop
    pos = float(alvo[0])
    saida = []
    for a in alvo:
        d = float(a) - pos
        if abs(d) > ZONA_MORTA:
            mover = d - np.sign(d) * ZONA_MORTA
            pos += max(-passo, min(passo, mover))
        saida.append(pos)
    return np.asarray(saida)


def alinhar(ant, atual):
    """Desconta o movimento da câmera: acha como o cenário andou (fluxo ótico em pontos) e
    deforma o quadro anterior para casar com o atual. Sem pontos suficientes: devolve como está."""
    a8, b8 = ant.astype("uint8"), atual.astype("uint8")
    pts = cv2.goodFeaturesToTrack(a8, maxCorners=200, qualityLevel=0.01, minDistance=6)
    if pts is None or len(pts) < 12:
        return ant
    nov, st, _ = cv2.calcOpticalFlowPyrLK(a8, b8, pts, None, winSize=(15, 15), maxLevel=2)
    ok = st.reshape(-1) == 1
    if ok.sum() < 12:
        return ant
    m, _ = cv2.estimateAffinePartial2D(pts[ok], nov[ok], method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if m is None:
        return ant
    return cv2.warpAffine(ant, m, (ant.shape[1], ant.shape[0]), borderMode=cv2.BORDER_REPLICATE)


def main():
    if len(sys.argv) < 5:
        erro("uso: movimento.py <video> <inicio> <fim> <saida.json> [excluir]")
    video, ini, fim, saida = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
    excluir = None
    if len(sys.argv) > 5 and sys.argv[5].strip():
        try:
            excluir = [float(v) for v in sys.argv[5].split(",")][:4]
        except ValueError:
            excluir = None
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        erro("nao consegui abrir o video: " + video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or fps > 240:
        fps = 30.0
    fw, fh = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if fw <= 0 or fh <= 0:
        erro("video sem dimensoes")
    passo = max(1, int(round(fps / AMOSTRAS_POR_S)))
    hop = passo / fps
    sw = LARG_PEQ
    sh = max(8, int(round(LARG_PEQ * fh / float(fw))))
    mascara = np.ones((sh, sw), dtype="float32")
    if excluir and len(excluir) == 4:
        x0, y0 = int(excluir[0] * sw), int(excluir[1] * sh)
        x1, y1 = int((excluir[0] + excluir[2]) * sw) + 1, int((excluir[1] + excluir[3]) * sh) + 1
        mascara[max(0, y0):min(sh, y1), max(0, x0):min(sw, x1)] = 0.0
    xs = (np.arange(sw) + 0.5) / sw
    ys = (np.arange(sh) + 0.5) / sh
    # 3ª pessoa: o personagem/carro fica perto do centro — leve preferência, nunca proibição
    centro = np.exp(-0.5 * (((xs[None, :] - 0.5) / 0.38) ** 2 + ((ys[:, None] - 0.55) / 0.5) ** 2))
    mascara = mascara * (0.35 + 0.65 * centro.astype("float32"))

    n_total = int(round((fim - ini) * fps))
    cap.set(cv2.CAP_PROP_POS_MSEC, ini * 1000.0)
    ant = None
    cxs, cys, pesos, perfis, cam = [], [], [], [], []
    larg_box = max(3, int(round(sw * min(1.0, (fh * 9.0 / 16.0) / fw))))   # largura do quadro 9:16
    f = 0
    while f < n_total:
        if f % passo:
            if not cap.grab():
                break
            f += 1
            continue
        ok, frame = cap.read()
        if not ok:
            break
        f += 1
        cinza = cv2.cvtColor(cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        cinza = cv2.GaussianBlur(cinza, (3, 3), 0).astype("float32")
        if ant is None:
            ant = cinza
            cxs.append(None); cys.append(None); pesos.append(0.0); perfis.append(np.zeros(sw)); cam.append(0.0)
            continue
        cam.append(float(np.median(np.abs(cinza - ant))))              # alto = a câmera do jogo está girando
        d = np.abs(cinza - alinhar(ant, cinza))
        ant = cinza
        d = np.clip(d - float(np.median(d)) - 6.0, 0, None) * mascara    # o que sobrou depois de alinhar
        if d.max() > 0:
            d = np.where(d >= np.percentile(d, 90), d, 0.0)               # só o que mais mudou
        w = float(d.sum())
        pesos.append(w)
        perfis.append(d.sum(axis=0))
        if w < sw * sh * 0.05:
            cxs.append(None); cys.append(None)
            continue
        cxs.append(float((d.sum(axis=0) * xs).sum() / w))
        cys.append(float((d.sum(axis=1) * ys).sum() / w))
    cap.release()
    if not cxs:
        erro("nenhum quadro lido no trecho")

    def preencher(v):
        prim = next((x for x in v if x is not None), 0.5)
        out, ult = [], prim
        for x in v:
            ult = x if x is not None else ult
            out.append(ult)
        return np.asarray(out, dtype="float64")

    # x: onde o QUADRO do celular captura mais movimento (~1 s em volta), não a média —
    # a média de duas coisas se mexendo caía no vazio entre elas
    mat = np.stack(perfis).astype("float64")
    r = int(max(1, round(3 * (1.0 / hop))))
    kt = np.exp(-0.5 * (np.arange(-r, r + 1) * hop / 1.0) ** 2); kt /= kt.sum()
    mat = np.apply_along_axis(lambda col: np.convolve(np.pad(col, r, mode="edge"), kt, mode="valid"), 0, mat)
    # Em 3ª pessoa o personagem/carro do jogador fica no MEIO da tela. Regra:
    #  - câmera girando (o cenário inteiro passa) → o "movimento" é só cenário: fica no centro;
    #  - câmera parada e algo andando de lado → vai até lá, mas SEM tirar o centro do quadro.
    caixa = np.ones(larg_box)
    meia = larg_box / (2.0 * sw)
    folga = max(0.0, meia - MARGEM_CENTRO)                          # quanto o quadro pode sair do meio
    camv = suavizar(np.asarray(cam, dtype="float64"), 0.5 / hop)
    alvo_x = []
    for linha, cmov in zip(mat, camv):
        sc = np.convolve(linha, caixa, mode="same")
        if cmov > CAMERA_GIRANDO or sc.max() <= 0:
            alvo_x.append(0.5); continue
        melhor = (int(np.argmax(sc)) + 0.5) / sw
        forca = min(1.0, sc.max() / (sc.mean() * 3.0 + 1e-6))      # o pico se destaca do resto?
        alvo_x.append(0.5 + max(-folga, min(folga, melhor - 0.5)) * forca)
    cx = np.asarray(alvo_x)
    cy = preencher(cys)
    sig = SIGMA_S / hop
    cx, cy = suavizar(cx, sig), suavizar(cy, sig)
    # zona morta + velocidade máx. nos dois sentidos do tempo (média = sem atraso)
    cx = (seguir(cx, hop) + seguir(cx[::-1], hop)[::-1]) / 2.0
    cy = (seguir(cy, hop) + seguir(cy[::-1], hop)[::-1]) / 2.0
    cx, cy = suavizar(cx, SIGMA_FINAL_S / hop), suavizar(cy, SIGMA_FINAL_S / hop)
    cx, cy = np.clip(cx, 0.0, 1.0), np.clip(cy, 0.0, 1.0)
    validos = sum(1 for x in cxs if x is not None)
    with open(saida, "w", encoding="utf-8") as fo:
        json.dump({"formato": "movimento-v1", "hop": round(hop, 5),
                   "cx": [round(float(v), 4) for v in cx], "cy": [round(float(v), 4) for v in cy],
                   "atividade": round(validos / float(len(cxs)), 3),
                   "camera": [round(v, 2) for v in cam]}, fo)
    print(f"MOVIMENTO_OK - {len(cxs)} amostras, {validos} com acao, faixa cx {cx.min():.2f}-{cx.max():.2f}")


if __name__ == "__main__":
    main()
