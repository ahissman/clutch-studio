# -*- coding: utf-8 -*-
"""HTTP com a stdlib (urllib): JSON, download em arquivo e multipart, com os
mesmos retries do template n8n (3x, 5s) e timeouts por tipo de chamada."""
import json
import os
import time
import urllib.error
import urllib.request
import uuid

from . import estado

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ClutchStudio/2.0"


def _com_ua(headers):
    return {"User-Agent": USER_AGENT, **(headers or {})}


class ErroApi(Exception):
    pass


def _erro_legivel(exc, url):
    if isinstance(exc, urllib.error.HTTPError):
        try:
            corpo = exc.read(500).decode("utf-8", "replace")
        except Exception:
            corpo = ""
        return f"HTTP {exc.code} em {url.split('?')[0]}: {corpo[:300]}"
    return f"{type(exc).__name__} em {url.split('?')[0]}: {exc}"


def _tentar(fn, url, tentativas, espera):
    ultimo = None
    for i in range(1, tentativas + 1):
        estado.checar_cancelado()
        try:
            return fn()
        except estado.Cancelado:
            raise
        except Exception as e:  # rede/HTTP — mesma política do n8n: retry com espera fixa
            ultimo = _erro_legivel(e, url)
            if i < tentativas:
                estado.log(f"tentativa {i}/{tentativas} falhou ({ultimo}) — aguardando {espera}s", "aviso")
                time.sleep(espera)
    raise ErroApi(ultimo)


def http_json(url, metodo="GET", corpo=None, headers=None, timeout=60, tentativas=3, espera=5):
    def chamada():
        dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
        h = _com_ua({"Content-Type": "application/json", **(headers or {})})
        if dados is None:
            h.pop("Content-Type", None)
        req = urllib.request.Request(url, data=dados, headers=h, method=metodo)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    return _tentar(chamada, url, tentativas, espera)


def http_form(url, campos, headers=None, timeout=60, tentativas=3, espera=5):
    """POST application/x-www-form-urlencoded (token OAuth)."""
    import urllib.parse
    def chamada():
        dados = urllib.parse.urlencode(campos).encode("utf-8")
        req = urllib.request.Request(url, data=dados, method="POST",
                                     headers=_com_ua({"Content-Type": "application/x-www-form-urlencoded",
                                                      **(headers or {})}))
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    return _tentar(chamada, url, tentativas, espera)


def baixar_arquivo(url, destino, headers=None, timeout=600, tentativas=3, espera=5):
    """Baixa em streaming para `destino` (via .part + rename: nunca deixa arquivo pela metade)."""
    def chamada():
        req = urllib.request.Request(url, headers=_com_ua(headers))
        parcial = destino + ".part"
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(parcial, "wb") as f:
            while True:
                estado.checar_cancelado()
                bloco = resp.read(256 * 1024)
                if not bloco:
                    break
                f.write(bloco)
        os.replace(parcial, destino)
        return destino
    return _tentar(chamada, url, tentativas, espera)


def http_multipart(url, campos, arquivo_campo, arquivo_nome, arquivo_bytes,
                   arquivo_mime="application/octet-stream", headers=None,
                   timeout=600, tentativas=3, espera=5):
    """POST multipart/form-data montado à mão (Whisper)."""
    def chamada():
        limite = "----ClutchStudio" + uuid.uuid4().hex
        partes = []
        for nome, valor in campos.items():
            # lista = campo repetido (ex.: timestamp_granularities[] = segment E word)
            for v in (valor if isinstance(valor, (list, tuple)) else [valor]):
                partes.append(
                    f"--{limite}\r\nContent-Disposition: form-data; name=\"{nome}\"\r\n\r\n{v}\r\n".encode("utf-8"))
        partes.append(
            (f"--{limite}\r\nContent-Disposition: form-data; name=\"{arquivo_campo}\"; "
             f"filename=\"{arquivo_nome}\"\r\nContent-Type: {arquivo_mime}\r\n\r\n").encode("utf-8"))
        partes.append(arquivo_bytes)
        partes.append(f"\r\n--{limite}--\r\n".encode("utf-8"))
        corpo = b"".join(partes)
        req = urllib.request.Request(url, data=corpo, method="POST",
                                     headers=_com_ua({"Content-Type": f"multipart/form-data; boundary={limite}",
                                                      **(headers or {})}))
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    return _tentar(chamada, url, tentativas, espera)


def http_bruto(url, metodo="GET", corpo_bytes=None, headers=None, timeout=120):
    """Uma chamada crua SEM retry (upload do YouTube: retry duplicaria o vídeo).
    Retorna (status, headers_resposta, corpo_bytes). HTTPError vira resultado normal
    (o resumable usa 308 como resposta válida)."""
    req = urllib.request.Request(url, data=corpo_bytes, headers=_com_ua(headers), method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
