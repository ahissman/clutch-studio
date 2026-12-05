"""Animações suaves (pontos de animação / keyframes) e transições entre trechos do editor.

Portado do FilmCraft (https://github.com/storytold/filmcraft):
  crates/project/src/keyframe.rs        → valor_em (value_at/scalar_at), suavizar (ease), bezier_y_para_x
                                          (cubic_bezier_y_for_x) — o mesmo código está em web/edicao.js
  crates/render/src/transitions/legacy.rs e lights.rs → as fórmulas das transições (cross_dissolve,
                                          dip_to_black/white, push, slide, wipe, cross_zoom, flash)
Copyright (c) 2026 ArtCraft Team and the FilmCraft contributors — MIT OR Apache-2.0 (à escolha).
  Permission is hereby granted, free of charge, to any person obtaining a copy of this software ... The
  above copyright notice and this permission notice shall be included in all copies or substantial
  portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

Adaptação ao Clutch: no FilmCraft a animação é calculada a cada quadro em Rust. Aqui ela vira uma
EXPRESSÃO do ffmpeg (pedaços retos; nos trechos suaves a curva é amostrada em 12 pontos) e as transições
viram o filtro `xfade` do ffmpeg — com as transições prontas dele quando a conta é a MESMA do FilmCraft
(dissolver = fade, empurrar = slide*, deslizar = cover*, cortina = wipe*) e com expressão própria
(`transition=custom`) quando não existe igual (preto, branco, zoom, flash). Só stdlib.
"""
INTERP = ("linear", "segurar", "bezier", "auto", "continuo", "entrar", "sair")


def bezier_y_para_x(x1, y1, x2, y2, x):
    def bx(s):
        return 3 * (1 - s) * (1 - s) * s * x1 + 3 * (1 - s) * s * s * x2 + s * s * s

    def by(s):
        return 3 * (1 - s) * (1 - s) * s * y1 + 3 * (1 - s) * s * s * y2 + s * s * s

    def dbx(s):
        return 3 * (1 - s) * (1 - s) * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s * s * (1 - x2)

    s = x
    for _ in range(8):
        d = dbx(s)
        if abs(d) < 1e-9:
            break
        ns = s - (bx(s) - x) / d
        if not (0.0 <= ns <= 1.0):
            break
        s = ns
    if abs(bx(s) - x) > 1e-7:
        lo, hi = 0.0, 1.0
        for _ in range(60):
            s = (lo + hi) / 2
            if bx(s) < x:
                lo = s
            else:
                hi = s
    return by(s)


def _lados(a, b):
    ia, ib = a.get("interp") or "linear", b.get("interp") or "linear"
    sai = ia in ("bezier", "auto", "continuo", "sair")
    entra = ib in ("bezier", "auto", "continuo", "entrar") or ia in ("bezier", "continuo")
    return sai, entra


def _suave(a, b):
    sai, entra = _lados(a, b)
    return sai or entra


def suavizar(a, b, u):
    sai, entra = _lados(a, b)
    if not sai and not entra:
        return u

    def inf(v):
        return max(0.01, min(1.0, 1 / 3 if v is None else float(v)))
    x1, y1 = (inf(a.get("infSaida")), 0.0) if sai else (1 / 3, 1 / 3)
    x2, y2 = (1 - inf(b.get("infEntrada")), 1.0) if entra else (2 / 3, 2 / 3)
    return bezier_y_para_x(x1, y1, x2, y2, u)


def valor_em(kfs, t, padrao=0.0):
    if not kfs:
        return padrao
    if t <= kfs[0]["t"]:
        return kfs[0]["v"]
    if t >= kfs[-1]["t"]:
        return kfs[-1]["v"]
    i = 0
    while i + 1 < len(kfs) and kfs[i + 1]["t"] <= t:
        i += 1
    a, b = kfs[i], kfs[i + 1]
    if a["t"] == t or a.get("interp") == "segurar":
        return a["v"]
    u = (t - a["t"]) / (b["t"] - a["t"])
    return a["v"] + (b["v"] - a["v"]) * suavizar(a, b, u)


