"""Molduras (post de rede social, notícia urgente, cartão arredondado) e vinheta de intro/outro.

Ideias vistas no NeonClipping (molduras) e no reelsaw/NeonClipping (biblioteca de intro/outro); o visual e o código
são próprios do Clutch Studio — nada de logo ou marca de outra rede social.

Ordem no corte: ... efeitos → MOLDURA → música → VINHETA (a vinheta entra nas duas versões, com e sem música).
"""
import os
import subprocess
import textwrap

from . import encoder, proc

FONTE = "C:/Windows/Fonts/arialbd.ttf"
COR = "0xC8F031"   # verde-limão do Clutch Studio


def _fonte():
    return FONTE.replace(":", "\\:") if os.path.exists(FONTE) else None


def _arquivo_texto(pasta, nome, texto):
    caminho = os.path.join(pasta, nome)
    with open(caminho, "wb") as f:   # bytes: CRLF do Windows viraria linha em branco no drawtext
        f.write(texto.encode("utf-8"))
    return caminho.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _drawtext(textfile, tamanho, cor, x, y, extra=""):
    f = _fonte()
    return (f"drawtext=textfile='{textfile}':fontsize={tamanho}:fontcolor={cor}:x={x}:y={y}:line_spacing=10"
            + (f":fontfile='{f}'" if f else "") + extra)


def opcoes(cfg):
    m = ((cfg or {}).get("cortes") or {}).get("moldura") or {}
    tipo = m.get("tipo") if m.get("tipo") in ("post", "noticia", "cartao") else None
    return tipo, str(m.get("texto") or "").strip()


def _mascara_arredondada(pasta, w, h, raio):
    """PNG (cinza) com o cantos arredondados: feito UMA vez e reaproveitado em todos os quadros."""
    caminho = os.path.join(pasta, f"mascara_{w}x{h}_{raio}.png")
    if not os.path.exists(caminho):
        expr = (f"if(lte(hypot(max(0\\,abs(X-{w}/2)-({w}/2-{raio}))\\,max(0\\,abs(Y-{h}/2)-({h}/2-{raio})))\\,{raio})\\,255\\,0)")
        proc.rodar(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=black:s={w}x{h}:d=1",
                    "-vf", f"format=gray,geq=lum='{expr}'", "-frames:v", "1", caminho], timeout=120)
    return caminho


