# -*- coding: utf-8 -*-
"""Transcrição do vídeo inteiro (por blocos de 10 min) e das palavras de cada corte —
nuvem (whisper-1 da OpenAI) ou local (faster-whisper no venv-cortes).

Porte dos nós `extrai-audio`, `carrega-audio`, `transcreve-audio`, `transcreve-local`,
`organiza-transcricao`, `gerar-legenda`, `transcreve-clip`, `transcreve-clip-local`.
Os dois caminhos entregam o MESMO formato (o da API da OpenAI)."""
import glob
import json
import math
import os

from . import config, estado, proc
from .apis import http_multipart

MOTOR = os.path.join(config.RAIZ, "motor")


def extrair_audio(pasta, video_id):
    """`extrai-audio`: mp3 128k 22050 Hz em blocos de 600 s (limite de 25 MB da API)."""
    padrao = os.path.join(pasta, f"audio_{video_id}_%03d.mp3")
    proc.rodar(["ffmpeg", "-y", "-v", "error", "-i", os.path.join(pasta, f"video_{video_id}.mp4"),
                "-vn", "-acodec", "libmp3lame", "-ab", "128k", "-ar", "22050",
                "-f", "segment", "-segment_time", "600", "-reset_timestamps", "1", padrao],
               log_arquivo=os.path.join(pasta, "comandos.log"), timeout=3600)
    return blocos_audio(pasta, video_id)


def blocos_audio(pasta, video_id):
    return sorted(glob.glob(os.path.join(pasta, f"audio_{video_id}_*.mp3")))


def _whisper(chave, arquivo, idioma, granularidade, timeout):
    with open(arquivo, "rb") as f:
        dados = f.read()
    return http_multipart(
        "https://api.openai.com/v1/audio/transcriptions",
        campos={"model": "whisper-1", "response_format": "verbose_json",
                "language": idioma, "timestamp_granularities[]": granularidade},
        arquivo_campo="file", arquivo_nome=os.path.basename(arquivo), arquivo_bytes=dados,
        arquivo_mime="audio/mpeg" if arquivo.endswith(".mp3") else "audio/wav",
        headers={"Authorization": f"Bearer {chave}"},
        timeout=timeout, tentativas=3, espera=5)


def _env_local(cfg, pasta):
    env = dict(os.environ)
    env["CORTES_BASE"] = pasta
    env["CORTES_MODELOS"] = os.path.join(cfg["avancado"]["pastaBase"], "modelos-whisper")
    env["CORTES_WHISPER_MODELO"] = str(cfg["transcricao"].get("modeloLocal") or "small")
    env["CORTES_WHISPER_DEVICE"] = str(cfg["transcricao"].get("device") or "auto")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _python_local(cfg):
    py = proc.python_motor(cfg)
    if not py:
        raise RuntimeError("Whisper local precisa do venv-cortes — use 'Instalar dependências' "
                           "(ou troque a transcrição para nuvem).")
    return py


def _rodar_local(cfg, pasta, args, video_id, detalhe_cb):
    """transcribe_local.py com retry 3× 5 s (mesma política do nó) e progresso lido do
    progresso_whisper_<id>.txt (dado por ARQUIVO, nunca stdout)."""
    import time
    py = _python_local(cfg)
    progresso = os.path.join(pasta, f"progresso_whisper_{video_id}.txt")
    ultimo = None
    for tentativa in range(1, 4):
        try:
            proc.rodar_com_progresso([py, os.path.join(MOTOR, "transcribe_local.py")] + args,
                                     progresso, detalhe_cb, env=_env_local(cfg, pasta),
                                     log_arquivo=os.path.join(pasta, "comandos.log"), timeout=6 * 3600)
            return
        except estado.Cancelado:
            raise
        except Exception as e:
            ultimo = e
            if tentativa < 3:
                estado.log(f"whisper local: tentativa {tentativa}/3 falhou ({e}) — aguardando 5s", "aviso")
                time.sleep(5)
    raise RuntimeError(f"whisper local falhou 3 vezes: {ultimo}")


