# -*- coding: utf-8 -*-
"""Transcrição do vídeo inteiro (por blocos de 10 min) e das palavras de cada corte —
sempre LOCAL (faster-whisper no venv-cortes). Clutch Studio: a transcrição na nuvem
(whisper-1 da OpenAI) foi removida — o Claude não transcreve áudio.

Porte dos nós `extrai-audio`, `carrega-audio`, `transcreve-audio`, `transcreve-local`,
`organiza-transcricao`, `gerar-legenda`, `transcreve-clip`, `transcreve-clip-local`.
A saída tem o mesmo formato do antigo whisper-1 (segments + words)."""
import glob
import json
import math
import os

from . import config, estado, proc
from . import faixas

MOTOR = os.path.join(config.RAIZ, "motor")


def extrair_audio(pasta, video_id):
    """`extrai-audio`: mp3 128k 22050 Hz em blocos de 600 s (limite de 25 MB da API)."""
    padrao = os.path.join(pasta, f"audio_{video_id}_%03d.mp3")
    # Clutch Studio: com faixas separadas, transcreve SÓ o microfone (sem o barulho do jogo)
    proc.rodar(["ffmpeg", "-y", "-v", "error", "-i", os.path.join(pasta, f"video_{video_id}.mp4"),
                *faixas.mapa_voz(pasta, video_id), "-vn", "-acodec", "libmp3lame", "-ab", "128k", "-ar", "22050",
                "-f", "segment", "-segment_time", "600", "-reset_timestamps", "1", padrao],
               log_arquivo=os.path.join(pasta, "comandos.log"), timeout=3600)
    return blocos_audio(pasta, video_id)


def blocos_audio(pasta, video_id):
    return sorted(glob.glob(os.path.join(pasta, f"audio_{video_id}_*.mp3")))



def _env_local(cfg, pasta):
    env = dict(os.environ)
    env["CORTES_BASE"] = pasta
    env["CORTES_MODELOS"] = os.path.join(cfg["avancado"]["pastaBase"], "modelos-whisper")
    env["CORTES_WHISPER_MODELO"] = str(cfg["transcricao"].get("modeloLocal") or "small")
    dev = str(cfg["transcricao"].get("device") or "auto")
    if dev == "cuda":   # o padrão é "cuda"; num PC sem placa NVIDIA o motor recusaria — usa o processador
        from . import instalacao
        if not instalacao.tem_nvidia():
            dev = "auto"
    env["CORTES_WHISPER_DEVICE"] = dev
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _python_local(cfg):
    py = proc.python_motor(cfg)
    if not py:
        raise RuntimeError("Whisper local precisa do venv-cortes — use 'Instalar dependências' "
                           "(botão nas Configurações).")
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

    detalhe_cb("Whisper local: carregando modelo…")
    _rodar_local(cfg, pasta, ["inteiro", video_id, idioma], video_id, detalhe_cb)
    with open(destino, encoding="utf-8") as f:
        return json.load(f)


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
                *faixas.mapa_voz(pasta, video_id), "-vn", "-ar", "16000", "-ac", "1", wav],
               log_arquivo=os.path.join(pasta, "comandos.log"), timeout=600)
    return wav


def palavras_corte(cfg, pasta, video_id, indice, detalhe_cb):
    """`transcreve-clip` / `transcreve-clip-local`: lista words [{word,start,end}]."""
    destino = os.path.join(pasta, f"words_{video_id}_{indice}.json")
    idioma = str(cfg["canal"].get("idioma") or "pt")
    _rodar_local(cfg, pasta, ["clipe", video_id, str(indice), idioma], video_id, detalhe_cb)
    with open(destino, encoding="utf-8") as f:
        return json.load(f).get("words") or []
