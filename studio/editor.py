# -*- coding: utf-8 -*-
"""Editor manual (Etapa 9 do redesenho) — o "CapCut" dentro do app.

Como funciona:
  1. abrir()   cria uma sessão em <pastaBase>/_editor/<eid>/ e, numa thread, faz um PROXY leve (540p, cheio de
               keyframes para a prévia pular rápido) só do trecho que interessa, + a FORMA DE ONDA do som.
  2. A tela edita um EDL (lista de edição) em JSON — tudo em segundos do vídeo ORIGINAL:
        clipes [{ini, fim, vel, cx, volVoz, volJogo, fadeIn, fadeOut, zooms:[{t, d, f}]}]
        textos [{t0, t1, texto, y, tam, cor}]   ·  sfx [{t, tipo}]   ·  legenda {ativa, palavras:{i: texto}}
        musica {nome, vol}  ·  formato "9:16" | "inteiro" | "16:9"
     (t0/t1 dos textos, t dos sons e t dos zooms são no tempo do vídeo FINAL / do clipe.)
  3. exportar() monta um comando ffmpeg só (filter_complex) a partir do vídeo original em qualidade cheia:
     cada clipe entra com -ss/-t (pulo rápido), recebe enquadramento 9:16, velocidade, zoom de ênfase e fades;
     tudo é concatenado; por cima entram os textos, a legenda (.ass do studio/legenda.py com os tempos
     remapeados), sons de impacto/whoosh (studio/efeitos.py) e a música. Encoder do studio/encoder.py.
Só stdlib (ffmpeg por subprocess)."""
import array
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid

from . import efeitos, encoder, faixas, legenda, musica, proc

MARGEM = 20.0            # s de sobra antes/depois do corte no proxy (para poder esticar o trecho)
PROXY_ALTURA = 540
FONTE_TEXTO = "C:/Windows/Fonts/ariblk.ttf"
VELOCIDADES = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)
_sessoes = {}            # eid -> estado vivo (progresso do proxy/exportação)
_trava = threading.Lock()


def _pasta(cfg, eid=""):
    p = os.path.join(cfg["avancado"]["pastaBase"], "_editor", re.sub(r"[^\w-]", "", eid))
    os.makedirs(p, exist_ok=True)
    return p


def _ler(caminho, padrao=None):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def _gravar(caminho, dados):
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False)
    os.replace(tmp, caminho)


def _limpar_antigas(cfg, dias=7):
    raiz = os.path.join(cfg["avancado"]["pastaBase"], "_editor")
    if not os.path.isdir(raiz):
        return
    limite = time.time() - dias * 86400
    for nome in os.listdir(raiz):
        p = os.path.join(raiz, nome)
        try:
            if os.path.isdir(p) and os.path.getmtime(os.path.join(p, "sessao.json")) < limite:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def _info_video(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate", "-of", "json", arq],
                       capture_output=True, timeout=60, creationflags=proc.FLAGS_SEM_JANELA)
    try:
        s = json.loads(r.stdout.decode("utf-8", "replace"))["streams"][0]
        n, d = (s.get("r_frame_rate") or "30/1").split("/")
        return int(s["width"]), int(s["height"]), (float(n) / float(d)) if float(d) else 30.0
    except (ValueError, KeyError, IndexError):
        return 1920, 1080, 30.0


