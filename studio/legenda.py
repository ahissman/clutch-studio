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
    # Overhaul Etapa 4: estilos novos (fundo em caixa, karaokê, neon, sombra)
    "caixa": {"rotulo": "Caixa (fundo escuro semitransparente)", "fonte": "Arial Black", "palavrasPorVez": 3,
              "maiusculas": True, "corDestaque": "#FFE600", "tamanho": 80, "cor": "#FFFFFF",
              "corContorno": "#000000", "contorno": 0, "emojis": True, "fundo": True, "fundoOpacidade": 60},
    "karaoke": {"rotulo": "Karaokê (frase inteira, a falada pinta)", "fonte": "Arial Black", "palavrasPorVez": 5,
                "maiusculas": False, "corDestaque": "#C8F031", "tamanho": 74, "cor": "#FFFFFF",
                "corContorno": "#000000", "contorno": 7, "emojis": False},
    "neon": {"rotulo": "Neon (verde com brilho)", "fonte": "Impact", "palavrasPorVez": 2,
             "maiusculas": True, "corDestaque": "#FFFFFF", "tamanho": 100, "cor": "#39FF14",
             "corContorno": "#0B5D00", "contorno": 6, "emojis": True, "brilho": True},
    "sombra": {"rotulo": "Sombra (sem contorno, sombra forte)", "fonte": "Segoe UI Black", "palavrasPorVez": 3,
               "maiusculas": True, "corDestaque": "#FFE600", "tamanho": 88, "cor": "#FFFFFF",
               "corContorno": "#000000", "contorno": 0, "emojis": False, "sombra": 7},
}
for _p in PRESETS.values():   # campos novos com o valor neutro em todos os presets
    _p.setdefault("fundo", False); _p.setdefault("fundoOpacidade", 60); _p.setdefault("fundoCor", "#000000")
    _p.setdefault("sombra", 0); _p.setdefault("brilho", False)
    _p.setdefault("emojisNivel", "poucos" if _p.get("emojis") else "sem")
CAMPOS_ESTILO = ("fonte", "palavrasPorVez", "maiusculas", "corDestaque", "tamanho", "cor", "corContorno",
                 "contorno", "emojis", "fundo", "fundoOpacidade", "fundoCor", "sombra", "brilho", "emojisNivel")

# Overhaul Etapa 4: ZONAS SEGURAS (fração da tela 9:16) onde cada app põe botões/textos por cima do vídeo.
# t = topo, b = rodapé (nome, descrição, música), r = coluna de botões na direita. Valores aproximados.
ZONAS = {"shorts": {"t": .13, "b": .24, "r": .14}, "tiktok": {"t": .09, "b": .27, "r": .13},
         "reels": {"t": .11, "b": .22, "r": .12}}
PLATAFORMAS = tuple(ZONAS)


def zona(cfg):
    """Zona segura somando as plataformas escolhidas (o pior caso de cada lado)."""
    pl = [x for x in ((cfg or {}).get("cortes") or {}).get("plataformas") or PLATAFORMAS if x in ZONAS] or list(PLATAFORMAS)
    return {k: max(ZONAS[x][k] for x in pl) for k in ("t", "b", "r")}
