# -*- coding: utf-8 -*-
"""compilado.py — Clutch Studio: o COMPILADO ENGRAÇADO.

Junta momentos de vários clipes (de qualquer projeto que ainda tenha o vídeo original)
num Short só, de até 60 s, com UMA música:
  - cada momento vira uma peça de 8–15 s: ~2,5 s antes do pico (contexto) + a reação;
  - com batida marcada, cada peça dura um número INTEIRO de batidas → toda troca de cena
    cai numa batida, e o DROP da música cai no pico do melhor momento;
  - cada peça é renderizada como um Short normal (layout/câmera/legenda) e depois emendada;
  - sai no Histórico como um Short comum (com música + sem música + youtube.txt).

Etapa 8 (aba Cortar → 🎞️ Compilado):
  - TEMAS: engraçado, Top fails, Top ação, melhores da semana, sem tema. O tema pré-marca os momentos,
    escreve o título e põe uma faixa com o tema nos 2,5 s iniciais; nos "Top N" cada momento ganha
    o número (#5 … #1) e a ordem é crescente (o melhor fecha);
  - ORDEM: crescente por nota (padrão: o melhor no final), melhor no começo, ou melhor no final;
  - TRANSIÇÕES curtas que não mudam a duração (as trocas continuam na batida): corte seco, flash, escurecer;
  - FORMATO: Short (até 60 s, peças de 8–15 s) ou vídeo LONGO 16:9 (até 15 min, cada momento inteiro, até 60 s).
"""
import datetime as dt
import math
import os
import shutil
import subprocess

from . import audio_final, cortes as mod_cortes, encoder, estado, faixas, layouts, legenda, musica, perfis, \
    pipeline, proc, projeto, publicar_textos

PECA_MIN, PECA_MAX, TOTAL_MAX = 8.0, 15.0, 60.0
LONGO_PECA_MAX, LONGO_TOTAL_MAX, LONGO_MAX_ITENS = 60.0, 900.0, 30
TEMAS = {
    "engracado": {"rotulo": "😂 Momentos engraçados", "titulo": "😂 {n} momentos mais engraçados{jogo}",
                  "faixa": "MOMENTOS ENGRAÇADOS 😂", "tipos": ["engracado"], "ranking": False},
    "fails": {"rotulo": "💀 Top fails", "titulo": "💀 TOP {n} FAILS{jogo}", "faixa": "TOP {n} FAILS 💀",
              "tipos": ["fail", "bug"], "ranking": True},
    "acao": {"rotulo": "💥 Top momentos de ação", "titulo": "💥 TOP {n} momentos de ação{jogo}",
             "faixa": "TOP {n} AÇÃO 💥", "tipos": ["acao", "clutch"], "ranking": True},
    "semana": {"rotulo": "📅 Melhores da semana", "titulo": "📅 Melhores momentos da semana{jogo}",
               "faixa": "MELHORES DA SEMANA 📅", "tipos": [], "ranking": False, "dias": 7},
    "livre": {"rotulo": "🎬 Sem tema", "titulo": "🎬 {n} melhores momentos{jogo}", "faixa": "", "tipos": [],
              "ranking": False},
}
ORDENS = ("crescente", "comeco", "final")
TRANSICOES = ("corte", "flash", "escurecer")
TRANSICAO_S = 0.18
CONTEXTO = 2.5                     # segundos ANTES do pico (regra: no máximo 2–3 s de contexto)
ENGRACADO = ("engracado",)
TALVEZ = ("fail", "bug")           # costumam ser engraçados também


