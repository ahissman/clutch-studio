# -*- coding: utf-8 -*-
"""Execução de processos (ffmpeg, yt-dlp, python do motor) com cancelamento e
log em arquivo, e detecção de programas SEM executar nada para detectar.

REGRA DA CASA: "python" do PATH nunca (stub da Store); `py -X`/`python -c` para
descobrir versão nunca (pymanager trava esperando stdin). Detecção 100 % por
sistema de arquivos, preferindo 3.12 (OpenCV 4.x só tem wheel até o 3.12)."""
import glob
import os
import shutil
import subprocess

from . import config, estado

FLAGS_SEM_JANELA = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW

_LINKS_WINGET = os.path.expandvars("%LOCALAPPDATA%\\Microsoft\\WinGet\\Links") if os.name == "nt" else ""


def garantir_path():
    """ffmpeg/yt-dlp/deno recém-instalados pelo winget ainda não estão no PATH
    deste processo — resolve sem exigir reiniciar o PC."""
    if os.name != "nt":
        return
    extras = [os.path.join(config.RAIZ, "ffmpeg", "bin"), _LINKS_WINGET]
    for pasta in extras:
        if os.path.isdir(pasta) and pasta.lower() not in os.environ.get("PATH", "").lower():
            os.environ["PATH"] = pasta + os.pathsep + os.environ.get("PATH", "")


def tem_ffmpeg():
    return bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))


def exe_deno():
    return shutil.which("deno")


def _scripts(venv):
    return os.path.join(venv, "Scripts" if os.name == "nt" else "bin")


def venv_padrao():
    return os.path.join(config.TRABALHO_PADRAO, "venv-cortes")


def python_venv_padrao():
    return os.path.join(_scripts(venv_padrao()), "python.exe" if os.name == "nt" else "python")


def python_motor(cfg=None):
    """python.exe com OpenCV para os scripts do motor. Ordem:
    1) motor.python do canal · 2) venv-cortes do app · 3) python_path.txt do
    produto n8n (CortesAuto, já tem OpenCV + faster-whisper) · 4) nada."""
    p = str(((cfg or {}).get("motor") or {}).get("python") or "").strip()
    if p and os.path.exists(p):
        return p
    p = python_venv_padrao()
    if os.path.exists(p):
        return p
    if config.PASTA_PRODUTO_N8N:
        try:
            with open(os.path.join(config.PASTA_PRODUTO_N8N, "python_path.txt"), encoding="utf-8") as f:
                p = f.read().strip().strip('"')
            if p and os.path.exists(p):
                return p
        except OSError:
            pass
    return None


def site_packages(py=None, cfg=None):
    """site-packages do python do motor. Windows: `<venv>\\Lib\\site-packages`;
    Mac/Linux: `<venv>/lib/python3.X/site-packages`. Só olha o disco."""
    py = py or python_motor(cfg)
    if not py:
        return None
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(py)))
    candidatos = [os.path.join(raiz, "Lib", "site-packages")]
    candidatos += sorted(glob.glob(os.path.join(raiz, "lib", "python3.*", "site-packages")), reverse=True)
    candidatos.append(os.path.join(raiz, "lib", "site-packages"))
    for c in candidatos:
        if os.path.isdir(c):
            return c
    return None


def python_base_312():
    """CPython 3.12 para CRIAR o venv (uv > instalação clássica > pymanager).
    Só olha o disco; nunca roda nada."""
    padroes = []
    if os.name == "nt":
        padroes = [
            os.path.expandvars("%APPDATA%\\uv\\python\\cpython-3.12*\\python.exe"),
            os.path.expandvars("%LOCALAPPDATA%\\Programs\\Python\\Python312\\python.exe"),
            os.path.expandvars("%ProgramFiles%\\Python312\\python.exe"),
            os.path.expandvars("%LOCALAPPDATA%\\Python\\pythoncore-3.12*\\python.exe"),
        ]
    else:
        padroes = ["/usr/bin/python3.12", "/usr/local/bin/python3.12",
                   os.path.expanduser("~/.local/share/uv/python/cpython-3.12*/bin/python3.12"),
                   "/opt/homebrew/bin/python3.12"]
    for padrao in padroes:
        achados = sorted(glob.glob(padrao), reverse=True)
        if achados:
            return achados[0]
    return None


def exe_uv():
    uv = shutil.which("uv")
    if not uv and os.name == "nt":
        atalho = os.path.join(_LINKS_WINGET, "uv.exe")
        if os.path.exists(atalho):
            uv = atalho
    return uv


def exe_ytdlp(cfg=None):
    """yt-dlp do venv do motor (pip, sempre atualizável) > yt-dlp do PATH (winget)."""
    py = python_motor(cfg)
    if py:
        cand = os.path.join(os.path.dirname(py), "yt-dlp.exe" if os.name == "nt" else "yt-dlp")
        if os.path.exists(cand):
            return cand
    return shutil.which("yt-dlp")