def transcrever_inteiro(cfg, pasta, video_id, detalhe_cb):
    """Devolve dict {text, segments, duration} unificado e grava transcricao_<id>.json."""
    destino = os.path.join(pasta, f"transcricao_{video_id}.json")
    idioma = str(cfg["canal"].get("idioma") or "pt")
    blocos = blocos_audio(pasta, video_id)
    if not blocos:
        raise RuntimeError("nenhum bloco de áudio — a extração de áudio falhou?")

    if cfg["transcricao"].get("modo") == "local":
        detalhe_cb("Whisper local: carregando modelo…")
        _rodar_local(cfg, pasta, ["inteiro", video_id, idioma], video_id, detalhe_cb)
        with open(destino, encoding="utf-8") as f:
            return json.load(f)

    chave = str(cfg["chaves"].get("openai") or "").strip()
    if not chave:
        raise RuntimeError("Preencha a chave da OpenAI nas Configurações (ou use o Whisper local).")
    # `organiza-transcricao`: soma os offsets pela DURAÇÃO real de cada bloco.
    # v1.2: pede segment E word na mesma chamada (as palavras alimentam o score).
    offset = 0.0
    segmentos, textos, palavras = [], [], []
    for i, mp3 in enumerate(blocos):
        detalhe_cb(f"nuvem: bloco {i + 1}/{len(blocos)} ({offset / 60:.0f} min prontos)")
        r = _whisper(chave, mp3, idioma, ["segment", "word"], timeout=600)
        segs = r.get("segments") or []
        for s in segs:
            segmentos.append({"start": round(float(s.get("start") or 0) + offset, 2),
                              "end": round(float(s.get("end") or 0) + offset, 2),
                              "text": str(s.get("text") or "")})
        for w in r.get("words") or []:
            palavras.append({"word": str(w.get("word") or ""), "start": round(float(w.get("start") or 0) + offset, 2),
                             "end": round(float(w.get("end") or 0) + offset, 2)})
        textos.append(str(r.get("text") or "").strip())
        dur = float(r.get("duration") or 0) or (float(segs[-1].get("end") or 0) if segs else 0.0)
        if not dur:
            dur = proc.duracao_midia(mp3)
        offset += dur
    saida = {"task": "transcribe", "language": idioma, "duration": round(offset, 2),
             "text": " ".join(t for t in textos if t), "segments": segmentos, "words": palavras}
    with open(destino, "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False)
    return saida


def organizar(transcricao):
    """`organiza-transcricao`: texto formatado "[Ns-Ms] fala" + totalBlocos pela duração."""
    linhas = []
    for seg in transcricao.get("segments") or []:
        ini = int(round(float(seg.get("start") or 0)))
        fim = int(round(float(seg.get("end") or 0)))
        linhas.append(f"[{ini}s-{fim}s] {str(seg.get('text') or '').strip()}")
    duracao = float(transcricao.get("duration") or 0)
    if not duracao and transcricao.get("segments"):
        duracao = float(transcricao["segments"][-1].get("end") or 0)
    return {
        "formattedTranscript": "\n".join(linhas) + "\n",
        "fullText": str(transcricao.get("text") or ""),
        "durationSeconds": int(round(duracao)),
        "totalBlocos": max(1, int(math.ceil(duracao / 600))) if duracao else 1,
    }


def extrair_wav_corte(pasta, video_id, indice, inicio, fim):
    """`gerar-legenda`: wav 16 kHz mono do trecho, para o Whisper palavra a palavra."""
    wav = os.path.join(pasta, f"clip_audio_{video_id}_{indice}.wav")
    proc.rodar(["ffmpeg", "-y", "-v", "error", "-ss", str(inicio), "-to", str(fim),
                "-i", os.path.join(pasta, f"video_{video_id}.mp4"),
                "-vn", "-ar", "16000", "-ac", "1", wav],
               log_arquivo=os.path.join(pasta, "comandos.log"), timeout=600)
    return wav


def palavras_corte(cfg, pasta, video_id, indice, detalhe_cb):
    """`transcreve-clip` / `transcreve-clip-local`: lista words [{word,start,end}]."""
    destino = os.path.join(pasta, f"words_{video_id}_{indice}.json")
    idioma = str(cfg["canal"].get("idioma") or "pt")
    if cfg["transcricao"].get("modo") == "local":
        _rodar_local(cfg, pasta, ["clipe", video_id, str(indice), idioma], video_id, detalhe_cb)
        with open(destino, encoding="utf-8") as f:
            return json.load(f).get("words") or []
    chave = str(cfg["chaves"].get("openai") or "").strip()
    wav = os.path.join(pasta, f"clip_audio_{video_id}_{indice}.wav")
    r = _whisper(chave, wav, idioma, "word", timeout=600)
    with open(destino, "w", encoding="utf-8") as f:
        json.dump({"task": "transcribe", "language": idioma, "text": r.get("text") or "",
                   "words": r.get("words") or []}, f, ensure_ascii=False)
    return r.get("words") or []