# ------------------------------------------------------------------ lista de momentos
def listar(cfg):
    """Momentos de todos os projetos que ainda têm o vídeo original. Engraçados primeiro."""
    base = cfg["avancado"]["pastaBase"]
    itens = []
    try:
        nomes = sorted(os.listdir(base), reverse=True)
    except OSError:
        nomes = []
    for nome in nomes:
        pasta = os.path.join(base, nome)
        if not os.path.isdir(pasta) or nome.startswith("_") or nome.lower() in pipeline.WHITELIST_LIMPEZA:
            continue
        cp = pipeline._ler_cp(pasta)
        if not cp or cp.get("tipo") == "compilado" or not cp.get("videoId"):
            continue
        vid = cp["videoId"]
        dados = projeto.carregar(pasta, vid)
        if not dados or not dados.get("candidatos"):
            continue
        tem_video = os.path.exists(os.path.join(pasta, f"video_{vid}.mp4"))
        for c in dados["candidatos"]:
            tipo = c.get("tipo") or ""
            thumb = f"thumb_cand_{c['id']}.jpg"
            itens.append({
                "pasta": nome, "projeto": cp.get("videoTitle") or vid, "id": c["id"],
                "title": c.get("title") or "", "tipo": tipo, "tipoRotulo": c.get("tipoRotulo") or "",
                "score": c.get("score") or 0, "start": c.get("start"), "end": c.get("end"),
                "status": c.get("status"),
                "aprovado": c.get("status") in ("aprovado", "renderizando", "pronto"),
                "data": nome[:10],
                "thumb": thumb if os.path.exists(os.path.join(pasta, thumb)) else None,
                "videoDisponivel": tem_video,
                "grupo": "engracado" if tipo in ENGRACADO else ("talvez" if tipo in TALVEZ else "outro"),
            })
    ordem = {"engracado": 0, "talvez": 1, "outro": 2}
    itens.sort(key=lambda x: (not x["videoDisponivel"], ordem[x["grupo"]], -float(x["score"] or 0)))
    return itens


# ------------------------------------------------------------------ peças e plano
def _pico(sa, sv, ini, fim):
    """Segundos (desde ini) do momento mais forte: risada, grito, impacto do jogo ou clarão."""
    melhor_v, melhor_t = 0.0, None
    fontes = []
    if sa:
        hop = float(sa.get("hop") or 0.5)
        fontes += [(sa.get("riso"), hop, 1.0), (sa.get("grito"), hop, 0.9), (sa.get("impacto"), hop, 0.9)]
    if sv:
        fontes.append((sv.get("clarao"), 1.0 / float(sv.get("fps") or 2.0), 0.7))
    for arr, hop, peso in fontes:
        arr = arr or []
        for k in range(max(0, int(ini / hop)), min(len(arr), int(fim / hop) + 1)):
            v = float(arr[k] or 0) * peso
            if v > melhor_v:
                melhor_v, melhor_t = v, k * hop - ini
    if melhor_t is None or melhor_v < 0.15:
        melhor_t = (fim - ini) / 3.0          # sem pico claro: 1/3 do trecho
    return max(0.0, min(fim - ini, melhor_t))


def pecas_de(cfg, escolha):
    """[{pasta, id}] → peças com o pico na fonte e a duração do vídeo original."""
    base = cfg["avancado"]["pastaBase"]
    saida = []
    for e in escolha or []:
        pasta = os.path.join(base, os.path.basename(str(e.get("pasta") or "")))
        cp = pipeline._ler_cp(pasta)
        if not cp or not cp.get("videoId"):
            raise RuntimeError(f"projeto não encontrado: {e.get('pasta')}")
        vid = cp["videoId"]
        dados = projeto.carregar(pasta, vid)
        c = next((x for x in dados.get("candidatos") or [] if x.get("id") == e.get("id")), None)
        if not c:
            raise RuntimeError(f"momento {e.get('id')} não encontrado em {cp.get('videoTitle') or vid}")
        video = os.path.join(pasta, f"video_{vid}.mp4")
        if not os.path.exists(video):
            raise RuntimeError(f"o vídeo original de '{cp.get('videoTitle') or vid}' já foi limpo — tire esse momento")
        sa, sv = pipeline._sinais(pasta, vid)
        dur_video = float(cp.get("duracao") or dados.get("duracao") or proc.duracao_midia(video) or c["end"])
        saida.append({"pasta": pasta, "vid": vid, "c": c, "titulo": c.get("title") or c["id"],
                      "score": float(c.get("score") or 0),
                      "pico": float(c["start"]) + _pico(sa, sv, float(c["start"]), float(c["end"])),
                      "durVideo": dur_video})
    return saida


def _sincroniza(cfg, analise, tem_musica):
    """(sincroniza?, motivo se não)."""
    if not tem_musica:
        return False, "sem música — só o som do jogo"
    modo = ((cfg or {}).get("musica") or {}).get("sincronia") or "auto"
    if modo == "so_musica":
        return False, "só a música de fundo (escolhido nas Configurações)"
    if not analise or not analise.get("bpm"):
        return False, "não consegui medir a batida — só de fundo"
    if modo == "auto" and float(analise.get("clareza") or 0) < musica.CLAREZA_MARCADA:
        return False, f"música calma, sem batida marcada (clareza {float(analise.get('clareza') or 0):.2f}) — só de fundo"
    return True, ""


