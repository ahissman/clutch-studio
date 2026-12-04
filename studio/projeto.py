# -*- coding: utf-8 -*-
"""Projeto de candidatos (fase A — "Real Vision" local): a partir da transcrição e
dos sinais de áudio/vídeo do motor, gera janelas (duração do perfil do jogo) alinhadas a frases,
pontua cada uma (score 0–100 explicável), tira sobreposições e guarda tudo em
`candidatos_<id>.json` na pasta da execução. Também guarda as decisões do usuário
(aprovar/rejeitar/ajustar) e monta o `plano` do checkpoint com os aprovados.

Só stdlib: os arrays vêm prontos dos scripts do motor; aqui é agregação."""
import datetime as dt
import json
import math
import os
import statistics
import threading

from . import cortes as mod_cortes
from . import layouts, legenda, lexico, perfis

_lock = threading.RLock()
VERSAO_CANDIDATOS = 1
STATUS = ("sugerido", "aprovado", "rejeitado", "renderizando", "pronto", "erro")

ROTULOS = {
    "energia": "pico de energia", "risadas": "risadas", "ritmo": "fala acelerada", "pausas": "sem enrolação",
    "entonacao": "tom de voz expressivo", "texto": "tensão / números no texto", "gancho": "gancho forte",
    "rostos": "rosto em close", "expressao": "sorriso", "fala": "conversa animada", "movimento": "gestos",
    "cenas": "cortes rápidos", "completude": "trecho completo", "posicao": "miolo do vídeo",
    # Clutch Studio (Etapa 3a)
    "gritos": "grito / reação forte", "impactos": "explosão / impacto no jogo", "acao": "jogo agitado",
    # Clutch Studio (Etapa 3b) — imagem da gameplay
    "agito": "tela em ação", "claroes": "clarão na tela", "semParada": "sem tela parada",
    # Clutch Studio (Etapa 3c) — palavras-gatilho do perfil do jogo (o motivo mostra as palavras)
    "gatilhos": "palavra-gatilho do jogo",
}
# sinais que entram no score mas não viram "motivo" no card (quase sempre altos, não dizem nada)
SEM_MOTIVO = ("semParada",)
# peso individual × peso do grupo (config `selecao.pesos`)
PESOS = {
    "texto": ("texto", 1.0), "gancho": ("texto", 1.5), "ritmo": ("texto", 0.6), "pausas": ("texto", 0.6),
    "completude": ("texto", 0.3), "posicao": ("texto", 0.5),
    "energia": ("audio", 1.0), "risadas": ("audio", 0.8), "entonacao": ("audio", 0.7),
    "rostos": ("rosto", 0.8), "expressao": ("rosto", 0.6), "fala": ("rosto", 0.8), "movimento": ("rosto", 0.4),
    "cenas": ("cena", 1.0),
    "gritos": ("audio", 0.9), "impactos": ("jogo", 1.2), "acao": ("jogo", 0.6),
    "agito": ("cena", 1.0), "claroes": ("cena", 0.7), "semParada": ("cena", 0.8),
    "gatilhos": ("texto", 1.3),
}
RELATIVOS = ("energia", "risadas", "ritmo", "entonacao", "texto", "rostos", "expressao", "fala", "movimento", "cenas",
             "gritos", "impactos", "acao", "agito", "claroes", "gatilhos")


# ------------------------------------------------------------------ arquivo
def caminho(pasta, vid):
    return os.path.join(pasta, f"candidatos_{vid}.json")


def carregar(pasta, vid):
    with _lock:
        try:
            with open(caminho(pasta, vid), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}


def salvar(pasta, vid, dados):
    with _lock:
        tmp = caminho(pasta, vid) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
        os.replace(tmp, caminho(pasta, vid))


# ------------------------------------------------------------------ frases e palavras
def frases_de(trans):
    """Frases = segmentos do Whisper fechados em pontuação final; sem pontuação, junta até 12 s."""
    frases = []
    atual = None
    for s in trans.get("segments") or []:
        texto = str(s.get("text") or "").strip()
        if not texto:
            continue
        try:
            ini, fim = float(s.get("start") or 0), float(s.get("end") or 0)
        except (TypeError, ValueError):
            continue
        if atual is None:
            atual = {"start": ini, "end": fim, "texto": texto}
        else:
            atual["end"] = fim
            atual["texto"] += " " + texto
        if texto[-1] in ".!?…" or (atual["end"] - atual["start"]) >= 12:
            frases.append(atual)
            atual = None
    if atual:
        frases.append(atual)
    return [f for f in frases if f["end"] > f["start"]]


def palavras_de(trans):
    """words do Whisper; sem elas, distribui as palavras de cada segmento uniformemente."""
    ws = trans.get("words") or []
    saida = []
    for w in ws:
        try:
            saida.append({"start": float(w.get("start") or 0), "end": float(w.get("end") or 0),
                          "word": str(w.get("word") or "")})
        except (TypeError, ValueError):
            continue
    if saida:
        return saida
    for s in trans.get("segments") or []:
        toks = str(s.get("text") or "").split()
        if not toks:
            continue
        ini, fim = float(s.get("start") or 0), float(s.get("end") or 0)
        passo = (fim - ini) / len(toks) if fim > ini else 0
        for k, tk in enumerate(toks):
            saida.append({"start": ini + k * passo, "end": ini + (k + 1) * passo, "word": tk})
    return saida


# ------------------------------------------------------------------ janelas
def gerar_janelas(frases, dmin, dmax, passo_min=15.0):
    """(i, j) de frases: começa em início de frase (a cada ≥ passo_min s) e termina
    em fim de frase com duração dentro de [dmin, dmax]."""
    janelas = []
    ultimo = -1e9
    for i, f in enumerate(frases):
        if f["start"] - ultimo < passo_min:
            continue
        ultimo = f["start"]
        for j in range(i, len(frases)):
            dur = frases[j]["end"] - f["start"]
            if dur < dmin:
                continue
            if dur > dmax:
                break
            janelas.append((i, j))
    return janelas


def _fatia(arr, hop, ini, fim):
    if not arr:
        return []
    i0 = max(0, int(ini / hop))
    i1 = min(len(arr), max(i0 + 1, int(math.ceil(fim / hop))))
    return arr[i0:i1]


def _media(v):
    return (sum(v) / len(v)) if v else 0.0


