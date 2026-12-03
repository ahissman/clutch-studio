# -*- coding: utf-8 -*-
"""YouTube por API oficial com OAuth2 de app instalado (loopback local).

Upload resumable SEM retry do insert (regra do produto: repetir o insert arrisca
Short duplicado); os BYTES podem ser retomados na MESMA sessão de upload. Também
faz a busca do vídeo mais recente do canal (`busca-pelo-video`) e a leitura do
vídeo colado (`busca-video-manual`)."""
import json
import os
import secrets
import time
import urllib.parse

from . import config, estado
from .apis import http_bruto, http_form, http_json

ESCOPOS = ("https://www.googleapis.com/auth/youtube.upload "
           "https://www.googleapis.com/auth/youtube.force-ssl "
           "https://www.googleapis.com/auth/youtube.readonly")
_state_pendente = [None]
CHUNK = 8 * 1024 * 1024  # múltiplo de 256 KiB, exigência da API
CUSTO_UPLOAD = 1600      # unidades da cota diária (10.000) por videos.insert


def url_autorizacao(cfg, porta):
    cid = str(cfg["youtube"].get("clientId") or "").strip()
    if not cid or not str(cfg["youtube"].get("clientSecret") or "").strip():
        raise RuntimeError("Preencha o Client ID e o Client Secret do Google primeiro (veja o README).")
    state = secrets.token_urlsafe(16)
    _state_pendente[0] = state
    params = {
        "client_id": cid,
        "redirect_uri": f"http://127.0.0.1:{porta}/oauth2/callback",
        "response_type": "code",
        "scope": ESCOPOS,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)


def trocar_code(cfg, code, state, porta):
    if not _state_pendente[0] or state != _state_pendente[0]:
        raise RuntimeError("state do OAuth não confere — tente conectar de novo")
    _state_pendente[0] = None
    resp = http_form("https://oauth2.googleapis.com/token", {
        "code": code,
        "client_id": cfg["youtube"]["clientId"].strip(),
        "client_secret": cfg["youtube"]["clientSecret"].strip(),
        "redirect_uri": f"http://127.0.0.1:{porta}/oauth2/callback",
        "grant_type": "authorization_code",
    }, tentativas=1)
    if "refresh_token" not in resp:
        raise RuntimeError("Google não devolveu refresh_token: " + str(resp)[:200])
    cfg["youtube"]["tokens"] = {
        "access_token": resp.get("access_token"),
        "refresh_token": resp["refresh_token"],
        "expiry": time.time() + int(resp.get("expires_in") or 3600) - 60,
    }
    config.salvar(cfg)


def conectado(cfg):
    return bool(((cfg.get("youtube") or {}).get("tokens") or {}).get("refresh_token"))


def access_token(cfg):
    tokens = (cfg.get("youtube") or {}).get("tokens") or {}
    if not tokens.get("refresh_token"):
        raise RuntimeError("YouTube não conectado — use o botão Conectar nas Configurações "
                           "(ou desligue a publicação).")
    if tokens.get("access_token") and time.time() < float(tokens.get("expiry") or 0):
        return tokens["access_token"]
    resp = http_form("https://oauth2.googleapis.com/token", {
        "client_id": cfg["youtube"]["clientId"].strip(),
        "client_secret": cfg["youtube"]["clientSecret"].strip(),
        "refresh_token": tokens["refresh_token"],
        "grant_type": "refresh_token",
    }, tentativas=3, espera=5)
    if "access_token" not in resp:
        raise RuntimeError("não consegui renovar o acesso ao YouTube (app Google 'Em teste' "
                           "desconecta a cada 7 dias — reconecte nas Configurações): " + str(resp)[:200])
    tokens["access_token"] = resp["access_token"]
    tokens["expiry"] = time.time() + int(resp.get("expires_in") or 3600) - 60
    cfg["youtube"]["tokens"] = tokens
    config.salvar(cfg)
    return tokens["access_token"]


DURACAO_API = {"qualquer": "any", "curto": "short", "medio": "medium", "longo": "long"}


def buscar_ultimo_video(cfg, channel_id, duracao):
    """`busca-pelo-video`: search?channelId&order=date&maxResults=1&type=video&videoDuration.
    Retry 3× 5 s. Retorna {videoId, videoTitle} ou None."""
    token = access_token(cfg)
    vd = DURACAO_API.get(str(duracao or "qualquer").lower(), "any")
    url = ("https://www.googleapis.com/youtube/v3/search?part=snippet,id&order=date&maxResults=1&type=video"
           f"&channelId={urllib.parse.quote(channel_id)}&videoDuration={vd}")
    r = http_json(url, headers={"Authorization": f"Bearer {token}"}, timeout=60, tentativas=3, espera=5)
    itens = r.get("items") or []
    if not itens:
        return None
    it = itens[0]
    return {"videoId": (it.get("id") or {}).get("videoId"),
            "videoTitle": (it.get("snippet") or {}).get("title") or ""}


