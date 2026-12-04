"""Efeitos do Short: barra de progresso, final em loop, flash e sons de impacto/whoosh.

Adaptado de NeonClipping — clip_effects.py (progress_filter, loop_filter, timed_flash, timed_audio)
https://github.com/iamajmeena/neonclipping — Copyright (c) 2026 Ajay K Meena — GNU AGPL-3.0.
Uso pessoal liberado pelo usuário. ATENÇÃO: se o Clutch Studio for distribuído, vendido ou oferecido pela rede a
outras pessoas, o código completo terá de ser publicado sob a AGPL-3.0 (ver CLAUDE.md).

O que mudou: lá você posiciona cada efeito à mão no editor; aqui o app escolhe sozinho — impacto nos picos de ação,
flash no pico mais forte, whoosh em cada emenda do corte de silêncios — e os tempos já estão no Short final
(depois do jump cut). A barra fica no TOPO (no rodapé ela brigaria com a barra do próprio Shorts/TikTok).
"""
import json
import os
import subprocess

from . import encoder, proc

COR_BARRA = "0xC8F031"           # verde-limão do Clutch Studio
PICO_IMPACTO = 0.6               # força de ação que ganha som de impacto (o pico do app é 0,45)
PICO_FLASH = 0.8                 # só o mais forte de todos ganha flash
IMPACTO_INTERVALO = 4.0
MAX_IMPACTOS, MAX_WHOOSH, MAX_FLASH = 6, 8, 2


def fps_de(caminho):
    try:
        s = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                            "-of", "default=noprint_wrappers=1:nokey=1", caminho],
                           capture_output=True, timeout=60, creationflags=getattr(proc, "FLAGS_SEM_JANELA", 0))
        a, _, b = s.stdout.decode("ascii", "replace").strip().partition("/")
        v = float(a) / float(b or 1)
        return v if 1 <= v <= 240 else 30.0
    except (ValueError, ZeroDivisionError, subprocess.SubprocessError, OSError):
        return 30.0


def enable(spans):
    return "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in spans)


def picos(acao, hop, ini_abs, dur_orig, minimo, intervalo, maximo):
    """Picos locais de ação dentro do corte (segundos relativos ao corte ORIGINAL), os mais fortes primeiro."""
    if not acao:
        return []
    k0, k1 = int(ini_abs / hop), int((ini_abs + dur_orig) / hop)
    cand = []
    for k in range(max(1, k0), min(len(acao) - 1, k1)):
        v = float(acao[k] or 0)
        if v >= minimo and v >= float(acao[k - 1] or 0) and v >= float(acao[k + 1] or 0):
            t = k * hop - ini_abs
            if 0.3 <= t <= dur_orig - 0.5:
                cand.append((v, t))
    escolhidos = []
    for v, t in sorted(cand, reverse=True):
        if len(escolhidos) >= maximo:
            break
        if all(abs(t - e) >= intervalo for e in escolhidos):
            escolhidos.append(t)
    return sorted(escolhidos)


def planejar(opc, acao, hop, ini_abs, dur_orig, manter=None):
    """Lista de (tipo, instante no Short final): 'hit', 'sweep', 'flash'."""
    from .jumpcut import mapear
    m = (lambda t: mapear(t, manter)) if manter else (lambda t: t)
    cues = []
    if opc.get("sons"):
        cues += [("hit", round(m(t), 3)) for t in picos(acao, hop, ini_abs, dur_orig, PICO_IMPACTO,
                                                         IMPACTO_INTERVALO, MAX_IMPACTOS)]
        if manter and len(manter) > 1:            # whoosh em cada emenda do corte de silêncios
            feito = 0.0
            for a, b in manter[:-1]:
                feito += b - a
                cues.append(("sweep", round(max(0.0, feito - 0.12), 3)))
            cues = [c for c in cues if c[0] != "sweep"] + [c for c in cues if c[0] == "sweep"][:MAX_WHOOSH]
    if opc.get("flash"):
        cues += [("flash", round(m(t), 3)) for t in picos(acao, hop, ini_abs, dur_orig, PICO_FLASH, 6.0, MAX_FLASH)]
    return sorted(cues, key=lambda c: c[1])