def expr_ffmpeg(kfs, var="T", amostras=12):
    """Expressão do ffmpeg que dá o valor da animação no tempo `var` (pedaços retos entre pontos)."""
    if not kfs:
        return "1"
    pts = [(kfs[0]["t"], kfs[0]["v"])]
    for a, b in zip(kfs, kfs[1:]):
        if a.get("interp") == "segurar":
            pts.append((b["t"] - 1e-4, a["v"]))
            pts.append((b["t"], b["v"]))
            continue
        n = amostras if _suave(a, b) else 1
        for k in range(1, n + 1):
            u = k / n
            pts.append((a["t"] + (b["t"] - a["t"]) * u, a["v"] + (b["v"] - a["v"]) * suavizar(a, b, u)))
    expr = f"{pts[-1][1]:.5f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(pts, pts[1:]))):
        if t1 - t0 < 1e-6:
            continue
        expr = f"if(lt({var},{t1:.4f}),{v0:.5f}+({v1 - v0:.5f})*({var}-{t0:.4f})/{t1 - t0:.5f},{expr})"
    return f"if(lt({var},{pts[0][0]:.4f}),{pts[0][1]:.5f},{expr})"


# ───────────────────────────── transições ─────────────────────────────
# id → (nome na tela, ffmpeg).  "custom:" = expressão própria (o vídeo passa em RGB, formato gbrp).
# Variáveis do xfade: P vai de 1 a 0, então o progresso do FilmCraft é p = 1-P.
_PL = "if(eq(PLANE,0),{f}0({x},{y}),if(eq(PLANE,1),{f}1({x},{y}),{f}2({x},{y})))"


def _amostra(f, x, y):
    return _PL.format(f=f, x=x, y=y)


_Z = "(1+3*if(lt(1-P,0.5),2*(1-P),2*P))"     # cross_zoom (legacy.rs): z = 1 + 3·(p<½ ? 2p : 2(1−p))
_ZX, _ZY = f"(W/2+(X-W/2)/{_Z})", f"(H/2+(Y-H/2)/{_Z})"
_CUT = "(clip(((1-P)-0.45)/0.1,0,1)*clip(((1-P)-0.45)/0.1,0,1)*(3-2*clip(((1-P)-0.45)/0.1,0,1)))"  # smoothstep(.45,.55,p)
_FL = "exp(-pow(((1-P)-0.5)/0.12,2))"

TRANSICOES = {
    "dissolver": ("Dissolver", "fade"),                         # cross_dissolve: mix(a, b, p)
    "preto": ("Passar pelo preto", "custom:if(gt(P,0.5),A*(2*P-1),B*(1-2*P))"),           # dip_to_black
    "branco": ("Passar pelo branco", "custom:if(gt(P,0.5),A*(2*P-1)+255*(2-2*P),B*(1-2*P)+255*2*P)"),  # dip_to_white
    "flash": ("Flash", f"custom:(A*(1-{_CUT})+B*{_CUT})+(255-(A*(1-{_CUT})+B*{_CUT}))*{_FL}"),   # flash (lights.rs)
    "empurrar": ("Empurrar", "slideleft"),                     # push: A sai e B entra juntos
    "deslizar": ("Deslizar por cima", "coverleft"),            # slide: B entra por cima de A
    "cortina": ("Cortina", "wiperight"),                       # wipe
    "zoom": ("Zoom", "custom:if(lt(1-P,0.5)," + _amostra("a", _ZX, _ZY) + "," + _amostra("b", _ZX, _ZY) + ")"),  # cross_zoom
}


def filtro_xfade(tipo, dur, offset):
    """(precisa_rgb, texto do filtro xfade)."""
    _, ff = TRANSICOES[tipo]
    if ff.startswith("custom:"):
        expr = ff[len("custom:"):].replace("'", "")
        return True, f"xfade=transition=custom:duration={dur:.3f}:offset={offset:.3f}:expr='{expr}'"
    return False, f"xfade=transition={ff}:duration={dur:.3f}:offset={offset:.3f}"
