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


def montar_ass(cfg, words, largura=1080, altura=1920):
    """Tela 1080×1920 por padrão; noutros formatos (fase E) o tamanho e as margens
    escalam pela altura, e PlayResX/Y seguem o formato."""
    lg = cfg["legenda"]
    esc = float(altura) / 1920.0
    tam = int(round(int(lg.get("tamanho") or 96) * esc))
    esp = int(round(int(lg.get("contorno") or 8) * esc))
    cor = _cor_ass(lg.get("cor"), "FFFFFF")
    cor_contorno = _cor_ass(lg.get("corContorno"), "000000")
    centro = str(lg.get("posicao") or "baixo").lower() == "centro"
    align = 5 if centro else 2        # 5 = bem no centro | 2 = embaixo, centralizado
    margem_v = 0 if centro else int(round(500 * esc))   # 'baixo': 500px da borda inferior (tela 1080x1920)

    eventos = []
    cursor = 0.0
    for i, w in enumerate(words):
        ini = max(float(w.get("start") or 0), cursor)
        if i + 1 < len(words):
            fim = max(float(words[i + 1].get("start") or ini), ini + 0.05)
        else:
            fim = float(w.get("end") or ini) + 0.5
        if fim <= ini:
            fim = ini + 0.05
        cursor = fim
        texto = str(w.get("word") or "").strip().replace("{", "").replace("}", "")
        if not texto:
            continue
        eventos.append(f"Dialogue: 0,{_fmt(ini)},{_fmt(fim)},Palavra,,0,0,0,,{texto}")
    # sem palavras (trecho só música etc.): .ass sem eventos — o vídeo sai sem legenda visível

    return (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {int(largura)}\nPlayResY: {int(altura)}\nScaledBorderAndShadow: yes\n"
            "\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Palavra,Arial Black,{tam},{cor},&H00FFFFFF,{cor_contorno},&H64000000,-1,0,0,0,100,100,0,0,1,"
            f"{esp},0,{align},{int(round(60 * esc))},{int(round(60 * esc))},{margem_v},1\n"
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
        # GameClipOS Etapa 6: antes este passo usava o padrão do ffmpeg (x264 CRF 23) e perdia nitidez
        encoder.rodar_ffmpeg(cfg, lambda va: ["ffmpeg", "-y", "-v", "error", "-i", entrada,
                                              "-vf", f"ass='{_escapar_filtro(ass)}'", *va, "-pix_fmt", "yuv420p",
                                              "-c:a", "copy", "-movflags", "+faststart", saida],
                             log_arquivo=log, timeout=3600)
    else:
        proc.rodar(["ffmpeg", "-y", "-v", "error", "-i", entrada, "-c", "copy", saida],
                   log_arquivo=log, timeout=600)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o Short final")
