# -*- coding: utf-8 -*-
"""Memória do canal na pasta de trabalho (tudo JSON, escrita atômica):

- fila_videos.json      — vídeos esperando corte (entrada: URL do YouTube ou arquivo local)
- fila_posts.json       — Shorts prontos esperando publicação (estoque do MODO_PODCAST
                          + excedente da cota no modo normal); mesma semântica do
                          `fila_posts.json` do template: FIFO, item só sai depois do
                          upload OK
- historico_videos.json — IDs já cortados (últimos 200) — `verifica-historico`
- cota.json             — uploads feitos HOJE (1 upload = 1.600 de 10.000 unidades)
"""
import datetime as dt
import json
import os
import re
import threading
import uuid

_lock = threading.RLock()

RE_YOUTUBE = re.compile(r"(?:youtube\.com/(?:watch\?[^#\s]*v=|shorts/|live/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})")
RE_ID = re.compile(r"^([A-Za-z0-9_-]{11})$")


def extrair_id(url):
    """`extrai-id-manual`: aceita watch, youtu.be, shorts, live, embed e o ID puro."""
    url = str(url or "").strip()
    m = RE_YOUTUBE.search(url) or RE_ID.match(url)
    if not m:
        raise RuntimeError(f'URL do YouTube inválida: "{url}". Cole o link completo do vídeo '
                           "(ex.: https://www.youtube.com/watch?v=XXXXXXXXXXX).")
    return m.group(1)


def _ler(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, type(padrao)) else padrao
    except (OSError, json.JSONDecodeError):
        return padrao


def _gravar(caminho, dados):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.replace(tmp, caminho)


# ------------------------------------------------------------ fila de vídeos
def _arq_videos(base):
    return os.path.join(base, "fila_videos.json")


def videos(base):
    with _lock:
        return _ler(_arq_videos(base), [])


def adicionar_video(base, url=None, arquivo=None):
    with _lock:
        lista = videos(base)
        if arquivo:
            arquivo = str(arquivo).strip().strip('"')
            if not os.path.isfile(arquivo):
                raise RuntimeError("arquivo não encontrado: " + arquivo)
            if not arquivo.lower().endswith((".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi", ".mpg", ".mpeg", ".ts")):
                raise RuntimeError("escolha um arquivo de vídeo (mp4, mkv, mov, webm…)")
            if any(v.get("videoId") == id_de_arquivo(arquivo) for v in lista):
                raise RuntimeError("esse arquivo já está na fila")
            item = {"id": uuid.uuid4().hex[:10], "tipo": "arquivo", "arquivo": arquivo,
                    "videoId": id_de_arquivo(arquivo), "titulo": os.path.splitext(os.path.basename(arquivo))[0]}
        else:
            vid = extrair_id(url)
            if any(v.get("videoId") == vid for v in lista):
                raise RuntimeError("esse vídeo já está na fila")
            item = {"id": uuid.uuid4().hex[:10], "tipo": "youtube", "url": f"https://www.youtube.com/watch?v={vid}",
                    "videoId": vid, "titulo": ""}
        item["adicionadoEm"] = dt.datetime.now().isoformat(timespec="seconds")
        lista.append(item)
        _gravar(_arq_videos(base), lista)
        return item, len(lista)


def atualizar_titulo(base, item_id, titulo):
    with _lock:
        lista = videos(base)
        for v in lista:
            if v.get("id") == item_id:
                v["titulo"] = titulo
        _gravar(_arq_videos(base), lista)


def remover_video(base, item_id):
    with _lock:
        lista = [v for v in videos(base) if v.get("id") != item_id]
        _gravar(_arq_videos(base), lista)


def retirar_video(base, item_id=None):
    """Tira (e devolve) o item da fila: o de id dado, ou o PRIMEIRO. None se vazia."""
    with _lock:
        lista = videos(base)
        if not lista:
            return None
        idx = 0
        if item_id:
            idx = next((i for i, v in enumerate(lista) if v.get("id") == item_id), None)
            if idx is None:
                raise RuntimeError("esse item não está mais na fila")
        item = lista.pop(idx)
        _gravar(_arq_videos(base), lista)
        return item