def _em_batidas(alvo, p):
    """Duração perto de `alvo` (8–15 s) com número inteiro de COMPASSOS (4 batidas); se não couber, de batidas."""
    for passo in (4, 1):
        opcoes = [nb * p for nb in range(passo, int(PECA_MAX / p) + 1, passo) if PECA_MIN - 1e-6 <= nb * p <= PECA_MAX + 1e-6]
        cabe = [d for d in opcoes if d <= alvo + 1e-6]
        if cabe:
            return max(cabe)
        if opcoes:
            return min(opcoes)
    return max(p, round(alvo / p) * p)


def _ordenar(pecas, ordem):
    por_nota = sorted(pecas, key=lambda x: -x["score"])
    melhor, resto = por_nota[0], por_nota[1:]
    if ordem == "crescente":
        return list(reversed(por_nota))                # da menor nota para a maior: o melhor fecha
    if ordem == "final":
        return resto + [melhor]                        # o 2º melhor abre, o melhor fecha
    return [melhor] + resto[1:] + resto[:1]            # o melhor abre (gancho), o 2º melhor fecha


def _planejar_longo(pecas, ordem):
    """Vídeo longo 16:9: cada momento entra inteiro (até 60 s), sem sincronia com a batida."""
    if len(pecas) > LONGO_MAX_ITENS:
        raise RuntimeError(f"no vídeo longo cabem até {LONGO_MAX_ITENS} momentos")
    plano, t = [], 0.0
    for pc in _ordenar(pecas, ordem):
        c = pc["c"]
        ini = max(0.0, float(c["start"]))
        fim = min(float(c["end"]), ini + LONGO_PECA_MAX, pc["durVideo"])
        dur = round(fim - ini, 3)
        if t + dur > LONGO_TOTAL_MAX:
            break
        plano.append({**pc, "ini": round(ini, 3), "fim": round(fim, 3), "dur": dur,
                      "lead": round(max(0.0, pc["pico"] - ini), 3), "t0": round(t, 3)})
        t += dur
    return {"pecas": plano, "total": round(t, 3), "offset": 0.0, "sincronizou": False,
            "motivo": "vídeo longo — a música fica só de fundo", "bpm": None}