# emoji depois de palavras-chave (fala do jogador). Desenhado com a fonte Segoe UI Emoji do Windows.
EMOJIS = [
    (r"^(k{3,}|(ha){2,}h?|(rs){2,}|kkk\w*)$", "😂"), (r"^(caramba|caraca|nossa|socorro)$", "😱"),
    (r"^(morri|morreu|morto|mataram|matou)$", "💀"), (r"^(tiro|tiros|atira|atirando|bala)$", "🔫"),
    (r"^(pol[ií]cia|viatura|pol[ií]cial|policiais)$", "🚓"), (r"^explod\w*$", "💥"),
    (r"^(carro|carr[aã]o|moto)$", "🚗"), (r"^(dinheiro|grana|milh[aã]o)$", "💰"),
    (r"^(fogo|pegando)$", "🔥"), (r"^(bugou|bug|bugado)$", "🤖"), (r"^(corre|correndo|foge)$", "🏃"),
]
# "muitos": mais palavras ganham emoji (além das de cima)
EMOJIS_EXTRA = [
    (r"^(vamo|vamos|bora|partiu)$", "🚀"), (r"^(n[aã]o|nunca)$", "🚫"), (r"^(sim|isso|boa)$", "👍"),
    (r"^(ganhei|ganhamos|venci|vitória|vitoria)$", "🏆"), (r"^(perdi|perdemos)$", "😭"), (r"^(medo|susto|cuidado)$", "😨"),
    (r"^(insano|absurdo|surreal|incr[ií]vel)$", "🤯"), (r"^(top|perfeito|lindo)$", "✨"), (r"^(raiva|odeio)$", "😡"),
    (r"^(olha|olhe|v[eê])$", "👀"), (r"^(acabou|fim|morreu)$", "☠️"), (r"^(rápido|rapido|voa|voando)$", "⚡"),
]
VICIOS = re.compile(r"^(h+[ãa]+h*|[ãa]+h+n*|ahn+|hu*m+|hmm+|é{2,}|e{2,}h*|eh+|uh+m*|ãã+|aham)$")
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
    if base.get("emojisNivel") not in ("sem", "poucos", "muitos"):
        base["emojisNivel"] = "poucos" if base.get("emojis") else "sem"
    for k in ("fundo", "brilho"):
        if k in lg:
            base[k] = bool(lg[k])
    # o campo de cor do navegador não tem "sem cor" e grava #000000: destaque da mesma cor do contorno (ou da
    # caixa de fundo) deixa a palavra invisível — nesse caso é "sem destaque"
    dq = str(base.get("corDestaque") or "").upper()
    if dq and (dq == str(base.get("corContorno") or "").upper()
               or (base.get("fundo") and dq == str(base.get("fundoCor") or "").upper())):
        base["corDestaque"] = ""
    return base


def _alfa(cor_ass, opacidade):
    """'&H00BBGGRR' + opacidade 0–100 → '&HAABBGGRR' (no ASS, 00 = opaco e FF = invisível)."""
    a = int(round((100 - max(0, min(100, int(opacidade)))) * 2.55))
    return "&H%02X" % a + cor_ass[4:]


# ── Overhaul Etapa 4: legenda em inglês (tradução da sua fala) ───────────────────────────────────────────
def frases(words, maximo=12):
    """Frases para traduzir: quebra em pausas/fim de frase, até `maximo` palavras."""
    return [{"start": float(g[0].get("start") or 0), "end": float(g[-1].get("end") or g[-1].get("start") or 0),
             "texto": " ".join(_limpo(w.get("word")) for w in g).strip()} for g in _grupos(words, maximo)]


def palavras_da_traducao(traducao):
    """Transforma as frases traduzidas em 'palavras' com tempo (dividido igualmente dentro da frase)."""
    saida = []
    for fr in traducao or []:
        pal = str(fr.get("texto") or "").split()
        if not pal:
            continue
        ini, fim = float(fr["start"]), max(float(fr["end"]), float(fr["start"]) + 0.3 * len(pal))
        passo = (fim - ini) / len(pal)
        for k, w in enumerate(pal):
            saida.append({"word": w, "start": ini + k * passo, "end": ini + (k + 1) * passo})
    return saida


def _emoji_de(palavra, nivel="poucos"):
    p = re.sub(r"[^\wáéíóúâêôãõç]", "", palavra.lower())
    for padrao, em in EMOJIS + (EMOJIS_EXTRA if nivel == "muitos" else []):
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


