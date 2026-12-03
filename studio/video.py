# -*- coding: utf-8 -*-
"""Definição e obtenção do vídeo de origem — porte dos nós `extrai-id-manual`,
`busca-video-manual`, `busca-pelo-video`, `define-video` e `baixa-video`.

Fonte ÚNICA do vídeo: {videoId, videoTitle, tipo (youtube|arquivo), manual, fonte}.
Dados do yt-dlp passam por ARQUIVO (`--print-to-file`), nunca por stdout."""
import os
import shutil

from . import encoder, estado, fila, proc, youtube

DURACAO_FAIXA = {"curto": (0, 240), "medio": (240, 1200), "longo": (1200, 10 ** 9)}


def _ytdlp_base(cfg):
    exe = proc.exe_ytdlp(cfg)
    if not exe:
        raise RuntimeError("yt-dlp não encontrado — use 'Instalar dependências' (ou instale via winget).")
    args = [exe, "--no-warnings", "--no-playlist"]
    cookies = proc.cookies_path(cfg)
    if cookies:
        args += ["--cookies", cookies]
    if proc.exe_deno():
        args += ["--js-runtimes", "deno", "--remote-components", "ejs:github"]
    return args


def _ler_linhas(caminho):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return [l.rstrip("\r\n") for l in f.readlines() if l.strip()]
    finally:
        try:
            os.remove(caminho)
        except OSError:
            pass


def titulo_youtube(cfg, video_id, pasta_tmp):
    """Título do vídeo colado: API (se conectado, como o `busca-video-manual`) ou yt-dlp."""
    if youtube.conectado(cfg):
        try:
            info = youtube.info_video(cfg, video_id)
            if info and info.get("videoTitle"):
                return info["videoTitle"]
        except estado.Cancelado:
            raise
        except Exception as e:
            estado.log(f"API do YouTube não respondeu o título ({e}) — tentando pelo yt-dlp", "aviso")
    saida = os.path.join(pasta_tmp, f"info_{video_id}.txt")
    try:
        proc.rodar(_ytdlp_base(cfg) + ["--skip-download", "--print-to-file", "%(title)s", saida,
                                       f"https://www.youtube.com/watch?v={video_id}"], timeout=120)
        linhas = _ler_linhas(saida)
        if linhas:
            return linhas[0]
    except estado.Cancelado:
        raise
    except Exception as e:
        estado.log(f"não consegui ler o título pelo yt-dlp ({e}) — seguindo com o ID", "aviso")
    return video_id


def buscar_mais_recente(cfg, pasta_tmp):
    """`busca-pelo-video`: vídeo mais recente do canal (filtro de duração). API quando
    conectado; senão listagem do canal pelo yt-dlp. None = nada encontrado."""
    channel_id = str(cfg["canal"].get("channelId") or "").strip()
    if not channel_id:
        return None
    duracao = str(cfg["canal"].get("tipoVideoCanal") or "qualquer").lower()
    if youtube.conectado(cfg):
        return youtube.buscar_ultimo_video(cfg, channel_id, duracao)
    saida = os.path.join(pasta_tmp, "canal_ultimos.txt")
    url = (f"https://www.youtube.com/channel/{channel_id}/videos" if channel_id.startswith("UC")
           else f"https://www.youtube.com/{channel_id}/videos")
    proc.rodar(_ytdlp_base(cfg)[:1] + ["--no-warnings", "--flat-playlist", "--playlist-end", "8",
                                       "--print-to-file", "%(id)s\t%(duration)s\t%(title)s", saida, url],
               timeout=180)
    for linha in _ler_linhas(saida):
        partes = linha.split("\t", 2)
        if len(partes) < 3 or not fila.RE_ID.match(partes[0]):
            continue
        try:
            dur = float(partes[1])
        except ValueError:
            dur = 0.0
        faixa = DURACAO_FAIXA.get(duracao)
        if faixa and dur and not (faixa[0] <= dur < faixa[1]):
            continue
        return {"videoId": partes[0], "videoTitle": partes[2]}
    return None


def baixar(cfg, pasta, video_id, detalhe_cb=None):
    """`baixa-video`: yt-dlp ≤1440p mp4+m4a, retry 5× 5 s, `if exist` = checkpoint."""
    import time
    destino = os.path.join(pasta, f"video_{video_id}.mp4")
    if os.path.exists(destino) and os.path.getsize(destino) > 0:
        return destino
    args = _ytdlp_base(cfg) + [
        "-f", "bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/mp4",
        "--merge-output-format", "mp4",
        "-o", destino, f"https://www.youtube.com/watch?v={video_id}"]
    ultimo = None
    for tentativa in range(1, 6):
        try:
            if detalhe_cb:
                detalhe_cb(f"yt-dlp baixando (tentativa {tentativa}/5)…")
            proc.rodar(args, log_arquivo=os.path.join(pasta, "comandos.log"), timeout=3 * 3600)
            if os.path.exists(destino) and os.path.getsize(destino) > 0:
                return destino
            ultimo = RuntimeError("yt-dlp terminou sem gerar o arquivo")
        except estado.Cancelado:
            raise
        except Exception as e:
            ultimo = e
        if tentativa < 5:
            estado.log(f"download: tentativa {tentativa}/5 falhou ({str(ultimo)[-300:]}) — aguardando 5s", "aviso")
            time.sleep(5)
    raise RuntimeError("download falhou 5 vezes — 90% dos casos é cookies.txt vencido "
                       f"(exporte de novo). Último erro: {str(ultimo)[-300:]}")


def importar_arquivo(pasta, video_id, origem):
    """Arquivo local: .mp4 vira hardlink/cópia de video_<id>.mp4; outros formatos
    (mkv/mov/webm…) são remuxados sem reencodar (fallback: reencode h264)."""
    destino = os.path.join(pasta, f"video_{video_id}.mp4")
    if os.path.exists(destino) and os.path.getsize(destino) > 0:
        return destino
    if not os.path.isfile(origem):
        raise RuntimeError("arquivo não encontrado: " + origem)
    if origem.lower().endswith(".mp4"):
        try:
            os.link(origem, destino)
        except OSError:
            shutil.copyfile(origem, destino)
        return destino
    log = os.path.join(pasta, "comandos.log")
    try:
        # -map 0:v:0 -map 0:a?: mantém TODAS as faixas de áudio do OBS (sem isso o ffmpeg só copia a 1ª)
        proc.rodar(["ffmpeg", "-y", "-v", "error", "-i", origem, "-map", "0:v:0", "-map", "0:a?", "-c", "copy",
                    "-movflags", "+faststart", destino],
                   log_arquivo=log, timeout=3600)
    except estado.Cancelado:
        raise
    except Exception:
        estado.log("não deu para converter sem reencodar — reencodando em h264 (demora mais)", "aviso")
        encoder.rodar_ffmpeg(None, lambda va: ["ffmpeg", "-y", "-v", "error", "-i", origem, "-map", "0:v:0",
                                               "-map", "0:a?", *va, "-pix_fmt", "yuv420p",
                                               "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", destino],
                             log_arquivo=log, timeout=6 * 3600)
    if not os.path.exists(destino) or os.path.getsize(destino) == 0:
        raise RuntimeError("não consegui importar o arquivo de vídeo")
    return destino
