import cv2
import json
import os
import sys
from collections import deque

# ============================================================================
#  detect_face.py (v1.11) - enquadramento inteligente do corte 9:16
#
#  O que este script faz (chamado pelo no 'detectar-pessoa' do fluxo n8n):
#    1. ANALISA o trecho do clipe a 4 amostras/segundo com uma REDE NEURAL
#       (YuNet, embutida no OpenCV 4.5.4+; modelo .onnx ao lado deste script).
#       Ela enxerga rosto de perfil, inclinado e pequeno - o detector antigo
#       (Haar) so via rosto de frente. Sem o modelo/OpenCV novo, cai no Haar
#       automaticamente (funciona como antes, so avisa no progresso).
#    2. Detecta TROCAS DE CENA (video multicam): mudanca de camera reposiciona
#       o enquadramento NA HORA, como um editor faria.
#    3. Com 2+ pessoas na cena, mede a ATIVIDADE DA BOCA de cada uma (os
#       pontos da boca vem da propria rede) e enquadra QUEM ESTA FALANDO -
#       so troca com dominancia clara e sustentada; sinal ambiguo (todo mundo
#       falando/rindo) mantem a camera parada.
#    4. Gera uma TRAJETORIA SUAVE por frame (zona morta + perseguicao com
#       velocidade limitada): a camera acompanha como um cinegrafista, sem
#       teleporte e sem tremedeira. Corte seco so em troca real de cena/pessoa.
#
#  Saida (mesmos nomes de sempre, formato novo):
#    positions_<id>.json  ->  {"formato": "trajetoria-v2", "fps": ..., "xs": [x por frame]}
#    meta_<id>_meta.json  ->  dimensoes/fps (o write_crop.py usa os dois)
#
#  IMPORTANTE (bug do n8n 2.x no Windows): o stdout deste script chega VAZIO
#  ao n8n. Tudo passa por arquivo; o print final e so um bonus.
# ============================================================================


def erro(msg, code=1):
    """Mensagem de erro clara no stderr + saida com codigo != 0 (o n8n mostra)."""
    sys.stderr.write("ERRO detect_face: " + msg + "\n")
    sys.exit(code)


if len(sys.argv) < 4:
    erro("faltam argumentos (video, inicio, fim). Este script e' chamado pelo fluxo n8n.")

video_path = sys.argv[1]
start_seconds = float(sys.argv[2])
end_seconds = float(sys.argv[3])
# 4o argumento opcional: 'rosto' (padrao) segue o rosto; 'centro' = corte fixo
# centralizado, sem varrer frames (bem mais rapido; DETECTAR_ROSTO=false no fluxo)
modo = sys.argv[4].strip().lower() if len(sys.argv) > 4 else "rosto"

if not os.path.exists(video_path):
    erro("video nao encontrado: " + video_path + " -- o download (baixa-video) provavelmente falhou; refaca o cookies.txt.")

base_dir = os.path.dirname(video_path)
video_name = os.path.splitext(os.path.basename(video_path))[0].replace('video_', '')
progress_path = os.path.join(base_dir, f'progress_{video_name}.txt')


