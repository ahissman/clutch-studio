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

from . import animacao, cor, efeitos, encoder, faixas, legenda, musica, proc

MARGEM = 20.0            # s de sobra antes/depois do corte no proxy (para poder esticar o trecho)
PROXY_ALTURA = 540
FONTE_TEXTO = "C:/Windows/Fonts/ariblk.ttf"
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
    sessao.update(eid=eid, nome=nome, fonte=fonte, offset=p_ini, fimProxy=p_fim, largura=w, altura=h, fps=fps,
                  durTotal=dur_total)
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
    out["transicoes"] = [{"id": k, "nome": v[0]} for k, v in animacao.TRANSICOES.items()]
    out["looks"] = [{"id": i, "nome": n} for i, n, _ in cor.LOOKS]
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
    for c in (edl.get("clipes") or [])[:120]:
        ini, fim = _num(c.get("ini"), 0, 0, 1e7), _num(c.get("fim"), 0, 0, 1e7)
        if fim - ini < 0.05:
            continue
        cor_c = c.get("cor") if isinstance(c.get("cor"), dict) else {}
        tr = c.get("trans") if isinstance(c.get("trans"), dict) else {}
        anim = c.get("anim") if isinstance(c.get("anim"), dict) else {}
        kz = sorted(({"t": _num(k.get("t"), 0, 0, 1e5), "v": _num(k.get("v"), 1, 1, 3),
                      "interp": k.get("interp") if k.get("interp") in animacao.INTERP else "linear"}
                     for k in (anim.get("zoom") or [])[:40] if isinstance(k, dict)), key=lambda k: k["t"])
        clipes.append({"ini": ini, "fim": fim, "vel": round(_num(c.get("vel"), 1, 0.25, 4), 3),
                       "cx": _num(c.get("cx"), 0.5, 0, 1), "volVoz": _num(c.get("volVoz"), 100, 0, 200),
                       "volJogo": _num(c.get("volJogo"), 100, 0, 200), "fadeIn": bool(c.get("fadeIn")),
                       "fadeOut": bool(c.get("fadeOut")),
                       "zooms": [{"t": _num(z.get("t"), 0, 0, 1e5), "d": _num(z.get("d"), .5, .2, 3), "f": _num(z.get("f"), .12, .03, .4)}
                                 for z in (c.get("zooms") or [])[:20] if isinstance(z, dict)],
                       "anim": {"zoom": kz},
                       "cor": {"look": cor_c.get("look") if cor_c.get("look") in cor.NUM_LOOK else "",
                               "forca": _num(cor_c.get("forca"), 100, 0, 100), "contraste": _num(cor_c.get("contraste"), 0, -100, 100),
                               "sat": _num(cor_c.get("sat"), 100, 0, 200), "vib": _num(cor_c.get("vib"), 0, -100, 100)},
                       "trans": {"tipo": tr.get("tipo") if tr.get("tipo") in animacao.TRANSICOES else "",
                                 "d": _num(tr.get("d"), 0.5, 0.2, 1.5)}})
    textos = [{"t0": _num(t.get("t0"), 0, 0, 1e5), "t1": _num(t.get("t1"), 2, 0, 1e5), "texto": str(t.get("texto") or "")[:120],
               "y": _num(t.get("y"), .2, .02, .95), "tam": _num(t.get("tam"), 80, 30, 200), "cor": str(t.get("cor") or "#FFFFFF")[:7]}
              for t in (edl.get("textos") or [])[:30] if isinstance(t, dict) and str(t.get("texto") or "").strip()]
    sfx = [{"t": _num(x.get("t"), 0, 0, 1e5), "tipo": "hit" if x.get("tipo") == "hit" else "sweep"}
           for x in (edl.get("sfx") or [])[:60] if isinstance(x, dict)]
    lg = edl.get("legenda") or {}
    mu = edl.get("musica") or {}
    return {"formato": edl.get("formato") if edl.get("formato") in ("9:16", "inteiro", "16:9") else "9:16",
            "clipes": clipes, "textos": textos, "sfx": sfx, "vinheta": _num(edl.get("vinheta"), 0, 0, 100),
            "legenda": {"ativa": bool(lg.get("ativa")),
                        "palavras": {str(k): str(v)[:40] for k, v in (lg.get("palavras") or {}).items()}},
            "musica": {"nome": os.path.basename(str(mu.get("nome") or "")), "vol": _num(mu.get("vol"), 25, 0, 100)}}