def info_video(cfg, video_id):
    """`busca-video-manual`: videos?part=snippet&id=. Retorna {videoId, videoTitle} ou None."""
    token = access_token(cfg)
    r = http_json(f"https://www.googleapis.com/youtube/v3/videos?part=snippet&id={urllib.parse.quote(video_id)}",
                  headers={"Authorization": f"Bearer {token}"}, timeout=60, tentativas=3, espera=5)
    itens = r.get("items") or []
    if not itens:
        return None
    return {"videoId": itens[0].get("id"), "videoTitle": (itens[0].get("snippet") or {}).get("title") or ""}


def publicar(cfg, arquivo, titulo, descricao, tags, publish_at, detalhe_cb=None):
    """`Upload a video` / `publica-lote`: videos.insert resumable. Categoria do canal
    (27 = Educação no template), privado + publishAt, notifySubscribers=false,
    embeddable=false, license youtube. Retorna o videoId. SEM retry do insert."""
    token = access_token(cfg)
    corpo = {
        "snippet": {
            "title": str(titulo)[:100],
            "description": str(descricao)[:5000],
            "tags": list(tags or [])[:30],
            "categoryId": str(cfg["publicacao"].get("categoria") or "27"),
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at,
            "selfDeclaredMadeForKids": False,
            "embeddable": False,
            "license": "youtube",
        },
    }
    tamanho = os.path.getsize(arquivo)

    # 1) abre a sessão resumable — UMA vez, sem retry (duplicaria o vídeo)
    status, headers, corpo_resp = http_bruto(
        "https://www.googleapis.com/upload/youtube/v3/videos"
        "?uploadType=resumable&part=snippet,status&notifySubscribers=false",
        "POST", json.dumps(corpo).encode("utf-8"),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(tamanho)},
        timeout=120)
    if status not in (200, 201):
        raise RuntimeError(f"YouTube recusou o upload (HTTP {status}): "
                           + corpo_resp[:300].decode("utf-8", "replace"))
    sessao = {k.lower(): v for k, v in headers.items()}.get("location")
    if not sessao:
        raise RuntimeError("YouTube não devolveu a URL da sessão de upload")

    # 2) envia os bytes em blocos; retomada NA MESMA sessão é segura (não duplica)
    enviados = 0
    falhas_seguidas = 0
    with open(arquivo, "rb") as f:
        while enviados < tamanho:
            estado.checar_cancelado()
            f.seek(enviados)
            bloco = f.read(CHUNK)
            fim = enviados + len(bloco) - 1
            status, headers, corpo_resp = http_bruto(
                sessao, "PUT", bloco,
                {"Authorization": f"Bearer {access_token(cfg)}",
                 "Content-Length": str(len(bloco)),
                 "Content-Range": f"bytes {enviados}-{fim}/{tamanho}"},
                timeout=600)
            if status in (200, 201):
                resp = json.loads(corpo_resp.decode("utf-8"))
                return resp.get("id") or resp.get("uploadId")
            if status == 308:
                faixa = {k.lower(): v for k, v in headers.items()}.get("range", "")
                enviados = int(faixa.split("-")[1]) + 1 if "-" in faixa else fim + 1
                falhas_seguidas = 0
                if detalhe_cb:
                    detalhe_cb(f"enviando… {enviados * 100 // tamanho}%")
                continue
            falhas_seguidas += 1
            if status in (500, 502, 503, 504) and falhas_seguidas <= 3:
                estado.log(f"upload: HTTP {status}, retomando a mesma sessão em 5s", "aviso")
                time.sleep(5)
                st2, h2, _ = http_bruto(sessao, "PUT", b"",
                                        {"Authorization": f"Bearer {access_token(cfg)}",
                                         "Content-Range": f"bytes */{tamanho}"}, timeout=60)
                faixa = {k.lower(): v for k, v in h2.items()}.get("range", "")
                enviados = int(faixa.split("-")[1]) + 1 if "-" in faixa else 0
                continue
            raise RuntimeError(f"upload falhou (HTTP {status}): "
                               + corpo_resp[:300].decode("utf-8", "replace"))
    raise RuntimeError("upload terminou sem resposta de conclusão do YouTube")