def progresso(txt):
    """Estado em arquivo: o n8n 2.x no Windows nao mostra stdout, entao se o no'
    parecer preso, este arquivo diz se o script esta andando ou travou de fato."""
    try:
        with open(progress_path, 'w') as f:
            f.write(txt + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Parametros do enquadramento (defaults calibrados com video real de podcast;
# nao ha o que o comprador precise mexer aqui)
# ---------------------------------------------------------------------------
AMOSTRAS_POR_S = 4        # analise: 4 amostras/s (era 1/s ate a v1.10)
SCORE_MIN      = 0.6      # confianca minima da rede neural (0-1)
DETECT_H       = 720.0    # detecta em frame reduzido a 720p de altura
SCENE_CUT_DIFF = 22.0     # diferenca media de luminancia p/ "trocou de cena"
THRESH_TROCA   = 300      # px (escala original): "outra posicao"
CONFIRMA_TROCA = 6        # amostras p/ trocar SEM cena nova (6 x 0,25s = 1,5s)
CLOSE_CLARO    = 1.4      # rosto 1,4x maior que o 2o => e' um close dele
DEAD_FRAC      = 0.06     # zona morta da camera: 6% da largura do crop
K_PERSEGUE     = 0.15     # ganho da perseguicao por frame
VMAX_CROP_S    = 1.2      # velocidade maxima do pan: 1,2 larguras de crop/s
# --- foco em quem fala ---
BOCA_MIN_PX    = 8        # largura minima da boca (frame de deteccao) p/ medir
ASSOC_DIST     = 150      # px p/ associar rosto <-> track entre amostras
JANELA_ATV     = 8        # amostras na media movel da atividade (2s)
HIST_MIN       = 4        # amostras minimas antes de confiar no sinal
PISO_ATV       = 3.0      # atividade minima p/ considerar "falando"
FATOR_DOM      = 1.4      # lider precisa de 1,4x a atividade do segundo...
MARGEM_DOM     = 2.0      # ...e pelo menos 2.0 acima dele
CONFIRMA_FALA  = 3        # amostras seguidas de dominancia p/ trocar (0,75s)
COOLDOWN_FALA  = 8        # amostras (2s) sem nova troca por fala

progresso("abrindo video...")
cap = cv2.VideoCapture(video_path)
if not cap.isOpened():
    erro("nao consegui abrir o video: " + video_path + " -- arquivo corrompido ou incompleto; refaca o download.")

fps = cap.get(cv2.CAP_PROP_FPS)
if not fps or fps <= 0 or fps > 240:
    fps = 30.0
frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
if frame_w <= 0 or frame_h <= 0:
    cap.release()
    erro("dimensoes invalidas do video (" + str(frame_w) + "x" + str(frame_h) + ") -- arquivo corrompido; refaca o download.")

crop_w = int(frame_h * 9 / 16)
center_default = (frame_w - crop_w) // 2
escala = frame_h / DETECT_H if frame_h > DETECT_H else 1.0
det_w, det_h = int(round(frame_w / escala)), int(round(frame_h / escala))

positions_path = os.path.join(base_dir, f'positions_{video_name}.json')
meta_path = os.path.join(base_dir, f'meta_{video_name}_meta.json')


def salvar(xs, detector_usado, n_amostras, n_com_rosto, cenas, cortes, trocas_fala):
    """Grava positions (trajetoria por frame) + meta e imprime o resumo-bonus."""
    with open(positions_path, 'w') as pf:
        json.dump({
            "formato": "trajetoria-v2",
            "fps": fps,
            "start": start_seconds,
            "end": end_seconds,
            "xs": xs
        }, pf)
    with open(meta_path, 'w') as mf:
        json.dump({
            "crop_w": int(crop_w),
            "frame_h": int(frame_h),
            "frame_w": int(frame_w),
            "start_seconds": start_seconds,
            "end_seconds": end_seconds,
            "fps": fps
        }, mf)
    progresso("concluido: " + str(len(xs)) + " posicoes (" + detector_usado + ")")
    print(json.dumps({
        "positions_file": positions_path,
        "detector": detector_usado,
        "crop_w": int(crop_w),
        "frame_w": int(frame_w),
        "frame_h": int(frame_h),
        "fps": fps,
        "amostras": n_amostras,
        "amostras_com_rosto": n_com_rosto,
        "trocas_de_cena": cenas,
        "cortes_da_camera": cortes,
        "trocas_por_fala": trocas_fala
    }))


# ---------------------------------------------------------------------------
# Modo 'centro': sem deteccao, 1 posicao fixa (o write_crop repete p/ todos
# os frames). Rapido como sempre foi.
# ---------------------------------------------------------------------------
if modo == "centro":
    cap.release()
    salvar([int(center_default)], "centro-fixo", 0, 0, 0, 0, 0)
    sys.exit(0)

# ---------------------------------------------------------------------------
# Detector: rede neural YuNet (preferida) com fallback automatico para o Haar
# antigo (OpenCV sem FaceDetectorYN ou modelo .onnx ausente - ex.: cliente que
# trocou os scripts sem rodar o instalador novo). Com Haar tudo funciona; so
# nao ha pontos da boca (o foco-no-falante fica desligado).
# ---------------------------------------------------------------------------
model_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          'face_detection_yunet_2023mar.onnx')
detector = None
cascade = None
detector_usado = "rede-neural"
if hasattr(cv2, 'FaceDetectorYN_create') and os.path.exists(model_path):
    try:
        detector = cv2.FaceDetectorYN_create(model_path, "", (det_w, det_h),
                                             SCORE_MIN, 0.3, 5000)
        detector.setInputSize((det_w, det_h))
    except cv2.error:
        detector = None
if detector is None:
    detector_usado = "haar-fallback"
    sys.stderr.write("AVISO detect_face: rede neural indisponivel (OpenCV antigo ou "
                     "modelo .onnx ausente) - usando o detector antigo. Rode o "
                     "instalador desta versao para ativar o enquadramento novo.\n")
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
MIN_FACE_HAAR = int(det_h * 0.10)


def x_de(cx):
    """centro do rosto (px originais) -> x do crop, dentro da tela"""
    return int(max(0, min(round(cx - crop_w / 2), frame_w - crop_w)))


def recorte(gray, cx, cy, w2, h2):
    x0, x1 = int(max(0, cx - w2)), int(min(gray.shape[1], cx + w2))
    y0, y1 = int(max(0, cy - h2)), int(min(gray.shape[0], cy + h2))
    if x1 - x0 < 4 or y1 - y0 < 3:
        return None
    p = cv2.resize(gray[y0:y1, x0:x1], (24, 16),
                   interpolation=cv2.INTER_AREA).astype('float32')
    return p - p.mean()


def patches(gray, f):
    """(boca+queixo, referencia=olhos) ancorados nos pontos da rede. O par
    desconta o ruido comum (tremor do recorte, blur, compressao): falar move a
    boca e o queixo, NAO os olhos."""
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
    """menor diferenca media deslizando +-2px: mata o tremor do recorte"""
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


def detectar(frame, gray):
    """lista de candidatos [{cx, w, boca, olhos}] na escala ORIGINAL, maior 1o"""
    cands = []
    if detector is not None:
        _, faces = detector.detect(frame)
        if faces is not None:
            for f in faces:
                if f[2] <= 0:
                    continue
                boca, olhos = patches(gray, f)
                cands.append({'cx': (f[0] + f[2] / 2.0) * escala,
                              'w': f[2] * escala, 'boca': boca, 'olhos': olhos})
    else:
        faces = cascade.detectMultiScale(gray, scaleFactor=1.05, minNeighbors=10,
                                         minSize=(MIN_FACE_HAAR, MIN_FACE_HAAR))
        for fx, fy, fw, fh in faces:
            cands.append({'cx': (fx + fw / 2.0) * escala, 'w': fw * escala,
                          'boca': None, 'olhos': None})
    cands.sort(key=lambda c: c['w'], reverse=True)
    return cands


# ---------------------------------------------------------------------------
# Fase 1: amostragem sequencial (1 seek so - regra da v1.9; seek por amostra
# em 4K custava ~6s CADA) + deteccao + trocas de cena + atividade labial
# ---------------------------------------------------------------------------
progresso("analisando o trecho...")
cap.set(cv2.CAP_PROP_POS_MSEC, start_seconds * 1000)
passo = max(1, int(round(fps / AMOSTRAS_POR_S)))
amostras = []
thumb_ant = None
com_rosto = 0
tracks = {}
prox_tid = 0
n = 0
while True:
    t = start_seconds + n * passo / fps
    if t >= end_seconds:
        break
    if n > 0:
        fim_do_video = False
        for _ in range(passo - 1):
            if not cap.grab():
                fim_do_video = True
                break
        if fim_do_video:
            break
    ret, frame = cap.read()
    if not ret:
        break
    if escala > 1.0:
        frame = cv2.resize(frame, (det_w, det_h), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    thumb = cv2.resize(gray, (48, 27), interpolation=cv2.INTER_AREA).astype('int16')
    cortou = False
    if thumb_ant is not None:
        cortou = abs(thumb - thumb_ant).mean() > SCENE_CUT_DIFF
    thumb_ant = thumb
    if cortou:
        tracks = {}
    cands = detectar(frame, gray)
    # associacao rosto <-> track (greedy, por proximidade) p/ medir a boca
    usados = set()
    for c in cands:
        melhor, melhor_d = None, ASSOC_DIST
        for tid, tr in tracks.items():
            if tid in usados:
                continue
            d = abs(tr['cx'] - c['cx'])
            if d < melhor_d:
                melhor, melhor_d = tid, d
        if melhor is None:
            tracks[prox_tid] = {'cx': c['cx'], 'boca': c['boca'],
                                'olhos': c['olhos'],
                                'hist': deque(maxlen=JANELA_ATV), 'miss': 0}
            c['tid'] = prox_tid
            prox_tid += 1
        else:
            tr = tracks[melhor]
            if tr['miss'] == 0:
                db = diff_alinhado(c['boca'], tr['boca'])
                do = diff_alinhado(c['olhos'], tr['olhos'])
                if db is not None and do is not None:
                    tr['hist'].append(max(0.0, db - do))
            tr['cx'], tr['boca'], tr['olhos'], tr['miss'] = \
                c['cx'], c['boca'], c['olhos'], 0
            c['tid'] = melhor
            usados.add(melhor)
        tr = tracks[c['tid']]
        c['atv'] = (sum(tr['hist']) / len(tr['hist'])
                    if len(tr['hist']) >= HIST_MIN else None)
    for tid in list(tracks):
        if tid not in {c['tid'] for c in cands}:
            tracks[tid]['miss'] += 1
            if tracks[tid]['miss'] > 2:
                del tracks[tid]
    if cands:
        com_rosto += 1
    amostras.append((t, cands, cortou))
    n += 1
    if n % 40 == 0:
        progresso("amostra " + str(n) + " (t=" + str(int(t)) + "s, trecho " +
                  str(int(start_seconds)) + "-" + str(int(end_seconds)) + "s)")
cap.release()


def escolhe_em_cena_nova(cands):
    """close claro segue o rosto; grupo => o mais central (composicao neutra)"""
    if len(cands) == 1 or cands[0]['w'] >= CLOSE_CLARO * cands[1]['w']:
        return cands[0]
    return min(cands, key=lambda c: abs(c['cx'] - frame_w / 2))


# ---------------------------------------------------------------------------
# Fase 2: rastreamento grudento (v1.7.2, adaptado) + cena nova reposiciona na
# hora + foco em quem fala. Gera keyframes {t, x, hard}.
# ---------------------------------------------------------------------------
progresso("calculando a trajetoria da camera...")
keyframes = []
alvo = None
cena_nova = True
pend_x, pend_n = None, 0
dom = {}
cooldown = 0
cenas = cortes_secos = trocas_por_fala = 0
for t, cands, cortou in amostras:
    if cortou:
        cena_nova = True
        pend_x, pend_n = None, 0
        dom = {}
        cooldown = 0
        cenas += 1
    if cooldown > 0:
        cooldown -= 1
    if not cands:
        keyframes.append({'t': t, 'x': alvo if alvo is not None else center_default,
                          'hard': False})
        continue
    if cena_nova or alvo is None:
        alvo = x_de(escolhe_em_cena_nova(cands)['cx'])
        keyframes.append({'t': t, 'x': alvo, 'hard': True})
        cena_nova = False
        cortes_secos += 1
        continue
    hard = False
    perto = [c for c in cands if abs(x_de(c['cx']) - alvo) <= THRESH_TROCA]
    if perto:
        alvo = x_de(min(perto, key=lambda c: abs(x_de(c['cx']) - alvo))['cx'])
        pend_x, pend_n = None, 0
    else:
        cand = x_de(cands[0]['cx'])
        if pend_x is not None and abs(cand - pend_x) <= THRESH_TROCA:
            pend_n += 1
        else:
            pend_x, pend_n = cand, 1
        if pend_n >= CONFIRMA_TROCA:
            alvo = pend_x
            pend_x, pend_n = None, 0
            hard = True
            cortes_secos += 1
    medidos = [c for c in cands if c.get('atv') is not None]
    if len(cands) >= 2 and len(medidos) >= 2:
        medidos.sort(key=lambda c: c['atv'], reverse=True)
        lider, segundo = medidos[0], medidos[1]
        if (lider['atv'] >= PISO_ATV
                and lider['atv'] >= FATOR_DOM * segundo['atv']
                and lider['atv'] - segundo['atv'] >= MARGEM_DOM):
            dom[lider['tid']] = dom.get(lider['tid'], 0) + 1
            for tid in list(dom):
                if tid != lider['tid']:
                    dom[tid] = 0
            x_falante = x_de(lider['cx'])
            if (dom[lider['tid']] >= CONFIRMA_FALA and cooldown == 0
                    and abs(x_falante - alvo) > 40):
                hard = abs(x_falante - alvo) > THRESH_TROCA
                if hard:
                    cortes_secos += 1
                alvo = x_falante
                pend_x, pend_n = None, 0
                cooldown = COOLDOWN_FALA
                trocas_por_fala += 1
    keyframes.append({'t': t, 'x': alvo, 'hard': hard})

# Fallback: nenhum frame lido no trecho (video mais curto que o clipe, etc.)
if not keyframes:
    sys.stderr.write("AVISO detect_face: nenhum frame lido no trecho; usando enquadramento central.\n")
    salvar([int(center_default)], detector_usado, 0, 0, 0, 0, 0)
    sys.exit(0)

# ---------------------------------------------------------------------------
# Fase 3: camera virtual por frame - zona morta + perseguicao suave com
# velocidade limitada; corte seco (teleporte) so nos keyframes 'hard'.
# ---------------------------------------------------------------------------
n_frames = int(round((end_seconds - start_seconds) * fps))
dead = DEAD_FRAC * crop_w
vmax_f = VMAX_CROP_S * crop_w / fps
xs = []
x_cam = float(keyframes[0]['x'])
movendo = False
ki = 0
hard_aplicado = set()
for f in range(n_frames):
    t = start_seconds + f / fps
    while ki + 1 < len(keyframes) and keyframes[ki + 1]['t'] <= t:
        ki += 1
    kf = keyframes[ki]
    if kf['hard'] and ki not in hard_aplicado:
        x_cam = float(kf['x'])
        movendo = False
        hard_aplicado.add(ki)
    desvio = kf['x'] - x_cam
    if movendo:
        if abs(desvio) < 3:
            movendo = False
        else:
            x_cam += max(-vmax_f, min(desvio * K_PERSEGUE, vmax_f))
    elif abs(desvio) > dead:
        movendo = True
        x_cam += max(-vmax_f, min(desvio * K_PERSEGUE, vmax_f))
    xs.append(int(max(0, min(round(x_cam), frame_w - crop_w))))

salvar(xs, detector_usado, len(amostras), com_rosto, cenas, cortes_secos,
       trocas_por_fala)
