# -*- coding: utf-8 -*-
"""Helpers do YuNet compartilhados pelos scripts do motor (analyze_video.py).
Cópia fiel das funções de atividade da boca do detect_face.py v1.11 — o
detect_face.py continua intocado (regra: os dois scripts do produto não mudam)."""
import os

import cv2

BOCA_MIN_PX = 8
MODELO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "face_detection_yunet_2023mar.onnx")


def criar_detector(largura, altura, score_min=0.6):
    """FaceDetectorYN ou None (OpenCV antigo / modelo ausente)."""
    if not hasattr(cv2, "FaceDetectorYN_create") or not os.path.exists(MODELO):
        return None
    try:
        det = cv2.FaceDetectorYN_create(MODELO, "", (int(largura), int(altura)), score_min, 0.3, 5000)
        det.setInputSize((int(largura), int(altura)))
        return det
    except cv2.error:
        return None


def recorte(gray, cx, cy, w2, h2):
    x0, x1 = int(max(0, cx - w2)), int(min(gray.shape[1], cx + w2))
    y0, y1 = int(max(0, cy - h2)), int(min(gray.shape[0], cy + h2))
    if x1 - x0 < 4 or y1 - y0 < 3:
        return None
    p = cv2.resize(gray[y0:y1, x0:x1], (24, 16), interpolation=cv2.INTER_AREA).astype("float32")
    return p - p.mean()


def patches(gray, f):
    """(boca+queixo, referência=olhos) ancorados nos 5 pontos da rede."""
    rcx, rcy, lcx, lcy = f[10], f[11], f[12], f[13]
    mw = ((rcx - lcx) ** 2 + (rcy - lcy) ** 2) ** 0.5
    if mw < BOCA_MIN_PX:
        return None, None
    bx, by = (rcx + lcx) / 2.0, (rcy + lcy) / 2.0 + 0.25 * mw
    boca = recorte(gray, bx, by, 0.9 * mw, 0.7 * mw)
    ox, oy = (f[4] + f[6]) / 2.0, (f[5] + f[7]) / 2.0
    olhos = recorte(gray, ox, oy, 0.9 * mw, 0.45 * mw)
    return boca, olhos


def diff_alinhado(novo, velho):
    """menor diferença média deslizando ±2 px: mata o tremor do recorte."""
    if novo is None or velho is None:
        return None
    ref = velho[2:14, 2:22]
    melhor = 1e9
    for dy in (-2, -1, 0, 1, 2):
        for dx in (-2, -1, 0, 1, 2):
            d = abs(novo[2 + dy:14 + dy, 2 + dx:22 + dx] - ref).mean()
            if d < melhor:
                melhor = d
    return float(melhor)


def sorriso(f):
    """Proxy de sorriso: largura da boca ÷ distância entre os olhos (0 se não medível)."""
    olhos = ((f[4] - f[6]) ** 2 + (f[5] - f[7]) ** 2) ** 0.5
    boca = ((f[10] - f[12]) ** 2 + (f[11] - f[13]) ** 2) ** 0.5
    if olhos < 4:
        return 0.0
    return float(boca / olhos)