def _atempo(v):
    """atempo aceita 0,5–100 por filtro: abaixo de 0,5 encadeia (0,25 = 0,5 × 0,5)."""
    if abs(v - 1) < 1e-6:
        return "atempo=1.0"
    partes = []
    while v < 0.5:
        partes.append("atempo=0.5")
        v /= 0.5
    partes.append(f"atempo={v:.4f}")
    return ",".join(partes)


def _cor_ff(hexa):
    h = (hexa or "#FFFFFF").lstrip("#")
    return "0x" + (h if re.fullmatch(r"[0-9a-fA-F]{6}", h) else "FFFFFF")


def _dur(c):
    return (c["fim"] - c["ini"]) / c["vel"]


def _palavras_remapeadas(sessao, edl):
    """Tempos das palavras no vídeo FINAL — mesma regra do FilmCraft (sequence_words, web/edicao.js):
    a palavra fica no trecho que contém o MEIO dela; começo/fim cortados ao trecho; a velocidade escala."""
    edits = (edl.get("legenda") or {}).get("palavras") or {}
    out, pos = [], 0.0
    for c in edl["clipes"]:
        for i, w in enumerate(sessao.get("palavras") or []):
            ws, we = float(w["start"]), max(float(w["end"]), float(w["start"]))
            meio = ws + (we - ws) / 2
            if not (c["ini"] <= meio < c["fim"]):
                continue
            txt = edits.get(str(i), w["word"]).strip()
            if not txt:
                continue      # palavra apagada na tela
            out.append({"word": txt, "start": round(pos + (max(ws, c["ini"]) - c["ini"]) / c["vel"], 3),
                        "end": round(pos + (min(we, c["fim"]) - c["ini"]) / c["vel"], 3)})
        pos += _dur(c)
    out.sort(key=lambda w: w["start"])
    return out


def _bordas_transicao(edl, lim_ini, lim_fim):
    """Metade da transição em cada corte (no tempo do vídeo final). A transição fica CENTRADA no corte e usa
    um pedacinho de vídeo de antes/depois (como no FilmCraft), então nada muda de lugar na linha do tempo."""
    cs, meias = edl["clipes"], []
    for k in range(len(cs) - 1):
        a, b = cs[k], cs[k + 1]
        tr = a.get("trans") or {}
        if not tr.get("tipo"):
            meias.append(0.0)
            continue
        h = min(tr["d"] / 2, (lim_fim - a["fim"]) / a["vel"], (b["ini"] - lim_ini) / b["vel"],
                _dur(a) / 2 - 0.05, _dur(b) / 2 - 0.05)
        meias.append(round(h, 3) if h >= 0.05 else 0.0)
    return meias