def montar_ass(cfg, words, largura=1080, altura=1920, topo=None, traducao=None):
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
    # Overhaul Etapa 4: posição respeitando a zona segura das plataformas escolhidas + ajuste fino (% da altura)
    pos = str(lg.get("posicao") or "baixo").lower()
    pos = pos if pos in ("baixo", "centro", "topo") else "baixo"
    try:
        ajuste = max(-12.0, min(12.0, float(lg.get("ajuste") or 0))) / 100.0   # + sobe, − desce
    except (TypeError, ValueError):
        ajuste = 0.0
    zs = zona(cfg) if float(largura) / float(altura) < 0.7 else {"t": .05, "b": .06, "r": .0}
    margem_lado = int(round(max(60 * esc, zs["r"] * largura)))
    pos_xy = ""
    if pos == "topo":
        align, margem_v = 8, int(round((zs["t"] + 0.02 - ajuste) * altura))
    elif pos == "centro":
        align, margem_v = 5, 0
        if ajuste:
            pos_xy = f"\\an5\\pos({int(largura / 2)},{int(round((0.5 - ajuste) * altura))})"
    else:
        align, margem_v = 2, int(round((zs["b"] + 0.01 + ajuste) * altura))
    margem_v = max(0, margem_v)
    # idioma: original | en (só a tradução, em karaokê) | ambos (original + tradução menor embaixo)
    idioma = str(lg.get("idioma") or "original")
    if idioma == "en" and traducao:
        words = palavras_da_traducao(traducao)
    nivel = est.get("emojisNivel") or "sem"
    fundo = bool(est.get("fundo"))
    if fundo:   # BorderStyle 3 = caixa atrás do texto (a cor da caixa vai no OutlineColour)
        borda, esp_estilo = 3, int(round(max(12, int(est.get("contorno") or 0)) * esc))
        cor_borda = _alfa(_cor_ass(est.get("fundoCor"), "000000"), est.get("fundoOpacidade", 60))
    else:
        borda, esp_estilo, cor_borda = 1, esp, cor_contorno
    sombra = int(round(max(0, min(12, int(est.get("sombra") or 0))) * esc))
    prefixo = "{" + pos_xy + ("\\blur4" if est.get("brilho") else "") + "}" if (pos_xy or est.get("brilho")) else ""
    n = est["palavrasPorVez"]
    if lg.get("tirarVicios", True):           # Overhaul 6: "hã", "ahn", "hum", "éé"… não viram legenda
        words = [w for w in words if not VICIOS.match(re.sub(r"[^\wáéíóúâêôãõç]", "", str(w.get("word") or "").lower()))]

    from . import censura
    mascara = censura.opcoes(cfg)["mascarar"]
    extras = censura.extras_de(cfg) if mascara else ()

    def txt(w):
        t = _limpo(w.get("word"))
        if mascara:                              # palavrão vira "p****" na legenda
            t = censura.mascarar(t, extras)
        t = t.upper() if est.get("maiusculas") else t
        em = _emoji_de(t, nivel) if nivel != "sem" else ""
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
                    eventos.append(f"Dialogue: 0,{_fmt(ini)},{_fmt(fim)},Palavra,,0,0,0,,{prefixo}{' '.join(partes)}")
        if idioma == "ambos" and traducao:   # a tradução, menor, logo abaixo (ou acima, se a legenda está no rodapé)
            for fr in traducao:
                t = _limpo(fr.get("texto"))
                if t:
                    eventos.append(f"Dialogue: 0,{_fmt(fr['start'])},{_fmt(max(fr['end'], fr['start'] + 0.6))},"
                                   f"Traducao,,0,0,0,,{t}")
    # texto do gancho no topo (2 primeiros segundos, entra com um "pulo")
    tp = (cfg.get("textoTopo") or {})
    if topo and tp.get("ativo", True):
        seg = max(1.0, min(6.0, float(tp.get("segundos") or 2.0)))
        t = _limpo(topo).upper()
        t = re.sub(r"([\U0001F300-\U0001FAFF☀-➿]+)", lambda m: f"{{\\fn{FONTE_EMOJI}}}{m.group(1)}{{\\fn{fonte}}}", t)
        anim = "{\\fad(80,250)\\fscx70\\fscy70\\t(0,160,\\fscx112\\fscy112)\\t(160,300,\\fscx100\\fscy100)}"
        eventos.insert(0, f"Dialogue: 1,{_fmt(0)},{_fmt(seg)},Topo,,0,0,0,,{anim}{t}")
    cor_topo = _cor_ass(tp.get("cor"), "FFE600")
    # a tradução ("ambos") fica colada na legenda principal; o gancho desce se a legenda ocupa o topo
    tam_tr = int(round(tam * 0.58))
    if align == 2:
        margem_tr, align_tr = margem_v + int(round(tam * 1.25)), 2
    elif align == 8:
        margem_tr, align_tr = margem_v + int(round(tam * 1.35)), 8
    else:
        margem_tr, align_tr = int(round(altura * 0.5 - tam * 1.1)), 2
    margem_topo = int(round(max(230 * esc, (zs["t"] + 0.01) * altura)))
    if align == 8:
        margem_topo = margem_v + int(round(tam * (2.6 + (1.0 if idioma == "ambos" and traducao else 0))))
    from . import marca                       # marca d'água em texto (o nome do canal num canto)
    estilo_marca, evento_marca = marca.ass(cfg, largura, altura)
    if evento_marca:
        eventos = eventos + [evento_marca]
    return (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {int(largura)}\nPlayResY: {int(altura)}\n"
            "ScaledBorderAndShadow: yes\nWrapStyle: 0\n"
            "\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Palavra,{fonte},{tam},{cor},&H00FFFFFF,{cor_borda},&H40000000,-1,0,0,0,100,100,0,0,{borda},"
            f"{esp_estilo},{sombra},{align},{margem_lado},{margem_lado},{margem_v},1\n"
            f"Style: Traducao,{fonte},{tam_tr},&H00F0F0F0,&H00FFFFFF,{cor_borda},&H40000000,-1,0,0,0,100,100,0,0,{borda},"
            f"{max(2, int(esp_estilo * 0.7))},{sombra},{align_tr},{margem_lado},{margem_lado},{max(0, margem_tr)},1\n"
            f"Style: Topo,{fonte},{int(round(78 * esc))},{cor_topo},&H00FFFFFF,&H00000000,&H50000000,-1,0,0,0,"
            f"100,100,0,0,1,{int(round(8 * esc))},{int(round(3 * esc))},8,{int(round(70 * esc))},"
            f"{int(round(70 * esc))},{margem_topo},1\n"
            + estilo_marca +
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


def traduzir(cfg, words, pasta, vid, indice):
    """Overhaul Etapa 4: traduz as frases da sua fala para o inglês (IA de texto do canal — Ollama ou Claude).
    Guarda em tr_<vid>_<i>.json (só refaz se o texto mudar). Falhou = None (a legenda sai no original)."""
    import hashlib
    import json
    from . import estado, ia
    if not ia.permitida(cfg):
        estado.log("legenda em inglês pulada: a IA está desligada (🤖 Usar IA) — legenda no original", "aviso")
        return None
    lista = [f for f in frases(words) if f["texto"]]
    if not lista:
        return None
    chave = hashlib.sha1("\n".join(f["texto"] for f in lista).encode("utf-8")).hexdigest()[:16]
    cache = os.path.join(pasta, f"tr_{vid}_{indice}.json")
    try:
        with open(cache, encoding="utf-8") as f:
            salvo = json.load(f)
        if salvo.get("chave") == chave:
            return salvo.get("frases")
    except (OSError, ValueError):
        pass
    sistema = ("Você traduz legendas de vídeos curtos de gameplay do português do Brasil para o inglês dos EUA. "
               "Tradução natural e curta, com gírias de gamer quando couber; mantenha palavrões leves e nomes "
               "próprios; não explique nada. Devolva JSON: {\"traducoes\": [\"...\", ...]} com o MESMO número "
               "de itens e na mesma ordem.")
    usuario = json.dumps({"frases": [f["texto"] for f in lista]}, ensure_ascii=False)
    try:
        bruto, _info = ia.texto(cfg, sistema, usuario, json_saida=True, timeout=300, temperatura=0.2)
        trad = (ia.extrair_json(bruto) or {}).get("traducoes") or []
    except Exception as e:  # noqa: BLE001 — tradução é opcional: nunca derruba o corte
        estado.log(f"tradução da legenda falhou ({str(e)[:120]}) — legenda no original", "aviso")
        return None
    if len(trad) != len(lista):
        estado.log("a IA devolveu a tradução com número de frases diferente — legenda no original", "aviso")
        return None
    saida = [dict(f, texto=str(t or "").strip()) for f, t in zip(lista, trad)]
    try:
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"chave": chave, "frases": saida}, f, ensure_ascii=False)
    except OSError:
        pass
    return saida