# ───────────────────────────── abrir a sessão ─────────────────────────────
def abrir(cfg, pasta_exec="", cand_id="", arquivo=""):
    """Devolve o eid. Do Revisar: (pasta_exec, cand_id). Do Novo vídeo "eu edito": (arquivo)."""
    _limpar_antigas(cfg)
    base = cfg["avancado"]["pastaBase"]
    sessao = {"criado": time.time(), "palavras": [], "faixas": {"modo": "misturado"}}
    if pasta_exec:
        alvo = os.path.join(base, os.path.basename(pasta_exec))
        from . import pipeline, projeto
        cp = pipeline._ler_cp(alvo) or {}
        vid = cp.get("videoId") or ""
        if not vid:
            for n in os.listdir(alvo):
                m = re.match(r"video_(.+)\.mp4$", n)
                if m:
                    vid = m.group(1)
                    break
        fonte = os.path.join(alvo, f"video_{vid}.mp4")
        if not os.path.isfile(fonte):
            raise RuntimeError("o vídeo original deste projeto não está mais na pasta (foi apagado?)")
        dados = projeto.carregar(alvo, vid) or {}
        cand = next((c for c in dados.get("candidatos") or [] if str(c.get("id")) == str(cand_id)), None)
        if not cand:
            raise RuntimeError("não achei esse momento no projeto")
        ini, fim = float(cand["start"]), float(cand["end"])
        nome = (cand.get("title") or f"corte {cand_id}")[:60]
        trans = _ler(os.path.join(alvo, f"transcricao_{vid}.json"), {}) or {}
        sessao["palavras"] = [{"word": str(w.get("word") or "").strip(), "start": float(w["start"]), "end": float(w["end"])}
                              for w in trans.get("words") or []
                              if "start" in w and ini - MARGEM - 1 <= float(w["start"]) <= fim + MARGEM + 1]
        sessao["faixas"] = faixas.ler(alvo, vid)
        sessao["origem"] = {"exec": os.path.basename(alvo), "cand": cand_id}
    else:
        if not (arquivo and os.path.isfile(arquivo)):
            raise RuntimeError("escolha um arquivo de vídeo do PC")
        fonte = arquivo
        dur = proc.duracao_midia(fonte)
        if dur <= 0:
            raise RuntimeError("não consegui ler esse vídeo")
        ini, fim = 0.0, dur
        nome = os.path.splitext(os.path.basename(fonte))[0][:60]
        sessao["origem"] = {"arquivo": fonte}
    dur_total = proc.duracao_midia(fonte)
    w, h, fps = _info_video(fonte)
    p_ini = max(0.0, ini - MARGEM) if pasta_exec else 0.0
    p_fim = min(dur_total, fim + MARGEM) if pasta_exec else dur_total
    eid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:5]
    pasta = _pasta(cfg, eid)
    fmt = (cfg.get("canal") or {}).get("formato") or "9:16"
    sessao.update(eid=eid, nome=nome, fonte=fonte, offset=p_ini, fimProxy=p_fim, largura=w, altura=h, fps=fps)
    edl = {"formato": "16:9" if fmt == "16:9" else "9:16",
           "clipes": [{"ini": round(ini, 2), "fim": round(fim, 2), "vel": 1.0, "cx": 0.5, "volVoz": 100, "volJogo": 100,
                       "fadeIn": False, "fadeOut": False, "zooms": []}],
           "textos": [], "sfx": [], "legenda": {"ativa": bool(sessao["palavras"]), "palavras": {}},
           "musica": {"nome": "", "vol": 25}}
    _gravar(os.path.join(pasta, "sessao.json"), sessao)
    _gravar(os.path.join(pasta, "edl.json"), edl)
    with _trava:
        _sessoes[eid] = {"proxy": "fazendo", "progresso": 0, "exportar": None}
    threading.Thread(target=_fazer_proxy, args=(cfg, eid), daemon=True).start()
    return eid


def _mapa_preview(sessao):
    """Áudio da prévia: voz + jogo juntos quando o OBS gravou separado; senão a 1ª faixa."""
    f = sessao.get("faixas") or {}
    if f.get("modo") == "separado" and f.get("voz") and f.get("jogo"):
        v, j = int(f["voz"]) - 1, int(f["jogo"]) - 1
        return ["-filter_complex", f"[0:a:{v}][0:a:{j}]amix=inputs=2:normalize=0[a]", "-map", "0:v:0", "-map", "[a]"]
    return ["-map", "0:v:0", "-map", "0:a:0?"]


def _fazer_proxy(cfg, eid):
    pasta = _pasta(cfg, eid)
    s = _ler(os.path.join(pasta, "sessao.json"), {})
    dur = max(0.1, s["fimProxy"] - s["offset"])
    saida = os.path.join(pasta, "proxy.mp4")
    args = ["ffmpeg", "-hide_banner", "-y", "-ss", f"{s['offset']:.3f}", "-t", f"{dur:.3f}", "-i", s["fonte"],
            *_mapa_preview(s), "-vf", f"scale=-2:{PROXY_ALTURA}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-movflags", "+faststart",
            "-progress", "pipe:1", "-nostats", saida]
    try:
        err = _rodar_com_progresso(args, os.path.join(pasta, "proxy.log"), dur,
                                   lambda pc: _sessoes[eid].__setitem__("progresso", pc))
        if err is not None or not os.path.isfile(saida):
            raise RuntimeError("o ffmpeg não conseguiu preparar a prévia: " + (err or "").strip()[-200:])
        _gravar(os.path.join(pasta, "onda.json"), _onda(saida, dur))
        with _trava:
            _sessoes[eid].update(proxy="pronto", progresso=100)
    except Exception as e:      # erro fica visível na tela do editor
        with _trava:
            _sessoes[eid].update(proxy="erro", erro=str(e)[:300])