def _montar(cfg, sessao, edl, pasta, saida, va, gpu=False):
    W, H = (1920, 1080) if edl["formato"] == "16:9" else (1080, 1920)
    sw, sh = sessao["largura"], sessao["altura"]
    f = sessao.get("faixas") or {}
    separado = f.get("modo") == "separado" and f.get("voz") and f.get("jogo")
    fps = min(60, round(sessao.get("fps") or 30))
    lim_fim = sessao.get("durTotal") or proc.duracao_midia(sessao["fonte"]) or sessao.get("fimProxy") or 1e9
    meias = _bordas_transicao(edl, 0.0, lim_fim)
    args = ["ffmpeg", "-hide_banner", "-y", "-v", "error"]
    filtros = []
    cs = edl["clipes"]
    pos_out = 0.0
    starts = []
    for i, c in enumerate(cs):
        pre = meias[i - 1] if i > 0 else 0.0
        pos = meias[i] if i < len(cs) - 1 else 0.0
        starts.append(pos_out)
        dur_out = _dur(c)
        pos_out += dur_out
        s_ini = c["ini"] - pre * c["vel"]
        s_len = (c["fim"] - c["ini"]) + (pre + pos) * c["vel"]
        if gpu:
            args += ["-hwaccel", "cuda"]      # decodifica na placa (NVDEC); os filtros recebem o quadro pronto
        args += ["-ss", f"{s_ini:.3f}", "-t", f"{s_len:.3f}", "-i", sessao["fonte"]]
        T = f"(t-{pre:.3f})"                   # tempo do trecho (0 = onde ele começa no vídeo final)
        v = f"[{i}:v:0]setpts=(PTS-STARTPTS)/{c['vel']},fps={fps}"
        if edl["formato"] == "9:16":
            cw = int(sh * 9 / 16) // 2 * 2
            x = int(max(0, min(sw - cw, c["cx"] * sw - cw / 2)))
            v += f",crop={cw}:{sh // 2 * 2}:{x}:0,scale={W}:{H}"
        elif edl["formato"] == "inteiro":
            v += (f",split[f{i}a][f{i}b];[f{i}a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:3,"
                  f"eq=brightness=-0.12[f{i}c];[f{i}b]scale={W}:-2[f{i}d];[f{i}c][f{i}d]overlay=0:(H-h)/2")
        else:
            v += f",scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2"
        if not cor.neutro(c.get("cor")):       # filtro de cor do FilmCraft como tabela 3D
            v += f",lut3d=file='{legenda._escapar_filtro(cor.arquivo_cube(c['cor'], os.path.join(pasta, 'cor')))}'"
        zexpr = []
        if c["zooms"]:
            zexpr.append("(1+" + "+".join(f"{zz['f']}*between({T},{zz['t']:.3f},{zz['t'] + zz['d']:.3f})" for zz in c["zooms"]) + ")")
        if (c.get("anim") or {}).get("zoom"):
            zexpr.append("(" + animacao.expr_ffmpeg(c["anim"]["zoom"], T) + ")")
        if zexpr:
            z = "*".join(zexpr)
            v += f",scale=w='trunc({W}*max(1,{z})/2)*2':h='trunc({H}*max(1,{z})/2)*2':eval=frame,crop={W}:{H}"
        if c["fadeIn"]:
            v += f",fade=t=in:st={pre:.3f}:d=0.3"
        if c["fadeOut"]:
            v += f",fade=t=out:st={max(0, pre + dur_out - 0.3):.3f}:d=0.3"
        v += ",setsar=1,format=yuv420p"
        filtros.append(v + f"[v{i}]")
        tempo = _atempo(c["vel"])
        if separado:
            vz, jg = int(f["voz"]) - 1, int(f["jogo"]) - 1
            a = (f"[{i}:a:{vz}]volume={c['volVoz'] / 100:.2f}[av{i}];[{i}:a:{jg}]volume={c['volJogo'] / 100:.2f}[aj{i}];"
                 f"[av{i}][aj{i}]amix=inputs=2:normalize=0,{tempo}")
        else:
            a = f"[{i}:a:0]volume={c['volVoz'] / 100:.2f},{tempo}"
        a += ",aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
        if c["fadeIn"]:
            a += f",afade=t=in:st={pre:.3f}:d=0.3"
        if c["fadeOut"]:
            a += f",afade=t=out:st={max(0, pre + dur_out - 0.3):.3f}:d=0.3"
        filtros.append(a + f",asetpts=PTS-STARTPTS[a{i}]")
    n = len(cs)
    # junta os trechos: corte seco = concat; com transição = xfade (vídeo) + acrossfade (som, potência constante)
    cv, ca = "[v0]", "[a0]"
    for i in range(1, n):
        h = meias[i - 1]
        if h > 0:
            rgb, xf = animacao.filtro_xfade(cs[i - 1]["trans"]["tipo"], 2 * h, starts[i] - h)
            if rgb:
                filtros.append(f"{cv}format=gbrp[xa{i}];[v{i}]format=gbrp[xb{i}];[xa{i}][xb{i}]{xf},format=yuv420p[xv{i}]")
            else:
                filtros.append(f"{cv}[v{i}]{xf}[xv{i}]")
            filtros.append(f"{ca}[a{i}]acrossfade=d={2 * h:.3f}:c1=qsin:c2=qsin[xa_{i}]")
            cv, ca = f"[xv{i}]", f"[xa_{i}]"
        else:
            filtros.append(f"{cv}{ca}[v{i}][a{i}]concat=n=2:v=1:a=1[xv{i}][xa_{i}]")
            cv, ca = f"[xv{i}]", f"[xa_{i}]"
    total = sum(_dur(c) for c in cs)
    vatual, entradas = cv, n
    # vinheta do FilmCraft (máscara multiplicada) — no vídeo todo
    if edl.get("vinheta", 0) > 0:
        mask = cor.mascara_vinheta(edl["vinheta"], W, H, os.path.join(pasta, "cor"))
        args += ["-loop", "1", "-framerate", str(fps), "-i", mask]
        filtros.append(f"{vatual}format=gbrp[vg0];[{entradas}:v]format=gbrp,scale={W}:{H}[vgm];"
                       f"[vg0][vgm]blend=all_mode=multiply:shortest=1,format=yuv420p[vgn]")
        vatual, entradas = "[vgn]", entradas + 1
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
    amix = [ca]
    for filtro, rot in efeitos.sons([(x["tipo"], x["t"]) for x in edl["sfx"]], prefixo="sx"):
        filtros.append(filtro)
        amix.append(rot)
    mu = edl.get("musica") or {}
    if mu.get("nome") and mu.get("vol", 0) > 0:
        try:
            cam = musica.caminho_seguro(cfg, mu["nome"])
            if os.path.isfile(cam):
                args += ["-stream_loop", "-1", "-i", cam]
                filtros.append(f"[{entradas}:a:0]atrim=0:{total:.3f},volume={mu['vol'] / 100:.2f},aresample=48000,"
                               f"aformat=sample_fmts=fltp:channel_layouts=stereo,afade=t=out:st={max(0, total - 1.5):.3f}:d=1.5[mus]")
                amix.append("[mus]")
                entradas += 1
        except RuntimeError:
            pass
    if len(amix) > 1:
        filtros.append("".join(amix) + f"amix=inputs={len(amix)}:normalize=0:duration=first,alimiter=limit=0.95[af]")
    else:
        filtros.append(f"{ca}alimiter=limit=0.95[af]")
    with open(os.path.join(pasta, "filtro.txt"), "w", encoding="utf-8") as ff:
        ff.write(";\n".join(filtros))
    return args + ["-/filter_complex", os.path.join(pasta, "filtro.txt"), "-map", vatual, "-map", "[af]",
                   *va, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                   "-t", f"{total:.3f}", saida], total


