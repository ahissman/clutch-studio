# -*- coding: utf-8 -*-
"""Faixas de áudio do vídeo: qual é a VOZ (microfone) e qual é o JOGO (Clutch Studio, Etapa 3a).

O OBS pode gravar várias faixas de áudio. No PC do usuário (medido):
  faixa 1 = mistura (voz + jogo) · faixa 2 = microfone · faixa 3 = jogo · faixa 4 = muda.

Config do canal (`audio`):
  faixas    — "auto" (descobre sozinho) | "manual" (usa faixaVoz/faixaJogo) | "misturado" (ignora as faixas)
  faixaVoz  — número da faixa do microfone (1-based, como no OBS)
  faixaJogo — número da faixa do jogo

O resultado fica em `<pasta>/faixas_<videoId>.json` e é usado por:
  - transcricao.py  → transcreve SÓ a faixa da voz (sem o barulho do jogo)
  - analyze_audio.py → gritos/risadas na voz, impactos no jogo
O vídeo final continua com o áudio original (a 1ª faixa, que no OBS é a mistura).
Só stdlib."""
import json
import os
import subprocess

from . import config, estado, proc

MODOS = ("auto", "manual", "misturado")
MOTOR = os.path.join(config.RAIZ, "motor")


def _arquivo(pasta, vid):
    return os.path.join(pasta, f"faixas_{vid}.json")


def contar(video):
    """Quantas faixas de áudio o vídeo tem (0 se o ffprobe falhar)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                            "-of", "csv=p=0", video], capture_output=True, text=True, timeout=60,
                           creationflags=proc.FLAGS_SEM_JANELA)
        return len(r.stdout.split())
    except (OSError, subprocess.SubprocessError):
        return 0


def _detectar(cfg, video):
    py = proc.python_motor(cfg)
    if not py:
        raise RuntimeError("o motor (venv-cortes) não está instalado")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    r = subprocess.run([py, os.path.join(MOTOR, "faixas_audio.py"), video], capture_output=True, timeout=1800,
                       env=env, creationflags=proc.FLAGS_SEM_JANELA)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:200] or f"exit {r.returncode}")
    return json.loads(r.stdout.decode("utf-8"))


def resolver(cfg, pasta, vid):
    """Decide (uma vez por vídeo) quais faixas usar. Nunca lança: na dúvida, 'misturado'."""
    caminho = _arquivo(pasta, vid)
    if os.path.exists(caminho):
        try:
            with open(caminho, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    au = cfg.get("audio") or {}
    modo = au.get("faixas") if au.get("faixas") in MODOS else "auto"
    video = os.path.join(pasta, f"video_{vid}.mp4")
    total = contar(video)
    saida = {"modo": "misturado", "voz": None, "jogo": None, "total": total, "motivo": ""}
    if modo == "misturado":
        saida["motivo"] = "configurado para usar o áudio misturado"
    elif total < 2:
        saida["motivo"] = "o vídeo tem só uma faixa de áudio (voz e jogo juntos)"
    elif modo == "manual":
        voz, jogo = int(au.get("faixaVoz") or 0), int(au.get("faixaJogo") or 0)
        if 1 <= voz <= total and 1 <= jogo <= total and voz != jogo:
            saida.update(modo="separado", voz=voz, jogo=jogo,
                         motivo=f"escolhido nas Configurações: voz = faixa {voz}, jogo = faixa {jogo}")
        else:
            saida["motivo"] = f"as faixas escolhidas ({voz} e {jogo}) não existem neste vídeo ({total} faixas)"
    else:
        try:
            d = _detectar(cfg, video)
            saida.update(modo=d.get("modo") or "misturado", voz=d.get("voz"), jogo=d.get("jogo"),
                         motivo=d.get("motivo") or "", detalhe=d.get("faixas"))
            if saida["modo"] != "separado":
                saida["voz"] = saida["jogo"] = None
        except Exception as e:   # detecção falhou: segue misturado, sem parar a execução
            saida["motivo"] = f"não consegui detectar as faixas ({str(e)[:120]})"
    estado.log(("🎙️ faixas separadas: " if saida["modo"] == "separado" else "🎙️ áudio misturado: ")
               + saida["motivo"], "info" if saida["modo"] == "separado" else "aviso")
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False)
    return saida


def ler(pasta, vid):
    try:
        with open(_arquivo(pasta, vid), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"modo": "misturado", "voz": None, "jogo": None}


def mapa_voz(pasta, vid):
    """Argumentos do ffmpeg para pegar só a faixa da voz ([] = 1ª faixa / misturado)."""
    f = ler(pasta, vid)
    return ["-map", f"0:a:{int(f['voz']) - 1}"] if f.get("modo") == "separado" and f.get("voz") else []


def args_motor(pasta, vid):
    """Argumentos extras do analyze_audio.py ("voz=2", "jogo=3") ou []."""
    f = ler(pasta, vid)
    if f.get("modo") == "separado" and f.get("voz") and f.get("jogo"):
        return [f"voz={int(f['voz'])}", f"jogo={int(f['jogo'])}"]
    return []