def _rodar_com_progresso(args, log, dur, ao_avancar):
    """Roda o ffmpeg lendo o -progress do stdout; os avisos vão para `log` (um pipe cheio travaria tudo) e
    -nostdin impede o ffmpeg de ficar esperando o teclado. Devolve None se deu certo, senão o fim do log."""
    with open(log, "ab") as fl:
        p = subprocess.Popen([args[0], "-nostdin"] + list(args[1:]), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=fl, creationflags=proc.FLAGS_SEM_JANELA)
        for linha in p.stdout:
            m = re.match(rb"out_time_us=(\d+)", linha)
            if m:
                with _trava:
                    ao_avancar(min(99, int(int(m.group(1)) / 1e6 / max(.1, dur) * 100)))
        p.wait()
    if p.returncode == 0:
        return None
    try:
        with open(log, encoding="utf-8", errors="replace") as fl:
            return fl.read()[-400:] or "o ffmpeg falhou"
    except OSError:
        return "o ffmpeg falhou"


def _onda(arq, dur):
    """Picos do som (0–100), N por segundo — desenhados na linha do tempo."""
    por_s = 50 if dur <= 600 else 20
    taxa = por_s * 40
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", arq, "-vn", "-ac", "1", "-ar", str(taxa), "-f", "s16le", "-"],
                       capture_output=True, timeout=600, creationflags=proc.FLAGS_SEM_JANELA)
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    picos = []
    for i in range(0, len(a), 40):
        bloco = a[i:i + 40]
        picos.append(min(100, int(max(abs(min(bloco)), abs(max(bloco))) / 327.67)) if bloco else 0)
    return {"porSegundo": por_s, "picos": picos}


def estado(cfg, eid):
    pasta = _pasta(cfg, eid)
    s = _ler(os.path.join(pasta, "sessao.json"))
    if not s:
        raise RuntimeError("essa edição não existe mais (sessões somem depois de 7 dias)")
    with _trava:
        vivo = dict(_sessoes.get(eid) or {})
    if not vivo:      # o app foi reaberto: o proxy que já existe continua valendo
        vivo = {"proxy": "pronto" if os.path.isfile(os.path.join(pasta, "proxy.mp4")) else "erro", "progresso": 100,
                "erro": "" if os.path.isfile(os.path.join(pasta, "proxy.mp4")) else "a prévia não terminou — abra de novo"}
    out = {k: v for k, v in s.items() if k not in ("fonte",)}
    out["fonteNome"] = os.path.basename(s["fonte"])
    out.update(vivo)
    out["edl"] = _ler(os.path.join(pasta, "edl.json"), {})
    if vivo.get("proxy") == "pronto":
        out["onda"] = _ler(os.path.join(pasta, "onda.json"), {"porSegundo": 20, "picos": []})
    out["musicas"] = [m["nome"] for m in musica.listar(cfg)["musicas"]]
    return out


def salvar(cfg, eid, edl):
    pasta = _pasta(cfg, eid)
    if not os.path.isfile(os.path.join(pasta, "sessao.json")):
        raise RuntimeError("essa edição não existe mais")
    _gravar(os.path.join(pasta, "edl.json"), _validar(edl))


def caminho_proxy(cfg, eid):
    return os.path.join(_pasta(cfg, eid), "proxy.mp4")


# ───────────────────────────── exportar ─────────────────────────────
def _num(v, padrao, a, b):
    try:
        return max(a, min(b, float(v)))
    except (TypeError, ValueError):
        return padrao