# ───────────────────────────── fala, pausas e prévias ─────────────────────────────
def _mapa_voz(sessao):
    """Faixa de áudio a ouvir para fala/pausas: a da VOZ quando o OBS gravou separado; senão a 1ª."""
    f = sessao.get("faixas") or {}
    if f.get("modo") == "separado" and f.get("voz"):
        return ["-map", f"0:a:{int(f['voz']) - 1}"]
    return ["-map", "0:a:0?"]


def transcrever(cfg, eid):
    """Whisper LOCAL (faster-whisper no venv, na placa de vídeo quando dá) palavra a palavra só do pedaço
    aberto no editor. É a única parte que usa IA — sem ela não dá para saber o que foi falado."""
    pasta = _pasta(cfg, eid)
    s = _ler(os.path.join(pasta, "sessao.json"))
    if not s:
        raise RuntimeError("essa edição não existe mais")
    with _trava:
        viva = _sessoes.setdefault(eid, {"proxy": "pronto", "progresso": 100})
        if (viva.get("fala") or {}).get("estado") == "fazendo":
            return
        viva["fala"] = {"estado": "fazendo", "fase": "separando o áudio…"}
    threading.Thread(target=_transcrever, args=(cfg, eid, pasta, s), daemon=True).start()


def _transcrever(cfg, eid, pasta, s):
    from . import transcricao
    try:
        wav = os.path.join(pasta, "clip_audio_ed_0.wav")
        dur = max(0.1, s["fimProxy"] - s["offset"])
        r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", f"{s['offset']:.3f}",
                            "-t", f"{dur:.3f}", "-i", s["fonte"], *_mapa_voz(s), "-vn", "-ar", "16000", "-ac", "1", wav],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=1800, creationflags=proc.FLAGS_SEM_JANELA)
        if r.returncode != 0 or not os.path.isfile(wav):
            raise RuntimeError("não consegui separar o áudio: " + r.stderr.decode("utf-8", "replace")[-200:])
        _sessoes[eid]["fala"]["fase"] = "ouvindo a fala (Whisper no seu PC)…"
        py = transcricao._python_local(cfg)
        idioma = str((cfg.get("canal") or {}).get("idioma") or "pt")
        rr = subprocess.run([py, os.path.join(config_raiz(), "motor", "transcribe_local.py"), "clipe", "ed", "0", idioma],
                            env=transcricao._env_local(cfg, pasta), stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=6 * 3600, creationflags=proc.FLAGS_SEM_JANELA)
        dados = _ler(os.path.join(pasta, "words_ed_0.json"), {}) or {}
        ws = dados.get("words") or []
        if rr.returncode != 0 and not ws:
            raise RuntimeError("o Whisper falhou: " + rr.stderr.decode("utf-8", "replace").strip()[-240:])
        s["palavras"] = [{"word": str(w.get("word") or "").strip(), "start": round(float(w["start"]) + s["offset"], 3),
                          "end": round(float(w["end"]) + s["offset"], 3)} for w in ws if "start" in w and str(w.get("word") or "").strip()]
        _gravar(os.path.join(pasta, "sessao.json"), s)
        with _trava:
            _sessoes[eid]["fala"] = {"estado": "pronto", "palavras": len(s["palavras"])}
    except Exception as e:  # noqa: BLE001 — o erro aparece na tela do editor
        with _trava:
            _sessoes[eid]["fala"] = {"estado": "erro", "erro": str(e)[:300]}


