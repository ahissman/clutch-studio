"""Filtros de cor (looks) e vinheta do editor — sem IA, matemática pura.

Portado do FilmCraft (https://github.com/storytold/filmcraft), crates/render/src/effects.rs:
  apply_look (os 8 looks procedurais), saturação/vibração e contraste do Lumetri básico, a mistura pela
  "intensidade do look" e a vinheta (vignette_amount/midpoint/roundness/feather).
Copyright (c) 2026 ArtCraft Team and the FilmCraft contributors — MIT OR Apache-2.0 (à escolha).
  Permission is hereby granted, free of charge, to any person obtaining a copy of this software ... The
  above copyright notice and this permission notice shall be included in all copies or substantial
  portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

Adaptação ao Clutch: a conta de cor (que no FilmCraft roda pixel a pixel) vira uma tabela 3D (.cube,
33³) que o ffmpeg aplica com `lut3d` — mesma conta, bem mais rápido. A vinheta (que depende do lugar do
pixel) vira uma máscara cinza do tamanho do vídeo, multiplicada com `blend`. A prévia do editor faz a
MESMA conta na placa de vídeo (WebGL, web/editor.js → SHADER_COR). Só stdlib.
"""
import hashlib
import os
import subprocess

from . import proc

# id → (nome na tela, número do look no FilmCraft). 0 = nenhum.
LOOKS = [
    ("", "Nenhum", 0),
    ("cinema", "Cinema (azul e laranja)", 1),
    ("quente", "Filme quente", 2),
    ("frio", "Frio", 3),
    ("dramatico", "Dramático", 4),
    ("desbotado", "Desbotado", 5),
    ("pb", "Preto e branco", 6),
    ("dourado", "Dourado", 7),
    ("noite", "Noite", 8),
]
NUM_LOOK = {i: n for i, _, n in LOOKS}


def _clamp(v, a=0.0, b=1.0):
    return a if v < a else b if v > b else v


def _s_curve(v, k):
    x = _clamp(v)
    return x + (x * x * (3.0 - 2.0 * x) - x) * k


def _mix(a, b, k):
    return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]


def aplicar_look(look, c):
    """apply_look (effects.rs) — cor em 0..1, já "display-encoded"."""
    l = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    if look == 1:
        sh, hi = (0.0, 0.08, 0.1), (0.1, 0.04, -0.06)
        c = [c[k] + sh[k] * (1.0 - l) + hi[k] * l for k in range(3)]
        return [_s_curve(v, 0.35) for v in c]
    if look == 2:
        c = [c[0] * 1.06 + 0.02, c[1] * 1.0 + 0.01, c[2] * 0.9]
        return [v * 0.94 + 0.04 for v in _mix(c, [l, l, l], 0.15)]
    if look == 3:
        return [_s_curve(v, 0.2) for v in (c[0] * 0.9, c[1] * 0.98, c[2] * 1.1 + 0.02)]
    if look == 4:
        return [_s_curve(v, 0.6) for v in _mix(c, [l, l, l], 0.55)]
    if look == 5:
        return [0.08 + v * 0.84 for v in _mix(c, [l, l, l], 0.25)]
    if look == 6:
        return [_s_curve(v, 0.3) for v in (l, l, l)]
    if look == 7:
        return [_s_curve(v, 0.15) for v in (c[0] * 1.1 + 0.03, c[1] * 1.02 + 0.01, c[2] * 0.82)]
    if look == 8:
        return [v * 0.8 for v in (c[0] * 0.75, c[1] * 0.85, c[2] * 1.15)]
    return list(c)