def planejar(cfg, pecas, analise=None, ordem="comeco", tem_musica=True, longo=False):
    """Ordem, início/fim de cada peça na fonte e de que segundo a música começa.
    Devolve {pecas: [{..., ini, fim, dur, t0}], total, offset, sincronizou, motivo, bpm}."""
    n = len(pecas)
    if n < 2:
        raise RuntimeError("escolha pelo menos 2 momentos para o compilado")
    if longo:
        return _planejar_longo(pecas, ordem)
    if n * PECA_MIN > TOTAL_MAX + 1e-6:
        raise RuntimeError(f"cabem no máximo {int(TOTAL_MAX // PECA_MIN)} momentos em 60 s (cada um tem pelo menos 8 s)")
    sinc, motivo = _sincroniza(cfg, analise, tem_musica)
    p = 60.0 / float(analise["bpm"]) if sinc else None
    alvo = min(PECA_MAX, TOTAL_MAX / n)

    seq = _ordenar(pecas, ordem)

    plano = []
    for pc in seq:
        lead = CONTEXTO
        dur = alvo
        if sinc:
            lead = max(1, round(CONTEXTO / p)) * p      # contexto = número inteiro de batidas
            dur = _em_batidas(alvo, p)
        if pc["pico"] - lead < 0:                       # pico logo no começo do vídeo
            lead = (math.floor(pc["pico"] / p) * p) if sinc else pc["pico"]
        ini = pc["pico"] - lead
        fim = ini + dur
        if fim > pc["durVideo"]:
            # o vídeo acaba logo depois do pico: encurta a peça (até 8 s) em vez de encher de contexto
            sobra = pc["durVideo"] - ini
            if sinc:
                dur = max(math.ceil(PECA_MIN / p - 1e-6), math.floor(sobra / p + 1e-6)) * p
            else:
                dur = max(PECA_MIN, sobra)
            dur = min(dur, pc["durVideo"])
            ini = max(0.0, min(ini, pc["durVideo"] - dur))
            fim = ini + dur
            lead = pc["pico"] - ini
        plano.append({**pc, "ini": round(ini, 3), "fim": round(fim, 3), "dur": round(dur, 3), "lead": round(lead, 3)})

    passo = p or 0.5
    while sum(x["dur"] for x in plano) > TOTAL_MAX + 1e-6:  # garante ≤ 60 s
        maior = max(plano, key=lambda x: x["dur"])
        if maior["dur"] - passo < min(PECA_MIN, maior["lead"] + 1.0):
            break
        maior["dur"] = round(maior["dur"] - passo, 3)
        maior["fim"] = round(maior["ini"] + maior["dur"], 3)
    t = 0.0
    for x in plano:
        x["t0"] = round(t, 3)
        t += x["dur"]
    total = round(t, 3)

    if not sinc:
        return {"pecas": plano, "total": total, "offset": 0.0, "sincronizou": False, "motivo": motivo, "bpm": None}

    bpm = float(analise["bpm"])
    pm = max(plano, key=lambda x: x["score"])     # o melhor momento (onde quer que ele esteja)
    A = pm["t0"] + pm["lead"]                       # instante do melhor momento no compilado
    usa_drop = float(analise.get("dropForca") or 0) >= 0.3
    if usa_drop:
        offset = float(analise.get("drop") or 0) - A
        if offset < 0:
            compasso = 4 * p
            offset += math.ceil(-offset / compasso) * compasso
    else:
        batidas = [b for b in (analise.get("batidas") or []) if b >= A]
        offset = (batidas[0] - A) if batidas else 0.0
    caiu_drop = usa_drop and abs(offset + A - float(analise.get("drop") or 0)) < 0.05
    motivo = (f"{'o drop' if caiu_drop else 'uma batida'} da música ({musica._mmss(offset + A)}) cai no melhor momento "
              f"(“{pm['titulo'][:40]}”) aos {A:.1f} s · as {len(plano)} trocas de cena caem na batida · {bpm:.0f} BPM")
    return {"pecas": plano, "total": total, "offset": round(offset, 3), "sincronizou": True, "motivo": motivo, "bpm": bpm}


# ------------------------------------------------------------------ render
FMT_AUDIO = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def _f(v):
    return f"{float(v):.3f}"


def _fps(caminho):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=avg_frame_rate", "-of", "default=nw=1:nk=1", caminho],
                           capture_output=True, text=True, timeout=60, creationflags=proc.FLAGS_SEM_JANELA)
        a, b = (r.stdout.strip() or "30/1").split("/")
        return float(a) / float(b or 1)
    except (OSError, ValueError, ZeroDivisionError, subprocess.SubprocessError):
        return 30.0


def _transicao(k, n, dur, tipo):
    """Filtro de transição da peça k (não muda a duração: as trocas continuam caindo na batida)."""
    d = _f(TRANSICAO_S)
    if tipo == "flash" and k > 0:
        return f",fade=t=in:st=0:d={d}:color=white"
    if tipo == "escurecer":
        f = f",fade=t=in:st=0:d={d}" if k > 0 else ""
        return f + (f",fade=t=out:st={_f(max(0.0, dur - TRANSICAO_S))}:d={d}" if k < n - 1 else "")
    return ""


def _sobreposicao(cfg, pasta, plano, tema, largura, altura):
    """.ass do compilado: faixa com o tema nos 2,5 s iniciais e, nos "Top N", o número de cada momento."""
    t = TEMAS.get(tema) or TEMAS["livre"]
    n = len(plano["pecas"])
    faixa = (t.get("faixa") or "").format(n=n)
    numeros = bool(t.get("ranking"))
    if not faixa and not numeros:
        return None
    cfg2 = dict(cfg)
    cfg2["legenda"] = dict(cfg.get("legenda") or {}, ativa=False)
    cfg2["textoTopo"] = dict(cfg.get("textoTopo") or {}, ativo=True, segundos=2.5)
    ass = legenda.montar_ass(cfg2, [], largura, altura, topo=faixa or None)
    if numeros:
        esc = float(altura) / 1920.0
        y = int(round((420 if altura > largura else 300) * esc))
        ev = []
        for k, x in enumerate(plano["pecas"]):
            num = n - k if tema in TEMAS and TEMAS[tema].get("ranking") else k + 1
            ini = x["t0"] + (2.5 if k == 0 and faixa else 0.0)
            fim = x["t0"] + x["dur"]
            if fim - ini < 0.5:
                continue
            ev.append(f"Dialogue: 2,{legenda._fmt(ini)},{legenda._fmt(fim)},Topo,,0,0,0,,"
                      f"{{\\an7\\pos({int(60 * esc)},{y})\\fs{int(130 * esc)}\\fad(120,0)}}#{num}")
        ass = ass.rstrip("\n") + "\n" + "\n".join(ev) + "\n"
    caminho = os.path.join(pasta, "compilado_sobreposicao.ass")
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(ass)
    return caminho


