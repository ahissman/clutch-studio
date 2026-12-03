# -*- coding: utf-8 -*-
"""Layouts "Prisma" (fase E): decide, a partir de amostras ao longo do TEMPO, como
reorganizar a cena 16:9 num Short. Só stdlib — é usado tanto pelo app (sugestão
por candidato, a partir dos sinais do analyze_video) quanto pelo motor
(layout_cena.py importa este módulo com o python do venv).

Amostra = {"faces": [[cx, cy, w, h], ...] normalizados 0–1 (até 4 rostos),
           "var": [16 floats] variação temporal por bloco (grade 4×4, 0–255),
           "tex": [16 floats] densidade de bordas por bloco (0–255)}

Layouts: foco (1 rosto, comportamento do produto) · duplo (2 pessoas, empilhado) ·
jogo (gameplay + webcam) · tela (tela compartilhada + apresentador)."""

LAYOUTS = ("foco", "duplo", "jogo", "tela", "react", "inteiro", "centro", "dividido")
FORMATOS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}
ROTULOS = {"inteiro": "gameplay inteira (sem zoom)", "centro": "gameplay com zoom (segue a ação)", "dividido": "gameplay inteira + zoom da ação", "foco": "foco no rosto", "duplo": "2 pessoas · empilhado", "jogo": "gameplay + webcam",
           "tela": "tela + apresentador", "react": "react · conteúdo em cima", "auto": "automático"}
# layouts que precisam da caixa do conteúdo (marcada na UI ou achada pela análise)
PRECISA_CAIXA = ("tela", "react")
ROTULOS_FORMATO = {"9:16": "9:16 (Shorts/Reels/TikTok)", "1:1": "1:1 (quadrado)", "4:5": "4:5 (feed)", "16:9": "16:9 (sem recorte)"}

# calibração (frações da tela / escala 0–255)
PRESENCA_MIN = 0.35        # track estável = presente em ≥ 35 % das amostras
PRESENCA_DUPLO = 0.55      # duplo/tela: a(s) pessoa(s) precisa(m) estar em cena ≥ 55 % do trecho
ASSOC_DIST = 0.12          # distância (normalizada) para ligar rosto a track
ROSTO_PEQUENO = 0.30       # altura < 30 % da tela = webcam (gameplay) / apresentador (tela)
ROSTO_MIN_DUPLO = 0.09     # cada pessoa do duplo precisa ter rosto ≥ 9 % da altura
SEP_MIN_DUPLO = 0.22       # separação horizontal mínima entre as 2 pessoas
VAR_JOGO_MIN = 5.0         # variação temporal média fora da webcam (0–255) para ser "jogo"
TEX_TELA_MIN = 10.0        # densidade de bordas mínima da região estática para ser "tela"
AREA_TELA_MIN = 0.40       # a região de tela precisa ocupar ≥ 40 % da imagem (fundo de estúdio não conta)
ROSTO_GRANDE = 0.30        # rosto ≥ 30 % da altura = pessoa em tela cheia (não cabe num inset)
FUNDIR_DIST = 0.08         # tracks a menos disto um do outro = a MESMA pessoa que sumiu e voltou
FUNDIR_RAZAO = 1.7         # ...desde que o rosto tenha tamanho parecido
FUNDIR_SOBREPOSICAO = 0.2  # se aparecem JUNTOS em > 20 % das amostras, são pessoas diferentes


def _med(v):
    if not v:
        return 0.0
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _media(v):
    return (sum(v) / len(v)) if v else 0.0