def id_de_arquivo(caminho):
    """Id curto e estável para um arquivo local (nome + tamanho)."""
    import hashlib
    try:
        tam = os.path.getsize(caminho)
    except OSError:
        tam = 0
    h = hashlib.sha1((os.path.basename(caminho).lower() + str(tam)).encode("utf-8")).hexdigest()[:10]
    return "arq" + h


# ------------------------------------------------------------ histórico
def _arq_hist(base):
    return os.path.join(base, "historico_videos.json")


def historico(base):
    with _lock:
        return _ler(_arq_hist(base), [])


def ja_cortado(base, video_id):
    return video_id in historico(base)


def registrar_historico(base, video_id):
    """`monta-historico`: push + mantém os últimos 200."""
    with _lock:
        h = historico(base)
        if video_id not in h:
            h.append(video_id)
        _gravar(_arq_hist(base), h[-200:])


# ------------------------------------------------------------ fila de publicação
def _arq_posts(base):
    return os.path.join(base, "fila_posts.json")


def posts(base):
    with _lock:
        return _ler(_arq_posts(base), [])


def pendentes(base):
    return [p for p in posts(base) if (p.get("status") or "aguardando") == "aguardando"]


def enfileirar_posts(base, itens):
    """`monta-fila` (podcast) / excedente da cota: ACRESCENTA ao fim (a intenção
    documentada do produto: execução manual não mexe na fila existente)."""
    with _lock:
        lista = posts(base)
        existentes = {(p.get("exec"), p.get("clipIndex")) for p in lista}
        novos = 0
        for it in itens:
            if (it.get("exec"), it.get("clipIndex")) in existentes:
                continue
            it = dict(it)
            it.setdefault("id", uuid.uuid4().hex[:10])
            it.setdefault("status", "aguardando")
            it.setdefault("adicionadoEm", dt.datetime.now().isoformat(timespec="seconds"))
            lista.append(it)
            novos += 1
        _gravar(_arq_posts(base), lista)
        return novos


def id_do_post(base, exec_nome, clip_index):
    for p in posts(base):
        if p.get("exec") == exec_nome and p.get("clipIndex") == clip_index:
            return p.get("id")
    return None


def atualizar_post(base, post_id, **campos):
    with _lock:
        lista = posts(base)
        for p in lista:
            if p.get("id") == post_id:
                p.update(campos)
        _gravar(_arq_posts(base), lista)


def remover_post(base, post_id):
    with _lock:
        _gravar(_arq_posts(base), [p for p in posts(base) if p.get("id") != post_id])


def limpar_publicados(base, manter=50):
    """Publicados ficam visíveis (histórico curto) — só os últimos `manter`."""
    with _lock:
        lista = posts(base)
        pub = [p for p in lista if p.get("status") == "publicado"]
        if len(pub) > manter:
            apagar = {p.get("id") for p in pub[:-manter]}
            lista = [p for p in lista if p.get("id") not in apagar]
            _gravar(_arq_posts(base), lista)


# ------------------------------------------------------------ cota diária
def _arq_cota(base):
    return os.path.join(base, "cota.json")


def usados_hoje(base):
    with _lock:
        c = _ler(_arq_cota(base), {})
        return int(c.get("uploads") or 0) if c.get("dia") == dt.date.today().isoformat() else 0


def registrar_upload(base):
    with _lock:
        hoje = dt.date.today().isoformat()
        c = _ler(_arq_cota(base), {})
        n = int(c.get("uploads") or 0) if c.get("dia") == hoje else 0
        _gravar(_arq_cota(base), {"dia": hoje, "uploads": n + 1})
        return n + 1


def cota_restante(cfg, base):
    return max(0, int(cfg["publicacao"].get("porDia") or 5) - usados_hoje(base))


def previsao_dias(cfg, base):
    """Para a UI: em que dia cada Short pendente deve sair, dado o ritmo da cota."""
    por_dia = max(1, int(cfg["publicacao"].get("porDia") or 5))
    restante_hoje = cota_restante(cfg, base)
    saida = {}
    dia = dt.date.today()
    vaga = restante_hoje
    for p in pendentes(base):
        while vaga <= 0:
            dia = dia + dt.timedelta(days=1)
            vaga = por_dia
        saida[p.get("id")] = dia.isoformat()
        vaga -= 1
    return saida