def aplicar(cor, c):
    """Ordem do Lumetri do FilmCraft: contraste → look (misturado pela intensidade) → saturação/vibração."""
    look = NUM_LOOK.get(cor.get("look") or "", 0)
    forca = float(cor.get("forca", 100)) / 100.0
    contraste = float(cor.get("contraste", 0)) / 100.0
    sat = float(cor.get("sat", 100)) / 100.0
    vib = float(cor.get("vib", 0)) / 100.0
    v = list(c)
    if abs(contraste) > 1e-4:     # S-curve em volta do cinza médio
        k = 1.0 + contraste
        out = []
        for q in v:
            q = _clamp(q)
            s = q * q * (3.0 - 2.0 * q)
            out.append(q + (s - q) * (k - 1.0) if k >= 1.0 else 0.5 + (q - 0.5) * k)
        v = out
    if look:
        lk = aplicar_look(look, v)
        v = [v[k] + (lk[k] - v[k]) * forca for k in range(3)]
    if abs(sat - 1.0) > 1e-4 or abs(vib) > 1e-4:
        l3 = 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
        cur = max(v) - min(v)
        s = sat * (1.0 + vib * (1.0 - _clamp(cur)))
        v = [l3 + (q - l3) * s for q in v]
    return [_clamp(q) for q in v]


def neutro(cor):
    cor = cor or {}
    return (not NUM_LOOK.get(cor.get("look") or "", 0) and abs(float(cor.get("contraste", 0))) < 0.01
            and abs(float(cor.get("sat", 100)) - 100) < 0.01 and abs(float(cor.get("vib", 0))) < 0.01)


def _chave(cor):
    partes = [str(cor.get(k, d)) for k, d in (("look", ""), ("forca", 100), ("contraste", 0), ("sat", 100), ("vib", 0))]
    return hashlib.sha1("|".join(partes).encode()).hexdigest()[:12]


def arquivo_cube(cor, pasta, n=33):
    """Grava (ou reaproveita) a tabela .cube desta cor e devolve o caminho."""
    os.makedirs(pasta, exist_ok=True)
    alvo = os.path.join(pasta, f"cor_{_chave(cor)}.cube")
    if os.path.isfile(alvo):
        return alvo
    linhas = ["TITLE \"Clutch Studio\"", f"LUT_3D_SIZE {n}", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    m = n - 1
    for b in range(n):            # .cube: o R varia mais rápido
        for g in range(n):
            for r in range(n):
                v = aplicar(cor, (r / m, g / m, b / m))
                linhas.append(f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}")
    tmp = alvo + ".tmp"
    with open(tmp, "w", encoding="ascii") as f:
        f.write("\n".join(linhas) + "\n")
    os.replace(tmp, alvo)
    return alvo


def expr_vinheta(quanto, w, h, meio=50, redondo=0, suave=50):
    """Fator 0..1 da vinheta (escurecer) por pixel, como expressão do ffmpeg `geq` (máscara de 1 quadro).
    FilmCraft: d = |(nx·aspect^round, ny)|/√2; edge = clamp((d − mid·0.9)/(feather·0.9)); k = 1 + va·0.2·smooth(edge)."""
    va = -abs(float(quanto)) / 20.0      # 0..100 na tela → 0..−5 no FilmCraft (só escurece)
    asp = (w / h) ** max(-1.0, min(1.0, redondo / 100.0))
    vm, vf = meio / 100.0, max(0.01, suave / 100.0)
    nx = f"((X/W-0.5)*2*{asp:.6f})"
    ny = "((Y/H-0.5)*2)"
    d = f"(sqrt({nx}*{nx}+{ny}*{ny})/1.41421356)"
    e = f"clip(({d}-{vm * 0.9:.6f})/{vf * 0.9:.6f},0,1)"
    k = f"max(0,1+({va:.6f})*0.2*({e}*{e}*(3-2*{e})))"
    return k


def mascara_vinheta(quanto, w, h, pasta):
    """PNG cinza (255 = sem mudança) com a vinheta — gerado 1x pelo ffmpeg e reaproveitado."""
    os.makedirs(pasta, exist_ok=True)
    alvo = os.path.join(pasta, f"vinheta_{int(quanto)}_{w}x{h}.png")
    if os.path.isfile(alvo):
        return alvo
    k = expr_vinheta(quanto, w, h)
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=white:s={w}x{h}:d=1,format=gray", "-vf", f"geq=lum='255*{k}'", "-frames:v", "1", alvo],
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=120, creationflags=proc.FLAGS_SEM_JANELA)
    if not os.path.isfile(alvo):
        raise RuntimeError("não consegui gerar a vinheta")
    return alvo
