# -*- coding: utf-8 -*-
"""Instalação guiada (tela inicial do app) — para quem abre o Clutch Studio pela 1ª vez num PC novo.

`estado(cfg)` devolve os passos em ordem, cada um com: está pronto? o que é (em palavras simples)? quanto baixa?
botão "Instalar" (o app faz sozinho) e/ou o comando para copiar (quando o usuário prefere fazer na mão).

  1 Programas básicos   FFmpeg (corta e junta o vídeo)                         — obrigatório
  2 Motor de vídeo      Python 3.12 + OpenCV + yt-dlp (venv-cortes)            — obrigatório
  3 Legenda             Whisper no PC (+ suporte à placa NVIDIA, se tiver)     — obrigatório
  4 IA                  Sem IA / IA no PC (Ollama) / Claude (assinatura)        — opcional
  5 YouTube             deno + cookies.txt (downloads que pedem login)         — opcional

"Pronto" = os 3 obrigatórios ok. `instalar(id)` roda UM serviço por vez em segundo plano (winget para programas,
instalar_deps para o motor/Whisper, API do Ollama para baixar os modelos) — sempre a pedido do usuário (clique).
Só stdlib."""
import json
import os
import shutil
import subprocess
import threading
import urllib.request

from . import config, ia, instalar_deps, proc

_trava = threading.Lock()
_job = {"id": "", "status": "parado", "detalhe": "", "pct": None}   # parado | instalando | concluido | erro

WINGET = {
    "ffmpeg": ("Gyan.FFmpeg", "FFmpeg"),
    "deno": ("DenoLand.Deno", "deno"),
    "ollama": ("Ollama.Ollama", "Ollama"),
    "uv": ("astral-sh.uv", "uv (instalador do Python)"),
}
CLAUDE_CMD = "irm https://claude.ai/install.ps1 | iex"


def tem_nvidia():
    """Placa NVIDIA com driver instalado (o driver traz o nvidia-smi)."""
    return bool(shutil.which("nvidia-smi")) or os.path.isfile(r"C:\Windows\System32\nvidia-smi.exe")


def _winget():
    return shutil.which("winget")


def _cmd_winget(pid):
    return f"winget install --id {pid} -e"


def _yunet():
    return os.path.exists(os.path.join(config.RAIZ, "motor", "face_detection_yunet_2023mar.onnx"))


def _modelos_ia(cfg):
    return [ia.modelo_local(cfg, "texto"), ia.modelo_local(cfg, "visao")]


def _tem_modelo(lista, alvo):
    return alvo in lista or (":" not in alvo and alvo + ":latest" in lista)