def config_raiz():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def silencios(cfg, eid, minimo=0.6, limiar_db=-35):
    """Silêncios do vídeo original (segundos do original) pela faixa de VOZ — sem IA: só o volume do som
    (filtro silencedetect do ffmpeg). O editor aplica a mesma regra do FilmCraft (find_pauses)."""
    s = _ler(os.path.join(_pasta(cfg, eid), "sessao.json"))
    if not s:
        raise RuntimeError("essa edição não existe mais")
    dur = max(0.1, s["fimProxy"] - s["offset"])
    r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-ss", f"{s['offset']:.3f}", "-t", f"{dur:.3f}", "-i", s["fonte"],
                        *_mapa_voz(s), "-vn", "-af", f"silencedetect=n={float(limiar_db):.0f}dB:d={max(0.2, float(minimo)):.2f}",
                        "-f", "null", "-"], stdin=subprocess.DEVNULL, capture_output=True, timeout=1800,
                       creationflags=proc.FLAGS_SEM_JANELA)
    txt = r.stderr.decode("utf-8", "replace")
    out, ini = [], None
    for m in re.finditer(r"silence_(start|end): (-?[\d.]+)", txt):
        t = float(m.group(2)) + s["offset"]
        if m.group(1) == "start":
            ini = max(s["offset"], t)
        elif ini is not None:
            out.append({"ini": round(ini, 3), "fim": round(t, 3)})
            ini = None
    if ini is not None:
        out.append({"ini": round(ini, 3), "fim": round(s["fimProxy"], 3)})
    return out


