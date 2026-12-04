"""Extras de um Short pronto (aba Prontos): legenda .srt, GIF de reação e pacote para editar no Premiere/DaVinci.

Ideias vistas no NeonClipping/reelsaw; código próprio do Clutch Studio (stdlib + ffmpeg).
Tudo é gerado na pasta da execução, ao lado do Short, e nunca mexe no vídeo original.
"""
import json
import os
import shutil
from xml.sax.saxutils import escape

from . import proc

FPS_XML = 30


def _plano_e_estado(pasta, cp, index):
    c = next((x for x in (cp.get("plano") or []) if int(x.get("index") or 0) == int(index)), None)
    st = (cp.get("cortes") or {}).get(str(index)) or {}
    if not c or not st.get("final") or not os.path.exists(os.path.join(pasta, st["final"])):
        raise RuntimeError("esse Short não está pronto (ou foi apagado)")
    return c, st


def _palavras_final(cfg, pasta, cp, c, st):
    """Palavras com o tempo do SHORT FINAL (depois do corte de silêncios), palavrão já mascarado se pedido."""
    from . import censura, jumpcut
    vid, i = cp.get("videoId"), c["index"]
    ini, fim = float(c["start_seconds"]), float(c["end_seconds"])
    words = jumpcut.palavras(pasta, vid, i, ini, fim)
    manter = (st.get("jumpcut") or {}).get("manter")
    dur = jumpcut.duracao(manter, fim - ini)
    mascara = censura.opcoes(cfg)["mascarar"] or censura.opcoes(cfg)["bip"]
    extras = censura.extras_de(cfg)
    saida = []
    for w in words:
        a, b = float(w["start"]), float(w["end"])
        if manter:
            a, b = jumpcut.mapear(a, manter), jumpcut.mapear(b, manter)
        if b <= 0 or a >= dur:
            continue
        txt = str(w.get("word") or "").strip()
        if mascara:
            txt = censura.mascarar(txt, extras)
        if txt:
            saida.append({"start": max(0.0, a), "end": min(dur, max(b, a + 0.05)), "word": txt})
    return saida


def _ts(t):
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(cfg, pasta, cp, index):
    """legenda_<id>_<N>.srt — frases curtas (até 7 palavras), no tempo do Short final."""
    from .legenda import _grupos
    c, st = _plano_e_estado(pasta, cp, index)
    words = _palavras_final(cfg, pasta, cp, c, st)
    if not words:
        raise RuntimeError("não achei a fala desse corte (transcrição apagada ou corte sem fala)")
    blocos = []
    for n, g in enumerate(_grupos(words, 7), 1):
        blocos.append(f"{n}\n{_ts(g[0]['start'])} --> {_ts(g[-1]['end'] + 0.15)}\n"
                      + " ".join(w["word"] for w in g) + "\n")
    nome = f"legenda_{cp.get('videoId')}_{index}.srt"
    with open(os.path.join(pasta, nome), "w", encoding="utf-8-sig") as f:
        f.write("\n".join(blocos))
    return nome


def gif(cfg, pasta, cp, index, segundos=3.0):
    """reacao_<id>_<N>.gif — 3 s em volta do momento mais forte, 360 px, 12 fps (bom para Discord/X)."""
    from . import jumpcut, musica, pipeline
    c, st = _plano_e_estado(pasta, cp, index)
    final = os.path.join(pasta, st["final"])
    dur = float(proc.duracao_midia(final) or 0)
    if dur <= 0.5:
        raise RuntimeError("não consegui ler a duração do Short")
    pico = 0.0
    try:
        sa, sv = pipeline._sinais(pasta, cp.get("videoId"))
        pico = float(musica.pico_do_corte(sa, sv, c["start_seconds"], c["end_seconds"])[0])
        manter = (st.get("jumpcut") or {}).get("manter")
        if manter:
            pico = jumpcut.mapear(pico, manter)
    except Exception:
        pico = dur / 2
    ini = max(0.0, min(dur - segundos, pico - segundos / 2))
    nome = f"reacao_{cp.get('videoId')}_{index}.gif"
    filtro = ("fps=12,scale=360:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];"
              "[b][p]paletteuse=dither=bayer:bayer_scale=4")
    proc.rodar(["ffmpeg", "-y", "-v", "error", "-ss", f"{ini:.2f}", "-t", f"{min(segundos, dur):.2f}", "-i", final,
                "-filter_complex", filtro, "-loop", "0", os.path.join(pasta, nome)], timeout=300)
    if not os.path.exists(os.path.join(pasta, nome)):
        raise RuntimeError("o ffmpeg não gerou o GIF")
    return nome


