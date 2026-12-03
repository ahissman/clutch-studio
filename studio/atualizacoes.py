# -*- coding: utf-8 -*-
"""Verificação de atualizações das dependências do motor, na abertura do app.

POR QUE existe (pedido do usuário, 2026-09-11): o yt-dlp quebra sozinho quando o
YouTube muda alguma coisa — quem fica com a versão velha simplesmente para de
baixar vídeo. O app olha uma vez por dia se saiu versão nova, avisa no topo e
atualiza com 1 clique. E, porque atualização também pode quebrar, ele guarda a
versão anterior de cada pacote e oferece **voltar** para ela.

REGRAS DA CASA respeitadas aqui:
- versão instalada lida do DISCO (`*.dist-info` no site-packages), nunca de stdout;
- nada de `python` do PATH: o pip roda com o python do venv do motor;
- só stdlib (urllib para o PyPI).
"""
import datetime as dt
import json
import os
import re
import subprocess
import threading

from . import config, proc

FLAGS_SEM_JANELA = 0x08000000 if os.name == "nt" else 0
ARQ = "atualizacoes.json"
INTERVALO_HORAS = 20          # uma olhada por dia, na prática
TIMEOUT_REDE = 8

# pacotes acompanhados: nome no PyPI -> como mostrar e o limite da família
# `maximo`: maior versão MAIOR permitida (o OpenCV 4.x é o único com YuNet; 5.x quebraria)
PACOTES = {
    "yt-dlp": {
        "rotulo": "yt-dlp (download do YouTube)",
        "porque": "o YouTube muda com frequência — versão velha para de baixar",
        "critico": True,
        "maximo": None,
    },
    "faster-whisper": {
        "rotulo": "faster-whisper (transcrição no PC)",
        "porque": "correções de precisão e de uso da placa de vídeo",
        "critico": False,
        "maximo": None,
    },
    "opencv-python": {
        "rotulo": "OpenCV (enquadramento e rostos)",
        "porque": "correções do detector de rosto",
        "critico": False,
        "maximo": 5,
    },
}

_lock = threading.Lock()
_ultimo = {"verificadoEm": None, "itens": [], "erro": ""}
estado_update = {"status": "parado", "detalhe": "", "pacote": ""}   # parado|rodando|concluido|erro


# ------------------------------------------------------------------ disco
def _site_packages(cfg=None):
    return proc.site_packages(cfg=cfg)


def versao_instalada(nome, cfg=None, site=None):
    """Lê a versão do `<dist>-<versao>.dist-info` — puro sistema de arquivos."""
    site = site or _site_packages(cfg)
    if not site:
        return ""
    alvo = nome.replace("-", "_").lower()
    melhor = ""
    try:
        for item in os.listdir(site):
            if not item.endswith(".dist-info"):
                continue
            corpo = item[: -len(".dist-info")]
            if "-" not in corpo:
                continue
            dist, _, versao = corpo.rpartition("-")
            if dist.replace("-", "_").lower() == alvo:
                melhor = versao
    except OSError:
        return ""
    return melhor


def _tupla(v):
    return tuple(int(p) for p in re.findall(r"\d+", str(v or ""))[:4]) or (0,)


def mais_nova(instalada, candidata):
    if not instalada or not candidata:
        return False
    return _tupla(candidata) > _tupla(instalada)


