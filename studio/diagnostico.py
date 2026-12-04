"""Relatar problema: junta num .txt o que ajuda a achar um erro — SEM segredos.

Ideia vista no NeonClipping/reelsaw; código próprio. Vai: versão, sistema, checagem do sistema, a config do canal
sem chaves/tokens/cookies/e-mail, e o fim dos logs das últimas execuções. Nada é enviado: o arquivo fica em
<pastaBase>/_diagnostico/ e você decide para quem mandar.
"""
import datetime as dt
import json
import os
import platform
import re
import sys

SEGREDO = re.compile(r"(token|chave|key|secret|senha|password|cookie|client|refresh|email|e-mail|oauth|api)", re.I)
RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
RE_LONGO = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")       # cara de chave/token


def _limpar(obj):
    if isinstance(obj, dict):
        return {k: ("•••" if SEGREDO.search(str(k)) and v not in ("", None, False, [], {}) else _limpar(v))
                for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, list):
        return [_limpar(x) for x in obj]
    if isinstance(obj, str):
        return RE_LONGO.sub("•••", RE_EMAIL.sub("•••@•••", obj))
    return obj


def _rabo(caminho, n):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.readlines()[-n:]
    except OSError:
        return []


def gerar(cfg):
    from . import VERSAO, sistema
    base = cfg["avancado"]["pastaBase"]
    linhas = [f"Clutch Studio {VERSAO} — diagnóstico de {dt.datetime.now():%d/%m/%Y %H:%M}",
              f"Sistema: {platform.platform()} · Python {sys.version.split()[0]}", ""]
    try:
        linhas.append("== Checagem do sistema ==")
        for it in sistema.checar(cfg):
            linhas.append(f"[{it['estado']}] {it['nome']}: {it['detalhe']}")
    except Exception as e:
        linhas.append(f"(checagem falhou: {e})")
    linhas += ["", "== Config do canal (sem segredos) ==", json.dumps(_limpar(cfg), ensure_ascii=False, indent=1)[:20000]]
    execs = []
    try:
        execs = sorted([n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n)) and not n.startswith("_")
                        and os.path.exists(os.path.join(base, n, "execucao.log"))], reverse=True)[:2]
    except OSError:
        pass
    for n in execs:
        linhas += ["", f"== Fim do log: {n} =="] + [RE_EMAIL.sub("•••@•••", l.rstrip("\n"))
                                                     for l in _rabo(os.path.join(base, n, "execucao.log"), 150)]
        cmd = _rabo(os.path.join(base, n, "comandos.log"), 30)
        if cmd:
            linhas += [f"-- comandos.log (fim) --"] + [l.rstrip("\n")[:600] for l in cmd]
    pasta = os.path.join(base, "_diagnostico")
    os.makedirs(pasta, exist_ok=True)
    caminho = os.path.join(pasta, f"diagnostico_{dt.datetime.now():%Y-%m-%d_%H%M%S}.txt")
    with open(caminho, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")
    return caminho
