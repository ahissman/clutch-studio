# -*- coding: utf-8 -*-
"""Música dos Shorts (GameClipOS — adianta parte das Etapas 7 e 9).

Parte 1 (este arquivo): de ONDE vem a música e a lista de músicas disponíveis.
  - fonte "pasta":   as músicas de uma pasta do PC (vazio = a pasta de músicas do app)
  - fonte "youtube": o usuário cola um link; o yt-dlp baixa SÓ o áudio para a pasta de músicas do app
As opções de mixagem (volume, abaixar na fala, volume do jogo, sincronia, saídas) ficam na config
`musica` e são usadas pela Parte 2 (render) e pela Parte 3 (batida).

Direitos autorais: música famosa num Short pode levar reivindicação (Content ID) — num Short de mais de
1 minuto isso BLOQUEIA o vídeo. Por isso a interface sempre avisa. Só stdlib."""
import os
import random
import re
import subprocess

from . import config, proc

EXTENSOES = (".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac", ".webm")
FONTES = ("pasta", "youtube")
ESCOLHAS = ("aleatoria", "fixa")
SINCRONIAS = ("auto", "sempre", "so_musica")
RE_LINK_YT = re.compile(r"^https?://(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", re.I)


def pasta_app(cfg=None):
    """Pasta de músicas do app (onde caem os downloads do YouTube): <pastaBase>/_musicas."""
    base = ((cfg or {}).get("avancado") or {}).get("pastaBase") or config.TRABALHO_PADRAO
    p = os.path.join(base, "_musicas")
    os.makedirs(p, exist_ok=True)
    return p


def pasta_da_fonte(cfg):
    m = (cfg or {}).get("musica") or {}
    if m.get("fonte") == "pasta" and str(m.get("pasta") or "").strip():
        return str(m["pasta"]).strip().strip("\"'")
    return pasta_app(cfg)


def duracao(caminho):
    try:
        return round(float(proc.duracao_midia(caminho) or 0), 1)
    except Exception:
        return 0.0


def listar(cfg):
    """Músicas da pasta escolhida: [{nome, caminho, duracao, tamanhoMB}] (ordem alfabética)."""
    pasta = pasta_da_fonte(cfg)
    saida = []
    if os.path.isdir(pasta):
        for nome in sorted(os.listdir(pasta), key=str.lower):
            caminho = os.path.join(pasta, nome)
            if os.path.isfile(caminho) and nome.lower().endswith(EXTENSOES):
                saida.append({"nome": nome, "caminho": caminho, "duracao": duracao(caminho),
                              "tamanhoMB": round(os.path.getsize(caminho) / 1048576, 1)})
    return {"pasta": pasta, "existe": os.path.isdir(pasta), "musicas": saida}


def caminho_seguro(cfg, nome):
    """Caminho de uma música da lista (só o nome, nunca um caminho de fora da pasta)."""
    nome = os.path.basename(str(nome or ""))
    caminho = os.path.join(pasta_da_fonte(cfg), nome)
    if not nome.lower().endswith(EXTENSOES) or not os.path.isfile(caminho):
        raise RuntimeError("música não encontrada: " + nome)
    return caminho


def baixar_link(cfg, link):
    """Baixa SÓ o áudio de um link do YouTube (m4a) para a pasta de músicas do app. Devolve o item da lista."""
    link = str(link or "").strip()
    if not RE_LINK_YT.match(link):
        raise RuntimeError("cole um link do YouTube (youtube.com/… ou youtu.be/…)")
    exe = proc.exe_ytdlp(cfg)
    if not exe:
        raise RuntimeError("yt-dlp não encontrado — use 'Instalar dependências'")
    pasta = pasta_app(cfg)
    marca = os.path.join(pasta, "_ultimo_download.txt")
    args = [exe, "--no-warnings", "--no-playlist", "-x", "--audio-format", "m4a", "--audio-quality", "0",
            "--restrict-filenames", "--max-filesize", "60M", "--match-filter", "duration < 900",
            "-o", os.path.join(pasta, "%(title).80s.%(ext)s"),
            "--print-to-file", "after_move:filepath", marca, link]
    cookies = proc.cookies_path(cfg)
    if cookies:
        args[1:1] = ["--cookies", cookies]
    try:
        r = subprocess.run(args, capture_output=True, timeout=600, creationflags=proc.FLAGS_SEM_JANELA)
    except subprocess.TimeoutExpired:
        raise RuntimeError("o download demorou demais (mais de 10 min)")
    caminho = ""
    try:
        with open(marca, encoding="utf-8", errors="replace") as f:
            linhas = [l.strip() for l in f if l.strip()]
        caminho = linhas[-1] if linhas else ""
        os.remove(marca)
    except OSError:
        pass
    if r.returncode != 0 or not caminho or not os.path.isfile(caminho):
        erro = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("não consegui baixar: " + ((erro[-1] if erro else "") or "o yt-dlp não gerou o arquivo")[:200]
                           + " (vídeo longo demais? o limite é 15 min)")
    nome = os.path.basename(caminho)
    return {"nome": nome, "caminho": caminho, "duracao": duracao(caminho),
            "tamanhoMB": round(os.path.getsize(caminho) / 1048576, 1)}


def escolher(cfg, semente=None):
    """A música que vai para um Short (Parte 2): a fixa escolhida ou uma aleatória da pasta. None = nenhuma."""
    m = (cfg or {}).get("musica") or {}
    if not m.get("ativa"):
        return None
    lista = listar(cfg)["musicas"]
    if not lista:
        return None
    if m.get("escolha") == "fixa" and m.get("arquivo"):
        for it in lista:
            if it["nome"] == os.path.basename(str(m["arquivo"])):
                return it
    return random.Random(semente).choice(lista)