def _fundir_tracks(brutos):
    """Junta os pedaços do MESMO rosto.

    POR QUE: quando a cena vira tela cheia no meio do corte, a webcam do gameplay (ou o
    apresentador do react) some por alguns segundos e volta no MESMO lugar. O associador
    por proximidade mata o track depois de 6 amostras sem rosto, então a pessoa vira dois
    tracks de presença baixa e o layout dividido se perde (medido: 0,33 + 0,33 em vez de
    0,66, abaixo do PRESENCA_MIN — o corte caía para foco central).

    Só junta quando os dois pedaços estão quase no mesmo ponto, com rosto de tamanho
    parecido e SEM aparecer juntos: duas pessoas simultâneas nunca se fundem."""
    saida = []
    for t in brutos:
        alvo = None
        for u in saida:
            juntos = len(set(t["idx"]) & set(u["idx"]))
            if juntos > FUNDIR_SOBREPOSICAO * min(len(t["idx"]), len(u["idx"])):
                continue
            d = ((_med(t["cx"]) - _med(u["cx"])) ** 2 + (_med(t["cy"]) - _med(u["cy"])) ** 2) ** 0.5
            ht, hu = _med(t["h"]), _med(u["h"])
            if d <= FUNDIR_DIST and max(ht, hu) / max(1e-6, min(ht, hu)) <= FUNDIR_RAZAO:
                alvo = u
                break
        if alvo is None:
            saida.append({k: list(v) for k, v in t.items()})
            continue
        for k in ("cx", "cy", "w", "h", "idx"):
            alvo[k] = alvo[k] + t[k]
        ordem = sorted(range(len(alvo["idx"])), key=lambda i: alvo["idx"][i])
        for k in ("cx", "cy", "w", "h", "idx"):
            alvo[k] = [alvo[k][i] for i in ordem]
    return saida


def tracks_de(amostras):
    """Rostos → tracks por proximidade (greedy). Cada track: listas cx, cy, w, h e índices."""
    tracks = []
    for i, a in enumerate(amostras):
        usados = set()
        for f in (a.get("faces") or [])[:4]:
            try:
                cx, cy, w, h = [float(x) for x in f[:4]]
            except (TypeError, ValueError):
                continue
            melhor, melhor_d = None, ASSOC_DIST
            for k, t in enumerate(tracks):
                if k in usados or t["idx"][-1] < i - 6:    # sumiu há mais de 6 amostras: track morto
                    continue
                d = ((t["cx"][-1] - cx) ** 2 + (t["cy"][-1] - cy) ** 2) ** 0.5
                if d < melhor_d:
                    melhor, melhor_d = k, d
            if melhor is None:
                tracks.append({"cx": [cx], "cy": [cy], "w": [w], "h": [h], "idx": [i]})
                usados.add(len(tracks) - 1)
            else:
                t = tracks[melhor]
                t["cx"].append(cx); t["cy"].append(cy); t["w"].append(w); t["h"].append(h); t["idx"].append(i)
                usados.add(melhor)
    tracks = _fundir_tracks(tracks)
    n = max(1, len(amostras))
    saida = []
    for k, t in enumerate(tracks):
        saida.append({"id": k, "presenca": len(t["idx"]) / n, "cx": _med(t["cx"]), "cy": _med(t["cy"]),
                      "w": _med(t["w"]), "h": _med(t["h"]),
                      "estab": 1.0 - min(1.0, (max(t["cx"]) - min(t["cx"])) + (max(t["cy"]) - min(t["cy"]))),
                      "_cx": t["cx"], "_cy": t["cy"], "_idx": t["idx"]})
    return saida


def _grade_media(amostras, chave):
    soma = [0.0] * 16
    n = 0
    for a in amostras:
        v = a.get(chave)
        if not v or len(v) < 16:
            continue
        for i in range(16):
            soma[i] += float(v[i])
        n += 1
    return [s / n for s in soma] if n else None


def _blocos_dentro(rect):
    """Índices da grade 4×4 cujo centro cai no retângulo normalizado (x, y, w, h)."""
    x, y, w, h = rect
    dentro = []
    for r in range(4):
        for c in range(4):
            bx, by = (c + 0.5) / 4.0, (r + 0.5) / 4.0
            if x <= bx <= x + w and y <= by <= y + h:
                dentro.append(r * 4 + c)
    return dentro


def _rect_track(t, margem=0.6):
    """Retângulo (normalizado) em volta do rosto do track, com margem proporcional."""
    w, h = t["w"] * (1 + 2 * margem), t["h"] * (1 + 2 * margem)
    x, y = max(0.0, t["cx"] - w / 2), max(0.0, t["cy"] - h / 2)
    return (x, y, min(1.0 - x, w), min(1.0 - y, h))


def _regiao_complementar(t):
    """Maior região retangular ao lado/acima do rosto (candidata a tela compartilhada)."""
    rx, ry, rw, rh = _rect_track(t, margem=0.5)
    opcoes = [
        ("esq", (0.0, 0.0, rx, 1.0)),
        ("dir", (rx + rw, 0.0, 1.0 - (rx + rw), 1.0)),
        ("cima", (0.0, 0.0, 1.0, ry)),
    ]
    melhor = None
    for nome, (x, y, w, h) in opcoes:
        if w <= 0.05 or h <= 0.05:
            continue
        area = w * h
        if melhor is None or area > melhor[1]:
            melhor = (nome, area, (x, y, w, h))
    return melhor


