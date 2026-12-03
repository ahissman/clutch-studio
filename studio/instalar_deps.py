# -*- coding: utf-8 -*-
"""Instalação das dependências pesadas com 1 clique, pela própria UI (mesmo padrão
do instalar_voz.py do FacelessOS).

Cria `<pasta de trabalho raiz>/venv-cortes` com CPython **3.12** (regra do OpenCV:
4.x só tem wheel até o 3.12) e instala `opencv-python<5`, numpy, yt-dlp e, se
pedido, faster-whisper (+ download do modelo). O app em si continua stdlib: só
chama os scripts de `motor/` com o python desse venv. Progresso em `estado_deps`
(exposto no /api/estado) e log em instalacao-deps.log.

REGRA DA CASA: Python NUNCA descoberto executando `py`/`python` — só por disco.
"""
import os
import shutil
import subprocess
import sys
import threading

from . import config, proc

FLAGS_SEM_JANELA = 0x08000000 if os.name == "nt" else 0

_lock = threading.Lock()
estado_deps = {"status": "parado", "detalhe": ""}   # parado | instalando | concluido | erro


def _set(status, detalhe):
    with _lock:
        estado_deps["status"] = status
        estado_deps["detalhe"] = detalhe


def _rodar(args, log, timeout, env=None):
    log.write("$ " + " ".join(str(a) for a in args) + "\n")
    log.flush()
    r = subprocess.run(args, stdout=log, stderr=subprocess.STDOUT,
                       creationflags=FLAGS_SEM_JANELA, timeout=timeout, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"comando falhou (exit {r.returncode}): {os.path.basename(str(args[0]))} "
                           f"— veja instalacao-deps.log")


def _criar_venv(venv, log):
    uv = proc.exe_uv()
    if uv:
        _rodar([uv, "venv", "--seed", "--python", "3.12", venv], log, 900)
        return
    base = proc.python_base_312()
    if not base:
        raise RuntimeError("não achei um Python 3.12 nem o uv. Rode 'Instalar Clutch Studio.bat' "
                           "(instala o uv + Python 3.12) e clique de novo.")
    _rodar([base, "-m", "venv", venv], log, 600)


# CTranslate2 (motor do faster-whisper) so acha o cuBLAS/cuDNN se eles vierem
# destes wheels dentro do venv — o transcribe_local.py poe as pastas no PATH do processo.
PACOTES_GPU = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12"]