def estado(cfg):
    proc.garantir_path()
    passos = []
    ff = proc.tem_ffmpeg()
    passos.append({
        "id": "ffmpeg", "obrigatorio": True, "ok": ff, "titulo": "Programas básicos",
        "explica": "FFmpeg — é ele que corta, junta e grava os vídeos.",
        "detalhe": "instalado" if ff else "falta instalar", "tamanho": "~100 MB",
        "acao": None if ff else ("ffmpeg" if _winget() else None),
        "comandos": [] if ff else [_cmd_winget(WINGET["ffmpeg"][0])]})

    py = proc.python_motor(cfg)
    yt = bool(proc.exe_ytdlp(cfg))
    motor_ok = bool(py) and yt and _yunet()
    falta = [n for n, ok in (("Python do motor", py), ("yt-dlp", yt), ("modelo de rosto", _yunet())) if not ok]
    passos.append({
        "id": "motor", "obrigatorio": True, "ok": motor_ok, "titulo": "Motor de vídeo",
        "explica": "Python 3.12 + OpenCV (acha o rosto e enquadra em pé) + yt-dlp (baixa do YouTube).",
        "detalhe": "instalado" if motor_ok else "falta: " + ", ".join(falta), "tamanho": "~300 MB",
        "acao": None if motor_ok else "motor", "comandos": []})

    nv = tem_nvidia()
    w = instalar_deps.tem_whisper_local(cfg)
    wg = instalar_deps.tem_whisper_gpu(cfg) if w else False
    passos.append({
        "id": "legenda", "obrigatorio": True, "ok": w, "titulo": "Legenda (Whisper)",
        "explica": "Escuta a sua fala e escreve a legenda — no seu PC, sem internet depois de instalado.",
        "detalhe": ("instalado" + (" · usando a placa NVIDIA" if wg else " · usando o processador")) if w else "falta instalar",
        "tamanho": "~460 MB" + (" (+700 MB para usar a placa NVIDIA)" if nv else ""),
        "acao": None if w and (wg or not nv) else "legenda",
        "rotuloAcao": "Usar a placa NVIDIA (5× mais rápido)" if w and nv and not wg else None,
        "comandos": [], "nvidia": nv})

    # ── opcionais ──
    exe_ol = ia._exe_ollama()
    vivo = ia.ollama_vivo(cfg) if exe_ol else False
    modelos = ia.ollama_modelos(cfg) if vivo else []
    faltam_mod = [m for m in _modelos_ia(cfg) if not _tem_modelo(modelos, m)]
    claude = bool(ia.exe_claude())
    ollama_ok = bool(exe_ol) and vivo and not faltam_mod
    opcoes = [
        {"id": "sem", "nome": "🚫 Sem IA", "ok": True, "explica": "Funciona em qualquer PC. O app escolhe os momentos "
         "pelos sinais medidos (voz, risada, movimento) e os títulos saem de modelos prontos."},
        {"id": "ollama", "nome": "🖥️ IA no PC (Ollama)", "ok": ollama_ok,
         "explica": "Grátis e privada, mas precisa de placa de vídeo boa (8 GB ou mais). Baixa ~14 GB.",
         "detalhe": ("pronta" if ollama_ok else "falta instalar o Ollama" if not exe_ol
                     else "o Ollama está fechado — abra pelo menu Iniciar" if not vivo
                     else "falta baixar: " + ", ".join(faltam_mod)),
         "acao": None if ollama_ok else ("ollama" if not exe_ol and _winget() else "ollama-ligar" if not vivo else "ollama-modelos"),
         "comandos": ([_cmd_winget(WINGET["ollama"][0])] if not exe_ol else []) + [f"ollama pull {m}" for m in faltam_mod]},
        {"id": "claude", "nome": "☁️ Claude (assinatura)", "ok": claude,
         "explica": "Roda na nuvem, com a SUA assinatura do Claude (Pro ou Max). Bom para PC sem placa forte.",
         "detalhe": "instalado — se pedir, entre na sua conta rodando 'claude' uma vez" if claude else "falta instalar",
         "acao": None,
         "comandos": [] if claude else [CLAUDE_CMD, "claude"],
         "ajuda": "Abra o PowerShell, cole o 1º comando, espere terminar, depois rode 'claude' e entre na sua conta. "
                  "Volte aqui e clique em Conferir de novo."},
    ]
    passos.append({"id": "ia", "obrigatorio": False, "ok": True, "titulo": "IA (opcional)",
                   "explica": "Ajuda a escolher os momentos e escreve os títulos. Dá para trocar depois no canal (chave 🤖 Usar IA).",
                   "detalhe": "prontas: " + ", ".join(o["nome"] for o in opcoes if o["ok"]), "opcoes": opcoes})

    deno = bool(proc.exe_deno())
    cookies = bool(proc.cookies_path(cfg))
    passos.append({
        "id": "youtube", "obrigatorio": False, "ok": deno and cookies, "titulo": "YouTube (opcional)",
        "explica": "Só se o YouTube pedir login para baixar algum vídeo.",
        "itens": [
            {"id": "deno", "nome": "deno (ajuda o yt-dlp)", "ok": deno, "acao": None if deno or not _winget() else "deno",
             "comandos": [] if deno else [_cmd_winget(WINGET["deno"][0])]},
            {"id": "cookies", "nome": "cookies.txt (sua sessão do YouTube)", "ok": cookies, "acao": None, "comandos": [],
             "ajuda": "No navegador, instale a extensão “Get cookies.txt LOCALLY”, entre no YouTube, exporte e salve o "
                      f"arquivo com o nome cookies.txt na pasta {config.TRABALHO_PADRAO}."}]})

    obrig = [p for p in passos if p["obrigatorio"]]
    with _trava:
        job = dict(_job)
    return {"passos": passos, "pronto": all(p["ok"] for p in obrig),
            "feitos": sum(1 for p in obrig if p["ok"]), "total": len(obrig),
            "winget": bool(_winget()), "pasta": config.TRABALHO_PADRAO, "job": job}


# ───────────────────────────── instalar (um por vez) ─────────────────────────────
def _set(**kw):
    with _trava:
        _job.update(kw)


def instalar(cfg, alvo):
    alvo = str(alvo or "")
    if alvo not in ("ffmpeg", "motor", "legenda", "ollama", "ollama-ligar", "ollama-modelos", "deno", "tudo"):
        raise RuntimeError("item desconhecido")
    with _trava:
        if _job["status"] == "instalando" or instalar_deps.estado_deps.get("status") == "instalando":
            raise RuntimeError("já tem uma instalação rodando — espere ela terminar")
        _job.update(id=alvo, status="instalando", detalhe="começando…", pct=None)
    threading.Thread(target=_rodar, args=(cfg, alvo), daemon=True).start()