def cookies_path(cfg):
    """cookies.txt: campo do canal > pasta de trabalho > pasta do produto n8n."""
    p = str(cfg["avancado"].get("cookies") or "").strip()
    if p and os.path.exists(p):
        return p
    for base in (cfg["avancado"].get("pastaBase") or "", config.TRABALHO_PADRAO, config.PASTA_PRODUTO_N8N):
        if base:
            cand = os.path.join(base, "cookies.txt")
            if os.path.exists(cand):
                return cand
    return None


def rodar(args, cwd=None, log_arquivo=None, timeout=None, env=None):
    """Roda um comando (lista de args, sem shell). Erro => RuntimeError com o
    fim do stderr. Respeita o cancelamento (mata o processo). O stdout volta
    só como bônus de diagnóstico — dados de verdade passam por ARQUIVO."""
    estado.checar_cancelado()
    proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=FLAGS_SEM_JANELA, env=env)
    estado.processo_atual[0] = proc
    try:
        try:
            saida, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise RuntimeError(f"comando estourou o tempo limite: {os.path.basename(str(args[0]))}")
    finally:
        estado.processo_atual[0] = None
    texto = (saida or b"").decode("utf-8", "replace")
    if log_arquivo:
        try:
            with open(log_arquivo, "a", encoding="utf-8") as f:
                f.write("$ " + " ".join(str(a) for a in args) + "\n" + texto + "\n\n")
        except OSError:
            pass
    if estado.cancelar_evento.is_set():
        raise estado.Cancelado()
    if proc.returncode != 0:
        raise RuntimeError(f"{os.path.basename(str(args[0]))} falhou (exit {proc.returncode}): "
                           + texto[-600:].strip())
    return texto


def rodar_com_progresso(args, progress_path, detalhe_cb, env=None, log_arquivo=None, timeout=None,
                        intervalo=2.0):
    """Roda um script do motor lendo o `progress_<id>.txt` que ELE grava (dado por
    arquivo, regra do produto) e repassando ao painel; cancelamento mata o processo."""
    import time
    estado.checar_cancelado()
    try:
        os.remove(progress_path)
    except OSError:
        pass
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=FLAGS_SEM_JANELA, env=env)
    estado.processo_atual[0] = proc
    inicio = time.time()
    ultimo = None
    pedacos = []

    def _drenar():
        # stdout dos scripts é pequeno; lê em thread para o pipe nunca encher
        try:
            for linha in proc.stdout:
                pedacos.append(linha)
        except (OSError, ValueError):
            pass
    import threading
    t = threading.Thread(target=_drenar, daemon=True)
    t.start()
    try:
        while proc.poll() is None:
            if estado.cancelar_evento.is_set():
                proc.kill()
                proc.wait()
                raise estado.Cancelado()
            if timeout and time.time() - inicio > timeout:
                proc.kill()
                proc.wait()
                raise RuntimeError(f"comando estourou o tempo limite: {os.path.basename(str(args[0]))}")
            try:
                with open(progress_path, encoding="utf-8", errors="replace") as f:
                    txt = f.read().strip()
                if txt and txt != ultimo:
                    ultimo = txt
                    detalhe_cb(txt[:120])
            except OSError:
                pass
            time.sleep(intervalo)
    finally:
        estado.processo_atual[0] = None
    t.join(timeout=5)
    texto = b"".join(pedacos).decode("utf-8", "replace")
    if log_arquivo:
        try:
            with open(log_arquivo, "a", encoding="utf-8") as f:
                f.write("$ " + " ".join(str(a) for a in args) + "\n" + texto + "\n\n")
        except OSError:
            pass
    if proc.returncode != 0:
        detalhe = texto.strip().splitlines()[-1] if texto.strip() else ""
        raise RuntimeError(f"{os.path.basename(str(args[1] if len(args) > 1 else args[0]))} falhou "
                           f"(exit {proc.returncode}): {detalhe[:400]}")
    return texto


def duracao_midia(caminho):
    try:
        saida = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", caminho],
            capture_output=True, creationflags=FLAGS_SEM_JANELA, timeout=60)
        return float(saida.stdout.decode("ascii", "replace").strip())
    except (ValueError, subprocess.SubprocessError, OSError):
        return 0.0


def _tem_claude():
    """O programa `claude` (Claude Code) = a "nuvem" do Clutch Studio, pela assinatura."""
    from . import ia   # import tardio (evita ciclo)
    return bool(ia.exe_claude())


def dependencias(cfg):
    """Painel de dependências da UI (tudo por sistema de arquivos/which)."""
    py = python_motor(cfg)
    motor = os.path.join(config.RAIZ, "motor")
    return {
        "ffmpeg": tem_ffmpeg(),
        "ytdlp": bool(exe_ytdlp(cfg)),
        "deno": bool(exe_deno()),
        "pythonMotor": bool(py),
        "pythonMotorCaminho": py or "",
        "modeloYunet": os.path.exists(os.path.join(motor, "face_detection_yunet_2023mar.onnx")),
        "cookies": bool(cookies_path(cfg)),
        "claude": _tem_claude(),
        "youtube": bool(((cfg.get("youtube") or {}).get("tokens") or {}).get("refresh_token")),
    }