# ------------------------------------------------------------------ PyPI
def _ultima_pypi(nome, maximo=None):
    """Última versão publicada. `maximo` = corta a família (OpenCV < 5)."""
    import urllib.request
    url = f"https://pypi.org/pypi/{nome}/json"
    req = urllib.request.Request(url, headers={"User-Agent": "Clutch Studio"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_REDE) as r:
        dados = json.loads(r.read().decode("utf-8"))
    versao = str((dados.get("info") or {}).get("version") or "")
    if maximo is None or _tupla(versao)[0] < int(maximo):
        return versao
    # a família nova quebraria (ex.: OpenCV 5 não tem o YuNet): maior estável abaixo do teto
    estaveis = [v for v in (dados.get("releases") or {})
                if re.fullmatch(r"\d+(\.\d+)*", str(v)) and _tupla(v)[0] < int(maximo)]
    return max(estaveis, key=_tupla) if estaveis else versao


# ------------------------------------------------------------------ cache em disco
def _arq(cfg=None):
    return os.path.join(config.TRABALHO_PADRAO, ARQ)


def _ler_cache(cfg=None):
    try:
        with open(_arq(cfg), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _gravar_cache(dados, cfg=None):
    try:
        os.makedirs(config.TRABALHO_PADRAO, exist_ok=True)
        with open(_arq(cfg), "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def _velho(quando):
    if not quando:
        return True
    try:
        d = dt.datetime.fromisoformat(str(quando))
    except ValueError:
        return True
    return (dt.datetime.now() - d).total_seconds() > INTERVALO_HORAS * 3600


# ------------------------------------------------------------------ verificação
def verificar(cfg=None, forcar=False):
    """Devolve {verificadoEm, itens[], erro}. Só vai à rede 1×/dia (ou com `forcar`).
    `itens` traz TODOS os pacotes instalados, com `atualizavel` marcando os atrasados."""
    cache = _ler_cache(cfg)
    site = _site_packages(cfg)
    if not site:
        saida = {"verificadoEm": cache.get("verificadoEm"), "itens": [],
                 "erro": "o motor (venv) ainda não está instalado",
                 "anteriores": cache.get("anteriores") or {}}
        with _lock:
            _ultimo.update(saida)
        return saida

    ultimas = dict(cache.get("ultimas") or {})
    erro = ""
    if forcar or _velho(cache.get("verificadoEm")):
        for nome, meta in PACOTES.items():
            if not versao_instalada(nome, site=site):
                continue
            try:
                ultimas[nome] = _ultima_pypi(nome, meta.get("maximo"))
            except Exception as e:      # sem internet / PyPI fora: mantém o que tinha
                erro = f"não consegui conferir agora ({str(e)[:80]})"
        quando = dt.datetime.now().isoformat(timespec="seconds")
    else:
        quando = cache.get("verificadoEm")

    itens, anteriores = [], dict(cache.get("anteriores") or {})
    for nome, meta in PACOTES.items():
        inst = versao_instalada(nome, site=site)
        if not inst:
            continue
        ult = str(ultimas.get(nome) or "")
        itens.append({
            "nome": nome, "rotulo": meta["rotulo"], "porque": meta["porque"],
            "critico": bool(meta["critico"]), "instalada": inst, "ultima": ult,
            "atualizavel": mais_nova(inst, ult),
            "anterior": anteriores.get(nome) or "",
        })
    itens.sort(key=lambda i: (not i["atualizavel"], not i["critico"], i["nome"]))
    _gravar_cache({"verificadoEm": quando, "ultimas": ultimas, "anteriores": anteriores}, cfg)
    saida = {"verificadoEm": quando, "itens": itens, "erro": erro,
             "atualizaveis": sum(1 for i in itens if i["atualizavel"]),
             "update": dict(estado_update)}
    with _lock:
        _ultimo.update({k: saida[k] for k in ("verificadoEm", "itens", "erro")})
    return saida


def resumo():
    """O que já foi verificado, SEM rede (entra no /api/estado)."""
    with _lock:
        itens = list(_ultimo.get("itens") or [])
        return {"verificadoEm": _ultimo.get("verificadoEm"), "erro": _ultimo.get("erro") or "",
                "atualizaveis": [i for i in itens if i.get("atualizavel")],
                "update": dict(estado_update)}


def verificar_em_segundo_plano(cfg=None, forcar=False):
    """Chamado na abertura do app: nunca atrasa o start nem derruba nada."""
    def alvo():
        try:
            verificar(cfg, forcar)
        except Exception:
            pass
    threading.Thread(target=alvo, daemon=True).start()


# ------------------------------------------------------------------ aplicar / voltar
def _set(status, detalhe, pacote=""):
    with _lock:
        estado_update.update({"status": status, "detalhe": detalhe, "pacote": pacote})


def _pip(cfg, spec, log_path):
    py = proc.python_motor(cfg)
    if not py:
        raise RuntimeError("o motor (venv) não está instalado")
    args = [py, "-m", "pip", "install", "--no-warn-script-location", "-U", spec]
    with open(log_path, "a", encoding="utf-8", errors="replace") as log:
        log.write(f"\n$ {' '.join(args)}\n")
        log.flush()
        r = subprocess.run(args, stdout=log, stderr=subprocess.STDOUT,
                           creationflags=FLAGS_SEM_JANELA, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"o pip falhou (exit {r.returncode}) — veja instalacao-deps.log")


def _thread_pip(cfg, nome, versao_alvo, voltando):
    log_path = os.path.join(config.TRABALHO_PADRAO, "instalacao-deps.log")
    antes = versao_instalada(nome, cfg)
    try:
        spec = f"{nome}=={versao_alvo}" if versao_alvo else nome
        _set("rodando", ("voltando para " if voltando else "atualizando para ") + (versao_alvo or "a última")
             + "…", nome)
        _pip(cfg, spec, log_path)
        depois = versao_instalada(nome, cfg)
        cache = _ler_cache(cfg)
        anteriores = dict(cache.get("anteriores") or {})
        if voltando:
            anteriores.pop(nome, None)
        elif antes and antes != depois:
            anteriores[nome] = antes      # guarda o plano B: "voltar para a anterior"
        cache["anteriores"] = anteriores
        _gravar_cache(cache, cfg)
        _set("concluido", f"{nome} {antes or '?'} → {depois or '?'} ✅"
             + ("" if voltando else " (dá para voltar para a anterior se quebrar)"), nome)
        verificar(cfg, forcar=True)
    except subprocess.TimeoutExpired:
        _set("erro", "demorou demais — confira a internet e tente de novo", nome)
    except Exception as e:
        _set("erro", f"{e}", nome)


def aplicar(cfg, nome):
    """Instala a última versão do pacote (thread; progresso em estado_update)."""
    if nome not in PACOTES:
        raise RuntimeError("pacote desconhecido: " + str(nome))
    with _lock:
        if estado_update["status"] == "rodando":
            raise RuntimeError("já tem uma atualização rodando")
        estado_update.update({"status": "rodando", "detalhe": "preparando…", "pacote": nome})
    ult = str((_ler_cache(cfg).get("ultimas") or {}).get(nome) or "")
    threading.Thread(target=_thread_pip, args=(cfg, nome, ult, False), daemon=True).start()
    return True


def reverter(cfg, nome):
    """Volta o pacote para a versão que estava antes da última atualização."""
    anterior = str((_ler_cache(cfg).get("anteriores") or {}).get(nome) or "")
    if not anterior:
        raise RuntimeError("não tenho versão anterior guardada para " + str(nome))
    with _lock:
        if estado_update["status"] == "rodando":
            raise RuntimeError("já tem uma atualização rodando")
        estado_update.update({"status": "rodando", "detalhe": "preparando…", "pacote": nome})
    threading.Thread(target=_thread_pip, args=(cfg, nome, anterior, True), daemon=True).start()
    return anterior