# ── pacote de edição (Premiere / DaVinci) ─────────────────────────────────────────────────────────────────────
def _url(caminho):
    return "file://localhost/" + os.path.abspath(caminho).replace("\\", "/").replace(" ", "%20")


def _clip_xml(cid, nome, caminho, frames, largura, altura, tipo, faixa_audio=1):
    midia = (f"<media><video><samplecharacteristics><width>{largura}</width><height>{altura}</height>"
             f"</samplecharacteristics></video><audio><channelcount>2</channelcount></audio></media>"
             if tipo == "video" else "<media><audio><channelcount>2</channelcount></audio></media>")
    return (f"<clipitem id=\"{cid}\"><name>{escape(nome)}</name><duration>{frames}</duration>"
            f"<rate><timebase>{FPS_XML}</timebase><ntsc>FALSE</ntsc></rate>"
            f"<start>0</start><end>{frames}</end><in>0</in><out>{frames}</out>"
            f"<file id=\"f-{cid}\"><name>{escape(nome)}</name><pathurl>{escape(_url(caminho))}</pathurl>"
            f"<rate><timebase>{FPS_XML}</timebase><ntsc>FALSE</ntsc></rate><duration>{frames}</duration>{midia}</file>"
            + (f"<sourcetrack><mediatype>audio</mediatype><trackindex>{faixa_audio}</trackindex></sourcetrack>"
               if tipo == "audio" else "") + "</clipitem>")


def xml_timeline(titulo, dur, videos, audios, largura=1920, altura=1080):
    """FCP7 XML (o Premiere e o DaVinci Resolve importam): uma faixa de vídeo por item de `videos` (embaixo → em
    cima) e uma de áudio por item de `audios`. Cada item = (nome, caminho)."""
    frames = int(round(dur * FPS_XML))
    tv = "".join(f"<track>{_clip_xml(f'v{k}', n, p, frames, largura, altura, 'video')}</track>"
                 for k, (n, p) in enumerate(videos, 1))
    ta = "".join(f"<track>{_clip_xml(f'a{k}', n, p, frames, largura, altura, 'audio')}</track>"
                 for k, (n, p) in enumerate(audios, 1))
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE xmeml>\n<xmeml version=\"4\"><sequence id=\"seq1\">"
            f"<name>{escape(titulo)}</name><duration>{frames}</duration>"
            f"<rate><timebase>{FPS_XML}</timebase><ntsc>FALSE</ntsc></rate>"
            f"<media><video><format><samplecharacteristics><width>{largura}</width><height>{altura}</height>"
            f"<rate><timebase>{FPS_XML}</timebase><ntsc>FALSE</ntsc></rate></samplecharacteristics></format>{tv}</video>"
            f"<audio>{ta}</audio></media></sequence></xmeml>\n")


