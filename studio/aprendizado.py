"""Clutch Studio Etapa 10 — aprender com o uso.

1) REGISTRO: cada decisão SUA na aba Candidatos vira uma linha em `<pasta base>/historico_decisoes.json`:
   aprovado / rejeitado (A / R) e ajuste de início/fim (E), com os sinais do candidato naquele momento
   (os mesmos 0–1 que formam o score). Decisões em lote ("aprovar os N melhores") e o modo automático
   ficam marcados como `lote` e NÃO entram no aprendizado (não dizem o que você gosta).
2) SUGESTÃO (Configurações → "🧠 Ajustar pesos pelo meu histórico"): para cada grupo de peso
   (texto, áudio, rosto, cena, jogo) compara a média do grupo nos que você APROVOU com a média nos que
   você REJEITOU. Grupo mais alto nos aprovados → sobe o peso; mais alto nos rejeitados → desce.
   Só sugere: os campos são preenchidos e VOCÊ clica em Salvar. Precisa de ≥ 10 decisões (≥ 3 de cada lado).
Só stdlib.
"""
import datetime as dt
import json
import os
import threading

ARQUIVO = "historico_decisoes.json"
MAX_EVENTOS = 5000
MIN_DECISOES, MIN_LADO = 10, 3
FORCA = 1.6                        # quanto a diferença (−1..1) mexe no peso
PESO_MIN, PESO_MAX = 0.2, 2.0
GRUPOS = ("texto", "audio", "rosto", "cena", "jogo")
ROTULO = {"texto": "texto, gancho e palavras-gatilho", "audio": "energia, risadas e gritos",
          "rosto": "rostos e expressão", "cena": "imagem do jogo (tela em ação, clarões)",
          "jogo": "impactos e agito do jogo"}
_trava = threading.Lock()


def _caminho(base):
    return os.path.join(base, ARQUIVO)


def ler(base):
    try:
        with open(_caminho(base), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("eventos"), list) else {"eventos": []}
    except (OSError, ValueError):
        return {"eventos": []}


def grupos_de(sinais):
    """Média ponderada (pesos individuais do score) dos sinais de cada grupo."""
    from .projeto import PESOS
    soma, peso = {}, {}
    for nome, (grupo, w) in PESOS.items():
        if nome in (sinais or {}):
            soma[grupo] = soma.get(grupo, 0.0) + w * float(sinais[nome] or 0)
            peso[grupo] = peso.get(grupo, 0.0) + w
    return {g: round(soma[g] / peso[g], 3) for g in soma if peso.get(g)}


def registrar(pasta, c, acao, lote=False, extra=None):
    """Acrescenta uma decisão. Nunca lança (aprender nunca pode atrapalhar o trabalho)."""
    try:
        base = os.path.dirname(os.path.abspath(pasta))
        ev = {"quando": dt.datetime.now().isoformat(timespec="seconds"), "acao": acao, "lote": bool(lote),
              "projeto": os.path.basename(os.path.abspath(pasta)), "id": c.get("id"),
              "score": c.get("score"), "scoreLocal": c.get("scoreLocal"), "tipo": c.get("tipo") or "",
              "duracao": round(float(c.get("end") or 0) - float(c.get("start") or 0), 2),
              "grupos": grupos_de(c.get("sinais"))}
        ev.update(extra or {})
        with _trava:
            d = ler(base)
            d["eventos"] = (d["eventos"] + [ev])[-MAX_EVENTOS:]
            tmp = _caminho(base) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, _caminho(base))
    except Exception:
        pass


def _media(lista, g):
    v = [e["grupos"][g] for e in lista if g in (e.get("grupos") or {})]
    return (sum(v) / len(v)) if v else None


def sugerir(cfg, base):
    """Sugestão de pesos a partir das SUAS decisões (a última de cada candidato vale)."""
    eventos = ler(base)["eventos"]
    ultima = {}
    for e in eventos:
        if e.get("acao") in ("aprovado", "rejeitado", "sugerido") and not e.get("lote"):
            ultima[(e.get("projeto"), e.get("id"))] = e
    aprov = [e for e in ultima.values() if e["acao"] == "aprovado"]
    rejei = [e for e in ultima.values() if e["acao"] == "rejeitado"]
    ajustes = [e for e in eventos if e.get("acao") == "ajuste"]
    atual = {g: float(((cfg.get("selecao") or {}).get("pesos") or {}).get(g, 1.0)) for g in GRUPOS}
    res = {"aprovados": len(aprov), "rejeitados": len(rejei), "ajustes": len(ajustes), "atual": atual,
           "sugerido": dict(atual), "grupos": [], "ok": False, "dicas": []}
    if ajustes:
        di = sum(float(e.get("inicioDelta") or 0) for e in ajustes) / len(ajustes)
        df = sum(float(e.get("fimDelta") or 0) for e in ajustes) / len(ajustes)
        if abs(di) >= 0.5:
            res["dicas"].append(f"Nos {len(ajustes)} ajustes você {'atrasou' if di > 0 else 'adiantou'} o INÍCIO em "
                                f"{abs(di):.1f} s em média" + (" — os cortes começam com contexto demais." if di > 0 else "."))
        if abs(df) >= 0.5:
            res["dicas"].append(f"…e {'esticou' if df > 0 else 'encurtou'} o FIM em {abs(df):.1f} s em média.")
    if len(aprov) + len(rejei) < MIN_DECISOES or len(aprov) < MIN_LADO or len(rejei) < MIN_LADO:
        res["motivo"] = (f"ainda é pouco: {len(aprov)} aprovado(s) e {len(rejei)} rejeitado(s). Preciso de pelo menos "
                         f"{MIN_DECISOES} decisões suas, com {MIN_LADO} de cada lado (A aprova, R rejeita).")
        return res
    for g in GRUPOS:
        ma, mr = _media(aprov, g), _media(rejei, g)
        if ma is None or mr is None:
            continue
        diff = ma - mr
        novo = round(max(PESO_MIN, min(PESO_MAX, atual[g] * (1.0 + FORCA * diff))), 1)
        res["sugerido"][g] = novo
        if novo > atual[g]:
            txt = f"você aprova mais quando tem {ROTULO[g]} (média {ma:.2f} nos aprovados × {mr:.2f} nos rejeitados)"
        elif novo < atual[g]:
            txt = f"{ROTULO[g]} pesa menos para você ({ma:.2f} nos aprovados × {mr:.2f} nos rejeitados)"
        else:
            txt = f"{ROTULO[g]}: sem diferença clara ({ma:.2f} × {mr:.2f})"
        res["grupos"].append({"grupo": g, "rotulo": ROTULO[g], "aprovados": round(ma, 3), "rejeitados": round(mr, 3),
                              "atual": atual[g], "sugerido": novo, "explicacao": txt})
    res["ok"] = True
    return res


