"""Marca d'água: o nome do canal (texto) ou o seu logo (PNG) num canto do Short — contra quem copia os cortes.

Logo: adaptado de NeonClipping — styling.py (watermark: overlay em um dos 4 cantos, tamanho em % da largura,
opacidade com colorchannelmixer, topo a 14 % e rodapé a 22 % da altura para fugir da interface do app)
https://github.com/iamajmeena/neonclipping — Copyright (c) 2026 Ajay K Meena — GNU AGPL-3.0 (uso pessoal; ver
CLAUDE.md). Texto: linha de crédito no próprio .ass (a ideia do "credit" do NeonClipping), sem render extra.

O que mudou: as margens vêm das zonas seguras das plataformas escolhidas (studio/legenda.py), e se a marca cair do
mesmo lado (topo/rodapé) que a legenda, ela troca de lado sozinha para não encostar no texto.
"""
import os

POSICOES = ("te", "td", "be", "bd")      # topo-esquerda, topo-direita, baixo-esquerda, baixo-direita


def opcoes(cfg):
    m = dict((cfg or {}).get("marca") or {})
    texto = str(m.get("texto") or "").strip()
    if not texto:
        nome = str(((cfg or {}).get("canal") or {}).get("nome") or "").strip()
        texto = "@" + nome.replace(" ", "").lower() if nome else ""
    logo = str(m.get("logo") or "").strip().strip("\"'")
    return {"ativa": bool(m.get("ativa")), "texto": texto[:40],
            "logo": logo if logo and os.path.isfile(logo) else "",
            "posicao": m.get("posicao") if m.get("posicao") in POSICOES else "te",
            "tamanho": max(8, min(30, int(m.get("tamanho") or 16))),
            "opacidade": max(20, min(100, int(m.get("opacidade") or 70)))}


def posicao_efetiva(cfg):
    """Troca topo↔rodapé se a legenda ocupa o mesmo lado. Devolve (posição, trocou)."""
    o = opcoes(cfg)
    p = o["posicao"]
    leg = (cfg.get("legenda") or {}) if cfg else {}
    lado_leg = {"topo": "t", "baixo": "b"}.get(str(leg.get("posicao") or "baixo")) if leg.get("ativa", True) else None
    if lado_leg and p[0] == lado_leg:
        return ("b" if p[0] == "t" else "t") + p[1], True
    return p, False


def _margens(cfg, largura, altura, pos):
    from .legenda import zona
    zs = zona(cfg) if float(largura) / float(altura) < 0.7 else {"t": .05, "b": .06, "r": .0}
    lado = int(round(largura * 0.055))
    direita = int(round(max(lado, (zs["r"] + 0.03) * largura))) if pos[0] == "b" else lado   # botões ficam embaixo à direita
    topo = int(round(max(altura * 0.14, (zs["t"] + 0.01) * altura)))
    baixo = int(round(max(altura * 0.22, (zs["b"] + 0.01) * altura)))
    return lado, direita, topo, baixo


def ass(cfg, largura, altura):
    """(linha de Style, linha de Dialogue) da marca em texto, ou ("", "") se desligada/sem texto/com logo."""
    o = opcoes(cfg)
    if not o["ativa"] or o["logo"] or not o["texto"]:
        return "", ""
    pos, _ = posicao_efetiva(cfg)
    lado, direita, topo, baixo = _margens(cfg, largura, altura, pos)
    esc = float(altura) / 1920.0
    tam = int(round(o["tamanho"] * 2.6 * esc))          # 16 → ~42 px num 1080x1920
    alinh = {"te": 7, "td": 9, "be": 1, "bd": 3}[pos]
    margem_v = topo if pos[0] == "t" else baixo
    alfa = "%02X" % int(round((100 - o["opacidade"]) * 2.55))
    estilo = (f"Style: Marca,Arial Black,{tam},&H{alfa}FFFFFF,&H00FFFFFF,&H{alfa}000000,&H80000000,-1,0,0,0,"
              f"100,100,0,0,1,{max(1, int(round(3 * esc)))},{max(0, int(round(2 * esc)))},{alinh},"
              f"{lado},{direita},{margem_v},1\n")
    texto = o["texto"].replace("{", "").replace("}", "").replace("\\", "")
    return estilo, f"Dialogue: 2,0:00:00.00,9:59:59.00,Marca,,0,0,0,,{texto}"


def filtro_logo(cfg, largura, altura, cadeia):
    """-vf completo com o logo por cima de `cadeia` (zoom/legenda). Sem logo = a própria cadeia."""
    o = opcoes(cfg)
    if not o["ativa"] or not o["logo"]:
        return cadeia
    from .legenda import _escapar_filtro
    pos, _ = posicao_efetiva(cfg)
    lado, direita, topo, baixo = _margens(cfg, largura, altura, pos)
    w = max(16, int(largura * o["tamanho"] / 100) // 2 * 2)
    x = str(lado) if pos[1] == "e" else f"W-w-{direita}"
    y = str(topo) if pos[0] == "t" else f"H-h-{baixo}"
    base = cadeia or "null"
    return (f"[in]{base}[base];movie='{_escapar_filtro(o['logo'])}',scale={w}:-2,format=rgba,"
            f"colorchannelmixer=aa={o['opacidade'] / 100:.2f}[wm];[base][wm]overlay={x}:{y}[out]")
