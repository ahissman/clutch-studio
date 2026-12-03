"""Clutch Studio Etapa 6 — UM lugar decide como o vídeo é codificado (h264).

Configurações → Cortes → "Render":
  rapido     (padrão) — h264_nvenc na placa NVIDIA (RTX), preset p5 + AQ, CQ 21. Medido no vídeo de teste:
               mesma qualidade visual do x264 slow CRF 18 (SSIM 0,994 × 0,991), ~2× mais rápido no encode,
               arquivo ~2× maior (irrelevante para o YouTube). Sem NVENC → x264 "veryfast" CRF 18.
  qualidade  — x264 preset slow CRF 17 (o mais lento, arquivo menor, qualidade máxima).

Fallback automático: `nvenc_ok()` testa a placa 1 vez (cache); se um render com NVENC falhar no meio,
`marcar_nvenc_ruim()` desliga o NVENC até o app fechar e quem chamou refaz com x264.
Os motores (venv separado) recebem os argumentos pela variável de ambiente GAMECLIP_VCODEC.
"""
import subprocess
import threading

from . import proc

X264_QUALIDADE = ["-c:v", "libx264", "-preset", "slow", "-crf", "17"]
X264_PADRAO = ["-c:v", "libx264", "-preset", "slow", "-crf", "18"]      # o que o app sempre usou
X264_RAPIDO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
NVENC = ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "21", "-b:v", "0",
         "-maxrate", "40M", "-bufsize", "80M", "-spatial-aq", "1", "-temporal-aq", "1", "-bf", "3",
         "-b_ref_mode", "middle"]
MODOS = ("rapido", "qualidade")

_trava = threading.Lock()
_nvenc = {"ok": None, "motivo": ""}


def nvenc_ok():
    """A placa codifica h264_nvenc de verdade? (testa 1 vez: 0,2 s de vídeo preto)."""
    with _trava:
        if _nvenc["ok"] is None:
            try:
                r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x240:d=0.2",
                                    "-c:v", "h264_nvenc", "-f", "null", "-"],
                                   capture_output=True, text=True, timeout=30, creationflags=proc.FLAGS_SEM_JANELA)
                _nvenc["ok"] = r.returncode == 0
                _nvenc["motivo"] = "" if _nvenc["ok"] else (r.stderr.strip().splitlines() or ["?"])[-1][:160]
            except (OSError, subprocess.SubprocessError) as e:
                _nvenc["ok"], _nvenc["motivo"] = False, str(e)[:160]
        return _nvenc["ok"]


def marcar_nvenc_ruim(motivo=""):
    with _trava:
        _nvenc["ok"], _nvenc["motivo"] = False, (motivo or "falhou durante um render")[:160]


def modo(cfg):
    m = ((cfg or {}).get("cortes") or {}).get("render") or "rapido"
    return m if m in MODOS else "rapido"


def args_video(cfg):
    """Argumentos de vídeo do ffmpeg (sem -pix_fmt) para o render final dos cortes."""
    if modo(cfg) == "qualidade":
        return list(X264_QUALIDADE)
    return list(NVENC) if nvenc_ok() else list(X264_RAPIDO)


def usa_nvenc(args):
    return "h264_nvenc" in args


def env_motor(cfg, env):
    """Passa a escolha para os motores (write_layout / write_crop rodam em outro Python)."""
    env["GAMECLIP_VCODEC"] = " ".join(args_video(cfg))
    return env


def estado_ui(cfg):
    ok = nvenc_ok()
    return {"modo": modo(cfg), "nvenc": ok, "motivo": _nvenc["motivo"],
            "usando": "NVENC (placa de vídeo)" if (modo(cfg) == "rapido" and ok) else "x264 (processador)"}


def rodar_ffmpeg(cfg, montar, **kw):
    """Roda `montar(args_de_video)` com o encoder escolhido; se o NVENC falhar, desliga e refaz com x264."""
    va = args_video(cfg)
    try:
        return proc.rodar(montar(va), **kw)
    except RuntimeError as e:
        if not usa_nvenc(va):
            raise
        marcar_nvenc_ruim(str(e))
        from . import estado
        estado.log("a placa de vídeo (NVENC) falhou neste render — refazendo no processador (x264)", "aviso")
        return proc.rodar(montar(list(X264_RAPIDO) if modo(cfg) == "rapido" else list(X264_QUALIDADE)), **kw)