LAYOUT_ROTULO = {"foco": "foco no rosto", "duplo": "2 pessoas", "centro": "gameplay com zoom", "dividido": "gameplay dividida",
                 "inteiro": "gameplay inteira", "jogo": "gameplay + webcam", "react": "react", "tela": "tela + apresentador"}


def resumo(cfg, base):
    """Overhaul Etapa 6 — "Aprendido com você" ampliado: duração preferida, início/fim, layout, pesos.
    Cada item tem `aplicar` (o que muda se você clicar) — nada é aplicado sozinho."""
    eventos = ler(base)["eventos"]
    sug = sugerir(cfg, base)
    itens = []
    ultima = {}
    for e in eventos:
        if e.get("acao") in ("aprovado", "rejeitado") and not e.get("lote"):
            ultima[(e.get("projeto"), e.get("id"))] = e
    durs = sorted(float(e.get("duracao") or 0) for e in ultima.values() if e["acao"] == "aprovado" and e.get("duracao"))
    if len(durs) >= 5:
        q = lambda p: durs[min(len(durs) - 1, int(round(p * (len(durs) - 1))))]
        dmin, dmax = int(round(q(0.25))), int(round(q(0.75)))
        if dmax - dmin < 6:
            dmin, dmax = max(5, dmin - 3), dmax + 3
        itens.append({"icone": "brain", "texto": f"Prefere cortes de <b>{dmin} a {dmax} s</b>", "detalhe": f"em {len(durs)} aprovados",
                      "aplicar": {"duracao": [dmin, dmax]}})
    aj = [e for e in eventos if e.get("acao") == "ajuste"]
    if len(aj) >= 3:
        di = sum(float(e.get("inicioDelta") or 0) for e in aj) / len(aj)
        df = sum(float(e.get("fimDelta") or 0) for e in aj) / len(aj)
        if abs(di) >= 0.5:
            itens.append({"icone": "cut", "texto": f"Começa o corte <b>{abs(di):.1f} s {'mais tarde' if di > 0 else 'mais cedo'}</b> que o app",
                          "detalhe": f"em {len(aj)} ajustes" + (" · menos contexto antes do pico" if di > 0 else " · mais contexto antes do pico"),
                          "aplicar": {"contextoAcao": round(max(1.0, min(5.0, float((cfg.get('selecao') or {}).get('contextoAcao') or 2.5) - di)), 1)}})
        if abs(df) >= 0.5:
            itens.append({"icone": "cut", "texto": f"{'Estica' if df > 0 else 'Encurta'} o fim em <b>{abs(df):.1f} s</b>",
                          "detalhe": f"em {len(aj)} ajustes", "aplicar": None})
    lays = [e.get("layout") for e in eventos if e.get("acao") == "layout" and e.get("layout")]
    if len(lays) >= 3:
        top = max(set(lays), key=lays.count)
        if lays.count(top) / len(lays) >= 0.5:
            itens.append({"icone": "film", "texto": f"Escolhe o layout <b>{LAYOUT_ROTULO.get(top, top)}</b>",
                          "detalhe": f"{lays.count(top)} de {len(lays)} vezes que trocou", "aplicar": None})
    if sug.get("ok"):
        mud = [g for g in sug["grupos"] if g["sugerido"] != g["atual"]]
        if mud:
            g = max(mud, key=lambda x: abs(x["sugerido"] - x["atual"]))
            itens.append({"icone": "eye", "texto": f"Aprova mais com <b>{g['rotulo']}</b>" if g["sugerido"] > g["atual"]
                          else f"<b>{g['rotulo']}</b> pesa menos para você",
                          "detalhe": f"peso {g['atual']:.1f} → {g['sugerido']:.1f} sugerido", "aplicar": {"pesos": sug["sugerido"]}})
    return {"itens": itens, "aprovados": sug["aprovados"], "rejeitados": sug["rejeitados"], "ajustes": sug["ajustes"],
            "motivo": "" if itens else "Ainda é pouco: aprove (A), rejeite (R) e ajuste (E) alguns cortes que o app começa a aprender o seu gosto."}


def esquecer(base):
    """Apaga o histórico de decisões (guarda uma cópia .bak)."""
    import shutil
    c = _caminho(base)
    if os.path.exists(c):
        shutil.copyfile(c, c + ".bak")
        os.remove(c)
