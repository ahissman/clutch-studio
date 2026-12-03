# -*- coding: utf-8 -*-
"""Legenda palavra por palavra (.ass) — porte do nó `monta-legenda` + `queimar-legenda`.

Timing (mesmo motor do DarkTube): 1 palavra por vez, sem sobreposição; cada palavra
fica na tela até a próxima começar; a última ganha +0,5 s. Estilo `Palavra` em Arial
Black, tamanho/cor/contorno/posição do PERSONALIZE AQUI, tela 1080×1920."""
import os
import re

from . import encoder, proc


def _cor_ass(hexa, padrao):
    """'#RRGGBB' -> '&H00BBGGRR' (o formato ASS usa BGR)."""
    m = re.match(r"^#?([0-9a-fA-F]{6})$", str(hexa or "").strip())
    rgb = m.group(1) if m else padrao
    return "&H00" + rgb[4:6].upper() + rgb[2:4].upper() + rgb[0:2].upper()


def _fmt(t):
    t = max(0.0, float(t or 0))
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = int(t % 60)
    cs = int((t - int(t)) * 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


# ── Clutch Studio Etapa 7: estilos de gameplay ──────────────────────────────────────────────────────────────
FONTES = ("Arial Black", "Impact", "Bahnschrift", "Segoe UI Black")
# presets prontos: escolher um preenche os campos (fonte, palavras por vez, destaque…); dá para salvar os seus
PRESETS = {
    "classico": {"rotulo": "Clássico (1 palavra, branca)", "fonte": "Arial Black", "palavrasPorVez": 1,
                 "maiusculas": False, "corDestaque": "", "tamanho": 96, "cor": "#FFFFFF",
                 "corContorno": "#000000", "contorno": 8, "emojis": False},
    "gameplay": {"rotulo": "Gameplay (3 palavras, a falada em amarelo)", "fonte": "Arial Black", "palavrasPorVez": 3,
                 "maiusculas": True, "corDestaque": "#FFE600", "tamanho": 86, "cor": "#FFFFFF",
                 "corContorno": "#000000", "contorno": 9, "emojis": True},
    "impacto": {"rotulo": "Impacto (2 palavras, Impact, destaque verde)", "fonte": "Impact", "palavrasPorVez": 2,
                "maiusculas": True, "corDestaque": "#39FF14", "tamanho": 104, "cor": "#FFFFFF",
                "corContorno": "#000000", "contorno": 10, "emojis": True},
    "minimo": {"rotulo": "Mínimo (frase curta, discreta)", "fonte": "Bahnschrift", "palavrasPorVez": 4,
               "maiusculas": False, "corDestaque": "", "tamanho": 70, "cor": "#FFFFFF",
               "corContorno": "#000000", "contorno": 5, "emojis": False},
}
CAMPOS_ESTILO = ("fonte", "palavrasPorVez", "maiusculas", "corDestaque", "tamanho", "cor", "corContorno",
                 "contorno", "emojis")
# emoji depois de palavras-chave (fala do jogador). Desenhado com a fonte Segoe UI Emoji do Windows.
EMOJIS = [
    (r"^(k{3,}|(ha){2,}h?|(rs){2,}|kkk\w*)$", "😂"), (r"^(caramba|caraca|nossa|socorro)$", "😱"),
    (r"^(morri|morreu|morto|mataram|matou)$", "💀"), (r"^(tiro|tiros|atira|atirando|bala)$", "🔫"),
    (r"^(pol[ií]cia|viatura|pol[ií]cial|policiais)$", "🚓"), (r"^explod\w*$", "💥"),
    (r"^(carro|carr[aã]o|moto)$", "🚗"), (r"^(dinheiro|grana|milh[aã]o)$", "💰"),
    (r"^(fogo|pegando)$", "🔥"), (r"^(bugou|bug|bugado)$", "🤖"), (r"^(corre|correndo|foge)$", "🏃"),
]
EMOJI_TIPO = {"engracado": "😂", "fail": "💀", "bug": "🤖", "acao": "💥", "clutch": "🔥", "susto": "😱"}
FONTE_EMOJI = "Segoe UI Emoji"


def estilo(cfg):
    """Campos de estilo efetivos da legenda (preset + o que o usuário mudou)."""
    lg = dict((cfg or {}).get("legenda") or {})
    base = dict(PRESETS["classico"])
    base.update({k: lg[k] for k in CAMPOS_ESTILO if k in lg and lg[k] not in (None, "")})
    if lg.get("corDestaque") == "":
        base["corDestaque"] = ""
    base["fonte"] = base["fonte"] if base["fonte"] in FONTES else "Arial Black"
    base["palavrasPorVez"] = max(1, min(5, int(base.get("palavrasPorVez") or 1)))
    return base


def _emoji_de(palavra):
    p = re.sub(r"[^\wáéíóúâêôãõç]", "", palavra.lower())
    for padrao, em in EMOJIS:
        if re.match(padrao, p):
            return em
    return ""


def _limpo(t):
    return str(t or "").strip().replace("{", "").replace("}", "").replace("\\", "")


def _grupos(words, n):
    """Junta as palavras em grupos de até n — quebra antes em pausas (> 0,6 s) e fim de frase."""
    grupos, atual = [], []
    for k, w in enumerate(words):
        if atual:
            pausa = float(w.get("start") or 0) - float(atual[-1].get("end") or 0)
            fim_frase = re.search(r"[.!?…]$", str(atual[-1].get("word") or "").strip())
            if len(atual) >= n or pausa > 0.6 or fim_frase:
                grupos.append(atual)
                atual = []
        atual.append(w)
    if atual:
        grupos.append(atual)
    return grupos


def texto_topo_auto(c):
    """Texto curto do topo quando ninguém escreveu: 1ª frase do gancho, até 5 palavras, + emoji do tipo."""
    base = re.split(r"(?<=[.!?…])\s+", str(c.get("hook") or c.get("title") or "").strip())[0]
    palavras = base.replace("…", "").split()
    if not palavras:
        return ""
    txt = " ".join(palavras[:5]).rstrip(",;:")
    if len(palavras) > 5:
        txt = txt.rstrip(".!?") + "…"
    em = EMOJI_TIPO.get(str(c.get("tipo") or c.get("visaoTipo") or "").lower(), "")
    return (txt.upper() + (" " + em if em else "")).strip()


def montar_ass(cfg, words, largura=1080, altura=1920, topo=None):
    """Tela 1080×1920 por padrão; noutros formatos o tamanho e as margens escalam pela altura.
    Etapa 7: grupos de palavras (karaokê: a palavra falada destacada e um pouco maior), maiúsculas,
    emojis depois de palavras-chave e o TEXTO DO TOPO nos primeiros segundos (`topo` = texto ou None)."""
    lg = cfg["legenda"]
    est = estilo(cfg)
    esc = float(altura) / 1920.0
    tam = int(round(int(est.get("tamanho") or 96) * esc))
    esp = int(round(int(est.get("contorno") or 8) * esc))
    cor = _cor_ass(est.get("cor"), "FFFFFF")
    cor_contorno = _cor_ass(est.get("corContorno"), "000000")
    destaque = _cor_ass(est.get("corDestaque"), "FFE600") if est.get("corDestaque") else ""
    fonte = est["fonte"]
    centro = str(lg.get("posicao") or "baixo").lower() == "centro"
    align = 5 if centro else 2        # 5 = bem no centro | 2 = embaixo, centralizado
    margem_v = 0 if centro else int(round(500 * esc))   # 'baixo': 500px da borda inferior (tela 1080x1920)
    n = est["palavrasPorVez"]

    def txt(w):
        t = _limpo(w.get("word"))
        t = t.upper() if est.get("maiusculas") else t
        em = _emoji_de(t) if est.get("emojis") else ""
        return t, em

    eventos = []
    if lg.get("ativa", True) and words:
        cursor = 0.0
        grupos = _grupos(words, n)
        for gi, g in enumerate(grupos):
            prox_ini = float(grupos[gi + 1][0].get("start") or 0) if gi + 1 < len(grupos) else None
            for k, w in enumerate(g):
                ini = max(float(w.get("start") or 0), cursor)
                if k + 1 < len(g):
                    fim = max(float(g[k + 1].get("start") or ini), ini + 0.05)
                elif prox_ini is not None:
                    fim = max(prox_ini, ini + 0.05)
                else:
                    fim = float(w.get("end") or ini) + 0.5
                fim = max(fim, ini + 0.05)
                cursor = fim
                partes = []
                for j, w2 in enumerate(g):
                    t, em = txt(w2)
                    if not t:
                        continue
                    pedaco = t
                    if j == k and len(g) > 1 and destaque:
                        pedaco = f"{{\\c{destaque}&\\fscx112\\fscy112}}{t}{{\\r}}"
                    elif j == k and len(g) == 1 and destaque:
                        pedaco = f"{{\\c{destaque}&}}{t}{{\\r}}"
                    if em:
                        pedaco += f" {{\\fn{FONTE_EMOJI}}}{em}{{\\fn{fonte}}}"
                    partes.append(pedaco)
                if partes:
                    eventos.append(f"Dialogue: 0,{_fmt(ini)},{_fmt(fim)},Palavra,,0,0,0,,{' '.join(partes)}")
    # texto do gancho no topo (2 primeiros segundos, entra com um "pulo")
    tp = (cfg.get("textoTopo") or {})
    if topo and tp.get("ativo", True):
        seg = max(1.0, min(6.0, float(tp.get("segundos") or 2.0)))
        t = _limpo(topo).upper()
        t = re.sub(r"([\U0001F300-\U0001FAFF☀-➿]+)", lambda m: f"{{\\fn{FONTE_EMOJI}}}{m.group(1)}{{\\fn{fonte}}}", t)
        anim = "{\\fad(80,250)\\fscx70\\fscy70\\t(0,160,\\fscx112\\fscy112)\\t(160,300,\\fscx100\\fscy100)}"
        eventos.insert(0, f"Dialogue: 1,{_fmt(0)},{_fmt(seg)},Topo,,0,0,0,,{anim}{t}")
    cor_topo = _cor_ass(tp.get("cor"), "FFE600")
    return (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {int(largura)}\nPlayResY: {int(altura)}\n"
            "ScaledBorderAndShadow: yes\nWrapStyle: 0\n"
            "\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Palavra,{fonte},{tam},{cor},&H00FFFFFF,{cor_contorno},&H64000000,-1,0,0,0,100,100,0,0,1,"
            f"{esp},0,{align},{int(round(60 * esc))},{int(round(60 * esc))},{margem_v},1\n"
            f"Style: Topo,{fonte},{int(round(78 * esc))},{cor_topo},&H00FFFFFF,&H00000000,&H50000000,-1,0,0,0,"
            f"100,100,0,0,1,{int(round(8 * esc))},{int(round(3 * esc))},8,{int(round(70 * esc))},"
            f"{int(round(70 * esc))},{int(round(230 * esc))},1\n"
            "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + "\n".join(eventos) + ("\n" if eventos else ""))


def salvar_ass(pasta, video_id, indice, conteudo):
    caminho = os.path.join(pasta, f"clip_audio_{video_id}_{indice}.ass")
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(conteudo)
    return caminho


def _escapar_filtro(caminho):
    """Caminho dentro do filtro `ass=`: barras normais, ':' e '\\' escapados (Windows)."""
    c = caminho.replace("\\", "/")
    c = c.replace(":", "\\:").replace("'", "\\'")
    return c


def queimar(pasta, entrada, saida, ass=None, cfg=None):
    """`queimar-legenda`: com .ass -> reencoda o vídeo com a legenda (áudio copiado);
    sem legenda -> cópia direta dos streams."""
    log = os.path.join(pasta, "comandos.log")
    if ass:
        # Clutch Studio Etapa 6: antes este passo usava o padrão do ffmpeg (x264 CRF 23) e perdia nitidez
        encoder.rodar_ffmpeg(cfg, lambda va: ["ffmpeg", "-y", "-v", "error", "-i", entrada,
                                              "-vf", f"ass='{_escapar_filtro(ass)}'", *va, "-pix_fmt", "yuv420p",
                                              "-c:a", "copy", "-movflags", "+faststart", saida],
                             log_arquivo=log, timeout=3600)
    else:
        proc.rodar(["ffmpeg", "-y", "-v", "error", "-i", entrada, "-c", "copy", saida],
                   log_arquivo=log, timeout=600)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o Short final")