def _emendar(cfg, pasta, plano, arquivos, item, saida_final, saida_sem, transicao="corte", sobre=None):
    """Emenda as peças (imagem), monta o áudio (voz/jogo separados quando dá) e grava
    `saida_sem` (som do jogo) e, com música, `saida_final` (música entrando no offset do plano)."""
    log = os.path.join(pasta, "comandos.log")
    n, total = len(arquivos), plano["total"]
    fps = 60 if max(_fps(a) for a in arquivos) >= 50 else 30
    # 1) imagem: cada peça cortada na duração EXATA do plano (as trocas caem na batida)
    video = os.path.join(pasta, "compilado_video.mp4")
    partes = [f"[{k}:v]tpad=stop_mode=clone:stop_duration=1,fps={fps},trim=duration={_f(x['dur'])},"
              f"setpts=PTS-STARTPTS{_transicao(k, n, x['dur'], transicao)},setsar=1,format=yuv420p[v{k}]"
              for k, x in enumerate(plano["pecas"])]
    partes.append("".join(f"[v{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=0"
                  + (f",ass='{legenda._escapar_filtro(sobre)}'" if sobre else "") + "[v]")
    args = ["ffmpeg", "-y", "-v", "error"]
    for a in arquivos:
        args += ["-i", a]
    args += ["-filter_complex", ";".join(partes), "-map", "[v]", "-an"]
    encoder.rodar_ffmpeg(cfg, lambda va: args + va + ["-pix_fmt", "yuv420p", "-movflags", "+faststart", video],
                         log_arquivo=log, timeout=3600)
    # 2) áudio: voz e jogo separados (faixas do OBS) em todas as peças? senão, o som de cada peça
    fxs = [faixas.ler(x["pasta"], x["vid"]) for x in plano["pecas"]]
    separado = all(f.get("modo") == "separado" and f.get("voz") and f.get("jogo") for f in fxs)
    args = ["ffmpeg", "-y", "-v", "error"]
    partes = []
    if separado:
        for k, x in enumerate(plano["pecas"]):
            args += ["-ss", _f(x["ini"]), "-t", _f(x["dur"] + 0.5), "-i", os.path.join(x["pasta"], f"video_{x['vid']}.mp4")]
        for nome, chave in (("voz", "voz"), ("jogo", "jogo")):
            for k, x in enumerate(plano["pecas"]):
                partes.append(f"[{k}:a:{int(fxs[k][chave]) - 1}]{FMT_AUDIO},apad,atrim=duration={_f(x['dur'])},"
                              f"asetpts=PTS-STARTPTS[{nome}{k}]")
            partes.append("".join(f"[{nome}{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1[{nome}]")
        stems = [os.path.join(pasta, "compilado_voz.wav"), os.path.join(pasta, "compilado_jogo.wav")]
        args += ["-filter_complex", ";".join(partes), "-map", "[voz]", stems[0], "-map", "[jogo]", stems[1]]
    else:
        for a in arquivos:
            args += ["-i", a]
        for k, x in enumerate(plano["pecas"]):
            partes.append(f"[{k}:a:0]{FMT_AUDIO},apad,atrim=duration={_f(x['dur'])},asetpts=PTS-STARTPTS[b{k}]")
        partes.append("".join(f"[b{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1[base]")
        stems = [os.path.join(pasta, "compilado_som.wav")]
        args += ["-filter_complex", ";".join(partes), "-map", "[base]", stems[0]]
    proc.rodar(args, log_arquivo=log, timeout=1800)
    # 3) versão sem música (som do jogo + voz, como gravado)
    ent = ["-i", video] + sum((["-i", s] for s in stems), [])
    fim_audio = ("," + audio_final.LOUDNORM if audio_final.opcoes(cfg)[0] else "") + "[aout]"   # Etapa 7
    mix_sem = ("[1:a][2:a]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95" if separado
               else "[1:a]anull") + fim_audio
    proc.rodar(["ffmpeg", "-y", "-v", "error"] + ent + ["-filter_complex", mix_sem, "-map", "0:v", "-map", "[aout]",
               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", _f(total), "-movflags", "+faststart",
               saida_sem],
               log_arquivo=log, timeout=1800)
    info = {"separado": separado, "abaixou": False}
    if item:
        # 4) versão com música (mesma mixagem do Short normal: a música abaixa quando você fala)
        m = cfg.get("musica") or {}
        vol_m = max(0, min(100, int(m.get("volume", 25)))) / 100.0
        vol_j = max(0, min(100, int(m.get("volumeJogo", 100)))) / 100.0
        im = len(stems) + 1
        mus = (f"[{im}:a]atrim=start={_f(plano['offset'])},asetpts=PTS-STARTPTS,{FMT_AUDIO},atrim=end={_f(total)},"
               f"volume={_f(vol_m)},afade=t=in:d=0.4,afade=t=out:st={_f(max(0.0, total - 1.5))}:d=1.5[mus]")
        if separado:
            partes = ["[1:a]asplit=2[voz][vozsc]", f"[2:a]volume={_f(vol_j)}[jogo]", mus]
            if m.get("abaixarNaFala", True):
                partes.append("[mus][vozsc]sidechaincompress=threshold=0.01:ratio=3:level_sc=3:attack=20:release=450[musd]")
                info["abaixou"] = True
            else:
                partes.append("[vozsc]anullsink;[mus]anull[musd]")
            partes.append("[voz][jogo][musd]amix=inputs=3:normalize=0:duration=first,alimiter=limit=0.95" + fim_audio)
        else:
            partes = [mus, "[1:a][mus]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95" + fim_audio]
        proc.rodar(["ffmpeg", "-y", "-v", "error"] + ent + ["-stream_loop", "-1", "-i", item["caminho"],
                   "-filter_complex", ";".join(partes), "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
                   "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", _f(total), "-movflags", "+faststart", saida_final],
                   log_arquivo=log, timeout=1800)
    for s in stems + [video] + ([sobre] if sobre else []):
        try:
            os.remove(s)
        except OSError:
            pass
    return info


def _textos(cfg, plano, titulo, tema="engracado"):
    jogo = ""
    try:
        jogo = perfis.carregar((cfg.get("canal") or {}).get("jogo")).get("nome") or ""
    except Exception:
        pass
    jogo = "" if jogo in ("", "Genérico") else jogo
    n = len(plano["pecas"])
    t = TEMAS.get(tema) or TEMAS["engracado"]
    titulo = (titulo or "").strip() or t["titulo"].format(n=n, jogo=(" no " + jogo) if jogo else "")
    rank = bool(t.get("ranking"))
    desc = ("Qual foi o melhor? Comenta o número 👇\n\n"
            + "\n".join(f"{(n - k + 1) if rank else k}. {x['titulo']}" for k, x in enumerate(plano["pecas"], 1)))
    return titulo[:100], desc[:500]


def _escolher_musica(cfg, musica_nome, semente):
    """'' / 'canal' = a música das Configurações · 'nenhuma' = sem música · nome = aquela música."""
    if musica_nome == "nenhuma":
        return None
    if musica_nome and musica_nome != "canal":
        caminho = musica.caminho_seguro(cfg, musica_nome)
        return {"nome": os.path.basename(caminho), "caminho": caminho}
    return musica.escolher(cfg, semente=semente)


def montar(cfg, escolha, ordem="crescente", musica_nome="canal", titulo="", tema="engracado", formato_saida="short",
           transicao="corte"):
    """Thread do compilado (usa o mesmo painel de progresso dos cortes)."""
    estado.iniciar_execucao()
    estado.resumo(canal=cfg["canal"].get("nome") or cfg.get("_id"), canalId=cfg.get("_id"), fase="compilado")
    pasta = None
    try:
        for eid in estado.estado["etapas"]:
            if eid not in ("preparar", "enquadrar", "renderizar", "legendar", "finalizar"):
                estado.etapa(eid, "pulado", "compilado")
        estado.etapa("preparar", "rodando", "juntando os momentos…")
        if not proc.tem_ffmpeg():
            raise RuntimeError("ffmpeg/ffprobe não encontrados no PATH")
        base = cfg["avancado"]["pastaBase"]
        agora = dt.datetime.now()
        vid = "cmp" + agora.strftime("%Y%m%d%H%M%S")
        pasta = os.path.join(base, agora.strftime("%Y-%m-%d_%H%M%S") + "_compilado")
        os.makedirs(pasta, exist_ok=True)
        estado.definir_pasta(pasta)
        pecas = pecas_de(cfg, escolha)
        item = _escolher_musica(cfg, musica_nome, vid)
        analise = None
        if item:
            estado.etapa("preparar", detalhe=f"ouvindo a batida de {item['nome']}…")
            analise = musica.analisar_batida(cfg, item["caminho"])
        longo = formato_saida == "longo"
        if (TEMAS.get(tema) or {}).get("ranking"):
            ordem = "crescente"                        # "Top N": contagem regressiva, o #1 fecha
        plano = planejar(cfg, pecas, analise, ordem, bool(item), longo=longo)
        n = len(plano["pecas"])
        estado.log(f"🎞️ compilado ({(TEMAS.get(tema) or TEMAS['livre'])['rotulo']}, "
                   f"{'vídeo longo 16:9' if longo else 'Short'}, transição: {transicao}): {n} momentos · {plano['total']:.1f} s"
                   + (f" · 🎵 {item['nome']}" if item else " · sem música"))
        estado.log(("🥁 " if plano["sincronizou"] else "") + plano["motivo"])
        estado.definir_cortes([{"index": k, "titulo": x["titulo"], "status": "pendente", "detalhe": f"{x['dur']:.1f} s"}
                               for k, x in enumerate(plano["pecas"], 1)])
        estado.etapa("preparar", "ok", f"{n} momentos · {plano['total']:.1f} s")

        formato = "16:9" if longo else (cfg["canal"].get("formato") or "9:16")
        if formato not in layouts.FORMATOS:
            formato = "9:16"
        largura, altura = layouts.FORMATOS[formato]
        arquivos = []
        for k, x in enumerate(plano["pecas"], 1):
            estado.checar_cancelado()
            rot = f"peça {k}/{n}"
            cb = (lambda d, k=k: estado.corte(k, detalhe=d))
            estado.corte(k, status="rodando", detalhe="enquadrando…")
            layout, fmt, caixa, cam = pipeline.decidir_layout(cfg, x["c"], formato)
            if longo and layout not in ("inteiro",):
                layout = "inteiro"                     # 16:9: a gameplay inteira, sem recorte
            bruto = os.path.join(pasta, f"peca_{k}_bruto.mp4")
            ass, tag = None, f"{vid}p{k}"
            if cfg["legenda"].get("ativa", True):
                ass = pipeline.legenda_trecho(cfg, x["pasta"], x["vid"], tag, x["ini"], x["fim"], largura, altura,
                                              rot, cb, reaproveitar=False)
            else:
                estado.etapa("legendar", "pulado", "legenda desligada")
            # Etapa 6/8: a legenda vai no MESMO render do enquadramento
            pipeline.render_vertical(cfg, x["pasta"], x["vid"], x["ini"], x["fim"], layout, fmt, caixa, cam, bruto,
                                     os.path.join(pasta, f"layout_peca_{k}.json"), rot, cb, ass=ass)
            peca = os.path.join(pasta, f"peca_{k}.mp4")
            estado.etapa("finalizar", "rodando", f"{rot}: gravando a peça…")
            os.replace(bruto, peca)
            for lixo in (bruto, os.path.join(x["pasta"], f"clip_audio_{x['vid']}_{tag}.ass"),
                         os.path.join(x["pasta"], f"clip_audio_{x['vid']}_{tag}.wav"),
                         os.path.join(x["pasta"], f"words_{x['vid']}_{tag}.json")):
                try:
                    os.remove(lixo)
                except OSError:
                    pass
            arquivos.append(peca)
            estado.corte(k, status="ok", detalhe=f"{x['dur']:.1f} s")

        estado.checar_cancelado()
        estado.etapa("finalizar", "rodando", "emendando as peças na batida…")
        final_nome = pipeline._final_nome(vid, 1)
        final = os.path.join(pasta, final_nome)
        sem = os.path.join(pasta, musica.nome_sem_musica(vid, 1))
        sobre = _sobreposicao(cfg, pasta, plano, tema, largura, altura)
        info = _emendar(cfg, pasta, plano, arquivos, item, final, sem, transicao=transicao, sobre=sobre)
        if not item:
            os.replace(sem, final)
        for a in arquivos:
            try:
                os.remove(a)
            except OSError:
                pass

        titulo_v, desc = _textos(cfg, plano, titulo, tema)
        c_plano = {"index": 1, "title": titulo_v, "hook": "", "description": desc,
                   "start_seconds": 0.0, "end_seconds": plano["total"]}
        dur = round(float(proc.duracao_midia(final) or plano["total"]), 1)
        st = {"final": final_nome, "duracao": dur, "layout": "compilado", "formato": formato,
              "concluidoEm": dt.datetime.now().isoformat(timespec="seconds")}
        if item:
            st["musica"] = item["nome"]
            st["sincronia"] = {"offset": plano["offset"], "sincronizou": plano["sincronizou"], "motivo": plano["motivo"]}
            if (cfg.get("musica") or {}).get("saidaSemMusica", True):
                st["semMusica"] = os.path.basename(sem)
            else:
                os.remove(sem)
            st["youtubeTxt"] = os.path.basename(musica.escrever_youtube_txt(
                cfg, pasta, vid, 1, c_plano, mod_cortes.tags_de(cfg), item, dur, final_nome, st["sincronia"]))
        st["thumb"] = pipeline._thumb(pasta, final_nome, 1)
        publicar_textos.escrever(cfg, pasta, {**c_plano, "tipo": (TEMAS.get(tema) or {}).get("tipos", [""])[:1][0]
                                              if (TEMAS.get(tema) or {}).get("tipos") else "",
                                              "tipoRotulo": f"compilado — {(TEMAS.get(tema) or TEMAS['livre'])['rotulo']}"},
                                 st, "compilado")
        cp = {"videoId": vid, "videoTitle": titulo_v, "tipo": "compilado", "manual": True, "origem": "compilado",
              "fonte": f"compilado de {n} momentos", "publicacao": "nenhuma", "duracao": plano["total"],
              "criadoEm": agora.isoformat(timespec="seconds"), "concluido": True,
              "plano": [c_plano], "cortes": {"1": st},
              "compilado": {"ordem": ordem, "offset": plano["offset"], "bpm": plano["bpm"], "motivo": plano["motivo"],
                            "tema": tema, "formatoSaida": formato_saida, "transicao": transicao,
                            "pecas": [{"pasta": os.path.basename(x["pasta"]), "id": x["c"]["id"], "titulo": x["titulo"],
                                       "ini": x["ini"], "fim": x["fim"], "dur": x["dur"], "t0": x["t0"]}
                                      for x in plano["pecas"]]}}
        pipeline._salvar_cp(pasta, cp)
        pipeline._escrever_meta(cfg, pasta, cp)
        pipeline._escrever_publicacao(cfg, pasta, cp)
        estado.etapa("finalizar", "ok", f"compilado ✓ {final_nome} ({dur:.0f} s)")
        estado.etapa("fechar", "ok", "veja no Histórico")
        estado.log(f"compilado pronto ✅ {final_nome} — {dur:.0f} s"
                   + (" · música abaixa quando você fala" if info.get("abaixou") else ""))
        estado.terminar_execucao("concluido")
    except estado.Cancelado:
        estado.log("compilado cancelado", "aviso")
        for eid, e in estado.estado["etapas"].items():
            if e["status"] == "rodando":
                estado.etapa(eid, "cancelado")
        _descartar(pasta)
        estado.terminar_execucao("cancelado")
    except Exception as e:
        estado.log(f"ERRO no compilado: {e}", "erro")
        for eid, et in estado.estado["etapas"].items():
            if et["status"] == "rodando":
                estado.etapa(eid, "erro", str(e)[:200])
        for c in estado.estado["cortes"]:
            if c.get("status") == "rodando":
                estado.corte(c["index"], status="erro", detalhe=str(e)[:80])
        _descartar(pasta)
        estado.terminar_execucao("erro")


def _descartar(pasta):
    """Compilado que não terminou não fica pela metade na pasta de trabalho."""
    if pasta and os.path.isdir(pasta) and pasta.endswith("_compilado") and not pipeline._ler_cp(pasta):
        shutil.rmtree(pasta, ignore_errors=True)
