"""Clutch Studio Etapa 7 — o áudio final de cada Short.

1) Volume igualado (Configurações → Áudio → "Igualar o volume"): `loudnorm` no padrão das plataformas
   (-14 LUFS, pico -1,5 dB). Sem isso, um Short sai baixinho e o seguinte estoura.
2) Rádio do jogo (EXPERIMENTAL, desligado por padrão): `motor/radio.py` acha trechos com música no SOM DO JOGO
   (rádio do carro → risco de Content ID) e o app ABAIXA (15 %) ou SILENCIA só o jogo nesses trechos — a sua
   voz fica intacta. Precisa das faixas separadas do OBS (voz e jogo); sem elas, avisa e não mexe.

`finalizar` roda depois do render (a imagem é copiada, sem re-render) e antes da música; o `musica.mixar`
usa `filtro_jogo` e `LOUDNORM` para a versão com música sair igual.
"""
import json
import os

from . import estado, faixas, proc

LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"
VOLUME_RADIO = {"abaixar": 0.15, "silenciar": 0.0}
FMT = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def _f(v):
    return f"{float(v):.3f}"


def opcoes(cfg):
    a = (cfg or {}).get("audio") or {}
    return bool(a.get("normalizar", True)), (a.get("radio") if a.get("radio") in VOLUME_RADIO else "normal")


def separado(pasta, vid):
    fx = faixas.ler(pasta, vid)
    ok = fx.get("modo") == "separado" and fx.get("voz") and fx.get("jogo") \
        and os.path.exists(os.path.join(pasta, f"video_{vid}.mp4"))
    return fx if ok else None


def radio_trechos(cfg, pasta, vid, ini, fim, i, rot=""):
    """Trechos (s a partir do início do corte) com música no som do jogo. [] se desligado/sem faixas."""
    _, radio = opcoes(cfg)
    if radio == "normal":
        return []
    fx = separado(pasta, vid)
    if not fx:
        estado.log(f"{rot}: 'rádio do jogo' precisa das faixas separadas do OBS (voz e jogo) — áudio mantido", "aviso")
        return []
    py = proc.python_motor(cfg)
    if not py:
        return []
    saida = os.path.join(pasta, f"radio_{vid}_{i}.json")
    try:
        proc.rodar([py, os.path.join(os.path.dirname(os.path.dirname(__file__)), "motor", "radio.py"),
                    os.path.join(pasta, f"video_{vid}.mp4"), str(ini), str(fim), str(int(fx["jogo"])), saida],
                   timeout=600, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        with open(saida, encoding="utf-8") as f:
            tr = json.load(f).get("trechos") or []
    except (RuntimeError, OSError, ValueError) as e:
        estado.log(f"{rot}: não consegui procurar música de rádio ({str(e)[:80]}) — áudio mantido", "aviso")
        return []
    if tr:
        total = sum(b - a for a, b in tr)
        estado.log(f"{rot}: 📻 música no som do jogo em {len(tr)} trecho(s) ({total:.0f} s) — "
                   f"{'abaixada' if radio == 'abaixar' else 'silenciada'} (sua voz fica)")
    return tr


def filtro_jogo(cfg, trechos):
    """',volume=...' para a faixa do jogo: baixa só nos trechos com rádio ('' = nada a fazer)."""
    _, radio = opcoes(cfg)
    if radio == "normal" or not trechos:
        return ""
    cond = "+".join(f"between(t,{_f(a)},{_f(b)})" for a, b in trechos)
    return f",volume='if({cond},{VOLUME_RADIO[radio]},1)':eval=frame"


def finalizar(cfg, pasta, vid, ini, fim, final, trechos, rot=""):
    """Reescreve SÓ o áudio de `final`: rádio do jogo + volume igualado. Nunca derruba o corte."""
    normalizar, radio = opcoes(cfg)
    usar_radio = radio != "normal" and bool(trechos)
    if not normalizar and not usar_radio:
        return False
    tmp = final + ".audio.mp4"
    dur = max(0.5, float(fim) - float(ini))
    fx = separado(pasta, vid) if usar_radio else None
    if fx:
        corte = f"asetpts=PTS-STARTPTS,{FMT}"
        partes = [f"[1:a:{int(fx['voz']) - 1}]{corte}[voz]",
                  f"[1:a:{int(fx['jogo']) - 1}]{corte}{filtro_jogo(cfg, trechos)}[jogo]",
                  "[voz][jogo]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95"
                  + (f",{LOUDNORM}" if normalizar else "") + "[aout]"]
        entradas = ["-i", final, "-ss", _f(ini), "-t", _f(dur), "-i", os.path.join(pasta, f"video_{vid}.mp4")]
    else:
        partes = [f"[0:a:0]{FMT},{LOUDNORM}[aout]"]
        entradas = ["-i", final]
    try:
        proc.rodar(["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex", ";".join(partes),
                    "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-ar", "48000", "-t", _f(dur), "-movflags", "+faststart", tmp],
                   log_arquivo=os.path.join(pasta, "comandos.log"), timeout=900)
        if not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
            raise RuntimeError("saída vazia")
        os.replace(tmp, final)
        return True
    except estado.Cancelado:
        raise
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        estado.log(f"{rot}: não consegui ajustar o áudio ({str(e)[-160:]}) — ficou o áudio original", "aviso")
        return False