# ── filtros (estrutura do NeonClipping: cada efeito lê [ent] e escreve [sai]) ──
def _barra(ent, sai, largura, altura, dur, fps):
    barra = max(6, (altura // 160) // 2 * 2)
    return (f"color=c={COR_BARRA}:s={largura}x{barra}:r={fps:.3f}:d={dur:.3f}[strip];"
            f"{ent}[strip]overlay=x='main_w*min(1,max(0,t/{dur:.4f}))-overlay_w':y=0:eval=frame:shortest=1{sai}")


def _loop(ent, sai, dur, fps):
    fade = min(0.30, dur / 4)
    at = dur - fade
    return (f"{ent}split[loop_video][first_frame];"
            f"[first_frame]trim=end_frame=1,setpts=PTS-STARTPTS,fps={fps:.3f},"
            f"tpad=stop_mode=clone:stop_duration={fade + .1:.3f},format=yuva420p,"
            f"fade=t=in:st=0:d={fade:.3f}:alpha=1,setpts=PTS+{at:.3f}/TB[loop_head];"
            f"[loop_video][loop_head]overlay=enable='gte(t,{at:.3f})':eof_action=repeat{sai}")


def _flash(ent, sai, cues):
    spans = [(t, t + .12) for k, t in cues if k == "flash"]
    return f"{ent}drawbox=x=0:y=0:w=iw:h=ih:color=white@0.27:t=fill:enable='{enable(spans)}'{sai}"


def sons(cues, prefixo="cue"):
    """Fontes de som sintetizadas (sem arquivo): lista de (filtro, rótulo)."""
    saida = []
    for n, (k, t) in enumerate([c for c in cues if c[0] in ("hit", "sweep")]):
        ms = int(round(1000 * t))
        if k == "hit":
            peca = "sine=f=92:r=48000:d=0.23,volume=1.5,afade=t=out:st=0.03:d=0.20"
        else:
            peca = "aevalsrc=0.15*sin(2*PI*(190*t+950*t*t)):s=48000:d=0.27,afade=t=in:d=0.04,afade=t=out:st=0.13:d=0.14"
        rot = f"[{prefixo}{n}]"
        saida.append((f"{peca},aformat=sample_fmts=fltp:channel_layouts=stereo,adelay={ms}:all=1{rot}", rot))
    return saida


def aplicar(cfg, entrada, saida, opc, cues, largura, altura, log_arquivo=None):
    """Grava `saida` = `entrada` com os efeitos escolhidos. Devolve a lista do que foi aplicado."""
    dur = float(proc.duracao_midia(entrada) or 0)
    if dur <= 0.5:
        raise RuntimeError("não consegui ler a duração do Short")
    fps = fps_de(entrada)
    cadeia, feitos, atual, n = [], [], "[0:v]", 0

    def prox():
        nonlocal n
        n += 1
        return f"[v{n}]"
    if opc.get("loop"):
        s = prox(); cadeia.append(_loop(atual, s, dur, fps)); atual = s; feitos.append("final em loop")
    if opc.get("flash") and any(k == "flash" for k, _ in cues):
        s = prox(); cadeia.append(_flash(atual, s, cues)); atual = s; feitos.append("flash")
    if opc.get("barra"):
        s = prox(); cadeia.append(_barra(atual, s, largura, altura, dur, fps)); atual = s; feitos.append("barra de progresso")
    sn = sons(cues) if opc.get("sons") else []
    if sn:
        cadeia += [f for f, _ in sn]
        cadeia.append("[0:a:0]aformat=sample_fmts=fltp:channel_layouts=stereo[base_a];[base_a]" + "".join(r for _, r in sn)
                      + f"amix=inputs={len(sn) + 1}:duration=first:normalize=0,alimiter=limit=0.96:latency=1[aout]")
        feitos.append(f"{len(sn)} som(ns)")
    if not feitos:
        return []
    mapa_v = ["-map", atual] if atual != "[0:v]" else ["-map", "0:v:0"]
    mapa_a = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"] if sn else ["-map", "0:a:0?", "-c:a", "copy"]
    if atual == "[0:v]":
        cadeia.append("[0:v]null[vnull]")
        mapa_v = ["-map", "[vnull]"]
    encoder.rodar_ffmpeg(cfg, lambda va: ["ffmpeg", "-y", "-v", "error", "-i", entrada,
                                          "-filter_complex", ";".join(cadeia), *mapa_v, *mapa_a,
                                          *va, "-pix_fmt", "yuv420p", "-t", f"{dur:.3f}",
                                          "-movflags", "+faststart", saida],
                         log_arquivo=log_arquivo, timeout=3600)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o Short com efeitos")
    return feitos


def guardar(st, cues, feitos):
    st["efeitos"] = {"feitos": feitos, "sons": [[k, t] for k, t in cues if k in ("hit", "sweep")]}
    return json.dumps(st["efeitos"])
