"""Corte de silêncios (jump cut): tira as pausas longas da sua fala e os "hã/ahn/hum" de dentro do Short.

Adaptado de ClipForge — backend/app/pipeline/fillers.py (detect_silence_and_fillers + build_jumpcut_select_filter)
https://github.com/Lunar0769/ClipForge — MIT License, Copyright (c) 2026 Lunar0769:
  Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
  documentation files (the "Software"), to deal in the Software without restriction, including without limitation
  the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
  permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright
  notice and this permission notice shall be included in all copies or substantial portions of the Software.
  THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

O que mudou em relação ao original (gameplay):
- a pausa só é cortada se o JOGO também estiver parado nela (sem impacto, clarão, grito ou risada) — calado no meio
  de uma perseguição continua no Short;
- vícios em português ("hã", "ahn", "hum", "éé") além dos do inglês;
- tempos relativos ao início do corte; corte final aplicado no Short já legendado (legenda queimada vai junto,
  então continua sincronizada sem realinhar palavras) e a música é mixada depois, sem picotar.
"""
import json
import os
import re

from . import encoder, proc

FILLERS_EN = {"um", "uh", "erm", "er", "ah", "hmm", "uhm", "umm"}
PAUSA_MAX = 0.75        # pausa maior que isso é candidata a corte (ClipForge: 0,75 s)
PAUSA_ALVO = 0.15       # o que sobra da pausa (ClipForge: 0,15 s)
ACAO_PARADA = 0.35      # ação do jogo abaixo disso = "parado" (pico de ação do app é 0,45)
MINIMO_ECONOMIA = 0.6   # cortar menos que isso não vale um render a mais


def _limpo(t):
    return re.sub(r"[^\wáéíóúâêôãõç]", "", str(t or "").strip().lower())


def _vicio(t):
    from .legenda import VICIOS
    p = _limpo(t)
    return bool(p) and (p in FILLERS_EN or bool(VICIOS.match(p)))


def palavras(pasta, vid, i, ini, fim):
    """Palavras do corte com tempo relativo ao início dele: as do Whisper do corte (mais precisas) ou, sem elas,
    as da transcrição do vídeo inteiro."""
    try:
        with open(os.path.join(pasta, f"words_{vid}_{i}.json"), encoding="utf-8") as f:
            ws = json.load(f).get("words") or []
        if ws:
            return [{"start": float(w["start"]), "end": float(w["end"]), "word": str(w.get("word") or "")} for w in ws]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        from .projeto import palavras_de
        with open(os.path.join(pasta, f"transcricao_{vid}.json"), encoding="utf-8") as f:
            ws = palavras_de(json.load(f))
    except (OSError, ValueError):
        return []
    return [{"start": w["start"] - ini, "end": w["end"] - ini, "word": w["word"]}
            for w in ws if w["start"] >= ini and w["end"] <= fim]


def _acao_no_trecho(acao, hop, ini_abs, a, b):
    """Maior força de ação entre a e b (segundos relativos ao corte)."""
    if not acao:
        return 0.0
    k0, k1 = int((ini_abs + a) / hop), int((ini_abs + b) / hop) + 1
    return max([float(x or 0) for x in acao[max(0, k0):max(0, k1)]] or [0.0])


def detectar(words, dur, acao=None, hop=0.5, ini_abs=0.0, pausa_max=PAUSA_MAX, alvo=PAUSA_ALVO):
    """Trechos para MANTER [(a, b)] em segundos relativos ao corte + segundos economizados.
    Lógica do ClipForge (pausa > pausa_max vira alvo; vício falado sempre sai), só que pausa com ação no jogo fica."""
    dentro = [w for w in words if w["start"] >= -0.05 and w["end"] <= dur + 0.05 and _limpo(w["word"])]
    if not dentro:
        return [(0.0, round(dur, 3))], 0.0
    falas, vicio_antes, pendente = [], [], False
    for w in dentro:
        if _vicio(w["word"]):
            pendente = True
            continue
        falas.append(w)
        vicio_antes.append(pendente)
        pendente = False
    if not falas:
        return [(0.0, round(dur, 3))], 0.0

    def parado(a, b):
        return _acao_no_trecho(acao, hop, ini_abs, a, b) < ACAO_PARADA

    # começo: antes da 1ª fala só sai se estiver parado (o app já escolheu onde começar — mexe pouco)
    pre = falas[0]["start"]
    seg_ini = 0.0 if pre <= alvo or not parado(0.0, pre) else falas[0]["start"] - alvo
    seg_fim = falas[0]["end"]
    manter = []
    for k in range(1, len(falas)):
        ant, atual = falas[k - 1], falas[k]
        pausa = atual["start"] - ant["end"]
        cortar = (pausa > pausa_max or (vicio_antes[k] and pausa > alvo)) and parado(ant["end"], atual["start"])
        if cortar:
            manter.append((round(max(0.0, seg_ini), 3), round(ant["end"] + alvo / 2, 3)))
            seg_ini = atual["start"] - alvo / 2
        seg_fim = atual["end"]
    pos = dur - seg_fim
    fim = dur if pos <= alvo or not parado(seg_fim, dur) else seg_fim + alvo
    manter.append((round(max(0.0, seg_ini), 3), round(min(dur, fim), 3)))
    manter = [(a, b) for a, b in manter if b - a > 0.05]
    economia = max(0.0, dur - sum(b - a for a, b in manter))
    return manter, round(economia, 2)


def expressao(manter):
    """between(t,a,b)+... para select/aselect (ClipForge: build_jumpcut_select_filter)."""
    return "+".join(f"between(t,{a:.3f},{max(a + 0.05, b):.3f})" for a, b in manter)


def filtro_audio(manter):
    """Pedaço de filtro de áudio que mantém só os trechos (vazio = nada a cortar)."""
    return f",aselect='{expressao(manter)}',asetpts=N/SR/TB" if manter else ""


def duracao(manter, dur):
    return sum(b - a for a, b in manter) if manter else dur


def mapear(t, manter):
    """Um instante do corte original → o mesmo instante no corte sem as pausas."""
    if not manter:
        return t
    feito = 0.0
    for a, b in manter:
        if t < a:
            return feito
        if t <= b:
            return feito + (t - a)
        feito += b - a
    return feito


def aplicar(cfg, entrada, saida, manter, log_arquivo=None):
    """Grava `saida` só com os trechos mantidos (imagem e som juntos — a legenda queimada vai junto)."""
    exp = expressao(manter)
    total = duracao(manter, 0)
    encoder.rodar_ffmpeg(cfg, lambda va: [
        "ffmpeg", "-y", "-v", "error", "-i", entrada,
        "-vf", f"select='{exp}',setpts=N/FRAME_RATE/TB", "-af", f"aselect='{exp}',asetpts=N/SR/TB",
        *va, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}",
        "-movflags", "+faststart", saida], log_arquivo=log_arquivo, timeout=3600)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o corte sem silêncios")