def aplicar(cfg, pasta, entrada, saida, titulo, canal, largura, altura, log_arquivo=None):
    """Grava `saida` com a moldura escolhida. Devolve o nome do estilo aplicado (ou None)."""
    tipo, texto = opcoes(cfg)
    if not tipo:
        return None
    texto = (texto or titulo or "").strip() or "olha isso"
    dur = float(proc.duracao_midia(entrada) or 0)
    if dur <= 0.3:
        raise RuntimeError("não consegui ler a duração do Short")
    W, H = int(largura), int(altura)
    extra_in = []
    if tipo == "post":
        topo = int(H * 0.20)
        vh = int((H - topo - H * 0.04) // 2 * 2)
        linhas = "\n".join(textwrap.wrap(texto, 30)[:3])
        tf = _arquivo_texto(pasta, "moldura_texto.txt", linhas)
        nf = _arquivo_texto(pasta, "moldura_nome.txt", ("@" + canal.lstrip("@")) if canal else "@seucanal")
        av = int(W * 0.09)
        filtro = (f"color=c=white:s={W}x{H}:d={dur:.3f}[bg];[0:v]scale=-2:{vh}[v];"
                  f"[bg][v]overlay=(W-w)/2:{topo}:shortest=1,"
                  f"drawbox=x={int(W * .05)}:y={int(H * .025)}:w={av}:h={av}:color={COR}:t=fill,"
                  + _drawtext(nf, int(W * .042), "0x111111", int(W * .05) + av + 24, int(H * .03)) + ","
                  + _drawtext(tf, int(W * .046), "0x111111", int(W * .05), int(H * .025) + av + 18) + "[vout]")
    elif tipo == "noticia":
        y = int(H * 0.60)
        hb = int(H * 0.085)
        tf = _arquivo_texto(pasta, "moldura_texto.txt", textwrap.shorten(texto.upper(), 34, placeholder="…"))
        lf = _arquivo_texto(pasta, "moldura_rotulo.txt", "URGENTE")
        filtro = (f"[0:v]drawbox=x=0:y={y}:w=iw:h={hb}:color=0xD7191C@0.95:t=fill,"
                  f"drawbox=x=0:y={y - int(hb * .55)}:w={int(W * .36)}:h={int(hb * .55)}:color=white:t=fill,"
                  + _drawtext(lf, int(hb * .36), "0xD7191C", int(W * .03), y - int(hb * .5)) + ","
                  + _drawtext(tf, int(hb * .42), "white", int(W * .03), f"{y}+({hb}-text_h)/2") + "[vout]")
    else:   # cartao
        fw, fh = int(W * 0.86) // 2 * 2, int(H * 0.86) // 2 * 2
        mascara = _mascara_arredondada(pasta, fw, fh, int(W * 0.05))
        extra_in = ["-loop", "1", "-i", mascara]
        filtro = (f"[0:v]split[a][b];[a]scale={W}:{H},boxblur=30:3,eq=brightness=-0.12[bg];"
                  f"[b]scale={fw}:{fh},format=yuva420p[fg0];[1:v]format=gray,scale={fw}:{fh}[m];"
                  f"[fg0][m]alphamerge[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,format=yuv420p[vout]")
    encoder.rodar_ffmpeg(cfg, lambda va: ["ffmpeg", "-y", "-v", "error", "-i", entrada, *extra_in,
                                          "-filter_complex", filtro, "-map", "[vout]", "-map", "0:a:0?", "-c:a", "copy",
                                          *va, "-pix_fmt", "yuv420p", "-t", f"{dur:.3f}", "-movflags", "+faststart", saida],
                         log_arquivo=log_arquivo, timeout=3600)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o Short com a moldura")
    return {"post": "post de rede social", "noticia": "notícia urgente", "cartao": "cartão arredondado"}[tipo]


# ── vinheta (intro/outro) ─────────────────────────────────────────────────────────────────────────────────────
def _tem_audio(caminho):
    try:
        s = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                            "-of", "csv=p=0", caminho], capture_output=True, timeout=60,
                           creationflags=getattr(proc, "FLAGS_SEM_JANELA", 0))
        return bool(s.stdout.strip())
    except (subprocess.SubprocessError, OSError):
        return False


def com_vinheta(cfg, entrada, saida, largura, altura, log_arquivo=None):
    """`saida` = [intro] + entrada + [outro], tudo no tamanho do Short (vinheta com faixa preta se o formato for outro).
    Devolve a lista do que entrou (['intro', 'outro']) ou [] se não há vinheta."""
    v = (cfg or {}).get("vinheta") or {}
    partes = []
    for k in ("intro", "outro"):
        p = str(v.get(k) or "")
        if p and not os.path.isfile(p):
            raise RuntimeError(f"a vinheta de {k} não existe mais: {p}")
        if p:
            partes.append((k, p))
    if not partes:
        return []
    ordem = ([p for k, p in partes if k == "intro"] + [entrada] + [p for k, p in partes if k == "outro"])
    W, H = int(largura), int(altura)
    args, filtros, rot = ["ffmpeg", "-y", "-v", "error"], [], ""
    for n, p in enumerate(ordem):
        args += ["-i", p]
    extra = len(ordem)
    for n, p in enumerate(ordem):
        filtros.append(f"[{n}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
                       f"setsar=1,fps=30,format=yuv420p[v{n}]")
        if _tem_audio(p):
            filtros.append(f"[{n}:a:0]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{n}]")
        else:
            d = float(proc.duracao_midia(p) or 1.0)
            args += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            filtros.append(f"[{extra}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{n}]")
            extra += 1
        rot += f"[v{n}][a{n}]"
    filtros.append(f"{rot}concat=n={len(ordem)}:v=1:a=1[vout][aout]")
    base = list(args)
    encoder.rodar_ffmpeg(cfg, lambda va: base + ["-filter_complex", ";".join(filtros), "-map", "[vout]", "-map", "[aout]",
                                                 *va, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                                                 "-movflags", "+faststart", saida],
                         log_arquivo=log_arquivo, timeout=3600)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o Short com a vinheta")
    return [k for k, _ in partes]