def _percentil(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    k = min(len(s) - 1, max(0, int(round((len(s) - 1) * p))))
    return s[k]


def sinais_brutos(ini, fim, frases_janela, palavras, sa, sv, globais, dur_total):
    """Valores brutos dos 17 sinais para uma janela [ini, fim]."""
    dur = max(1.0, fim - ini)
    texto = " ".join(f["texto"] for f in frases_janela)
    st = lexico.sinais_texto(texto)
    ws = [w for w in palavras if w["start"] >= ini - 0.01 and w["end"] <= fim + 0.01]
    # pausas: soma de gaps > 0,7 s entre palavras
    gaps = 0.0
    for a, b in zip(ws, ws[1:]):
        g = b["start"] - a["end"]
        if g > 0.7:
            gaps += g
    frac_pausas = gaps / dur
    texto_ini = " ".join(w["word"] for w in ws if w["start"] < ini + 3.0) or (frases_janela[0]["texto"][:80] if frases_janela else "")
    s = {
        "texto": (st["humor"] + st["tensao"] + st["numeros"] + st["pessoal"] + st["contraste"] + st["dica"]) / st["palavras"] * 100.0,
        "ritmo": len(ws) / dur,
        "pausas": 1.0 - min(1.0, frac_pausas / 0.4),
        "completude": 1.0,
        "posicao": 0.2 if (dur_total and (ini < 0.03 * dur_total or fim > 0.97 * dur_total)) else 1.0,
        "humorTokens": st["humor"],
    }
    # Clutch Studio 3c: palavras-gatilho do perfil do jogo (por minuto) + bônus no gancho se vierem logo no início
    gat = globais.get("gatilhos") or []
    if gat:
        n_gat, achados = lexico.achar_gatilhos(texto, gat)
        s["gatilhos"] = n_gat / dur * 60.0
        s["gatilhosAchados"] = achados[:4]
        bonus_gancho = 0.25 if lexico.achar_gatilhos(texto_ini, gat)[0] else 0.0
    else:
        bonus_gancho = 0.0
    if sa:
        hop = float(sa.get("hop") or 0.5)
        rms = _fatia(sa.get("rms") or [], hop, ini, fim)
        riso = _fatia(sa.get("riso") or [], hop, ini, fim)
        pitch = [p for p in _fatia(sa.get("pitch") or [], hop, ini, fim) if p]
        med = globais.get("rmsMediana") or 1e-6
        p85 = globais.get("rmsP85") or 1e-6
        s["energia"] = 0.7 * (_media(rms) / med) + 0.3 * (sum(1 for r in rms if r > p85) / dur * 60.0 / 10.0)
        s["risadas"] = _media(riso) + 0.15 * st["humor"]
        s["entonacao"] = (statistics.pstdev(pitch) / (globais.get("pitchMediana") or 1.0)) if len(pitch) >= 4 else 0.0
        rms_ini = _fatia(sa.get("rms") or [], hop, ini, ini + 2.0)
        energia_ini = min(1.5, _media(rms_ini) / med) / 1.5
        s["gancho"] = min(1.0, 0.7 * lexico.forca_gancho(texto_ini) + 0.3 * energia_ini + bonus_gancho)
        # Etapa 4: ação nos primeiros 3 s (batida, explosão, grito, risada) também é gancho
        acao_ini = globais.get("acao")
        if acao_ini:
            h = globais.get("acaoHop") or 0.5
            pico_ini = max(acao_ini[int(ini / h):int((ini + 3.0) / h) + 1] or [0.0])
            s["gancho"] = max(s["gancho"], min(1.0, 0.85 * pico_ini + 0.15 * energia_ini))
        # Clutch Studio: gritos (faixa da voz) e impactos/agito (faixa do jogo); vídeo antigo sem eles = ignora
        if sa.get("grito") is not None:
            grito = _fatia(sa.get("grito") or [], hop, ini, fim)
            s["gritos"] = _media(grito) + 0.5 * (sum(1 for g in grito if g >= 0.5) / dur * 60.0 / 10.0)
        if sa.get("impacto") is not None:
            imp = _fatia(sa.get("impacto") or [], hop, ini, fim)
            jogo = _fatia(sa.get("jogo") or [], hop, ini, fim)
            s["impactos"] = max(imp or [0.0]) * 0.5 + (sum(1 for v in imp if v >= 0.5) / dur * 60.0 / 10.0)
            s["acao"] = _media(jogo) / (globais.get("jogoMediana") or 1e-6)
    else:
        s["gancho"] = min(1.0, lexico.forca_gancho(texto_ini) + bonus_gancho)
    if sv:
        hop = 1.0 / float(sv.get("fps") or 2.0)
        rostos = _fatia(sv.get("rostos") or [], hop, ini, fim)
        rmax = _fatia(sv.get("rostoMax") or [], hop, ini, fim)
        sorr = _fatia(sv.get("sorriso") or [], hop, ini, fim)
        boca = _fatia(sv.get("boca") or [], hop, ini, fim)
        mov = _fatia(sv.get("movimento") or [], hop, ini, fim)
        cortes = _fatia(sv.get("corte") or [], hop, ini, fim)
        fal = _fatia(sv.get("falante") or [], hop, ini, fim)
        com_rosto = [k for k, r in enumerate(rostos) if r > 0]
        frac = len(com_rosto) / len(rostos) if rostos else 0.0
        close = _media([rmax[k] for k in com_rosto]) if com_rosto else 0.0
        s["rostos"] = frac * (0.5 + 0.5 * min(1.0, close * 3.0))
        s["expressao"] = (_media([sorr[k] for k in com_rosto]) / (globais.get("sorrisoMediana") or 1.0)) if com_rosto else 0.0
        trocas = sum(1 for a, b in zip(fal, fal[1:]) if a >= 0 and b >= 0 and a != b)
        s["fala"] = (_media([boca[k] for k in com_rosto]) / (globais.get("bocaMediana") or 1.0) if com_rosto else 0.0) + 0.2 * (trocas / dur * 60.0)
        s["movimento"] = _media(mov)
        s["cenas"] = sum(cortes) / dur * 60.0
        # Clutch Studio 3b: tela inteira (vídeo antigo sem esses arrays = ignora)
        if sv.get("movTela") is not None:
            mt = _fatia(sv.get("movTela") or [], hop, ini, fim)
            med_mt = globais.get("movTelaMediana") or 1e-6
            s["agito"] = _media(mt) / med_mt + 0.5 * (sum(1 for v in mt if v > 1.8 * med_mt) / max(1, len(mt)))
            cl = _fatia(sv.get("clarao") or [], hop, ini, fim)
            s["claroes"] = max(cl or [0.0]) * 0.5 + (sum(1 for v in cl if v >= 0.5) / dur * 60.0 / 10.0)
            # tela parada (menu, mapa, pausa, loading): amostras com quase nenhum movimento
            frac_parada = sum(1 for v in mt if v < 0.3 * med_mt) / max(1, len(mt))
            s["semParada"] = 1.0 - min(1.0, frac_parada / 0.4)
    return s


def gatilhos_do_canal(cfg):
    """Palavras-gatilho do perfil do JOGO atual do canal (Etapa 3c)."""
    try:
        return list(perfis.carregar(((cfg or {}).get("canal") or {}).get("jogo")).get("gatilhos") or [])
    except Exception:
        return []


def _globais(sa, sv, cfg=None):
    g = {"gatilhos": gatilhos_do_canal(cfg) if cfg is not None else []}
    if sa:
        rms = [r for r in (sa.get("rms") or []) if r > 0]
        g["rmsMediana"] = statistics.median(rms) if rms else 1e-6
        g["rmsP85"] = _percentil(rms, 0.85) if rms else 1e-6
        pitch = [p for p in (sa.get("pitch") or []) if p]
        g["pitchMediana"] = statistics.median(pitch) if pitch else 1.0
        jogo = [r for r in (sa.get("jogo") or []) if r > 0]
        g["jogoMediana"] = statistics.median(jogo) if jogo else 1e-6
    if sv:
        sorr = [x for x, r in zip(sv.get("sorriso") or [], sv.get("rostos") or []) if r > 0 and x > 0]
        g["sorrisoMediana"] = statistics.median(sorr) if sorr else 1.0
        boca = [x for x, r in zip(sv.get("boca") or [], sv.get("rostos") or []) if r > 0]
        g["bocaMediana"] = (statistics.median(boca) or 1.0) if boca else 1.0
        mt = [v for v in (sv.get("movTela") or []) if v > 0]
        g["movTelaMediana"] = statistics.median(mt) if mt else 1e-6
    return g


def _normalizar(cands):
    """Sinais relativos viram percentil dentro do vídeo (0–1); absolutos ficam."""
    for nome in RELATIVOS:
        vals = [c["_bruto"].get(nome) for c in cands if nome in c["_bruto"]]
        if not vals:
            continue
        ordenado = sorted(vals)
        n = len(ordenado)
        for c in cands:
            if nome not in c["_bruto"]:
                continue
            v = c["_bruto"][nome]
            # rank médio (empates) → 0..1
            lo = _bisect_left(ordenado, v)
            hi = _bisect_right(ordenado, v)
            c["sinais"][nome] = round(((lo + hi - 1) / 2.0) / max(1, n - 1), 3) if n > 1 else 0.5
    for c in cands:
        for nome in ("pausas", "gancho", "completude", "posicao", "semParada"):
            if nome in c["_bruto"]:
                c["sinais"][nome] = round(max(0.0, min(1.0, float(c["_bruto"][nome]))), 3)


def _bisect_left(a, x):
    lo, hi = 0, len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if a[mid] < x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _bisect_right(a, x):
    lo, hi = 0, len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if x < a[mid]:
            hi = mid
        else:
            lo = mid + 1
    return lo


def pontuar(cand, pesos_grupo):
    """scoreLocal 0–100 + motivos (3 maiores contribuições com sinal ≥ 0,6)."""
    soma = peso_total = 0.0
    contrib = []
    for nome, (grupo, w) in PESOS.items():
        if nome not in cand["sinais"]:
            continue
        peso = w * float(pesos_grupo.get(grupo, 1.0))
        val = cand["sinais"][nome]
        soma += peso * val
        peso_total += peso
        contrib.append((peso * val, val, nome))
    score = round(100.0 * soma / peso_total) if peso_total else 0
    contrib.sort(reverse=True)
    achados = (cand.get("_bruto") or {}).get("gatilhosAchados") or []
    gat_txt = "gatilho: " + ", ".join(f"“{a}”" for a in achados[:3])
    motivos = [(gat_txt if n == "gatilhos" and achados else ROTULOS[n])
               for _, v, n in contrib if v >= 0.6 and n not in SEM_MOTIVO][:3]
    return int(max(0, min(100, score))), motivos


# ------------------------------------------------------------------ Etapa 4: foco na ação
ACAO_HOP = 0.5
CONTEXTO_PADRAO = 2.5        # segundos ANTES do pico (regra do usuário: no máximo 2–3 s de contexto)
PICO_ACAO = 0.45             # força mínima para contar como pico de ação


def curva_acao(sa, sv, dur_total):
    """Força da ação a cada 0,5 s (0–1): o maior entre impacto do jogo, clarão, grito e risada."""
    n = int(max(1.0, float(dur_total or 0)) / ACAO_HOP) + 1
    a = [0.0] * n
    fontes = []
    if sa:
        h = float(sa.get("hop") or 0.5)
        fontes += [(sa.get("impacto"), h, 1.0), (sa.get("grito"), h, 0.9), (sa.get("riso"), h, 0.9)]
    if sv:
        fontes.append((sv.get("clarao"), 1.0 / float(sv.get("fps") or 2.0), 0.8))
    for arr, h, peso in fontes:
        for k, v in enumerate(arr or []):
            idx = int(k * h / ACAO_HOP)
            if idx < n and v:
                a[idx] = max(a[idx], float(v) * peso)
    return a


def _parado(sv, globais, ini, fim):
    """Fração do trecho com a TELA PARADA (mapa, menu, pausa, parado na rua): movimento quase nenhum."""
    if not sv or sv.get("movTela") is None or fim <= ini:
        return 0.0
    h = 1.0 / float(sv.get("fps") or 2.0)
    mt = _fatia(sv.get("movTela") or [], h, ini, fim)
    med = globais.get("movTelaMediana") or 1e-6
    return sum(1 for v in mt if v < 0.3 * med) / max(1, len(mt))


def _fala_por_s(palavras, ini, fim):
    if fim <= ini:
        return 0.0
    return sum(1 for w in palavras if ini <= w["start"] < fim) / (fim - ini)


def focar_na_acao(ini, fim, acao, frases, palavras, sv, globais, dmin, dur_total, contexto=CONTEXTO_PADRAO):
    """Regra do usuário: se o trecho tem ação, foca NELA — corta a parte parada (mapa, menu, parado na rua,
    silêncio) do começo, deixando só `contexto` s antes do 1º pico, e a cauda parada do fim.
    Fala no começo é contexto (não corta). Nunca deixa o corte abaixo de `dmin`. Devolve (ini, fim, foco|None)."""
    ks = list(range(max(0, int(ini / ACAO_HOP)), min(len(acao), int(fim / ACAO_HOP) + 1)))
    if not ks:
        return ini, fim, None
    forte = max(acao[k] for k in ks)
    if forte < PICO_ACAO:
        return ini, fim, None                     # sem ação clara: é um momento de conversa, fica como está
    limiar = max(PICO_ACAO, 0.6 * forte)
    p1 = next(k for k in ks if acao[k] >= limiar) * ACAO_HOP
    pu = max(k for k in ks if acao[k] >= limiar) * ACAO_HOP
    novo_ini, novo_fim, cortes = ini, fim, []
    # começo: corta se antes da ação está parado OU quase sem fala
    if p1 - contexto - ini >= 2.0:
        alvo = p1 - contexto
        if _parado(sv, globais, ini, alvo) >= 0.4 or _fala_por_s(palavras, ini, alvo) < 1.0:
            f = next((f for f in frases if f["start"] < alvo < f["end"]), None)
            if f and alvo - f["start"] <= 1.5:     # não começa no meio de uma frase curta
                alvo = f["start"]
            cortes.append(f"{alvo - ini:.0f} s de {'tela parada' if _parado(sv, globais, ini, alvo) >= 0.4 else 'enrolação'} no começo")
            novo_ini = alvo
    # fim: corta a cauda PARADA depois da última ação (deixa 5 s de reação)
    alvo_fim = pu + 5.0
    if fim - alvo_fim >= 3.0 and _parado(sv, globais, alvo_fim, fim) >= 0.5:
        f = next((f for f in frases if f["start"] < alvo_fim < f["end"]), None)
        if f:
            alvo_fim = min(fim, f["end"])           # termina a frase
        if fim - alvo_fim >= 2.0:
            cortes.append(f"{fim - alvo_fim:.0f} s de tela parada no fim")
            novo_fim = alvo_fim
    if novo_fim - novo_ini < dmin:                 # ficou curto: completa com o que vem DEPOIS (a reação)
        novo_fim = min(float(dur_total or novo_fim), novo_ini + dmin)
        if novo_fim - novo_ini < dmin:
            novo_ini = max(0.0, novo_fim - dmin)
    if not cortes:
        return ini, fim, None
    return round(novo_ini, 2), round(novo_fim, 2), {
        "antes": [round(ini, 2), round(fim, 2)], "pico": round(p1, 2),
        "motivo": "✂️ focado na ação: cortei " + " e ".join(cortes)}


def terminar_frase(ini, fim, frases, dmin, dmax, dur_total):
    """Overhaul Etapa 6: o corte nunca termina no meio de uma frase. Se o fim cai dentro de uma frase, estica até
    o fim dela (+0,3 s de respiro) quando cabe em dmax+3 s; senão recua para o fim da frase anterior (se o corte
    continuar com pelo menos dmin). Também não começa no meio de uma frase (volta até 1,5 s). Devolve (ini, fim, mudou)."""
    novo_ini, novo_fim = ini, fim
    f0 = next((f for f in frases if f["start"] < ini - 0.1 < f["end"]), None)
    if f0 and ini - f0["start"] <= 1.5:
        novo_ini = max(0.0, f0["start"] - 0.1)
    f = next((f for f in frases if f["start"] < fim - 0.15 and f["end"] > fim + 0.15), None)
    if f:
        if f["end"] - novo_ini <= dmax + 3.0:
            novo_fim = min(float(dur_total or f["end"] + 0.3), f["end"] + 0.3)
        else:
            antes = [x for x in frases if x["end"] <= f["start"] + 0.05 and x["end"] - novo_ini >= dmin]
            if antes:
                novo_fim = antes[-1]["end"] + 0.3
    mudou = abs(novo_ini - ini) > 0.05 or abs(novo_fim - fim) > 0.05
    return round(novo_ini, 2), round(novo_fim, 2), mudou


def gerar_clipe(cfg, trans, sa, sv, duracao_total):
    """Overhaul Etapa 6 — modo "clipes já editados · tirar o que sobra": o vídeo inteiro vira UM candidato,
    sem a parte morta do começo e do fim (antes da 1ª fala/ação e depois da última, com 0,4 s de respiro)."""
    frases = frases_de(trans) if trans else []
    palavras = palavras_de(trans) if trans else []
    dur = float(duracao_total or (frases[-1]["end"] if frases else 0) or 0)
    acao = curva_acao(sa, sv, dur) if dur else []
    marcos = [f["start"] for f in frases] + [k * ACAO_HOP for k, v in enumerate(acao) if v >= PICO_ACAO]
    fins = [f["end"] for f in frases] + [k * ACAO_HOP + ACAO_HOP for k, v in enumerate(acao) if v >= PICO_ACAO]
    ini = max(0.0, min(marcos) - 0.4) if marcos else 0.0
    fim = min(dur, max(fins) + 0.4) if fins else dur
    if fim - ini < 3.0:
        ini, fim = 0.0, dur
    cortado = round(ini + (dur - fim), 1)
    texto = " ".join(f["texto"] for f in frases)
    primeira = frases[0]["texto"] if frases else ""
    globais = _globais(sa, sv, cfg)
    bruto = sinais_brutos(ini, fim, frases, palavras, sa, sv, globais, dur) if frases else {}
    c = {"start": round(ini, 2), "end": round(fim, 2), "_bruto": bruto, "sinais": {}}
    _normalizar([c])
    c["scoreLocal"], c["motivos"] = pontuar(c, (cfg.get("selecao") or {}).get("pesos") or {})
    motivo = f"✂️ clipe editado: tirei {cortado:.1f} s de sobra no começo/fim" if cortado >= 0.3 else "clipe editado (já estava limpo)"
    return {
        "versao": VERSAO_CANDIDATOS, "geradoEm": dt.datetime.now().isoformat(timespec="seconds"),
        "alvo": 1, "janela": {"min": 3, "max": 180}, "pesos": (cfg.get("selecao") or {}).get("pesos") or {},
        "duracao": dur, "temAudio": bool(sa), "temVideo": bool(sv), "ranqueado": False, "promptVersao": None,
        "frases": [[round(f["start"], 2), round(f["end"], 2)] for f in frases], "modo": "clipe",
        "candidatos": [{
            "id": "c01", "start": c["start"], "end": c["end"], "startOriginal": c["start"], "endOriginal": c["end"],
            "texto": texto[:1200], "origem": "clipe", "foco": {"antes": [0.0, round(dur, 2)], "pico": c["start"], "motivo": motivo},
            "scoreLocal": c["scoreLocal"], "scoreIa": None, "score": c["scoreLocal"], "sinais": c["sinais"],
            "motivos": [motivo] + list(c["motivos"] or []), "motivoIa": "",
            "title": primeira[:60].strip(), "hook": primeira[:120].strip(), "description": "",
            "status": "sugerido", "index": None, "ajustado": False, "decididoEm": None,
            "serie": _serie_energia(sa, c["start"], c["end"]), "serieJogo": _serie_energia(sa, c["start"], c["end"], chave="jogo"),
            "marcas": _marcas(sa, sv, c["start"], c["end"]), **_campos_layout(sv, c["start"], c["end"]),
        }],
    }


def janelas_de_acao(acao, frases, dmin, dmax, dur_total, contexto=CONTEXTO_PADRAO):
    """Etapa 4: picos de ação viram janelas MESMO SEM FALA: começa `contexto` s antes do pico e vai enquanto
    a ação continua (mín. dmin, máx. dmax), terminando a frase se alguém estiver falando."""
    picos = []
    for k in range(1, len(acao) - 1):
        if acao[k] >= PICO_ACAO and acao[k] >= acao[k - 1] and acao[k] >= acao[k + 1]:
            picos.append((acao[k], k * ACAO_HOP))
    picos.sort(reverse=True)
    escolhidos = []
    for v, t in picos:
        if all(abs(t - e) >= dmin * 0.75 for e in escolhidos):
            escolhidos.append(t)
    saida = []
    for t in sorted(escolhidos):
        ini = max(0.0, t - contexto)
        fim = ini + dmin
        while fim + 1.0 <= ini + dmax:              # estica enquanto a ação continua nos próximos 4 s
            prox = acao[int(fim / ACAO_HOP):int((fim + 4.0) / ACAO_HOP) + 1]
            if max(prox or [0.0]) < PICO_ACAO:
                break
            fim += 1.0
        f = next((f for f in frases if f["start"] < fim < f["end"]), None)
        if f and f["end"] - ini <= dmax:
            fim = f["end"]
        fim = min(float(dur_total or fim), fim)
        if fim - ini >= min(dmin, 8.0):
            saida.append((round(ini, 2), round(fim, 2)))
    return saida


def _sobreposicao(a, b):
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    return inter / max(1.0, min(a["end"] - a["start"], b["end"] - b["start"]))


def gerar(cfg, trans, sa, sv, duracao_total):
    """Candidatos pontuados, sem sobreposição (> 40 %), distribuídos pelo vídeo."""
    sel = cfg.get("selecao") or {}
    ed = cfg.get("edicao") or {}
    if ed.get("tipo") == "clipes" and ed.get("clipes") == "limpar":     # Overhaul 6: clipe já editado
        return gerar_clipe(cfg, trans, sa, sv, duracao_total)
    # Clutch Studio: a duração vem do PERFIL DO JOGO (Configurações → Perfil do canal → Jogo atual);
    # os campos antigos selecao.duracaoMin/Max (45–75 s, de podcast) não são mais usados
    dmin, dmax = perfis.duracao_do_canal(cfg)
    por_hora = float(sel.get("candidatosPorHora") or 22)
    pesos_grupo = sel.get("pesos") or {}
    frases = frases_de(trans)
    palavras = palavras_de(trans)
    if not frases:
        raise RuntimeError("transcrição sem frases — nada para analisar")
    dur_total = float(duracao_total or frases[-1]["end"])
    globais = _globais(sa, sv, cfg)
    # cortes curtos (10–20 s) precisam de inícios mais próximos que os 15 s do podcast
    janelas = gerar_janelas(frases, dmin, dmax, passo_min=max(4.0, min(15.0, dmin * 0.5)))
    if not janelas:   # vídeo muito curto: uma janela com tudo
        janelas = [(0, len(frases) - 1)]
    # Etapa 4: curva de ação (impacto, clarão, grito, risada) — base do foco e das janelas sem fala
    acao = curva_acao(sa, sv, dur_total)
    globais["acao"], globais["acaoHop"] = acao, ACAO_HOP
    focar = bool(sel.get("focarAcao", True))
    contexto = max(1.0, min(5.0, float(sel.get("contextoAcao") or CONTEXTO_PADRAO)))
    intervalos = [(frases[i]["start"], frases[j]["end"], None) for i, j in janelas]
    intervalos += [(a, b, "acao") for a, b in janelas_de_acao(acao, frases, dmin, dmax, dur_total, contexto)]
    cands = []
    vistos = set()
    for ini0, fim0, origem in intervalos:
        ini, fim, foco = (focar_na_acao(ini0, fim0, acao, frases, palavras, sv, globais, dmin, dur_total, contexto)
                          if focar else (ini0, fim0, None))
        if sel.get("fraseCompleta", True):        # Overhaul 6: termina (e começa) na frase inteira
            ini, fim, mudou = terminar_frase(ini, fim, frases, dmin, dmax, dur_total)
            if mudou:
                foco = dict(foco or {"antes": [round(ini0, 2), round(fim0, 2)], "pico": round(ini, 2)})
                foco["motivo"] = ((foco.get("motivo") or "").rstrip(".") + (" · " if foco.get("motivo") else "")
                                  + "💬 termina com a frase completa")
        chave = (round(ini, 1), round(fim, 1))
        if chave in vistos:
            continue
        vistos.add(chave)
        dentro = [k for k, f in enumerate(frases) if f["end"] > ini and f["start"] < fim]
        fi, fj = (dentro[0], dentro[-1]) if dentro else (None, None)
        fr = frases[fi:fj + 1] if dentro else []
        bruto = sinais_brutos(ini, fim, fr, palavras, sa, sv, globais, dur_total)
        cands.append({"start": round(ini, 2), "end": round(fim, 2), "fi": fi, "fj": fj, "origem": origem,
                      "foco": foco, "texto": " ".join(f["texto"] for f in fr), "_bruto": bruto, "sinais": {}})
    _normalizar(cands)
    for c in cands:
        c["scoreLocal"], c["motivos"] = pontuar(c, pesos_grupo)
        c["score"] = c["scoreLocal"]
        c["scoreIa"] = None
    cands.sort(key=lambda c: (-c["score"], c["start"]))
    # NMS + teto por bloco de 10 min + alvo
    horas = dur_total / 3600.0
    alvo = int(max(min(8, len(cands)), min(60, round(horas * por_hora))))
    blocos = max(1, int(math.ceil(dur_total / 600.0)))
    teto_bloco = alvo if blocos <= 1 else max(2, int(math.ceil(0.4 * alvo)))
    por_bloco = {}
    escolhidos = []
    for c in cands:
        if len(escolhidos) >= alvo:
            break
        if any(_sobreposicao(c, e) > 0.4 for e in escolhidos):
            continue
        b = int(c["start"] // 600)
        if por_bloco.get(b, 0) >= teto_bloco:
            continue
        por_bloco[b] = por_bloco.get(b, 0) + 1
        escolhidos.append(c)
    escolhidos.sort(key=lambda c: (-c["score"], c["start"]))
    saida = []
    for k, c in enumerate(escolhidos):
        primeira = frases[c["fi"]]["texto"] if c["fi"] is not None else ""
        saida.append({
            "id": f"c{k + 1:02d}", "start": c["start"], "end": c["end"],
            "startOriginal": c["start"], "endOriginal": c["end"],
            "texto": c["texto"][:1200], "origem": c.get("origem"), "foco": c.get("foco"),
            "scoreLocal": c["scoreLocal"], "scoreIa": None, "score": c["score"],
            "sinais": c["sinais"], "motivos": c["motivos"], "motivoIa": "",
            "title": primeira[:60].strip(), "hook": primeira[:120].strip(), "description": "",
            "status": "sugerido", "index": None, "ajustado": False, "decididoEm": None,
            "serie": _serie_energia(sa, c["start"], c["end"]),
            "serieJogo": _serie_energia(sa, c["start"], c["end"], chave="jogo"),
            "marcas": _marcas(sa, sv, c["start"], c["end"]),
            **_campos_layout(sv, c["start"], c["end"]),
        })
    return {
        "versao": VERSAO_CANDIDATOS, "geradoEm": dt.datetime.now().isoformat(timespec="seconds"),
        "alvo": alvo, "janela": {"min": dmin, "max": dmax}, "pesos": pesos_grupo, "duracao": dur_total,
        "temAudio": bool(sa), "temVideo": bool(sv), "ranqueado": False, "promptVersao": None,
        "frases": [[round(f["start"], 2), round(f["end"], 2)] for f in frases],
        "candidatos": saida,
    }


def _campos_layout(sv, ini, fim):
    """Sugestão de layout "Prisma" (fase E) para a janela — tolerante (sem sinais = foco)."""
    try:
        s = layouts.sugerir(sv, ini, fim)
    except Exception:
        s = None
    if not s:
        return {"layout": "auto", "formato": None, "layoutSugerido": "foco", "layoutConfianca": 0.0, "layoutMotivo": ""}
    return {"layout": "auto", "formato": None, "layoutSugerido": s["layout"], "layoutConfianca": s["confianca"],
            "layoutMotivo": s.get("motivo") or "", "camSugerida": s.get("camJogo")}


def _serie_energia(sa, ini, fim, n=40, chave="rms"):
    """40 pontos 0–1 da energia dentro da janela (sparkline da UI). chave="jogo" = som do jogo (3d)."""
    if not sa:
        return []
    hop = float(sa.get("hop") or 0.5)
    rms = _fatia(sa.get(chave) or [], hop, ini, fim)
    if not rms:
        return []
    topo = max(rms) or 1e-6
    saida = []
    for k in range(n):
        a = int(k * len(rms) / n)
        b = max(a + 1, int((k + 1) * len(rms) / n))
        saida.append(round(_media(rms[a:b]) / topo, 2))
    return saida


def _marcas(sa, sv, ini, fim):
    """Posições (0–1) de risadas, gritos, impactos do jogo e cortes de cena dentro da janela."""
    dur = max(1.0, fim - ini)
    m = {"riso": [], "corte": [], "grito": [], "impacto": []}
    if sa:
        hop = float(sa.get("hop") or 0.5)
        i0 = int(ini / hop)
        for chave in ("riso", "grito", "impacto"):
            for k, v in enumerate(_fatia(sa.get(chave) or [], hop, ini, fim)):
                if v >= 0.5:
                    m[chave].append(round(((i0 + k) * hop - ini) / dur, 2))
    if sv:
        hop = 1.0 / float(sv.get("fps") or 2.0)
        cortes = sv.get("corte") or []
        i0 = int(ini / hop)
        for k, v in enumerate(_fatia(cortes, hop, ini, fim)):
            if v:
                m["corte"].append(round(((i0 + k) * hop - ini) / dur, 2))
    m["riso"] = sorted(set(m["riso"]))[:12]
    m["grito"] = sorted(set(m["grito"]))[:12]
    m["impacto"] = sorted(set(m["impacto"]))[:12]
    m["corte"] = sorted(set(m["corte"]))[:20]
    return m


# ------------------------------------------------------------------ decisões
def _achar(dados, cid):
    for c in dados.get("candidatos") or []:
        if c.get("id") == cid:
            return c
    return None


def decidir(pasta, vid, ids, status, lote=False):
    """`lote` = decisão em massa/automática: fica no histórico mas não ensina o app (Etapa 10)."""
    from . import aprendizado
    if status not in ("sugerido", "aprovado", "rejeitado"):
        raise RuntimeError("status inválido")
    with _lock:
        dados = carregar(pasta, vid)
        n = 0
        mudou = []
        for cid in ids or []:
            c = _achar(dados, cid)
            if not c or c.get("status") in ("renderizando", "pronto"):
                continue
            if c.get("status") != status:
                mudou.append(c)
            c["status"] = status
            c["decididoEm"] = dt.datetime.now().isoformat(timespec="seconds")
            n += 1
        salvar(pasta, vid, dados)
    for c in mudou:
        aprendizado.registrar(pasta, c, status, lote=lote)
    return n


def aprovar_top(pasta, vid, n):
    """Aprova os N melhores por score (os já aprovados/renderizados contam no N)."""
    with _lock:
        dados = carregar(pasta, vid)
        cands = sorted([c for c in dados.get("candidatos") or [] if c.get("status") != "rejeitado"],
                       key=lambda c: (-int(c.get("score") or 0), c["start"]))
        ids = [c["id"] for c in cands[:max(0, int(n))] if c.get("status") == "sugerido"]
    return decidir(pasta, vid, ids, "aprovado", lote=True)


def rejeitar_abaixo(pasta, vid, minimo):
    with _lock:
        dados = carregar(pasta, vid)
        ids = [c["id"] for c in dados.get("candidatos") or []
               if c.get("status") == "sugerido" and int(c.get("score") or 0) < int(minimo)]
    return decidir(pasta, vid, ids, "rejeitado", lote=True)


def _validar_caixa(caixa):
    """[x, y, w, h] normalizados, com tamanho mínimo. None = limpar/sem caixa."""
    if caixa in (None, "", [], {}):
        return None
    try:
        v = [float(x) for x in caixa]
    except (TypeError, ValueError):
        raise RuntimeError("caixa inválida")
    if len(v) != 4:
        raise RuntimeError("a caixa precisa de 4 números (x, y, largura, altura)")
    x, y = max(0.0, min(0.98, v[0])), max(0.0, min(0.98, v[1]))
    w, h = max(0.02, min(1.0 - x, v[2])), max(0.02, min(1.0 - y, v[3]))
    if w < 0.08 or h < 0.08:
        raise RuntimeError("a janela marcada ficou pequena demais")
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


def _validar_cam(cam):
    """Quadro da câmera [x, y, w, h] (normalizado no vídeo original), marcado à mão no Ajustar.
    None = voltar ao automático (o app segue o rosto)."""
    if cam in (None, "", [], {}):
        return None
    try:
        v = [float(x) for x in cam]
    except (TypeError, ValueError):
        raise RuntimeError("quadro da câmera inválido")
    if len(v) != 4:
        raise RuntimeError("o quadro da câmera precisa de 4 números (x, y, largura, altura)")
    x, y = max(0.0, min(0.97, v[0])), max(0.0, min(0.97, v[1]))
    w, h = max(0.03, min(1.0 - x, v[2])), max(0.03, min(1.0 - y, v[3]))
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


def definir_layout_todos(pasta, vid, layout=None, formato=None, caixa=None, usar_caixa=False,
                         cam=None, usar_cam=False):
    """Aplica layout/formato (e opcionalmente a caixa) a todos os candidatos ainda
    não renderizados — a janela costuma estar no mesmo lugar no vídeo inteiro."""
    with _lock:
        dados = carregar(pasta, vid)
        cx = _validar_caixa(caixa) if usar_caixa else None
        qc = _validar_cam(cam) if usar_cam else None
        n = 0
        for c in dados.get("candidatos") or []:
            if c.get("status") in ("renderizando", "pronto"):
                continue
            if layout is not None:
                c["layout"] = layout if layout in layouts.LAYOUTS else "auto"
            if formato is not None:
                c["formato"] = formato if formato in layouts.FORMATOS else None
            if usar_caixa:
                c["caixaConteudo"] = cx
            if usar_cam:
                c["camManual"] = qc
                if qc and layout in (None, "auto"):
                    c["layout"] = "jogo"
            n += 1
        salvar(pasta, vid, dados)
        return n


def _repontuar(c, dados, ini, fim, trans, sa, sv, cfg):
    """Sinais, nota local, sparkline e layout de um trecho [ini, fim] (normalizado contra os outros candidatos)."""
    frases = frases_de(trans)
    dentro = [f for f in frases if f["end"] > ini and f["start"] < fim]
    pal = palavras_de(trans)
    bruto = sinais_brutos(ini, fim, dentro or frases[:1], pal, sa, sv, _globais(sa, sv, cfg), dados.get("duracao"))
    c["texto"] = " ".join(f["texto"] for f in dentro)[:1200]
    c["_bruto"] = bruto
    c.setdefault("sinais", {})
    # normaliza contra os demais (mantém os percentis deles)
    for nome in RELATIVOS:
        if nome in bruto:
            outros = [x["_bruto"][nome] for x in dados["candidatos"] if x.get("_bruto") and nome in x["_bruto"]]
            outros = outros or [bruto[nome]]
            s = sorted(outros)
            c["sinais"][nome] = round(_bisect_left(s, bruto[nome]) / max(1, len(s) - 1), 3) if len(s) > 1 else 0.5
    for nome in ("pausas", "gancho", "completude", "posicao", "semParada"):
        if nome in bruto:
            c["sinais"][nome] = round(max(0.0, min(1.0, float(bruto[nome]))), 3)
    c["scoreLocal"], c["motivos"] = pontuar(c, (cfg or {}).get("selecao", {}).get("pesos") or {})
    c["scoreIa"] = None
    c["scoreVisao"] = None   # 3d: o tipo do momento fica; a nota da visão era do trecho antigo
    c["score"] = c["scoreLocal"]
    c["serie"] = _serie_energia(sa, ini, fim)
    c["serieJogo"] = _serie_energia(sa, ini, fim, chave="jogo")
    c["marcas"] = _marcas(sa, sv, ini, fim)
    c.update({k: v for k, v in _campos_layout(sv, ini, fim).items() if k not in ("layout", "formato")})


# ------------------------------------------------------------------ corte por tempo digitado / linha do tempo
def _segundos(txt):
    """'1:35:00' | '95:00' | '1h35m' | '1h35m20s' | '35m' | '90s' | '5700' → segundos (ou None)."""
    t = str(txt or "").strip().lower().replace(",", ".").replace(" ", "")
    if not t:
        return None
    if ":" in t:
        partes = t.split(":")
        try:
            v = [float(p or 0) for p in partes]
        except ValueError:
            return None
        if len(v) > 3:
            return None
        seg = 0.0
        for p in v:
            seg = seg * 60 + p
        return seg
    import re as _re
    m = _re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?:in)?)?(?:(\d+(?:\.\d+)?)s?)?", t)
    if not m or not any(m.groups()):
        return None
    h, mi, s = (float(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def ler_trecho(texto, fim_txt=None):
    """'1h35m até 1h36m' (ou dois campos) → (ini, fim) em segundos. Erro em português simples."""
    import re as _re
    if fim_txt is None:
        pedacos = _re.split(r"\s*(?:até|ate|a|to|-|–|—)\s*", str(texto or "").strip(), maxsplit=1)
        if len(pedacos) != 2:
            raise RuntimeError("escreva o começo e o fim, por exemplo: 1:35:00 até 1:36:00 (ou 1h35m até 1h36m)")
        texto, fim_txt = pedacos
    ini, fim = _segundos(texto), _segundos(fim_txt)
    if ini is None or fim is None:
        raise RuntimeError("não entendi o tempo — use 1:35:00, 95:00, 1h35m ou 90s")
    return ini, fim


def adicionar_manual(pasta, vid, ini, fim, trans, sa, sv, cfg):
    """Corte escolhido por você (tempo digitado ou arrastado na linha do tempo): entra já APROVADO."""
    with _lock:
        dados = carregar(pasta, vid)
        if not dados:
            raise RuntimeError("esta execução ainda não tem candidatos")
        total = float(dados.get("duracao") or 0)
        ini, fim = max(0.0, float(ini)), float(fim)
        if total:
            fim = min(fim, total)
        if fim - ini < 5 or fim - ini > 180:
            raise RuntimeError(f"o corte precisa ter entre 5 s e 180 s (ficou com {max(0, int(fim - ini))} s)")
        n = 1 + max([int(c["id"][1:]) for c in dados["candidatos"] if str(c.get("id", "")).startswith("m")
                     and c["id"][1:].isdigit()] or [0])
        c = {"id": f"m{n:02d}", "start": round(ini, 2), "end": round(fim, 2),
             "startOriginal": round(ini, 2), "endOriginal": round(fim, 2), "origem": "manual", "foco": None,
             "texto": "", "sinais": {}, "motivos": [], "motivoIa": "✋ escolhido por você",
             "title": "", "hook": "", "description": "", "status": "aprovado", "index": None, "ajustado": True,
             "decididoEm": dt.datetime.now().isoformat(timespec="seconds"), "layout": "auto", "formato": None}
        if trans is not None:
            _repontuar(c, dados, ini, fim, trans, sa, sv, cfg)
        else:
            c.update({"score": 50, "scoreLocal": 50, "scoreIa": None, **_campos_layout(sv, ini, fim)})
        primeira = (c.get("texto") or "").split(".")[0].strip()
        c["title"], c["hook"] = primeira[:60], primeira[:120]
        dados["candidatos"].append(c)
        salvar(pasta, vid, dados)
    return c


def ajustar(pasta, vid, cid, start=None, end=None, title=None, hook=None, description=None,
            trans=None, sa=None, sv=None, cfg=None, layout=None, formato=None,
            caixa=None, usar_caixa=False, cam=None, usar_cam=False, texto_topo=None):
    """Ajuste manual: início/fim (5–180 s), metadados e layout/formato. Re-pontua localmente na hora."""
    with _lock:
        dados = carregar(pasta, vid)
        c = _achar(dados, cid)
        if not c:
            raise RuntimeError("candidato não encontrado")
        if c.get("status") in ("renderizando", "pronto"):
            raise RuntimeError("esse candidato já foi renderizado — edite no Histórico")
        if start is not None and end is not None:
            ini, fim = float(start), float(end)
            if fim - ini < 5 or fim - ini > 180:
                raise RuntimeError("a duração precisa ficar entre 5 s e 180 s")
            if ini < 0:
                ini = 0.0
            # trecho inalterado (salvou só textos/layout/janela): não re-pontua nem
            # descarta a nota da IA
            if abs(round(ini, 2) - float(c["start"])) < 0.01 and abs(round(fim, 2) - float(c["end"])) < 0.01:
                start = end = None
        trecho_antes = None
        if start is not None and end is not None:
            trecho_antes = (float(c["start"]), float(c["end"]))
            c["start"], c["end"], c["ajustado"] = round(ini, 2), round(fim, 2), True
            if trans is not None:
                _repontuar(c, dados, ini, fim, trans, sa, sv, cfg)
        if usar_caixa:
            c["caixaConteudo"] = _validar_caixa(caixa)
            # marcar a janela já significa "este corte é react" (a menos que o
            # usuário tenha escolhido outro layout na mesma ação)
            if c["caixaConteudo"] and layout in (None, "auto"):
                c["layout"] = "react"
            elif not c["caixaConteudo"] and (c.get("layout") in layouts.PRECISA_CAIXA) and layout is None:
                c["layout"] = "auto"
        if usar_cam:
            c["camManual"] = _validar_cam(cam)
            # câmera ajustada à mão = este corte é "gameplay + webcam"
            if c["camManual"] and layout in (None, "auto"):
                c["layout"] = "jogo"
        layout_antes = c.get("layout")
        if layout is not None:
            c["layout"] = layout if layout in layouts.LAYOUTS else "auto"
        if formato is not None:
            c["formato"] = formato if formato in layouts.FORMATOS else None
        for campo, val in (("title", title), ("hook", hook), ("description", description)):
            if val is not None:
                c[campo] = str(val).strip()[:500 if campo == "description" else 120]
        if texto_topo is not None:                 # Etapa 7: texto do topo escrito à mão (vazio = nenhum)
            c["textoTopo"] = str(texto_topo).strip()[:60]
            c["topoManual"] = True
        salvar(pasta, vid, dados)
    if layout not in (None, "auto") and layout != layout_antes:   # Overhaul 6: layout que você escolhe
        from . import aprendizado
        aprendizado.registrar(pasta, c, "layout", extra={"layout": layout})
    if trecho_antes:                               # Etapa 10: o que você costuma mudar no início/fim
        from . import aprendizado
        aprendizado.registrar(pasta, c, "ajuste", extra={
            "inicioDelta": round(float(c["start"]) - trecho_antes[0], 2),
            "fimDelta": round(float(c["end"]) - trecho_antes[1], 2)})
    return c


def marcar_render(pasta, vid, index, status):
    """Loop de render avisa o projeto: renderizando → pronto | erro (liga pelo `index`)."""
    with _lock:
        dados = carregar(pasta, vid)
        if not dados:
            return
        for c in dados.get("candidatos") or []:
            if c.get("index") == index:
                c["status"] = status
        salvar(pasta, vid, dados)


def montar_plano(cfg, cp, dados):
    """Aprovados ainda sem `index` entram no `plano` do checkpoint, por score
    decrescente, com índices contínuos após os existentes. Devolve quantos entraram."""
    plano = cp.setdefault("plano", [])
    existentes = [int(p.get("index") or 0) for p in plano]
    prox = (max(existentes) + 1) if existentes else 1
    novos = sorted([c for c in dados.get("candidatos") or [] if c.get("status") == "aprovado" and c.get("index") is None],
                   key=lambda c: (-int(c.get("score") or 0), c["start"]))
    if not novos:
        return 0
    horarios = mod_cortes.horarios_publicacao(cfg, len(novos))
    for k, c in enumerate(novos):
        idx = prox + k
        c["index"] = idx
        c["status"] = "renderizando"
        plano.append({"index": idx, "start_seconds": float(c["start"]), "end_seconds": float(c["end"]),
                      "title": c.get("title") or f"Corte {idx}", "description": c.get("description") or "",
                      "hook": c.get("hook") or "", "publishAt": horarios[k],
                      "candidatoId": c["id"], "score": int(c.get("score") or 0),
                      "layout": c.get("layout") or "auto", "formato": c.get("formato") or None,
                      "caixaConteudo": c.get("caixaConteudo") or None,
                      "layoutSugerido": c.get("layoutSugerido") or "foco",
                      "layoutConfianca": c.get("layoutConfianca") or 0.0,
                      # câmera ajustada à mão no Ajustar (faltava aqui: o render nunca a recebia)
                      "camManual": c.get("camManual") or None,
                      # Etapa 7: texto do topo (manual, da IA ou automático pelo gancho)
                      "textoTopo": c.get("textoTopo") if c.get("topoManual") or c.get("textoTopo")
                      else legenda.texto_topo_auto(c),
                      "tipo": c.get("visaoTipo") or c.get("tipo")})
    cp.setdefault("cortes", {})
    return len(novos)


def top(dados, n):
    cands = sorted([c for c in dados.get("candidatos") or [] if c.get("status") != "rejeitado"],
                   key=lambda c: (-int(c.get("score") or 0), c["start"]))
    return cands[:max(0, int(n))]


def resumo(dados):
    cands = dados.get("candidatos") or []
    conta = {s: 0 for s in STATUS}
    for c in cands:
        conta[c.get("status") or "sugerido"] = conta.get(c.get("status") or "sugerido", 0) + 1
    return {"total": len(cands), **conta, "ranqueado": bool(dados.get("ranqueado")),
            "melhor": max([int(c.get("score") or 0) for c in cands] or [0])}


def para_ui(dados):
    saida = json.loads(json.dumps({k: v for k, v in dados.items() if k != "candidatos"}))
    saida["candidatos"] = [{k: v for k, v in c.items() if not k.startswith("_")} for c in dados.get("candidatos") or []]
    saida["resumo"] = resumo(dados)
    return saida