def _fora_da_caixa(estaveis, caixa):
    """Maior rosto estável FORA da caixa do conteúdo (é o apresentador, não quem
    aparece dentro do vídeo reagido)."""
    if not caixa:
        return estaveis[0] if estaveis else None
    x, y, w, h = caixa
    fora = [t for t in estaveis if not (x <= t["cx"] <= x + w and y <= t["cy"] <= y + h)]
    return (fora or estaveis or [None])[0]


def decidir(amostras, forcar=None, caixa=None):
    """Devolve {layout, confianca, motivo, regioes, tracks, alternativas}.
    `caixa` = janela do conteúdo (x, y, w, h normalizados) marcada pelo usuário ou
    encontrada por um modelo de visão: quando vem, manda no layout (react/tela)."""
    amostras = [a for a in (amostras or []) if isinstance(a, dict)]
    tracks = tracks_de(amostras)
    estaveis = sorted([t for t in tracks if t["presenca"] >= PRESENCA_MIN], key=lambda t: -t["h"])
    var = _grade_media(amostras, "var")
    tex = _grade_media(amostras, "tex")
    pontos = {"foco": 0.3, "duplo": 0.0, "jogo": 0.0, "tela": 0.0, "react": 0.0}
    regioes = {}
    motivo = {}

    # ---- foco: 1 rosto estável (quanto maior e mais presente, mais confiança)
    if estaveis:
        t0 = estaveis[0]
        pontos["foco"] = min(1.0, 0.4 + 0.4 * t0["presenca"] + 0.2 * min(1.0, t0["h"] / 0.3))
        motivo["foco"] = f"{len(estaveis)} rosto(s) estável(is)"
        regioes["foco"] = {"track": t0["id"]}

    # ---- jogo: webcam pequena e parada num canto + resto da tela com muita variação
    # (e NENHUMA outra pessoa relevante em cena — mesa de podcast com gente se mexendo não é jogo)
    if estaveis and var:
        for t in estaveis:
            canto = (t["cx"] < 0.36 or t["cx"] > 0.64) and (t["cy"] < 0.40 or t["cy"] > 0.60)
            outros = [o for o in estaveis if o is not t and o["h"] >= ROSTO_MIN_DUPLO]
            if t["h"] < ROSTO_PEQUENO and canto and t["estab"] > 0.75 and not outros:
                cam = _rect_track(t, margem=0.7)
                dentro = set(_blocos_dentro(cam))
                fora = [var[i] for i in range(16) if i not in dentro]
                v_fora = _media(fora)
                v_cam = _media([var[i] for i in dentro]) if dentro else 0.0
                if v_fora >= VAR_JOGO_MIN and v_fora >= 0.8 * v_cam:
                    conf = min(1.0, 0.45 + 0.25 * min(1.0, v_fora / (VAR_JOGO_MIN * 3)) + 0.3 * t["presenca"])
                    if conf > pontos["jogo"]:
                        pontos["jogo"] = conf
                        regioes["jogo"] = {"cam": [round(x, 4) for x in cam], "track": t["id"]}
                        motivo["jogo"] = f"webcam de {t['h'] * 100:.0f}% no canto · variação fora {v_fora:.0f}"

    # ---- duplo: 2 rostos estáveis, tamanhos parecidos, separados horizontalmente
    grandes = [t for t in estaveis if t["h"] >= ROSTO_MIN_DUPLO]
    if len(grandes) >= 2:
        a, b = grandes[0], grandes[1]
        sep = abs(a["cx"] - b["cx"])
        razao = max(a["h"], b["h"]) / max(1e-6, min(a["h"], b["h"]))
        # as duas pessoas precisam estar em cena na MAIOR parte do trecho (trecho que alterna
        # plano aberto e close-ups fica em foco — o duplo empilharia rosto que sumiu)
        if sep >= SEP_MIN_DUPLO and razao <= 2.6 and min(a["presenca"], b["presenca"]) >= PRESENCA_DUPLO:
            conf = min(1.0, 0.45 + 0.3 * min(a["presenca"], b["presenca"]) + 0.25 * min(1.0, (sep - SEP_MIN_DUPLO) / 0.3))
            pontos["duplo"] = conf
            esq, dir_ = (a, b) if a["cx"] <= b["cx"] else (b, a)
            regioes["duplo"] = {"tracks": [esq["id"], dir_["id"]]}
            motivo["duplo"] = f"2 rostos ({a['h'] * 100:.0f}% e {b['h'] * 100:.0f}%) separados {sep * 100:.0f}%"

    # ---- tela: 1 rosto num lado + região grande, estática e com textura (slides/código)
    if (estaveis and var and tex and len(grandes) <= 1 and estaveis[0]["h"] <= ROSTO_PEQUENO
            and estaveis[0]["presenca"] >= PRESENCA_DUPLO):
        t = estaveis[0]
        comp = _regiao_complementar(t)
        if comp:
            nome, area, rect = comp
            blocos = _blocos_dentro(rect)
            rosto_blocos = _blocos_dentro(_rect_track(t, 0.3))
            if blocos and area >= AREA_TELA_MIN:
                v_tela = _media([var[i] for i in blocos])
                tx_tela = _media([tex[i] for i in blocos])
                v_rosto = _media([var[i] for i in rosto_blocos]) if rosto_blocos else v_tela + 1
                if tx_tela >= TEX_TELA_MIN and v_tela <= max(3.0, 0.7 * v_rosto):
                    conf = min(1.0, 0.4 + 0.3 * min(1.0, tx_tela / (TEX_TELA_MIN * 2.5)) + 0.3 * min(1.0, area / 0.6))
                    pontos["tela"] = conf
                    regioes["tela"] = {"conteudo": [round(x, 4) for x in rect], "track": t["id"], "lado": nome}
                    motivo["tela"] = f"região {nome} {area * 100:.0f}% estática (var {v_tela:.0f}, textura {tx_tela:.0f})"

    # ---- caixa do conteúdo dada (marcação manual ou modelo de visão): manda no layout
    if caixa and len(caixa) == 4:
        alvo = forcar if forcar in PRECISA_CAIXA else "react"
        dono = _fora_da_caixa(estaveis, caixa)
        regioes[alvo] = {"conteudo": [round(float(v), 4) for v in caixa],
                         "track": dono["id"] if dono else None}
        pontos[alvo] = 1.0
        motivo[alvo] = "janela do conteúdo marcada" + ("" if dono else " (sem rosto fora da janela)")

    if forcar in LAYOUTS:
        escolhido = forcar
        # forçou react/tela sem caixa: usa a região complementar ao rosto principal
        if escolhido in PRECISA_CAIXA and escolhido not in regioes and estaveis:
            comp = _regiao_complementar(estaveis[0])
            if comp:
                regioes[escolhido] = {"conteudo": [round(float(v), 4) for v in comp[2]],
                                      "track": estaveis[0]["id"], "lado": comp[0]}
                pontos[escolhido] = 0.5
                motivo[escolhido] = f"região {comp[0]} (estimada — marque a janela para acertar)"
    else:
        # foco é o fallback: um layout ESPECÍFICO com confiança ≥ 0,5 ganha dele;
        # entre específicos, maior confiança e, no empate, react (caixa dada) > jogo > duplo > tela
        prioridade = ("react", "jogo", "duplo", "tela")
        especificos = [(pontos[k], -prioridade.index(k), k) for k in prioridade if pontos[k] >= 0.5 and k in regioes]
        escolhido = max(especificos)[2] if especificos else "foco"
    if escolhido not in ("foco", "inteiro", "centro", "dividido") and escolhido not in regioes:
        escolhido = "foco"
    return {
        "layout": escolhido,
        "confianca": round(pontos.get(escolhido, 0.3), 2),
        "motivo": motivo.get(escolhido, "sem rosto estável — enquadramento central"),
        "regioes": regioes.get(escolhido, {}),
        "camJogo": (regioes.get("jogo") or {}).get("cam"),   # webcam achada (mesmo se outro layout ganhou)
        "alternativas": {k: round(v, 2) for k, v in pontos.items()},
        "tracks": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items() if not k.startswith("_")}
                   for t in tracks],
        "_tracks": tracks,
    }