def _validar(edl):
    edl = edl if isinstance(edl, dict) else {}
    clipes = []
    for c in (edl.get("clipes") or [])[:80]:
        ini, fim = _num(c.get("ini"), 0, 0, 1e7), _num(c.get("fim"), 0, 0, 1e7)
        if fim - ini < 0.2:
            continue
        vel = _num(c.get("vel"), 1, 0.5, 2)
        clipes.append({"ini": ini, "fim": fim, "vel": min(VELOCIDADES, key=lambda x: abs(x - vel)),
                       "cx": _num(c.get("cx"), 0.5, 0, 1), "volVoz": _num(c.get("volVoz"), 100, 0, 200),
                       "volJogo": _num(c.get("volJogo"), 100, 0, 200), "fadeIn": bool(c.get("fadeIn")),
                       "fadeOut": bool(c.get("fadeOut")),
                       "zooms": [{"t": _num(z.get("t"), 0, 0, 1e5), "d": _num(z.get("d"), .5, .2, 3), "f": _num(z.get("f"), .12, .03, .4)}
                                 for z in (c.get("zooms") or [])[:20] if isinstance(z, dict)]})
    textos = [{"t0": _num(t.get("t0"), 0, 0, 1e5), "t1": _num(t.get("t1"), 2, 0, 1e5), "texto": str(t.get("texto") or "")[:120],
               "y": _num(t.get("y"), .2, .02, .95), "tam": _num(t.get("tam"), 80, 30, 200), "cor": str(t.get("cor") or "#FFFFFF")[:7]}
              for t in (edl.get("textos") or [])[:30] if isinstance(t, dict) and str(t.get("texto") or "").strip()]
    sfx = [{"t": _num(x.get("t"), 0, 0, 1e5), "tipo": "hit" if x.get("tipo") == "hit" else "sweep"}
           for x in (edl.get("sfx") or [])[:60] if isinstance(x, dict)]
    lg = edl.get("legenda") or {}
    mu = edl.get("musica") or {}
    return {"formato": edl.get("formato") if edl.get("formato") in ("9:16", "inteiro", "16:9") else "9:16",
            "clipes": clipes, "textos": textos, "sfx": sfx,
            "legenda": {"ativa": bool(lg.get("ativa")),
                        "palavras": {str(k): str(v)[:40] for k, v in (lg.get("palavras") or {}).items()}},
            "musica": {"nome": os.path.basename(str(mu.get("nome") or "")), "vol": _num(mu.get("vol"), 25, 0, 100)}}


def _atempo(v):
    return "atempo=1.0" if v == 1 else f"atempo={v}"


def _cor_ff(hexa):
    h = (hexa or "#FFFFFF").lstrip("#")
    return "0x" + (h if re.fullmatch(r"[0-9a-fA-F]{6}", h) else "FFFFFF")


def _palavras_remapeadas(sessao, edl):
    """Tempos das palavras no vídeo FINAL (depois de cortar, reordenar e mudar a velocidade)."""
    edits = (edl.get("legenda") or {}).get("palavras") or {}
    out, pos = [], 0.0
    for c in edl["clipes"]:
        for i, w in enumerate(sessao.get("palavras") or []):
            if c["ini"] <= w["start"] < c["fim"]:
                txt = edits.get(str(i), w["word"]).strip()
                if not txt:
                    continue      # palavra apagada na tela
                out.append({"word": txt, "start": round(pos + (w["start"] - c["ini"]) / c["vel"], 3),
                            "end": round(pos + (min(w["end"], c["fim"]) - c["ini"]) / c["vel"], 3)})
        pos += (c["fim"] - c["ini"]) / c["vel"]
    return out