def pacote_edicao(cfg, pasta, cp, index):
    """Pasta edicao_<N>/ com o trecho em 16:9, a facecam recortada (se o app sabe onde ela está), voz e jogo em
    faixas separadas (OBS), a legenda .srt e timeline.xml para importar no Premiere ou no DaVinci Resolve.
    Sem o vídeo original (já limpo): vai o Short pronto + o áudio dele."""
    from . import faixas
    c, st = _plano_e_estado(pasta, cp, index)
    vid = cp.get("videoId")
    ini, fim = float(c["start_seconds"]), float(c["end_seconds"])
    dur = fim - ini
    destino = os.path.join(pasta, f"edicao_{index}")
    os.makedirs(destino, exist_ok=True)
    original = os.path.join(pasta, f"video_{vid}.mp4")
    videos, audios, aviso = [], [], ""
    rodar = lambda args: proc.rodar(["ffmpeg", "-y", "-v", "error"] + args, timeout=1800)
    if os.path.exists(original):
        jogo = os.path.join(destino, "gameplay_16x9.mp4")
        rodar(["-ss", f"{ini:.3f}", "-t", f"{dur:.3f}", "-i", original, "-map", "0:v:0", "-an",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", jogo])
        videos.append(("gameplay_16x9.mp4", jogo))
        cam = None
        try:
            with open(os.path.join(pasta, f"layout_{vid}_{index}.json"), encoding="utf-8") as f:
                reg = json.load(f).get("regioes") or {}
            cam = reg.get("cam") if reg.get("cam") else None
        except (OSError, ValueError):
            pass
        if cam and len(cam) == 4:
            x, y, w, h = (float(v) for v in cam)
            fc = os.path.join(destino, "facecam.mp4")
            rodar(["-ss", f"{ini:.3f}", "-t", f"{dur:.3f}", "-i", original, "-map", "0:v:0", "-an",
                   "-vf", f"crop=iw*{w:.4f}:ih*{h:.4f}:iw*{x:.4f}:ih*{y:.4f},scale=trunc(iw/2)*2:trunc(ih/2)*2",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", fc])
            videos.append(("facecam.mp4", fc))
        fx = faixas.ler(pasta, vid)
        if fx.get("modo") == "separado" and fx.get("voz") and fx.get("jogo"):
            for nome, n in (("voz.wav", fx["voz"]), ("jogo.wav", fx["jogo"])):
                p = os.path.join(destino, nome)
                rodar(["-ss", f"{ini:.3f}", "-t", f"{dur:.3f}", "-i", original, "-map", f"0:a:{int(n) - 1}",
                       "-ac", "2", "-ar", "48000", p])
                audios.append((nome, p))
        else:
            p = os.path.join(destino, "audio.wav")
            rodar(["-ss", f"{ini:.3f}", "-t", f"{dur:.3f}", "-i", original, "-map", "0:a:0?", "-ac", "2", "-ar", "48000", p])
            audios.append(("audio.wav", p))
        largura, altura = 1920, 1080
    else:
        aviso = "o vídeo original já foi limpo — fui com o Short pronto (jogo e facecam juntos)"
        p = os.path.join(destino, "short.mp4")
        shutil.copyfile(os.path.join(pasta, st["final"]), p)
        dur = float(proc.duracao_midia(p) or dur)
        videos.append(("short.mp4", p))
        a = os.path.join(destino, "audio.wav")
        rodar(["-i", p, "-map", "0:a:0?", "-ac", "2", "-ar", "48000", a])
        audios.append(("audio.wav", a))
        largura, altura = 1080, 1920
    try:                                   # legenda no tempo do trecho ORIGINAL (o pacote não tem o jump cut)
        from .legenda import _grupos
        from . import jumpcut
        ws = [w for w in jumpcut.palavras(pasta, vid, index, ini, fim) if w["end"] > 0]
        if ws and os.path.exists(original):
            blocos = [f"{n}\n{_ts(g[0]['start'])} --> {_ts(g[-1]['end'] + 0.15)}\n" + " ".join(w["word"] for w in g) + "\n"
                      for n, g in enumerate(_grupos(ws, 7), 1)]
            with open(os.path.join(destino, "legenda.srt"), "w", encoding="utf-8-sig") as f:
                f.write("\n".join(blocos))
        elif not os.path.exists(original):
            shutil.copyfile(os.path.join(pasta, srt(cfg, pasta, cp, index)), os.path.join(destino, "legenda.srt"))
    except Exception:
        pass
    with open(os.path.join(destino, "timeline.xml"), "w", encoding="utf-8") as f:
        f.write(xml_timeline(c.get("title") or f"Corte {index}", dur, videos, audios, largura, altura))
    with open(os.path.join(destino, "LEIA-ME.txt"), "w", encoding="utf-8") as f:
        f.write("Premiere: Arquivo › Importar › timeline.xml\nDaVinci Resolve: File › Import › Timeline › timeline.xml\n"
                "Faixas: " + ", ".join(n for n, _ in videos + audios) + "\n" + (f"Aviso: {aviso}\n" if aviso else ""))
    return {"pasta": destino, "aviso": aviso, "arquivos": [n for n, _ in videos + audios]}