# ────────────────────── a divisão da tela vale SÓ enquanto faz sentido ──────────────
# REGRA (pedido do usuário, 2026-09-11): todo layout dividido depende de um segundo
# elemento em cena — a janela do conteúdo (react/tela), a webcam no canto (jogo) ou a
# segunda pessoa (duplo). Quando esse elemento some no meio do corte, dividir a tela
# mostraria a MESMA pessoa duas vezes: aquele trecho vira foco em tela cheia. As
# funções abaixo devolvem 1/0 por amostra e o write_layout troca de layout por frame.

def _histerese(cru, fps_amostra=4.0):
    """Só troca de estado depois de ~1 s no estado novo — sem isso o layout pisca."""
    if not cru:
        return []
    n = max(2, int(round(fps_amostra)))
    saida, atual, seguidas = [], cru[0], 0
    for v in cru:
        if v == atual:
            seguidas = 0
        else:
            seguidas += 1
            if seguidas >= n:
                atual = v
                seguidas = 0
        saida.append(atual)
    return saida


def presenca_janela(caixa, amostras, fps_amostra=4.0):
    """react/tela: a janela do conteúdo some quando a cena vira tela cheia. Evidência
    direta e barata: um rosto GRANDE atravessando a borda da caixa = cena contínua ali
    (um rosto DENTRO do vídeo reagido nunca cruza a borda, por isso não gera alarme
    falso). Testado no react real: separa 100 % dos trechos com/sem janela."""
    if not caixa or len(caixa) != 4:
        return []
    x, y, w, h = caixa
    bordas = [v for v in (x, x + w) if 0.02 < v < 0.98]
    cru = []
    for a in amostras:
        cruza = False
        for f in (a.get("faces") or []):
            if len(f) < 4 or float(f[3]) < ROSTO_GRANDE:   # só rosto grande (o do apresentador)
                continue
            fcx, fw = float(f[0]), float(f[2])
            if any(fcx - fw / 2 < b < fcx + fw / 2 for b in bordas):
                cruza = True
                break
        cru.append(0 if cruza else 1)
    return _histerese(cru, fps_amostra)


