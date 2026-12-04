"""Censura de palavrão (protege a monetização): bip no áudio, *** na legenda e facecam desfocada na hora.

Ideia vista no NeonClipping (bip/desfoque), mas o código daqui foi escrito do zero para o Clutch Studio:
usa os tempos de cada palavra que o Whisper já dá (words_<id>_<N>.json) e os trechos do corte de silêncios.

Onde roda: depois do corte de silêncios (tempos do Short final) e antes dos efeitos e da música. Com as faixas
separadas do OBS a música refaz o áudio a partir da faixa da voz — por isso `filtro_voz` e `sons_bip` também
entram na mixagem (musica.mixar), senão o palavrão voltaria.
"""
import os
import re

from . import encoder, proc

# raízes de palavrão em português e inglês (palavra inteira, depois de tirar a pontuação)
RE_PALAVRAO = re.compile(
    r"^(porra|caralh\w*|carai\w*|krl|crl|merda\w*|put[ao]s?|putaria|puta\w*|fod[aeio]\w*|fud\w*|cacete|"
    r"buceta\w*|arrombad\w*|vsf|fdp|pqp|cuz[aã]o|bosta\w*|fuck\w*|shit\w*|bitch\w*|asshole\w*|"
    r"motherfuck\w*|cunt\w*|dick\w*)$")
MARGEM = 0.06          # segundos a mais antes/depois da palavra
FREQ_BIP = 1000        # Hz
BIP_MINIMO = 0.35      # segundos: bip mais curto que isso deixa a palavra escapar


def _limpo(t):
    return re.sub(r"[^\wáéíóúâêôãõç]", "", str(t or "").strip().lower())


def extras_de(cfg):
    txt = str((((cfg or {}).get("cortes") or {}).get("censura") or {}).get("extras") or "")
    return {_limpo(x) for x in re.split(r"[,;\n]+", txt) if _limpo(x)}


def opcoes(cfg):
    cs = ((cfg or {}).get("cortes") or {}).get("censura") or {}
    return {k: bool(cs.get(k)) for k in ("bip", "mascarar", "desfocar")}


def eh_palavrao(palavra, extras=()):
    p = _limpo(palavra)
    return bool(p) and (p in extras or bool(RE_PALAVRAO.match(p)))


def mascarar(texto, extras=()):
    """'porra' → 'p****' (a primeira letra fica, para quem lê entender que tinha algo ali)."""
    if not eh_palavrao(texto, extras):
        return texto
    letras = [k for k, ch in enumerate(texto) if ch.isalnum()]
    if len(letras) < 2:
        return texto
    return "".join(ch if (not ch.isalnum() or k == letras[0]) else "*" for k, ch in enumerate(texto))


def trechos(words, extras=(), manter=None, dur=None):
    """Trechos (a, b) do palavrão no Short final (segundos), já juntando os que se encostam."""
    from .jumpcut import mapear
    spans = []
    for w in words or []:
        if not eh_palavrao(w.get("word"), extras):
            continue
        a, b = float(w["start"]) - MARGEM, float(w["end"]) + MARGEM
        if b - a < BIP_MINIMO:                 # o Whisper às vezes marca a palavra curtinha demais
            meio = (a + b) / 2
            a, b = meio - BIP_MINIMO / 2, meio + BIP_MINIMO / 2
        if manter:
            a, b = mapear(max(0.0, a), manter), mapear(b, manter)
        a = max(0.0, a)
        if dur:
            b = min(float(dur), b)
        if b - a >= 0.08:
            spans.append((round(a, 3), round(b, 3)))
    spans.sort()
    juntos = []
    for a, b in spans:
        if juntos and a <= juntos[-1][1] + 0.05:
            juntos[-1] = (juntos[-1][0], max(juntos[-1][1], b))
        else:
            juntos.append((a, b))
    return juntos


def _enable(spans):
    return "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in spans)


def filtro_voz(spans):
    """Pedaço de filtro que silencia a voz nos trechos (para colar numa cadeia de áudio)."""
    return f",volume=0:enable='{_enable(spans)}'" if spans else ""


def sons_bip(spans, prefixo="bip"):
    """Fontes do bip (lista de (filtro, rótulo)) para um amix."""
    saida = []
    for n, (a, b) in enumerate(spans):
        rot = f"[{prefixo}{n}]"
        saida.append((f"sine=f={FREQ_BIP}:r=48000:d={b - a:.3f},volume=0.35,"
                      f"aformat=sample_fmts=fltp:channel_layouts=stereo,adelay={int(round(a * 1000))}:all=1{rot}", rot))
    return saida


def retangulo_cam(layout, largura, altura):
    """Onde fica a facecam no Short: 'jogo' = faixa de cima (44 %); foco/duplo = a tela toda é a pessoa.
    Layouts só de gameplay (inteiro, centro, dividido, tela, react) não têm facecam fixa → None."""
    if layout == "jogo":
        return (0, 0, int(largura), int(round(altura * 0.44)) // 2 * 2)
    if layout in ("foco", "duplo"):
        return (0, 0, int(largura), int(altura))
    return None


def aplicar(cfg, entrada, saida, spans, bip=True, rect=None, log_arquivo=None):
    """Grava `saida` = `entrada` com bip (voz zerada + tom de 1 kHz) e/ou desfoque no retângulo. Devolve o que fez."""
    dur = float(proc.duracao_midia(entrada) or 0)
    if dur <= 0.3 or not spans:
        return []
    feitos, cadeia = [], []
    if rect:
        x, y, w, h = rect
        cadeia.append(f"[0:v]split[vb][vc];[vc]crop={w}:{h}:{x}:{y},boxblur=24:2[cam];"
                      f"[vb][cam]overlay={x}:{y}:enable='{_enable(spans)}'[vout]")
        feitos.append("facecam desfocada")
    else:
        cadeia.append("[0:v]null[vout]")
    if bip:
        fontes = sons_bip(spans)
        cadeia += [f for f, _ in fontes]
        cadeia.append(f"[0:a:0]aformat=sample_fmts=fltp:channel_layouts=stereo{filtro_voz(spans)}[base];[base]"
                      + "".join(r for _, r in fontes)
                      + f"amix=inputs={len(fontes) + 1}:duration=first:normalize=0,alimiter=limit=0.96[aout]")
        mapa_a = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
        feitos.append(f"{len(spans)} bip(s)")
    else:
        mapa_a = ["-map", "0:a:0?", "-c:a", "copy"]
    if not feitos:
        return []
    encoder.rodar_ffmpeg(cfg, lambda va: ["ffmpeg", "-y", "-v", "error", "-i", entrada,
                                          "-filter_complex", ";".join(cadeia), "-map", "[vout]", *mapa_a,
                                          *va, "-pix_fmt", "yuv420p", "-t", f"{dur:.3f}",
                                          "-movflags", "+faststart", saida],
                         log_arquivo=log_arquivo, timeout=3600)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o Short com a censura")
    return feitos