def _instalar_thread(com_whisper, com_gpu=False):
    raiz = config.TRABALHO_PADRAO
    venv = proc.venv_padrao()
    os.makedirs(raiz, exist_ok=True)
    log_path = os.path.join(raiz, "instalacao-deps.log")
    try:
        with open(log_path, "a", encoding="utf-8", errors="replace") as log:
            py = proc.python_venv_padrao()
            if not os.path.exists(py):
                _set("instalando", "1/4 criando o ambiente Python 3.12 (venv-cortes)…")
                _criar_venv(venv, log)
            if not os.path.exists(py):
                raise RuntimeError("o venv foi criado mas o python.exe não apareceu em " + py)

            _set("instalando", "2/4 instalando OpenCV (<5) + numpy + yt-dlp (~150 MB)…")
            _rodar([py, "-m", "pip", "install", "--no-warn-script-location", "-U", "pip"], log, 600)
            _rodar([py, "-m", "pip", "install", "--no-warn-script-location", "-U",
                    "opencv-python<5", "numpy", "yt-dlp"], log, 1800)

            _set("instalando", "3/4 conferindo o OpenCV e a rede neural YuNet…")
            teste = ("import cv2, numpy, os, sys; "
                     "sys.exit(0 if hasattr(cv2, 'FaceDetectorYN_create') else 3)")
            _rodar([py, "-c", teste], log, 120)

            if com_whisper:
                _set("instalando", "4/4 instalando o faster-whisper e baixando o modelo (~460 MB)…")
                # av<19: o PyAV 19 removeu o `metadata_errors` que o faster-whisper 1.2.1 passa
                # para av.open() -> "TypeError: open() got an unexpected keyword argument"
                _rodar([py, "-m", "pip", "install", "--no-warn-script-location", "-U", "faster-whisper", "av<19"], log, 1800)
                if com_gpu and gpu_possivel():
                    _set("instalando", "4/4 instalando o suporte à placa NVIDIA (cuBLAS + cuDNN, ~700 MB)…")
                    try:
                        _rodar([py, "-m", "pip", "install", "--no-warn-script-location", "-U", *PACOTES_GPU],
                               log, 2400)
                    except Exception as e:   # sem GPU/sem espaço: o Whisper ainda roda em CPU
                        log.write(f"[aviso] suporte a GPU não instalado ({e}); o Whisper vai rodar em CPU\n")
                env = dict(os.environ)
                env["CORTES_BASE"] = raiz
                env["CORTES_MODELOS"] = os.path.join(raiz, "modelos-whisper")
                env["CORTES_WHISPER_MODELO"] = "small"
                try:
                    _rodar([py, os.path.join(config.RAIZ, "motor", "transcribe_local.py"), "preparar"],
                           log, 3600, env=env)
                except Exception as e:  # sem internet agora: baixa na 1ª transcrição
                    log.write(f"[aviso] modelo não baixado agora ({e}); baixa na 1ª transcrição local\n")
            else:
                _set("instalando", "4/4 finalizando…")

        # preenche o canal ativo (os demais canais detectam o venv sozinhos)
        cfg = config.carregar()
        if cfg.get("_id"):
            cfg["motor"]["python"] = proc.python_venv_padrao()
            config.salvar(cfg)
        _set("concluido", "dependências instaladas ✅ (venv-cortes pronto"
             + (" · Whisper local ok" if com_whisper else "") + ")")
    except subprocess.TimeoutExpired:
        _set("erro", "a instalação estourou o tempo limite — confira a internet e clique de novo (ela continua de onde parou)")
    except Exception as e:
        _set("erro", f"{e} — clique de novo para retomar (log: instalacao-deps.log em {raiz})")


def iniciar(com_whisper=False, com_gpu=False):
    with _lock:
        if estado_deps["status"] == "instalando":
            return False
        estado_deps["status"] = "instalando"
        estado_deps["detalhe"] = "preparando…"
    threading.Thread(target=_instalar_thread, args=(bool(com_whisper), bool(com_gpu)),
                     daemon=True).start()
    return True


def ja_instalado(cfg):
    return bool(proc.python_motor(cfg))


def gpu_possivel():
    """macOS não tem CUDA (o CTranslate2 não usa Metal): lá o Whisper é sempre CPU."""
    return sys.platform != "darwin"


def tem_whisper_gpu(cfg):
    """cuBLAS/cuDNN dentro do venv = o Whisper local pode usar a placa NVIDIA."""
    site = proc.site_packages(cfg=cfg)
    if not site or not gpu_possivel():
        return False
    nvidia = os.path.join(site, "nvidia")
    if not os.path.isdir(nvidia):
        return False
    try:      # Windows: <pacote>/bin · Linux: <pacote>/lib
        return any(os.path.isdir(os.path.join(nvidia, d, sub))
                   for d in os.listdir(nvidia) for sub in ("bin", "lib"))
    except OSError:
        return False


def tem_whisper_local(cfg):
    site = proc.site_packages(cfg=cfg)
    if site and os.path.isdir(os.path.join(site, "faster_whisper")):
        return True
    py = proc.python_motor(cfg)
    if not py:
        return False
    # venv fora do padrão (ex.: Python do produto n8n): procura ao lado do executável
    for pasta in (os.path.join(os.path.dirname(py), "Lib", "site-packages"),
                  os.path.join(os.path.dirname(py), "..", "Lib", "site-packages")):
        if os.path.isdir(os.path.join(pasta, "faster_whisper")):
            return True
    return False
