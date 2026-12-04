# -*- coding: utf-8 -*-
"""Estado vivo da execução (etapas + cortes + log) e distribuição para a UI (SSE)."""
import json
import os
import queue
import threading
import time

# Etapas do fluxo, na MESMA ordem do template n8n. As quatro do meio rodam
# por CORTE (o detalhe mostra "corte 2/5"); o checkpoint é por corte.
ETAPAS = [
    ("preparar",    "Preparar"),
    ("video",       "Definir o vídeo"),
    ("baixar",      "Baixar o vídeo"),
    ("audio",       "Extrair o áudio"),
    ("transcrever", "Transcrever"),
    ("analisar",    "Analisar sinais"),
    ("escolher",    "Ranquear candidatos"),
    ("aprovar",     "Aguardando aprovação"),
    ("enquadrar",   "Enquadrar no rosto"),
    ("renderizar",  "Recortar em 9:16"),
    ("legendar",    "Legenda"),
    ("finalizar",   "Finalizar o Short"),
    ("publicar",    "Publicar no YouTube"),
    ("fechar",      "Concluir"),
]

_lock = threading.RLock()
_clientes = []           # list[queue.Queue] — um por conexão SSE
_LOG_MAX = 800


def _novo_estado():
    return {
        "status": "parado",            # parado | rodando | aguardando | concluido | erro | cancelado
        "inicio": None,
        "fim": None,
        "pasta": None,
        "etapas": {eid: {"id": eid, "nome": nome, "status": "pendente", "detalhe": ""}
                   for eid, nome in ETAPAS},
        "resumo": {},                  # canal, canalId, fase, videoId, videoTitle, publishAt…
        "cortes": [],                  # [{index, titulo, status, detalhe, final, duracao, videoId}]
        "log": [],
        "erro": None,                  # Overhaul 8: {titulo, fazer, tecnico} quando a execução falha
    }


estado = _novo_estado()
cancelar_evento = threading.Event()
processo_atual = [None]   # Popen corrente (para matar no cancelamento)


def _snapshot():
    with _lock:
        return json.loads(json.dumps(estado))


def _emitir():
    snap = _snapshot()
    with _lock:
        mortos = []
        for q in _clientes:
            try:
                q.put_nowait(snap)
            except queue.Full:
                mortos.append(q)
        for q in mortos:
            _clientes.remove(q)


def assinar():
    q = queue.Queue(maxsize=50)
    with _lock:
        _clientes.append(q)
    q.put_nowait(_snapshot())
    return q


def desassinar(q):
    with _lock:
        if q in _clientes:
            _clientes.remove(q)


def log(msg, nivel="info"):
    linha = {"t": time.strftime("%H:%M:%S"), "nivel": nivel, "msg": str(msg)}
    with _lock:
        estado["log"].append(linha)
        del estado["log"][:-_LOG_MAX]
        pasta = estado.get("pasta")
    if pasta:
        try:
            with open(os.path.join(pasta, "execucao.log"), "a", encoding="utf-8") as f:
                f.write(f"[{linha['t']}] {nivel.upper()}: {linha['msg']}\n")
        except OSError:
            pass
    _emitir()


def etapa(eid, status=None, detalhe=None):
    with _lock:
        e = estado["etapas"][eid]
        if status:
            e["status"] = status
        if detalhe is not None:
            e["detalhe"] = str(detalhe)
    _emitir()


def resumo(**kv):
    with _lock:
        estado["resumo"].update(kv)
    _emitir()


def definir_cortes(lista):
    """Plano de cortes (do GPT ou do checkpoint) — a UI mostra a grade 9:16 ao vivo."""
    with _lock:
        estado["cortes"] = [dict(c) for c in lista]
    _emitir()


def corte(index, **kv):
    with _lock:
        for c in estado["cortes"]:
            if c.get("index") == index:
                c.update(kv)
                break
    _emitir()


def iniciar_execucao():
    global estado
    with _lock:
        estado = _novo_estado()
        estado["status"] = "rodando"
        estado["inicio"] = time.strftime("%Y-%m-%d %H:%M:%S")
    cancelar_evento.clear()
    _emitir()


def definir_erro(info):
    with _lock:
        estado["erro"] = info
    _emitir()


def terminar_execucao(status_final):
    with _lock:
        estado["status"] = status_final
        estado["fim"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _emitir()


def definir_pasta(pasta):
    with _lock:
        estado["pasta"] = pasta
    _emitir()


def rodando():
    with _lock:
        return estado["status"] == "rodando"


def checar_cancelado():
    if cancelar_evento.is_set():
        raise Cancelado()


class Cancelado(Exception):
    pass