def previa_transicao(cfg, eid, edl, k):
    """2 segundos em volta do corte k, de verdade (mesmo código da exportação), em 540p, para ver a transição."""
    pasta = _pasta(cfg, eid)
    s = _ler(os.path.join(pasta, "sessao.json"))
    if not s:
        raise RuntimeError("essa edição não existe mais")
    edl = _validar(edl)
    cs = edl["clipes"]
    k = int(k)
    if not (0 <= k < len(cs) - 1):
        raise RuntimeError("escolha um corte entre dois trechos")
    a, b = dict(cs[k]), dict(cs[k + 1])
    a["ini"] = max(a["ini"], a["fim"] - 1.2 * a["vel"])
    b["fim"] = min(b["fim"], b["ini"] + 1.2 * b["vel"])
    mini = dict(edl, clipes=[a, b], textos=[], sfx=[], legenda={"ativa": False, "palavras": {}}, musica={"nome": "", "vol": 0})
    saida = os.path.join(pasta, f"previa_trans_{k}.mp4")
    args, total = _montar(cfg, s, mini, pasta, saida, ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30"])
    r = subprocess.run(args[:1] + ["-nostdin"] + args[1:], stdin=subprocess.DEVNULL, capture_output=True, timeout=300,
                       creationflags=proc.FLAGS_SEM_JANELA)
    if r.returncode != 0 or not os.path.isfile(saida):
        raise RuntimeError("não consegui fazer a prévia: " + r.stderr.decode("utf-8", "replace")[-240:])
    return saida


def demo_transicao(cfg, tipo):
    """Mini vídeo (2 s, 180×320) mostrando a transição entre duas cenas de teste — para a miniatura animada."""
    if tipo not in animacao.TRANSICOES:
        raise RuntimeError("transição desconhecida")
    pasta = os.path.join(cfg["avancado"]["pastaBase"], "_editor", "_demos")
    os.makedirs(pasta, exist_ok=True)
    saida = os.path.join(pasta, f"trans_{tipo}_v1.mp4")
    if os.path.isfile(saida):
        return saida
    _, xf = animacao.filtro_xfade(tipo, 0.8, 0.6)
    fc = ("[0:v]format=gbrp[a];[1:v]format=gbrp[b];[a][b]" + xf + ",format=yuv420p[v]")
    r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=s=180x320:r=30:d=2,hue=h=60",
                        "-f", "lavfi", "-i", "smptebars=s=180x320:r=30:d=2",
                        "-filter_complex", fc, "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-t", "2", saida],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=120, creationflags=proc.FLAGS_SEM_JANELA)
    if r.returncode != 0 or not os.path.isfile(saida):
        raise RuntimeError("não consegui fazer a demonstração: " + r.stderr.decode("utf-8", "replace")[-200:])
    return saida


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
        def rodar(va, gpu=False):
            args, total = _montar(cfg, sessao, edl, pasta, saida, va, gpu)
            with open(log, "a", encoding="utf-8") as fl:
                fl.write("\n" + " ".join(args) + "\n")
            err = _rodar_com_progresso(args[:5] + ["-progress", "pipe:1", "-nostats"] + args[5:], log, total,
                                       lambda pc: _sessoes[eid]["exportar"].__setitem__("progresso", pc))
            if err is not None or not os.path.isfile(saida):
                raise RuntimeError((err or "o ffmpeg não gerou o arquivo").strip()[-300:])
        va = encoder.args_video(cfg)
        try:
            rodar(va, gpu=encoder.usa_nvenc(va))     # placa NVIDIA: decodifica (NVDEC) e codifica (NVENC) na GPU
        except RuntimeError as e:
            if not (encoder.usa_nvenc(va) and re.search(r"nvenc|cuda|nvcuda|nvdec|cuvid|no capable devices|hwaccel", str(e), re.I)):
                raise
            try:
                rodar(va, gpu=False)                  # tenta só sem a decodificação na placa
            except RuntimeError as e2:
                if not re.search(r"nvenc|cuda|nvcuda|no capable devices", str(e2), re.I):
                    raise
                encoder.marcar_nvenc_ruim("editor")
                rodar(list(encoder.X264_RAPIDO), gpu=False)
        with _trava:
            _sessoes[eid]["exportar"] = {"estado": "pronto", "saida": saida, "nome": os.path.basename(saida)}
    except Exception as e:
        with _trava:
            _sessoes[eid]["exportar"] = {"estado": "erro", "erro": str(e)[:400]}