def _montar(cfg, sessao, edl, pasta, saida, va):
    W, H = (1920, 1080) if edl["formato"] == "16:9" else (1080, 1920)
    sw, sh = sessao["largura"], sessao["altura"]
    f = sessao.get("faixas") or {}
    separado = f.get("modo") == "separado" and f.get("voz") and f.get("jogo")
    args = ["ffmpeg", "-hide_banner", "-y", "-v", "error"]
    filtros, vlabels, alabels = [], [], []
    for i, c in enumerate(edl["clipes"]):
        args += ["-ss", f"{c['ini']:.3f}", "-t", f"{c['fim'] - c['ini']:.3f}", "-i", sessao["fonte"]]
        dur_out = (c["fim"] - c["ini"]) / c["vel"]
        v = f"[{i}:v:0]setpts=(PTS-STARTPTS)/{c['vel']},fps={min(60, round(sessao.get('fps') or 30))}"
        if edl["formato"] == "9:16":
            cw = int(sh * 9 / 16) // 2 * 2
            x = int(max(0, min(sw - cw, c["cx"] * sw - cw / 2)))
            v += f",crop={cw}:{sh // 2 * 2}:{x}:0,scale={W}:{H}"
        elif edl["formato"] == "inteiro":
            v += (f",split[f{i}a][f{i}b];[f{i}a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:3,"
                  f"eq=brightness=-0.12[f{i}c];[f{i}b]scale={W}:-2[f{i}d];[f{i}c][f{i}d]overlay=0:(H-h)/2")
        else:
            v += f",scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2"
        if c["zooms"]:
            z = "+".join(f"{zz['f']}*between(t,{zz['t']:.3f},{zz['t'] + zz['d']:.3f})" for zz in c["zooms"])
            v += f",scale=w='trunc({W}*(1+{z})/2)*2':h='trunc({H}*(1+{z})/2)*2':eval=frame,crop={W}:{H}"
        if c["fadeIn"]:
            v += ",fade=t=in:st=0:d=0.3"
        if c["fadeOut"]:
            v += f",fade=t=out:st={max(0, dur_out - 0.3):.3f}:d=0.3"
        v += ",setsar=1,format=yuv420p"
        filtros.append(v + f"[v{i}]")
        vlabels.append(f"[v{i}]")
        tempo = _atempo(c["vel"])
        if separado:
            vz, jg = int(f["voz"]) - 1, int(f["jogo"]) - 1
            a = (f"[{i}:a:{vz}]volume={c['volVoz'] / 100:.2f}[av{i}];[{i}:a:{jg}]volume={c['volJogo'] / 100:.2f}[aj{i}];"
                 f"[av{i}][aj{i}]amix=inputs=2:normalize=0,{tempo}")
        else:
            a = f"[{i}:a:0]volume={c['volVoz'] / 100:.2f},{tempo}"
        a += ",aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
        if c["fadeIn"]:
            a += ",afade=t=in:st=0:d=0.3"
        if c["fadeOut"]:
            a += f",afade=t=out:st={max(0, dur_out - 0.3):.3f}:d=0.3"
        filtros.append(a + f",asetpts=PTS-STARTPTS[a{i}]")
        alabels.append(f"[a{i}]")
    n = len(edl["clipes"])
    filtros.append("".join(x for par in zip(vlabels, alabels) for x in par) + f"concat=n={n}:v=1:a=1[vc][ac]")
    total = sum((c["fim"] - c["ini"]) / c["vel"] for c in edl["clipes"])
    vatual = "[vc]"
    # legenda (karaokê do app, com os tempos remapeados)
    if (edl.get("legenda") or {}).get("ativa") and sessao.get("palavras"):
        words = _palavras_remapeadas(sessao, edl)
        if words:
            ass = os.path.join(pasta, "legenda.ass")
            with open(ass, "w", encoding="utf-8") as fa:
                fa.write(legenda.montar_ass(cfg, words, W, H))
            filtros.append(f"{vatual}ass='{legenda._escapar_filtro(ass)}'[vl]")
            vatual = "[vl]"
    # textos escritos na tela
    for k, t in enumerate(edl["textos"]):
        arq = os.path.join(pasta, f"texto_{k}.txt")
        with open(arq, "w", encoding="utf-8") as ft:
            ft.write(t["texto"])
        fonte = FONTE_TEXTO.replace(":", "\\:") if os.path.isfile(FONTE_TEXTO) else ""
        filtros.append(f"{vatual}drawtext=textfile='{legenda._escapar_filtro(arq)}'"
                       + (f":fontfile='{fonte}'" if fonte else "")
                       + f":fontsize={int(t['tam'] * H / 1920)}:fontcolor={_cor_ff(t['cor'])}:borderw={max(2, int(t['tam'] / 10))}"
                       f":bordercolor=black:x=(w-text_w)/2:y={t['y']:.3f}*h-text_h/2"
                       f":enable='between(t,{t['t0']:.3f},{t['t1']:.3f})'[vt{k}]")
        vatual = f"[vt{k}]"
    # sons + música
    amix = ["[ac]"]
    for filtro, rot in efeitos.sons([(x["tipo"], x["t"]) for x in edl["sfx"]], prefixo="sx"):
        filtros.append(filtro)
        amix.append(rot)
    mu = edl.get("musica") or {}
    if mu.get("nome") and mu.get("vol", 0) > 0:
        try:
            cam = musica.caminho_seguro(cfg, mu["nome"])
            if os.path.isfile(cam):
                args += ["-stream_loop", "-1", "-i", cam]
                filtros.append(f"[{n}:a:0]atrim=0:{total:.3f},volume={mu['vol'] / 100:.2f},aresample=48000,"
                               f"aformat=sample_fmts=fltp:channel_layouts=stereo,afade=t=out:st={max(0, total - 1.5):.3f}:d=1.5[mus]")
                amix.append("[mus]")
        except RuntimeError:
            pass
    if len(amix) > 1:
        filtros.append("".join(amix) + f"amix=inputs={len(amix)}:normalize=0:duration=first,alimiter=limit=0.95[af]")
    else:
        filtros.append("[ac]alimiter=limit=0.95[af]")
    with open(os.path.join(pasta, "filtro.txt"), "w", encoding="utf-8") as ff:
        ff.write(";\n".join(filtros))
    return args + ["-/filter_complex", os.path.join(pasta, "filtro.txt"), "-map", vatual, "-map", "[af]",
                   *va, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                   "-t", f"{total:.3f}", saida], total