def presenca_cam(cam, amostras, fps_amostra=4.0):
    """jogo: a webcam do canto às vezes TOMA a tela inteira no meio do corte.

    Evidência: rosto GRANDE (tamanho impossível para um inset) **e** nenhum rosto
    pequeno dentro do retângulo da cam. A segunda condição evita alarme falso em
    close-up do próprio jogo: numa cutscene a webcam do canto continua lá.

    Rosto NENHUM não é evidência — gameplay puro, com a pessoa fora de quadro,
    continua dividido."""
    if not cam or len(cam) != 4:
        return []
    x, y, w, h = cam
    cru = []
    for a in amostras:
        faces = [f for f in (a.get("faces") or []) if len(f) >= 4]
        grande = any(float(f[3]) >= ROSTO_GRANDE for f in faces)
        inset = any(float(f[3]) < ROSTO_GRANDE and x <= float(f[0]) <= x + w and y <= float(f[1]) <= y + h
                    for f in faces)
        cru.append(0 if (grande and not inset) else 1)
    return _histerese(cru, fps_amostra)


def presenca_track(track, n_amostras, fps_amostra=4.0):
    """duplo: a segunda pessoa saiu de cena? 1 = o rosto daquele track está na amostra.
    Tolera piscada do detector (a histerese exige ~1 s fora para dar como ausente)."""
    cru = [0] * max(0, int(n_amostras))
    for i in (track or {}).get("_idx", []):
        if 0 <= i < len(cru):
            cru[i] = 1
    return _histerese(cru, fps_amostra)


def amostras_de_sinais(sv, ini, fim):
    """Recorta as amostras [ini, fim] do sinais_video_<id>.json (fase A) no formato
    que `decidir` espera. Vídeos analisados antes da v1.3 não têm 'faces' → []."""
    if not sv or not sv.get("faces"):
        return []
    fps = float(sv.get("fps") or 2.0)
    i0 = max(0, int(ini * fps))
    i1 = min(len(sv["faces"]), max(i0 + 1, int(fim * fps)))
    var = sv.get("var") or []
    tex = sv.get("tex") or []
    return [{"faces": sv["faces"][i], "var": var[i] if i < len(var) else None, "tex": tex[i] if i < len(tex) else None}
            for i in range(i0, i1)]


def sugerir(sv, ini, fim):
    """Sugestão de layout para uma janela de candidato (tolerante: None sem dados)."""
    amostras = amostras_de_sinais(sv, ini, fim)
    if len(amostras) < 4:
        return None
    d = decidir(amostras)
    return {"layout": d["layout"], "confianca": d["confianca"], "motivo": d["motivo"],
            "alternativas": d["alternativas"], "camJogo": d.get("camJogo")}
