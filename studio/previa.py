# -*- coding: utf-8 -*-
"""Quadro (foto) do vídeo do usuário para a prévia da legenda no celular (Etapa 7 do redesenho).

Usa o vídeo escolhido no passo 1; sem ele, o vídeo mais recente que o app já baixou/cortou.
O ffmpeg tira 1 quadro em `pos` (0–1 da duração), reduzido para 720 px, guardado em <pastaBase>/_previa/."""
import glob
import hashlib
import os
import subprocess

from . import proc

EXT = (".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi")


def _mais_recente(base):
    achados = []
    for padrao in ("*/video_*.mp4", "*/*.mp4"):
        for a in glob.glob(os.path.join(base, padrao)):
            nome = os.path.basename(os.path.dirname(a))
            if not nome.startswith("_") and os.path.getsize(a) > 1_000_000:
                achados.append(a)
        if achados:
            break
    return max(achados, key=os.path.getmtime) if achados else None


def quadro(cfg, arquivo="", pos=0.35):
    base = cfg["avancado"]["pastaBase"]
    arq = arquivo if arquivo and os.path.isfile(arquivo) and arquivo.lower().endswith(EXT) else _mais_recente(base)
    if not arq:
        return None
    pos = max(0.02, min(0.95, float(pos or 0.35)))
    pasta = os.path.join(base, "_previa")
    os.makedirs(pasta, exist_ok=True)
    chave = hashlib.md5(f"{os.path.abspath(arq)}|{os.path.getmtime(arq)}|{pos:.2f}".encode("utf-8")).hexdigest()[:16]
    saida = os.path.join(pasta, f"{chave}.jpg")
    if os.path.isfile(saida):
        return saida
    dur = proc.duracao_midia(arq) or 60
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{dur * pos:.2f}", "-i", arq,
                    "-frames:v", "1", "-vf", "scale=-2:720", "-q:v", "4", saida],
                   capture_output=True, timeout=60, creationflags=proc.FLAGS_SEM_JANELA)
    return saida if os.path.isfile(saida) else None