def _rodar(cfg, alvo):
    try:
        if alvo == "tudo":
            if not proc.tem_ffmpeg():
                _winget_instalar("ffmpeg")
            if not (proc.python_motor(cfg) and instalar_deps.tem_whisper_local(cfg)) or (
                    tem_nvidia() and not instalar_deps.tem_whisper_gpu(cfg)):
                _deps(cfg)
        elif alvo in ("ffmpeg", "deno", "ollama"):
            _winget_instalar(alvo)
            if alvo == "ollama":
                _set(detalhe="ligando o Ollama…")
                ia.ollama_iniciar(cfg)
        elif alvo in ("motor", "legenda"):
            _deps(cfg)
        elif alvo == "ollama-ligar":
            _set(detalhe="ligando o Ollama…")
            if not ia.ollama_iniciar(cfg):
                raise RuntimeError("o Ollama não respondeu — abra o app do Ollama pelo menu Iniciar")
        elif alvo == "ollama-modelos":
            _baixar_modelos(cfg)
        _set(status="concluido", detalhe="pronto ✅", pct=100)
    except Exception as e:  # noqa: BLE001 — o erro aparece na tela, com o que fazer
        _set(status="erro", detalhe=str(e)[:300], pct=None)


def _winget_instalar(alvo):
    pid, nome = WINGET[alvo]
    if not _winget():
        raise RuntimeError(f"o winget (instalador do Windows) não foi encontrado — instale o {nome} na mão: "
                           f"{_cmd_winget(pid)}")
    _set(detalhe=f"baixando e instalando o {nome}… (pode levar alguns minutos)", pct=None)
    r = subprocess.run(["winget", "install", "--id", pid, "-e", "--silent", "--accept-package-agreements",
                        "--accept-source-agreements", "--disable-interactivity"],
                       capture_output=True, timeout=1800, stdin=subprocess.DEVNULL, creationflags=proc.FLAGS_SEM_JANELA)
    proc.garantir_path()
    saida = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
    ja = "already installed" in saida.lower() or "já está instalado" in saida.lower() or "no available upgrade" in saida.lower()
    if r.returncode != 0 and not ja:
        ult = [l.strip() for l in saida.splitlines() if l.strip()][-1:] or ["?"]
        raise RuntimeError(f"o winget não conseguiu instalar o {nome} ({ult[0][:160]}). "
                           f"Tente pelo PowerShell: {_cmd_winget(pid)}")


def _deps(cfg):
    """Motor + Whisper juntos (o mesmo instalador do botão antigo). Precisa do uv ou de um Python 3.12."""
    if not proc.exe_uv() and not proc.python_base_312():
        _winget_instalar("uv")
    nv = tem_nvidia()
    if not instalar_deps.iniciar(com_whisper=True, com_gpu=nv):
        raise RuntimeError("já tem uma instalação do motor rodando")
    import time
    while True:
        time.sleep(1.5)
        st = dict(instalar_deps.estado_deps)
        _set(detalhe=st.get("detalhe") or "instalando…")
        if st.get("status") == "erro":
            raise RuntimeError(st.get("detalhe") or "a instalação do motor falhou")
        if st.get("status") != "instalando":
            break


def _baixar_modelos(cfg):
    """`ollama pull` pela API do Ollama (dá a porcentagem). Modelos: os do canal (gemma4:12b e qwen3-vl:8b)."""
    if not ia.ollama_iniciar(cfg):
        raise RuntimeError("o Ollama não respondeu — abra o app do Ollama pelo menu Iniciar e tente de novo")
    lista = ia.ollama_modelos(cfg)
    for k, m in enumerate(_modelos_ia(cfg)):
        if _tem_modelo(lista, m):
            continue
        req = urllib.request.Request(ia.url_ollama(cfg) + "/api/pull", data=json.dumps({"name": m}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=7200) as r:
            for linha in r:
                try:
                    d = json.loads(linha.decode("utf-8"))
                except ValueError:
                    continue
                if d.get("error"):
                    raise RuntimeError(f"o Ollama não conseguiu baixar {m}: {d['error'][:160]}")
                tot, feito = d.get("total"), d.get("completed")
                pct = round(100 * feito / tot, 1) if tot and feito else None
                _set(detalhe=f"baixando o modelo {m} ({k + 1} de 2)… " + (f"{feito / 1e9:.1f} de {tot / 1e9:.1f} GB" if pct else str(d.get("status") or "")),
                     pct=pct)
