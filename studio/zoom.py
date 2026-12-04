"""Zoom de ênfase: a imagem dá um "empurrão" curto (8–12 %) nas palavras fortes e nos picos de ação.

Técnica adaptada de ClipForge — backend/app/pipeline/reframe/layouts.py (ZOOM_EXPR: punch-in avaliado quadro a
quadro com clip() para subir/descer suave) — https://github.com/Lunar0769/ClipForge — MIT License,
Copyright (c) 2026 Lunar0769 (aviso completo em studio/jumpcut.py).

O que mudou: o ClipForge dá o zoom num ritmo fixo (a cada 12 s, com zoompan a 30 fps). Aqui o zoom cai nos
momentos que importam (palavra-gatilho do jogo, palavra com emoji, risada, pico de ação) e usa scale com
eval=frame + crop, que mantém os 60 fps da gameplay. Entra ANTES da legenda no mesmo render: a imagem aproxima,
a legenda fica parada e nítida.
"""
import re

SUBIDA, SEGURA, DESCIDA = 0.12, 0.5, 0.3     # segundos de cada fase do "empurrão"
INTERVALO_MIN = 4.0                          # entre um zoom e outro (no teste, 2,5 s ficou agitado)
POR_SEGUNDOS = 6.0                           # no máximo 1 zoom a cada ~6 s de corte
PICO_FORTE = 0.6                             # força de ação que merece zoom (o pico do app é 0,45)


def momentos(words, dur, gatilhos=None, acao=None, hop=0.5, ini_abs=0.0):
    """Instantes (s, relativos ao corte) que ganham zoom, já espaçados. Prioridade: gatilho > emoji/risada > ação."""
    from . import lexico
    from .legenda import _emoji_de
    cand = []
    for w in words or []:
        txt = str(w.get("word") or "")
        try:
            t = float(w["start"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 0.3 <= t <= dur - 0.6:
            continue
        if gatilhos and lexico.achar_gatilhos(txt, gatilhos)[0]:
            cand.append((3, t))
        elif _emoji_de(txt, "poucos") or re.match(r"^(k{3,}|(ha){2,})", txt.lower()):
            cand.append((2, t))
    if acao:
        k0, k1 = int(ini_abs / hop), int((ini_abs + dur) / hop)
        for k in range(max(1, k0), min(len(acao) - 1, k1)):
            v = float(acao[k] or 0)
            if v >= PICO_FORTE and v >= float(acao[k - 1] or 0) and v >= float(acao[k + 1] or 0):
                t = k * hop - ini_abs
                if 0.3 <= t <= dur - 0.6:
                    cand.append((1, t))
    maximo = max(1, int(dur / POR_SEGUNDOS))
    escolhidos = []
    for prio, t in sorted(cand, key=lambda x: (-x[0], x[1])):
        if len(escolhidos) >= maximo:
            break
        if all(abs(t - e) >= INTERVALO_MIN for e in escolhidos):
            escolhidos.append(t)
    return sorted(round(t, 2) for t in escolhidos)


def expressao(instantes, forca=0.10):
    """Fator de zoom em função de t: 1 + força × (soma dos 'empurrões', que não se sobrepõem)."""
    if not instantes:
        return "1"
    partes = []
    for a in instantes:
        a0 = max(0.0, a - SUBIDA)              # começa a subir um pouquinho antes da palavra
        b = a + SEGURA + DESCIDA
        partes.append(f"clip((t-{a0:.3f})/{SUBIDA},0,1)*clip(({b:.3f}-t)/{DESCIDA},0,1)")
    return f"1+{forca:.3f}*(" + "+".join(partes) + ")"


def filtro(instantes, largura, altura, forca=0.10):
    """Filtro de vídeo (para o -vf do render, antes da legenda). Vazio = sem zoom."""
    if not instantes:
        return ""
    z = expressao(instantes, forca)
    return (f"scale=w='trunc(iw*({z})/2)*2':h='trunc(ih*({z})/2)*2':eval=frame,"
            f"crop={int(largura)}:{int(altura)}")