def exportar(cfg, eid, edl):
    pasta = _pasta(cfg, eid)
    sessao = _ler(os.path.join(pasta, "sessao.json"))
    if not sessao:
        raise RuntimeError("essa edição não existe mais")
    edl = _validar(edl)
    if not edl["clipes"]:
        raise RuntimeError("a linha do tempo está vazia")
    _gravar(os.path.join(pasta, "edl.json"), edl)
    with _trava:
        viva = _sessoes.setdefault(eid, {"proxy": "pronto", "progresso": 100})
        if (viva.get("exportar") or {}).get("estado") == "fazendo":
            raise RuntimeError("já está exportando — espere terminar")
        viva["exportar"] = {"estado": "fazendo", "inicio": time.time()}
    threading.Thread(target=_exportar, args=(cfg, eid, sessao, edl), daemon=True).start()


def _exportar(cfg, eid, sessao, edl):
    pasta = _pasta(cfg, eid)
    destino_dir = os.path.join(cfg["avancado"]["pastaBase"], "Editados")
    os.makedirs(destino_dir, exist_ok=True)
    nome = re.sub(r'[<>:"/\\|?*\n\r]+', " ", sessao.get("nome") or "edição").strip()[:50] or "edição"
    saida = os.path.join(destino_dir, f"{time.strftime('%Y-%m-%d_%H%M')} {nome}.mp4")
    log = os.path.join(pasta, "exportar.log")
    try:
        def rodar(va):
            args, total = _montar(cfg, sessao, edl, pasta, saida, va)
            with open(log, "a", encoding="utf-8") as fl:
                fl.write("\n" + " ".join(args) + "\n")
            err = _rodar_com_progresso(args[:5] + ["-progress", "pipe:1", "-nostats"] + args[5:], log, total,
                                       lambda pc: _sessoes[eid]["exportar"].__setitem__("progresso", pc))
            if err is not None or not os.path.isfile(saida):
                raise RuntimeError((err or "o ffmpeg não gerou o arquivo").strip()[-300:])
        va = encoder.args_video(cfg)
        try:
            rodar(va)
        except RuntimeError as e:
            if not (encoder.usa_nvenc(va) and re.search(r"nvenc|cuda|nvcuda|no capable devices", str(e), re.I)):
                raise
            encoder.marcar_nvenc_ruim("editor")
            rodar(list(encoder.X264_RAPIDO))
        with _trava:
            _sessoes[eid]["exportar"] = {"estado": "pronto", "saida": saida, "nome": os.path.basename(saida)}
    except Exception as e:
        with _trava:
            _sessoes[eid]["exportar"] = {"estado": "erro", "erro": str(e)[:400]}
