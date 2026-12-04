# -*- coding: utf-8 -*-
"""Orquestrador do Clutch Studio: roda as etapas na MESMA ordem do template n8n
"Cortes Automáticos YT Shorts" v1.12.0, com os mesmos pontos de tolerância e as
mesmas políticas de retry (upload SEM retry).

CHECKPOINT POR CORTE (checkpoint.json na pasta da execução): download, áudio,
transcrição, plano da IA e, para cada corte, enquadramento/render/legenda/final/
upload. "Continuar de onde parou" reaproveita tudo — corte já renderizado não é
refeito, upload já feito não se repete, chamada paga não se repete.

FASES (nó `decide-fase`): 'postar' (MODO_PODCAST com fila) publica o lote do dia;
'produzir' corta um vídeo novo. No modo normal a publicação respeita a cota do dia
e o excedente vai para a fila de publicação (sai nos dias seguintes)."""
import datetime as dt
import json
import os
import re
import shutil

from . import config as mod_config
from . import cortes as mod_cortes
from . import audio_final, encoder, erros, estado, faixas, fila, ia, layouts, legenda, musica, proc, projeto, publicar_textos, ranking, transcricao, video, visao_momentos, youtube

MOTOR = os.path.join(mod_config.RAIZ, "motor")
ARQ_CHECKPOINT = "checkpoint.json"

# artefatos PERSISTENTES na pasta de trabalho que nenhuma limpeza toca
WHITELIST_LIMPEZA = {"venv-cortes", "modelos-whisper", "cookies.txt", "fila_videos.json",
                     "fila_posts.json", "historico_videos.json", "cota.json", "publicacao.log",
                     "instalacao-deps.log"}

# o que a limpeza do fim (`limpar-arquivos`) apaga da pasta da execução
# (sinais_*, candidatos_*, ranking_*, thumb_cand_* ficam: são o projeto; previa_cand_* é bruto)
PADROES_BRUTOS = ("video_", "audio_", "positions_", "meta_", "progress_", "progresso_whisper_",
                  "short_", "clip_audio_", "words_", "ffmpeg_err_", "info_", "previa_cand_")
ETAPAS_PRODUCAO = ("video", "baixar", "audio", "transcrever", "analisar", "escolher", "aprovar",
                   "enquadrar", "renderizar", "legendar", "finalizar")


# ------------------------------------------------------------------ checkpoint
def _ler_cp(pasta):
    try:
        with open(os.path.join(pasta, ARQ_CHECKPOINT), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _salvar_cp(pasta, cp):
    try:
        tmp = os.path.join(pasta, ARQ_CHECKPOINT + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cp, f, ensure_ascii=False, indent=2)
        os.replace(tmp, os.path.join(pasta, ARQ_CHECKPOINT))
    except OSError as e:
        estado.log(f"não consegui salvar o checkpoint ({e})", "aviso")


def _final_nome(video_id, i):
    return f"final_short_{video_id}_{i}.mp4"


def _thumb_nome(i):
    return f"thumb_{i}.jpg"


def execucao_retomavel(base):
    """A pasta MAIS RECENTE com checkpoint inacabado (para o botão Continuar)."""
    try:
        pastas = sorted((n for n in os.listdir(base)
                         if os.path.isdir(os.path.join(base, n)) and not n.startswith("_")
                         and n.lower() not in WHITELIST_LIMPEZA
                         and os.path.exists(os.path.join(base, n, ARQ_CHECKPOINT))),
                        reverse=True)
    except OSError:
        return None
    for nome in pastas[:1]:
        pasta = os.path.join(base, nome)
        cp = _ler_cp(pasta)
        if not cp or cp.get("concluido") or cp.get("fase") == "postar":
            return None
        proj = cp.get("projeto") or {}
        if proj.get("status") == "aguardando_aprovacao":
            dados = projeto.carregar(pasta, cp.get("videoId") or "")
            r = projeto.resumo(dados) if dados else {}
            return {"pasta": nome, "titulo": cp.get("videoTitle") or cp.get("videoId") or "",
                    "aguardandoAprovacao": True, "candidatos": r.get("total", 0), "aprovados": r.get("aprovado", 0),
                    "feito": ["transcrição", f"{r.get('total', 0)} candidatos"]}
        feito = []
        if cp.get("baixado"):
            feito.append("download")
        if cp.get("transcricao"):
            feito.append("transcrição")
        if cp.get("plano"):
            feito.append(f"plano de {len(cp['plano'])} cortes")
        prontos = sum(1 for c in (cp.get("cortes") or {}).values() if c.get("final"))
        if prontos:
            feito.append(f"{prontos} Short(s) renderizado(s)")
        pub = sum(1 for c in (cp.get("cortes") or {}).values() if c.get("videoId"))
        if pub:
            feito.append(f"{pub} publicado(s)")
        return {"pasta": nome, "titulo": cp.get("videoTitle") or cp.get("videoId") or "", "feito": feito}
    return None


def _limpar_execucoes_antigas(base, pasta_atual, retencao_dias):
    if not retencao_dias or int(retencao_dias) <= 0:
        return
    limite = dt.datetime.now() - dt.timedelta(days=int(retencao_dias))
    atual = os.path.basename(pasta_atual or "")
    try:
        for nome in os.listdir(base):
            caminho = os.path.join(base, nome)
            if (not os.path.isdir(caminho) or nome == atual or nome.startswith("_")
                    or nome.lower() in WHITELIST_LIMPEZA
                    or not os.path.exists(os.path.join(caminho, ARQ_CHECKPOINT))):
                continue
            try:
                quando = dt.datetime.strptime(nome[:17], "%Y-%m-%d_%H%M%S")
            except ValueError:
                quando = dt.datetime.fromtimestamp(os.path.getmtime(caminho))
            if quando < limite:
                # Shorts ainda na fila de publicação não podem sumir
                if any(p.get("exec") == nome for p in fila.pendentes(base)):
                    continue
                shutil.rmtree(caminho, ignore_errors=True)
                estado.log(f"retenção ({retencao_dias} dias): pasta {nome} apagada")
    except OSError as e:
        estado.log(f"limpeza por retenção falhou ({e}) — seguindo", "aviso")


def _tolerante(eid, fn):
    """Roda uma etapa que PODE falhar sem derrubar a execução."""
    try:
        fn()
        return True
    except estado.Cancelado:
        raise
    except Exception as e:
        estado.etapa(eid, "aviso", str(e)[:200])
        estado.log(f"{eid}: {e} — seguindo sem", "aviso")
        return False


def _escrever_publicacao(cfg, pasta, cp):
    """publicacao.txt: um bloco por Short (título/descrição/tags) para colar no YouTube Studio."""
    tags = ", ".join(mod_cortes.tags_de(cfg))
    blocos = [f"VIDEO DE ORIGEM: {cp.get('videoTitle') or ''} ({cp.get('videoId') or ''})\n"]
    for c in cp.get("plano") or []:
        i = c["index"]
        st = (cp.get("cortes") or {}).get(str(i)) or {}
        blocos.append(
            f"==== SHORT #{i} ({int(c['start_seconds'])}s-{int(c['end_seconds'])}s) ====\n"
            f"ARQUIVO: {st.get('final') or '(nao renderizado)'}"
            + (f" · layout {st.get('layout')} {st.get('formato')}" if st.get('layout') else "") + "\n"
            f"TITULO:\n{c.get('title') or ''}\n\n"
            f"DESCRICAO (colar inteira no YouTube):\n{(c.get('hook') or '')}{(c.get('description') or '')}\n\n"
            f"TAGS:\n{tags}\n\n"
            f"Horario sugerido de publicacao: {st.get('publishAt') or c.get('publishAt') or ''}\n"
            + (f"YouTube: https://youtu.be/{st['videoId']}\n" if st.get("videoId") else "") + "\n")
    try:
        with open(os.path.join(pasta, "publicacao.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(blocos))
    except OSError as e:
        estado.log(f"não consegui gravar publicacao.txt ({e})", "aviso")


def _escrever_meta(cfg, pasta, cp):
    cortes = []
    for c in cp.get("plano") or []:
        st = (cp.get("cortes") or {}).get(str(c["index"])) or {}
        cortes.append({**c, **st})
    try:
        with open(os.path.join(pasta, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"videoId": cp.get("videoId"), "videoTitle": cp.get("videoTitle"),
                       "tipo": cp.get("tipo"), "origem": cp.get("origem"), "fonte": cp.get("fonte"),
                       "duracao": cp.get("duracao"), "tags": mod_cortes.tags_de(cfg),
                       "concluido": bool(cp.get("concluido")), "cortes": cortes},
                      f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _cortes_para_ui(cp):
    saida = []
    for c in cp.get("plano") or []:
        st = (cp.get("cortes") or {}).get(str(c["index"])) or {}
        status = "ok" if st.get("final") else "pendente"
        saida.append({"index": c["index"], "titulo": c.get("title"), "status": status,
                      "detalhe": "", "final": st.get("final"), "thumb": st.get("thumb"),
                      "duracao": st.get("duracao") or (c["end_seconds"] - c["start_seconds"]),
                      "videoId": st.get("videoId"), "publishAt": st.get("publishAt"),
                      "layout": st.get("layout") or (c.get("layout") if c.get("layout") not in (None, "auto") else c.get("layoutSugerido")),
                      "formato": st.get("formato") or c.get("formato"),
                      "t": int(dt.datetime.now().timestamp())})
    return saida


def _thumb(pasta, final, i):
    """Miniatura do Short (extra do app, tolerante) para a grade da UI — 480 px de altura."""
    alvo = os.path.join(pasta, _thumb_nome(i))
    try:
        proc.rodar(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", os.path.join(pasta, final),
                    "-frames:v", "1", "-vf", "scale=-2:480", alvo], timeout=120)
        return _thumb_nome(i) if os.path.exists(alvo) else None
    except estado.Cancelado:
        raise
    except Exception:
        return None


def _limpar_brutos(pasta, cp, manter_video=False, manter_previas=False):
    """`limpar-arquivos`: apaga vídeo, áudios, trajetórias, wavs, .ass, cortes brutos…
    Mantém final_short_*, thumbs, transcricao (pequena), checkpoint/meta/logs.
    `manter_previas`: as prévias dos candidatos ficam (o cliente ainda pode aprovar
    mais depois); "Liberar espaço" apaga."""
    apagados = 0
    try:
        for nome in os.listdir(pasta):
            if manter_video and nome.startswith("video_"):
                continue
            if manter_previas and nome.startswith("previa_cand_"):
                continue
            if nome.startswith(PADROES_BRUTOS) and not nome.startswith("final_short_"):
                try:
                    os.remove(os.path.join(pasta, nome))
                    apagados += 1
                except OSError:
                    pass
    except OSError:
        pass
    return apagados


# ------------------------------------------------------------------ fase POSTAR
def _publicar_um(cfg, base, post, detalhe_cb):
    """Um upload da fila (sem retry). Atualiza fila, cota e o checkpoint da execução de origem."""
    arquivo = post.get("finalFile") or ""
    if not os.path.isfile(arquivo):
        raise RuntimeError(f"Short da fila não encontrado no disco: {arquivo}")
    descricao = (post.get("hook") or "") + (post.get("description") or "")
    vid = youtube.publicar(cfg, arquivo, post.get("title") or "Short", descricao,
                           post.get("tags") or mod_cortes.tags_de(cfg), post["publishAt"], detalhe_cb)
    fila.registrar_upload(base)
    fila.atualizar_post(base, post["id"], status="publicado", videoId=vid,
                        publicadoEm=dt.datetime.now().isoformat(timespec="seconds"))
    pasta_exec = os.path.join(base, post.get("exec") or "")
    cp = _ler_cp(pasta_exec)
    if cp:
        st = cp.setdefault("cortes", {}).setdefault(str(post.get("clipIndex")), {})
        st["videoId"] = vid
        st["publishAt"] = post["publishAt"]
        _salvar_cp(pasta_exec, cp)
        _escrever_meta(cfg, pasta_exec, cp)
        _escrever_publicacao(cfg, pasta_exec, cp)
    return vid


def _publicar_lote(cfg, base, ids=None):
    """`prepara-lote` → `publica-lote` → `atualiza-fila`: os próximos N da fila, em
    ordem, limitados pela cota do dia ("publica até N por dia"). `ids` restringe a
    Shorts específicos (botão "Publicar agora" do histórico). Falha no meio = fila
    intacta daquele item em diante (stopWorkflow)."""
    pend = fila.pendentes(base)
    if ids:
        pend = [p for p in pend if p.get("id") in set(ids)]
    por_dia = int(cfg["publicacao"].get("porDia") or 5)
    n_lote = min(len(pend), fila.cota_restante(cfg, base))
    if n_lote <= 0:
        if pend:
            estado.log(f"cota de hoje esgotada ({fila.usados_hoje(base)}/{por_dia}) "
                       f"— {len(pend)} Short(s) esperam o próximo dia", "aviso")
            estado.resumo(cotaAviso=f"cota do dia esgotada ({por_dia}/dia) — {len(pend)} Short(s) ficam para amanhã")
        return 0
    lote = pend[:n_lote]
    horarios = mod_cortes.horarios_publicacao(cfg, len(lote))
    feitos = 0
    for i, post in enumerate(lote):
        estado.checar_cancelado()
        post["publishAt"] = horarios[i]
        estado.etapa("publicar", "rodando", f"lote {i + 1}/{len(lote)}: {post.get('title', '')[:50]}")
        vid = _publicar_um(cfg, base, post, lambda d: estado.etapa("publicar", detalhe=d))
        feitos += 1
        estado.log(f"publicado (privado, agendado {horarios[i]}): https://youtu.be/{vid}")
        estado.resumo(publicados=feitos)
    restantes = len(fila.pendentes(base))
    if restantes:
        estado.resumo(cotaAviso=f"{restantes} Short(s) ainda na fila — saem nos próximos dias ({por_dia} por dia)")
    fila.limpar_publicados(base)
    return feitos


def _executar_postar(cfg, base, ids=None):
    """Dia de publicar (fase `postar`): só sobe Shorts da fila, não corta nada."""
    estado.resumo(fase="postar", videoTitle="Publicando os Shorts da fila")
    for eid in ETAPAS_PRODUCAO:
        estado.etapa(eid, "pulado", "dia de publicar")
    estado.etapa("preparar", "ok", f"{len(fila.pendentes(base))} Short(s) na fila")
    if not youtube.conectado(cfg):
        raise RuntimeError("há Shorts na fila, mas o YouTube não está conectado — "
                           "Configurações → Publicação → Conectar YouTube")
    estado.etapa("publicar", "rodando")
    n = _publicar_lote(cfg, base, ids)
    estado.etapa("publicar", "ok" if n else "aviso", f"{n} publicado(s) · {len(fila.pendentes(base))} na fila")
    estado.etapa("fechar", "ok")


# ------------------------------------------------------------------ fase PRODUZIR
def _definir_video(cfg, base, entrada, pasta_tmp):
    """`decide-fase` + `origem-manual` + `define-video` + `verifica-historico`.
    Devolve dict {videoId, videoTitle, tipo, manual, fonte, origem, filaItem} ou None (dia ocioso)."""
    origem = str((entrada or {}).get("origem") or "manual")
    url = str((entrada or {}).get("url") or "").strip()
    arquivo = str((entrada or {}).get("arquivo") or "").strip().strip('"')
    fila_id = str((entrada or {}).get("filaId") or "").strip()

    if arquivo:
        if not os.path.isfile(arquivo):
            raise RuntimeError("arquivo não encontrado: " + arquivo)
        vid = fila.id_de_arquivo(arquivo)
        return {"videoId": vid, "videoTitle": os.path.splitext(os.path.basename(arquivo))[0],
                "tipo": "arquivo", "manual": True, "fonte": arquivo, "origem": "manual"}
    if url:
        vid = fila.extrair_id(url)   # inválida = erro claro antes de gastar qualquer coisa
        estado.etapa("video", detalhe="lendo o título…")
        return {"videoId": vid, "videoTitle": titulo_ou_id(cfg, vid, pasta_tmp), "tipo": "youtube",
                "manual": True, "fonte": f"https://www.youtube.com/watch?v={vid}", "origem": "manual"}

    item = fila.retirar_video(base, fila_id or None)
    if item:
        if item.get("tipo") == "arquivo":
            return {"videoId": item["videoId"], "videoTitle": item.get("titulo") or item["videoId"],
                    "tipo": "arquivo", "manual": True, "fonte": item["arquivo"], "origem": "fila",
                    "filaItem": item}
        vid = item["videoId"]
        titulo = item.get("titulo") or titulo_ou_id(cfg, vid, pasta_tmp)
        return {"videoId": vid, "videoTitle": titulo, "tipo": "youtube", "manual": True,
                "fonte": item.get("url"), "origem": "fila", "filaItem": item}

    # fila vazia: busca automática do vídeo mais recente do canal (`busca-pelo-video`)
    if not str(cfg["canal"].get("channelId") or "").strip():
        raise RuntimeError("fila de vídeos vazia e sem ID do canal nas Configurações — "
                           "cole uma URL ou configure o canal para a busca automática.")
    estado.etapa("video", detalhe="buscando o vídeo mais recente do canal…")
    achado = video.buscar_mais_recente(cfg, pasta_tmp)
    if not achado or not achado.get("videoId"):
        raise RuntimeError("nenhum vídeo encontrado: o canal pode não ter vídeo com a duração "
                           "configurada (DURACAO_VIDEO) ou o ID do canal está errado.")
    if fila.ja_cortado(base, achado["videoId"]):
        return None   # já cortado = dia ocioso, aguardando vídeo novo (sem erro)
    return {"videoId": achado["videoId"], "videoTitle": achado.get("videoTitle") or achado["videoId"],
            "tipo": "youtube", "manual": False, "fonte": f"https://www.youtube.com/watch?v={achado['videoId']}",
            "origem": origem}


def titulo_ou_id(cfg, vid, pasta_tmp):
    return video.titulo_youtube(cfg, vid, pasta_tmp) or vid


def _rodar_motor(cfg, pasta, script, args, video_id, detalhe_cb, vf=None):
    py = proc.python_motor(cfg)
    if not py:
        raise RuntimeError("Python com OpenCV não encontrado — clique em 'Instalar dependências' no painel.")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if script in ("write_layout.py", "write_crop.py"):
        encoder.env_motor(cfg, env)
        if vf:
            env["GAMECLIP_VF"] = vf          # Etapa 6: legenda queimada no MESMO render
    proc.rodar_com_progresso([py, os.path.join(MOTOR, script)] + [str(a) for a in args],
                             os.path.join(pasta, f"progress_{video_id}.txt"), detalhe_cb, env=env,
                             log_arquivo=os.path.join(pasta, "comandos.log"), timeout=4 * 3600)


def _rodar_render(cfg, pasta, script, args, video_id, detalhe_cb, vf=None):
    """write_layout / write_crop com o encoder da Etapa 6; se o NVENC falhar, desliga e refaz no x264."""
    try:
        _rodar_motor(cfg, pasta, script, args, video_id, detalhe_cb, vf)
    except RuntimeError as e:
        if not encoder.usa_nvenc(encoder.args_video(cfg)):
            raise
        encoder.marcar_nvenc_ruim(str(e))
        estado.log("a placa de vídeo (NVENC) falhou neste render — refazendo no processador (x264)", "aviso")
        _rodar_motor(cfg, pasta, script, args, video_id, detalhe_cb, vf)


def decidir_layout(cfg, c, formato=None):
    """Layout e formato de um corte: escolha manual > câmera ajustada à mão > sugestão da análise > foco."""
    formato = formato or c.get("formato") or cfg["canal"].get("formato") or "9:16"
    if formato not in layouts.FORMATOS:
        formato = "9:16"
    layout = c.get("layout") or "auto"
    caixa = c.get("caixaConteudo") or None
    cam_manual = c.get("camManual") or None
    if layout == "auto" and cam_manual:          # câmera enquadrada à mão no Ajustar
        layout = "jogo"
    padrao = (cfg.get("selecao") or {}).get("layoutPadrao") or "auto"
    if layout == "auto" and padrao in layouts.LAYOUTS and not (padrao in layouts.PRECISA_CAIXA and not caixa):
        layout = padrao                          # Etapa 6: layout escolhido no passo Cortes vale para todos
    sugestao_ok = (cfg.get("selecao") or {}).get("layoutAuto", True) or padrao != "auto"   # padrão inviável = automático
    if layout == "auto":
        layout = ("react" if caixa else (c.get("layoutSugerido") or "foco")) \
            if sugestao_ok else "foco"
    if (layout == "foco" and c.get("layout") in (None, "auto") and not caixa
            and sugestao_ok
            and float(c.get("layoutConfianca") or 0) <= 0.3):
        # Clutch Studio Etapa 5: sem rosto estável = é só gameplay → zoom que segue a ação
        layout = "centro"
    if layout not in layouts.LAYOUTS:
        layout = "foco"
    return layout, formato, caixa, cam_manual


SO_GAMEPLAY = ("inteiro", "centro", "dividido")     # não procuram rosto nem webcam
COM_MOVIMENTO = ("centro", "dividido")              # usam o motor/movimento.py (onde está a ação)


def trajetoria_movimento(cfg, pasta, vid, video_path, ini, fim, saida_json, excluir=None, cb=None):
    """motor/movimento.py → {"hop", "cx", "cy"} (tempo a partir de `ini`). None se falhar (fica no centro)."""
    args = [video_path, ini, fim, saida_json, ",".join(str(v) for v in excluir) if excluir else ""]
    try:
        _rodar_motor(cfg, pasta, "movimento.py", args, vid, cb or (lambda d: None))
        with open(saida_json, encoding="utf-8") as f:
            return json.load(f)
    except (RuntimeError, OSError, json.JSONDecodeError) as e:
        estado.log(f"não consegui achar a ação ({str(e)[:80]}) — zoom fixo no centro", "aviso")
        return None


def _lay_gameplay(cfg, pasta, vid, video_path, ini, fim, layout, lay_json, cam_manual, rot, cb):
    lay = {"formato": "layout-v1", "layout": layout, "regioes": {}, "trajetorias": {}, "janela": None, "tracks": []}
    if layout in COM_MOVIMENTO:
        estado.etapa("enquadrar", "rodando", f"{rot}: procurando onde está a ação…")
        mov = trajetoria_movimento(cfg, pasta, vid, video_path, ini, fim, lay_json + ".mov.json", cam_manual,
                                   lambda d: (estado.etapa("enquadrar", detalhe=f"{rot}: {d}"), cb(d)))
        if mov:
            lay["trajetorias"]["movimento"] = {"hop": mov.get("hop"), "cx": mov.get("cx"), "cy": mov.get("cy")}
    with open(lay_json, "w", encoding="utf-8") as f:
        json.dump(lay, f)
    return lay


def movimento_previa(cfg, pasta, vid, c):
    """Trajetória da ação na PRÉVIA do candidato (para o celular 📱 do Ajustar mostrar o zoom andando).
    Cache em movimento_cand_<id>.json, refeito quando a prévia muda."""
    previa = os.path.join(pasta, f"previa_cand_{c['id']}.mp4")
    if not os.path.exists(previa) or c.get("_previa") != marca_previa(c):
        raise RuntimeError("gere a prévia primeiro")
    cache = os.path.join(pasta, f"movimento_cand_{c['id']}.json")
    marca = marca_previa(c)
    try:
        with open(cache, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("marca") == marca:
            return d
    except (OSError, json.JSONDecodeError):
        pass
    py = proc.python_motor(cfg)
    if not py:
        raise RuntimeError("Python com OpenCV não encontrado")
    dur = float(c["end"]) - float(c["start"])
    exc = ",".join(str(v) for v in c["camManual"]) if c.get("camManual") else ""
    proc.rodar([py, os.path.join(MOTOR, "movimento.py"), previa, "0", str(dur), cache, exc], timeout=600,
               env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    with open(cache, encoding="utf-8") as f:
        d = json.load(f)
    d["marca"] = marca
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(d, f)
    return d


def render_vertical(cfg, pasta, vid, ini, fim, layout, formato, caixa, cam_manual, bruto, lay_json, rot, cb,
                    ao_enquadrar=None, ass=None, zoom=None):
    """Enquadra e renderiza o trecho [ini, fim] do video_<vid>.mp4 em `bruto` (ainda sem legenda).
    Usado pelo corte normal e pelo compilado. Devolve o layout usado de verdade."""
    video_path = os.path.join(pasta, f"video_{vid}.mp4")
    vf = f"ass='{legenda._escapar_filtro(ass)}'" if ass else None
    if zoom:                                  # zoom de ênfase ANTES da legenda: a imagem aproxima, o texto não
        vf = zoom + ("," + vf if vf else "")
    if cfg is not None:                       # logo da marca d'água por cima de tudo (não entra no zoom)
        from . import marca
        largura_f, altura_f = layouts.FORMATOS[formato]
        vf = marca.filtro_logo(cfg, largura_f, altura_f, vf) or None
    if not (layout == "foco" and formato == "9:16"):
        # caminho novo: layout_cena.py (cena ao longo do tempo) + write_layout.py (composição)
        rotulo = layouts.ROTULOS.get(layout, layout)
        if layout in SO_GAMEPLAY:
            # só a gameplay: não precisa achar rosto nem webcam (zoom/dividido seguem a ação)
            _lay_gameplay(cfg, pasta, vid, video_path, ini, fim, layout, lay_json, cam_manual, rot, cb)
        else:
            estado.etapa("enquadrar", "rodando", f"{rot}: analisando a cena ({rotulo})…")
            args = [video_path, ini, fim, lay_json, layout, 4, ",".join(str(v) for v in caixa) if caixa else ""]
            _rodar_motor(cfg, pasta, "layout_cena.py", args,
                         vid, lambda d: (estado.etapa("enquadrar", detalhe=f"{rot}: {d}"), cb(d)))
        try:
            with open(lay_json, encoding="utf-8") as f:
                lay = json.load(f)
            if layout == "jogo" and cam_manual:
                # o quadro marcado à mão manda: câmera fixa nele, tela sempre dividida
                lay["layout"] = "jogo"
                lay["regioes"] = dict(lay.get("regioes") or {}, cam=cam_manual, camManual=True)
                lay["janela"] = None
                with open(lay_json, "w", encoding="utf-8") as f:
                    json.dump(lay, f)
                estado.log(f"{rot}: 🎥 câmera no quadro que você ajustou")
            usado = lay.get("layout") or layout
            if layout == "jogo" and usado == "foco" and not cam_manual:
                # Clutch Studio: pediu gameplay + webcam, mas não há webcam nesta cena → só a gameplay com zoom
                lay = _lay_gameplay(cfg, pasta, vid, video_path, ini, fim, "centro", lay_json, None, rot, cb)
                estado.log(f"{rot}: sem webcam nesta cena — usando gameplay com zoom (segue a ação)", "aviso")
                usado = layout = "centro"
            if usado != layout:
                estado.log(f"{rot}: layout '{rotulo}' não se aplica a esta cena ({lay.get('motivo')}) — usando foco", "aviso")
        except (OSError, json.JSONDecodeError):
            raise RuntimeError("layout_cena não gravou o layout da cena")
        if ao_enquadrar:
            ao_enquadrar(usado)
        estado.etapa("enquadrar", "ok", f"{rot} ✓ ({layouts.ROTULOS.get(usado, usado)} · {formato})")

        estado.etapa("renderizar", "rodando", f"{rot}: x264 slow CRF 18 ({formato})…")
        cb("renderizando…")
        _rodar_render(cfg, pasta, "write_layout.py", [video_path, lay_json, bruto, ini, fim, formato],
                     vid, lambda d: (estado.etapa("renderizar", detalhe=f"{rot}: {d}"), cb(d)), vf)
        if not os.path.exists(bruto) or os.path.getsize(bruto) == 0:
            raise RuntimeError("write_layout não gerou o corte bruto")
    else:
        usado = "foco"
        estado.etapa("enquadrar", "rodando", f"{rot}: analisando…")
        modo = "rosto" if cfg["cortes"].get("rosto", True) else "centro"
        _rodar_motor(cfg, pasta, "detect_face.py", [video_path, ini, fim, modo],
                     vid, lambda d: (estado.etapa("enquadrar", detalhe=f"{rot}: {d}"), cb(d)))
        positions = os.path.join(pasta, f"positions_{vid}.json")
        if not os.path.exists(positions):
            raise RuntimeError(f"detect_face não gravou {os.path.basename(positions)} (exit 0 sem arquivo)")
        if ao_enquadrar:
            ao_enquadrar(usado)
        estado.etapa("enquadrar", "ok", f"{rot} ✓ ({modo})")

        estado.etapa("renderizar", "rodando", f"{rot}: x264 slow CRF 18…")
        cb("renderizando…")
        _rodar_render(cfg, pasta, "write_crop.py", [video_path, positions, bruto, ini, fim],
                     vid, lambda d: (estado.etapa("renderizar", detalhe=f"{rot}: {d}"), cb(d)), vf)
        if not os.path.exists(bruto) or os.path.getsize(bruto) == 0:
            raise RuntimeError("write_crop não gerou o corte bruto")
    estado.etapa("renderizar", "ok", f"{rot} ✓")
    return usado


def _traducao(cfg, words, pasta, vid, i):
    """Overhaul Etapa 4: legenda em inglês (só a tradução) ou nos dois idiomas."""
    if str((cfg.get("legenda") or {}).get("idioma") or "original") not in ("en", "ambos") or not words:
        return None
    estado.etapa("legendar", detalhe="traduzindo a legenda para o inglês…")
    return legenda.traduzir(cfg, words, pasta, vid, i)


def legenda_trecho(cfg, pasta, vid, i, ini, fim, largura, altura, rot, cb, reaproveitar=True, topo=None):
    """Legenda palavra a palavra do trecho → clip_audio_<vid>_<i>.ass (na pasta do vídeo). Devolve o caminho.
    Etapa 7: o .ass é SEMPRE remontado (é instantâneo) — estilo/texto do topo mudam sem refazer o Whisper;
    o que se aproveita são as palavras (words_<vid>_<i>.json). Legenda desligada = só o texto do topo."""
    ass_path = os.path.join(pasta, f"clip_audio_{vid}_{i}.ass")
    words_path = os.path.join(pasta, f"words_{vid}_{i}.json")
    if not cfg["legenda"].get("ativa", True):
        legenda.salvar_ass(pasta, vid, i, legenda.montar_ass(cfg, [], largura, altura, topo=topo))
        return ass_path
    if reaproveitar and os.path.exists(words_path):
        with open(words_path, encoding="utf-8") as f:
            words = json.load(f).get("words") or []
        legenda.salvar_ass(pasta, vid, i, legenda.montar_ass(cfg, words, largura, altura, topo=topo,
                                                             traducao=_traducao(cfg, words, pasta, vid, i)))
        estado.etapa("legendar", "ok", f"{rot}: aproveitada ✓")
        return ass_path
    estado.etapa("legendar", "rodando", f"{rot}: extraindo áudio…")
    cb("legendando…")
    transcricao.extrair_wav_corte(pasta, vid, i, ini, fim)
    estado.etapa("legendar", detalhe=f"{rot}: Whisper palavra a palavra…")
    words = transcricao.palavras_corte(cfg, pasta, vid, i,
                                       lambda d: estado.etapa("legendar", detalhe=f"{rot}: {d}"))
    legenda.salvar_ass(pasta, vid, i, legenda.montar_ass(cfg, words, largura, altura, topo=topo,
                                                         traducao=_traducao(cfg, words, pasta, vid, i)))
    estado.etapa("legendar", "ok", f"{rot}: {len(words)} palavras")
    return ass_path


def _processar_corte(cfg, pasta, cp, c, total):
    """Loop por corte (nó `loop`): detectar-pessoa → corta-video → [legenda] → queimar."""
    i = c["index"]
    vid = cp["videoId"]
    st = cp.setdefault("cortes", {}).setdefault(str(i), {})
    rot = f"corte {i}/{total}"
    final = os.path.join(pasta, _final_nome(vid, i))
    if st.get("final") and os.path.exists(final):
        for eid in ("enquadrar", "renderizar", "legendar", "finalizar"):
            estado.etapa(eid, "ok", f"{rot}: aproveitado ✓")
        estado.corte(i, status="ok", final=st["final"], thumb=st.get("thumb"), duracao=st.get("duracao"))
        return
    estado.corte(i, status="rodando", detalhe="enquadrando…")
    bruto = os.path.join(pasta, f"short_{vid}_clip{i}.mp4")
    ini, fim = c["start_seconds"], c["end_seconds"]

    # ---- fase E: layout "Prisma" e formato deste corte
    layout, formato, caixa, cam_manual = decidir_layout(cfg, c)
    largura, altura = layouts.FORMATOS[formato]
    st["layout"], st["formato"] = layout, formato

    # ---- ramo B (vem ANTES desde a Etapa 6): legenda palavra a palavra, feita do vídeo ORIGINAL —
    # assim ela é queimada no mesmo render do enquadramento (um render a menos, sem perda de geração)
    ass = None
    topo = (c.get("textoTopo") or "").strip() if (cfg.get("textoTopo") or {}).get("ativo", True) else ""
    from . import marca
    tem_marca = bool(marca.opcoes(cfg)["ativa"] and marca.opcoes(cfg)["texto"])
    if cfg["legenda"].get("ativa", True) or topo or tem_marca:
        ass = legenda_trecho(cfg, pasta, vid, i, ini, fim, largura, altura, rot, lambda d: estado.corte(i, detalhe=d),
                             topo=topo or None)
        st["legendado"] = True
        _salvar_cp(pasta, cp)
        if not cfg["legenda"].get("ativa", True):
            estado.etapa("legendar", "ok", f"{rot}: legenda desligada — só o texto do topo e a marca")
    else:
        estado.etapa("legendar", "pulado", "legenda desligada")

    # ---- ramo A: enquadramento + render (positions/meta são por corte: sequencial)
    if os.path.exists(bruto) and os.path.getsize(bruto) > 0 and st.get("renderizado"):
        estado.etapa("enquadrar", "ok", f"{rot}: aproveitado ✓")
        estado.etapa("renderizar", "ok", f"{rot}: aproveitado ✓")
    else:
        def _enquadrado(usado):
            st["layout"] = usado
            st["enquadrado"] = True
            _salvar_cp(pasta, cp)
        render_vertical(cfg, pasta, vid, ini, fim, layout, formato, caixa, cam_manual, bruto,
                        os.path.join(pasta, f"layout_{vid}_{i}.json"), rot,
                        lambda d: estado.corte(i, detalhe=d), _enquadrado, ass=ass,
                        zoom=_zoom_enfase(cfg, pasta, cp, st, vid, i, ini, fim, largura, altura, rot))
        st["renderizado"] = True
        st["legendaNoRender"] = bool(ass)
        _salvar_cp(pasta, cp)

    # ---- final_short_<id>_<N>.mp4: a legenda já veio no render → só copia; bruto antigo (de antes
    # da Etapa 6, retomado do checkpoint) sem legenda → queima como antes
    estado.etapa("finalizar", "rodando", f"{rot}: gravando o Short final…")
    estado.corte(i, detalhe="finalizando…")
    legenda.queimar(pasta, bruto, final, None if st.get("legendaNoRender") else ass, cfg=cfg)
    # Etapa 7: rádio do jogo (experimental) + volume igualado — só o áudio, a imagem é copiada
    radio = audio_final.radio_trechos(cfg, pasta, vid, ini, fim, i, rot)
    st["radio"] = radio
    if audio_final.finalizar(cfg, pasta, vid, ini, fim, final, radio, rot):
        st["audioFinal"] = {"normalizado": audio_final.opcoes(cfg)[0], "radio": len(radio)}
    _sem_silencios(cfg, pasta, cp, st, vid, i, ini, fim, final, rot)
    _censura(cfg, pasta, st, vid, i, ini, fim, final, largura, altura, rot)
    _efeitos(cfg, pasta, cp, st, vid, i, ini, fim, final, largura, altura, rot)
    _moldura(cfg, pasta, c, st, i, final, largura, altura, rot)
    _musica_no_corte(cfg, pasta, c, st, vid, i, ini, fim, final, rot)
    st["final"] = _final_nome(vid, i)
    st["thumb"] = _thumb(pasta, st["final"], i)      # miniatura ANTES da vinheta (senão vira a intro)
    _vinheta(cfg, pasta, st, i, final, largura, altura, rot)
    st["duracao"] = round(proc.duracao_midia(final) or (fim - ini), 1)
    # Etapa 9: pasta organizada para postar (<base>/<jogo>/AAAA-MM-DD_tema/) + textos por plataforma
    estado.etapa("finalizar", "rodando", f"{rot}: textos para YouTube/TikTok/Instagram…")
    publicar_textos.escrever(cfg, pasta, c, st, rot)
    st["concluidoEm"] = dt.datetime.now().isoformat(timespec="seconds")
    _salvar_cp(pasta, cp)
    estado.etapa("finalizar", "ok", f"{rot} ✓ {st['final']}")
    estado.corte(i, status="ok", detalhe="", final=st["final"], thumb=st["thumb"], duracao=st["duracao"],
                 layout=st.get("layout"), formato=st.get("formato"), t=int(dt.datetime.now().timestamp()))


def _zoom_enfase(cfg, pasta, cp, st, vid, i, ini, fim, largura, altura, rot):
    """Zoom de ênfase (técnica do ClipForge, MIT): devolve o filtro de vídeo, ou None. Nunca derruba o corte."""
    st.pop("zoom", None)
    ct = cfg.get("cortes") or {}
    if not ct.get("zoomEnfase"):
        return None
    from . import jumpcut, zoom
    try:
        sa, sv = _sinais(pasta, vid)
        dur_total = float(cp.get("duracao") or 0) or float(fim)
        acao = projeto.curva_acao(sa, sv, dur_total) if (sa or sv) else []
        words = jumpcut.palavras(pasta, vid, i, ini, fim)
        inst = zoom.momentos(words, float(fim) - float(ini), projeto.gatilhos_do_canal(cfg), acao,
                             projeto.ACAO_HOP, float(ini))
        if not inst:
            estado.log(f"{rot}: nenhum momento forte para o zoom de ênfase")
            return None
        forca = max(5, min(15, int(ct.get("zoomForca") or 10))) / 100.0
        st["zoom"] = inst
        estado.log(f"{rot}: 🔍 zoom de ênfase em {len(inst)} momento(s): " + ", ".join(f"{t:.1f}s" for t in inst))
        return zoom.filtro(inst, largura, altura, forca)
    except Exception as e:
        estado.log(f"{rot}: zoom de ênfase desligado neste corte ({str(e)[-160:]})", "aviso")
        return None


def _efeitos(cfg, pasta, cp, st, vid, i, ini, fim, final, largura, altura, rot):
    """Barra de progresso, final em loop, flash e sons (adaptado do NeonClipping, AGPL — uso pessoal).
    Roda depois do corte de silêncios (tempos do Short final) e antes da música. Nunca derruba o corte."""
    st.pop("efeitos", None)
    opc = (cfg.get("cortes") or {}).get("efeitos") or {}
    if not any(opc.get(k) for k in ("barra", "loop", "sons", "flash")):
        return
    from . import efeitos
    try:
        sa, sv = _sinais(pasta, vid)
        dur_total = float(cp.get("duracao") or 0) or float(fim)
        acao = projeto.curva_acao(sa, sv, dur_total) if (sa or sv) else []
        manter = (st.get("jumpcut") or {}).get("manter")
        cues = efeitos.planejar(opc, acao, projeto.ACAO_HOP, float(ini), float(fim) - float(ini), manter)
        estado.etapa("finalizar", "rodando", f"{rot}: efeitos…")
        estado.corte(i, detalhe="efeitos…")
        tmp = final + ".fx.mp4"
        feitos = efeitos.aplicar(cfg, final, tmp, opc, cues, largura, altura,
                                 log_arquivo=os.path.join(pasta, "comandos.log"))
        if not feitos:
            return
        os.replace(tmp, final)
        efeitos.guardar(st, cues, feitos)
        estado.log(f"{rot}: ✨ efeitos: " + ", ".join(feitos))
    except estado.Cancelado:
        raise
    except Exception as e:
        estado.log(f"{rot}: não consegui pôr os efeitos ({str(e)[-200:]}) — o Short ficou sem eles", "aviso")


def _moldura(cfg, pasta, c, st, i, final, largura, altura, rot):
    """Moldura (post, notícia, cartão) por cima do Short, antes da música. Nunca derruba o corte."""
    st.pop("moldura", None)
    from . import moldura
    if not moldura.opcoes(cfg)[0]:
        return
    try:
        estado.corte(i, detalhe="moldura…")
        tmp = final + ".mold.mp4"
        canal = str((cfg.get("canal") or {}).get("nome") or "")
        feito = moldura.aplicar(cfg, pasta, final, tmp, c.get("title") or "", canal, largura, altura,
                                log_arquivo=os.path.join(pasta, "comandos.log"))
        if feito:
            os.replace(tmp, final)
            st["moldura"] = feito
            estado.log(f"{rot}: 🖼️ moldura: {feito}")
    except estado.Cancelado:
        raise
    except Exception as e:
        estado.log(f"{rot}: não consegui pôr a moldura ({str(e)[-200:]}) — o Short ficou sem ela", "aviso")


def _vinheta(cfg, pasta, st, i, final, largura, altura, rot):
    """Intro/outro: entra no fim de tudo, nas duas versões (com e sem música). Nunca derruba o corte."""
    st.pop("vinheta", None)
    v = cfg.get("vinheta") or {}
    if not (v.get("intro") or v.get("outro")):
        return
    from . import moldura
    try:
        estado.corte(i, detalhe="vinheta…")
        feitos = []
        for nome in [final] + ([os.path.join(pasta, st["semMusica"])] if st.get("semMusica") else []):
            if not os.path.exists(nome):
                continue
            tmp = nome + ".vin.mp4"
            feitos = moldura.com_vinheta(cfg, nome, tmp, largura, altura, log_arquivo=os.path.join(pasta, "comandos.log"))
            if feitos:
                os.replace(tmp, nome)
        if feitos:
            st["vinheta"] = feitos
            estado.log(f"{rot}: 🎬 vinheta: " + " + ".join(feitos))
    except estado.Cancelado:
        raise
    except Exception as e:
        estado.log(f"{rot}: não consegui pôr a vinheta ({str(e)[-200:]}) — o Short ficou sem ela", "aviso")


def _censura(cfg, pasta, st, vid, i, ini, fim, final, largura, altura, rot):
    """Palavrão: bip no áudio e/ou facecam desfocada naquele instante. Roda depois do corte de silêncios
    (tempos do Short final) e antes dos efeitos/música. Nunca derruba o corte."""
    st.pop("censura", None)
    from . import censura, jumpcut
    opc = censura.opcoes(cfg)
    if not (opc["bip"] or opc["desfocar"]):
        return
    try:
        manter = (st.get("jumpcut") or {}).get("manter")
        words = jumpcut.palavras(pasta, vid, i, ini, fim)
        dur = jumpcut.duracao(manter, float(fim) - float(ini))
        spans = censura.trechos(words, censura.extras_de(cfg), manter, dur)
        if not spans:
            estado.log(f"{rot}: nenhum palavrão para bipar ✓")
            return
        rect = censura.retangulo_cam(st.get("layout"), largura, altura) if opc["desfocar"] else None
        if opc["desfocar"] and not rect and not opc["bip"]:
            estado.log(f"{rot}: layout sem facecam fixa — nada para desfocar")
            return
        estado.etapa("finalizar", "rodando", f"{rot}: censurando {len(spans)} palavrão(ões)…")
        estado.corte(i, detalhe="bip no palavrão…")
        tmp = final + ".bip.mp4"
        feitos = censura.aplicar(cfg, final, tmp, spans, bip=opc["bip"], rect=rect,
                                 log_arquivo=os.path.join(pasta, "comandos.log"))
        if not feitos:
            return
        os.replace(tmp, final)
        st["censura"] = {"trechos": [list(s) for s in spans], "bip": opc["bip"], "feitos": feitos}
        estado.log(f"{rot}: 🤐 censura: " + ", ".join(feitos))
    except estado.Cancelado:
        raise
    except Exception as e:
        estado.log(f"{rot}: não consegui pôr o bip ({str(e)[-200:]}) — o Short ficou sem censura", "aviso")


def _sem_silencios(cfg, pasta, cp, st, vid, i, ini, fim, final, rot):
    """Jump cut (adaptado do ClipForge, MIT): tira as pausas longas da fala e os "hã" — só onde o jogo também
    está parado. Roda no Short já legendado (a legenda vai junto) e ANTES da música (ela não fica picotada).
    Nunca derruba o corte: se falhar, o Short fica como estava."""
    st.pop("jumpcut", None)
    ct = cfg.get("cortes") or {}
    if not ct.get("tirarSilencios"):
        return
    from . import jumpcut
    try:
        sa, sv = _sinais(pasta, vid)
        dur_total = float(cp.get("duracao") or 0) or float(fim)
        acao = projeto.curva_acao(sa, sv, dur_total) if (sa or sv) else []
        words = jumpcut.palavras(pasta, vid, i, ini, fim)
        manter, economia = jumpcut.detectar(words, float(fim) - float(ini), acao, projeto.ACAO_HOP, float(ini),
                                            pausa_max=float(ct.get("pausaMax") or jumpcut.PAUSA_MAX))
        if economia < jumpcut.MINIMO_ECONOMIA:
            estado.log(f"{rot}: sem pausas longas para tirar ✓")
            return
        estado.etapa("finalizar", "rodando", f"{rot}: tirando {economia:.1f} s de silêncio…")
        estado.corte(i, detalhe="tirando silêncios…")
        tmp = final + ".jc.mp4"
        jumpcut.aplicar(cfg, final, tmp, manter, log_arquivo=os.path.join(pasta, "comandos.log"))
        os.replace(tmp, final)
        st["jumpcut"] = {"manter": manter, "economia": economia, "pausas": len(manter) - 1}
        estado.log(f"{rot}: ✂️ tirei {economia:.1f} s de silêncio ({len(manter) - 1} pausa(s), só onde o jogo estava parado)")
    except estado.Cancelado:
        raise
    except Exception as e:
        estado.log(f"{rot}: não consegui tirar os silêncios ({str(e)[-200:]}) — o Short ficou com as pausas", "aviso")


def _musica_no_corte(cfg, pasta, c, st, vid, i, ini, fim, final, rot):
    """Clutch Studio (Música, parte 2): a imagem já está pronta em `final` (com o áudio original).
    Com música ligada: `final` vira a versão YouTube Shorts COM música (é a que o app publica) e a versão
    sem música fica em tiktok_reels_<id>_<N>.mp4 (TikTok/Reels põem a música no próprio app).
    Nunca derruba o corte: se a mixagem falhar, o Short fica sem música e o log avisa."""
    m = cfg.get("musica") or {}
    if not m.get("ativa"):
        return
    com, sem = bool(m.get("saidaShorts", True)), bool(m.get("saidaSemMusica", True))
    if not com:
        estado.log(f"{rot}: música ligada, mas a saída 'Shorts com música' está desmarcada — Short sem música", "aviso")
        return
    item = musica.escolher(cfg, semente=f"{vid}-{i}")
    if not item:
        estado.log(f"{rot}: música ligada, mas não achei nenhuma música em {musica.pasta_da_fonte(cfg)}", "aviso")
        return
    estado.etapa("finalizar", "rodando", f"{rot}: ouvindo a batida de {item['nome']}…")
    estado.corte(i, detalhe="música…")
    # parte 3: de que segundo a música começa (drop no momento mais forte, ou só fundo)
    sa, sv = _sinais(pasta, vid)
    analise = musica.analisar_batida(cfg, item["caminho"])
    manter = (st.get("jumpcut") or {}).get("manter")
    pico = musica.pico_do_corte(sa, sv, ini, fim)
    if manter:
        from . import jumpcut
        pico = (round(jumpcut.mapear(pico[0], manter), 2),) + tuple(pico[1:])
    sinc = musica.plano_sincronia(cfg, analise, pico, jumpcut.duracao(manter, fim - ini) if manter else fim - ini)
    estado.etapa("finalizar", "rodando", f"{rot}: colocando a música ({item['nome']})…")
    sem_musica = os.path.join(pasta, musica.nome_sem_musica(vid, i))
    os.replace(final, sem_musica)
    try:
        info = musica.mixar(cfg, pasta, vid, ini, fim, sem_musica, final, item, offset=sinc["offset"],
                            log_arquivo=os.path.join(pasta, "comandos.log"), radio=st.get("radio"), manter=manter,
                            sons=(st.get("efeitos") or {}).get("sons"),
                            bip=[tuple(x) for x in (st.get("censura") or {}).get("trechos") or []]
                            if (st.get("censura") or {}).get("bip") else None)
    except estado.Cancelado:
        os.replace(sem_musica, final)
        raise
    except Exception as e:
        if os.path.exists(final):
            os.remove(final)
        os.replace(sem_musica, final)
        estado.log(f"{rot}: não consegui colocar a música ({str(e)[-200:]}) — o Short ficou sem música", "aviso")
        return
    st["musica"] = item["nome"]
    st["sincronia"] = sinc
    if sem:
        st["semMusica"] = os.path.basename(sem_musica)
    else:
        os.remove(sem_musica)
        st.pop("semMusica", None)
    try:
        dur = float(proc.duracao_midia(final) or (fim - ini))
        st["youtubeTxt"] = os.path.basename(musica.escrever_youtube_txt(
            cfg, pasta, vid, i, c, mod_cortes.tags_de(cfg), item, dur, os.path.basename(final), sinc))
    except OSError as e:
        estado.log(f"{rot}: não consegui gravar o youtube.txt ({e})", "aviso")
    estado.log(f"{rot}: 🎵 {item['nome']} — {'🥁 ' if sinc['sincronizou'] else ''}{sinc['motivo']} · "
               + ("abaixa quando você fala" if info.get("abaixou") else "sem abaixar na fala (áudio misturado)")
               + (f" · versão TikTok/Reels sem música: {st['semMusica']}" if sem else ""))


def _publicar_producao(cfg, base, pasta, cp):
    """`publica-hoje` / `monta-fila` com a escolha do cliente ("Depois de cortar"):
    nenhuma = só gerar · agora = sobe na hora até a cota (excedente na fila) ·
    fila = guarda tudo e publica aos poucos. Sem YouTube conectado, agora/fila
    viram "guardar na fila" com aviso (nada se perde)."""
    modo = cp.get("publicacao") if cp.get("publicacao") in mod_config.MODOS_PUBLICACAO else cfg["publicacao"].get("modo")
    plano = cp.get("plano") or []
    tags = mod_cortes.tags_de(cfg)
    itens = []
    for c in plano:
        st = (cp.get("cortes") or {}).get(str(c["index"])) or {}
        if not st.get("final") or st.get("videoId") or st.get("enfileirado"):
            continue
        itens.append({"exec": os.path.basename(pasta), "clipIndex": c["index"],
                      "finalFile": os.path.join(pasta, st["final"]), "title": c.get("title"),
                      "hook": c.get("hook") or "", "description": c.get("description") or "",
                      "tags": tags, "videoOrigem": cp.get("videoTitle")})
    if not itens:
        estado.etapa("publicar", "ok", "nada novo a publicar")
        return

    if modo == "nenhuma":
        estado.etapa("publicar", "pulado", "só gerar — os Shorts ficaram na pasta (publicacao.txt pronto)")
        return

    if modo == "agora" and not youtube.conectado(cfg):
        estado.log("publicação 'assim que cortar' pedida, mas o YouTube não está conectado — "
                   "guardei os Shorts na fila; conecte em Configurações → Publicação e clique em "
                   "'Publicar o lote de hoje'", "aviso")
        estado.resumo(cotaAviso="YouTube não conectado — Shorts guardados na fila de publicação")
        modo = "fila"

    if modo == "fila":
        n = fila.enfileirar_posts(base, itens)
        for it in itens:
            cp["cortes"].setdefault(str(it["clipIndex"]), {})["enfileirado"] = True
        _salvar_cp(pasta, cp)
        por_dia = int(cfg["publicacao"].get("porDia") or 5)
        estado.etapa("publicar", "ok", f"{n} Short(s) guardados na fila (até {por_dia} por dia)")
        estado.log(f"{n} Short(s) na fila de publicação — a rotina publica até {por_dia} por dia")
        return

    restante = fila.cota_restante(cfg, base)
    agora, depois = itens[:restante], itens[restante:]
    horarios = mod_cortes.horarios_publicacao(cfg, len(agora))
    feitos = 0
    for k, it in enumerate(agora):
        estado.checar_cancelado()
        estado.etapa("publicar", "rodando", f"upload {k + 1}/{len(agora)}: {it['title'][:50]}")
        it["publishAt"] = horarios[k]
        it["id"] = f"{it['exec']}-{it['clipIndex']}"
        # publicação direta (sem passar pela fila): mesma função, sem retry
        vid = youtube.publicar(cfg, it["finalFile"], it["title"], it["hook"] + it["description"],
                               it["tags"], it["publishAt"], lambda d: estado.etapa("publicar", detalhe=d))
        fila.registrar_upload(base)
        st = cp["cortes"].setdefault(str(it["clipIndex"]), {})
        st["videoId"], st["publishAt"] = vid, it["publishAt"]
        _salvar_cp(pasta, cp)
        feitos += 1
        estado.corte(it["clipIndex"], videoId=vid, publishAt=it["publishAt"])
        estado.resumo(publicados=feitos)
        estado.log(f"Short #{it['clipIndex']} no ar (privado, agendado {it['publishAt']}): https://youtu.be/{vid}")
    if depois:
        n = fila.enfileirar_posts(base, depois)
        for it in depois:
            cp["cortes"].setdefault(str(it["clipIndex"]), {})["enfileirado"] = True
        _salvar_cp(pasta, cp)
        aviso = (f"{n} Short(s) passaram da cota de hoje ({cfg['publicacao'].get('porDia')} por dia) "
                 "e foram para a fila de publicação — saem nos próximos dias")
        estado.log(aviso, "aviso")
        estado.resumo(cotaAviso=aviso)
    estado.etapa("publicar", "ok", f"{feitos} publicado(s)" + (f" · {len(depois)} na fila" if depois else ""))


def _sinais(pasta, vid):
    sa = sv = None
    try:
        with open(os.path.join(pasta, f"sinais_audio_{vid}.json"), encoding="utf-8") as f:
            sa = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    try:
        with open(os.path.join(pasta, f"sinais_video_{vid}.json"), encoding="utf-8") as f:
            sv = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    return sa, sv


def _thumbs_candidatos(pasta, vid, dados):
    """Miniatura 9:16 (centro) de cada candidato — tolerante, para a grade da UI."""
    video_path = os.path.join(pasta, f"video_{vid}.mp4")
    n = 0
    for c in dados.get("candidatos") or []:
        alvo = os.path.join(pasta, f"thumb_cand_{c['id']}.jpg")
        if os.path.exists(alvo):
            continue
        estado.checar_cancelado()
        try:
            proc.rodar(["ffmpeg", "-y", "-v", "error", "-ss", str(float(c["start"]) + 1.0), "-i", video_path,
                        "-frames:v", "1", "-vf", "crop=ih*9/16:ih,scale=270:480", alvo], timeout=120)
            n += 1
        except estado.Cancelado:
            raise
        except Exception:
            pass
    return n


ALTURA_PREVIA = 720     # era 480: a câmera (~12 % da tela) ficava com ~100 px e borrava na prévia 📱


def marca_previa(c):
    """Marca da prévia atual: muda quando o trecho muda ou quando a qualidade da prévia muda."""
    return f"{c['start']}-{c['end']}@{ALTURA_PREVIA}"


def previa_candidato(pasta, vid, c, forcar=False):
    """previa_cand_<id>.mp4: o trecho em 720p (16:9 inteiro, para JULGAR o conteúdo),
    h264 ultrafast — ~3 s por candidato. Refeita quando início/fim mudam."""
    video_path = os.path.join(pasta, f"video_{vid}.mp4")
    if not os.path.exists(video_path):
        raise RuntimeError("o vídeo original já foi limpo desta execução — a prévia só existe enquanto o projeto está aberto")
    nome = f"previa_cand_{c['id']}.mp4"
    saida = os.path.join(pasta, nome)
    marca = marca_previa(c)
    if not forcar and os.path.exists(saida) and c.get("_previa") == marca:
        return nome
    proc.rodar(["ffmpeg", "-y", "-v", "error", "-ss", str(c["start"]), "-to", str(c["end"]), "-i", video_path,
                "-vf", f"scale=-2:{ALTURA_PREVIA}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", saida], timeout=600)
    c["_previa"] = marca
    return nome


def _previas_candidatos(pasta, vid, dados, detalhe_cb):
    """Prévia de todos os candidatos (tolerante por candidato) — o cliente precisa
    ASSISTIR para aprovar. Grava o marcador no candidatos_<id>.json."""
    cands = dados.get("candidatos") or []
    n = 0
    for k, c in enumerate(cands):
        estado.checar_cancelado()
        detalhe_cb(f"prévias {k + 1}/{len(cands)}…")
        try:
            previa_candidato(pasta, vid, c)
            n += 1
        except estado.Cancelado:
            raise
        except Exception as e:
            estado.log(f"prévia de {c['id']} falhou ({str(e)[:80]}) — pode gerar na aba Candidatos", "aviso")
    projeto.salvar(pasta, vid, dados)
    return n


def _projeto_de_candidatos(cfg, base, pasta, cp, trans, org, entrada):
    """Etapas analisar → escolher (ranquear) → aprovar. Devolve False quando a
    execução PARA para o usuário revisar (modo 'aprovar')."""
    vid = cp["videoId"]
    proj = cp.setdefault("projeto", {"versao": 2})
    sel = cfg.get("selecao") or {}

    # ---- analisar sinais (áudio e vídeo no venv; cada um tolerante)
    if proj.get("sinais"):
        estado.etapa("analisar", "ok", "aproveitado ✓")
    else:
        estado.etapa("analisar", "rodando", "áudio: energia, voz, risadas…")
        faixas.resolver(cfg, pasta, vid)   # execução antiga (sem faixas_<id>.json): decide agora
        ok_a = _tolerante("analisar", lambda: _rodar_motor(cfg, pasta, "analyze_audio.py",
                                                           [pasta, vid, *faixas.args_motor(pasta, vid)], vid,
                                                           lambda d: estado.etapa("analisar", detalhe=d)))
        estado.etapa("analisar", "rodando" if ok_a else "aviso", "vídeo: rostos, sorriso, fala, cortes de cena…")
        ok_v = _tolerante("analisar", lambda: _rodar_motor(cfg, pasta, "analyze_video.py", [pasta, vid, "2"], vid,
                                                           lambda d: estado.etapa("analisar", detalhe=d)))
        proj["sinais"] = True
        proj["sinaisAudio"], proj["sinaisVideo"] = bool(ok_a), bool(ok_v)
        _salvar_cp(pasta, cp)
        if ok_a and ok_v:
            estado.etapa("analisar", "ok", "áudio + vídeo analisados")
        elif ok_a or ok_v:
            estado.etapa("analisar", "aviso", "só " + ("áudio" if ok_a else "vídeo") + " — o resto ficou pelo texto")
        else:
            estado.etapa("analisar", "aviso", "sem motor: score só pelo texto (instale as dependências)")

    # ---- candidatos + ranking
    dados = projeto.carregar(pasta, vid)
    if dados.get("candidatos"):
        estado.etapa("escolher", "ok", f"aproveitado ✓ ({len(dados['candidatos'])} candidatos)")
    else:
        estado.etapa("escolher", "rodando", "gerando janelas e pontuando…")
        sa, sv = _sinais(pasta, vid)
        dados = projeto.gerar(cfg, trans, sa, sv, cp.get("duracao"))
        projeto.salvar(pasta, vid, dados)
        estado.log(f"{len(dados['candidatos'])} candidatos (alvo {dados['alvo']}) — melhor score local "
                   f"{max([c['score'] for c in dados['candidatos']] or [0])}")
        estado.etapa("escolher", "rodando", "miniaturas…")
        _thumbs_candidatos(pasta, vid, dados)
        # Clutch Studio (3d): a IA de visão olha os quadros e diz o tipo do momento (antes do ranking de texto,
        # que passa a receber "o que aparece na tela")
        if sel.get("usarIa", True) and sel.get("visaoMomentos", True):
            rotulo_v = f"{ia.modelo_em_uso(cfg, 'visao')} ({ia.provedor(cfg, 'visao')})"
            estado.etapa("escolher", "rodando", f"{rotulo_v} olhando os momentos…")
            def _visao():
                n, modelo = visao_momentos.classificar(cfg, pasta, vid, dados, sa, sv,
                                                       lambda d: estado.etapa("escolher", detalhe=d))
                for c in dados["candidatos"]:
                    ranking.combinar(cfg, c)
                dados["candidatos"].sort(key=lambda c: (-int(c.get("score") or 0), c["start"]))
                projeto.salvar(pasta, vid, dados)
                tipos = ", ".join(f"{c['id']} {c['tipoRotulo']}" for c in dados["candidatos"] if c.get("tipo"))
                estado.log(f"visão ({modelo or rotulo_v}): {n} momentos classificados" + (f" — {tipos}" if tipos else ""))
            _tolerante("escolher", _visao)
        if sel.get("usarIa", True):
            rotulo_ia = f"{ia.modelo_em_uso(cfg, 'texto')} ({ia.provedor(cfg, 'texto')})"
            estado.etapa("escolher", "rodando", f"{rotulo_ia} ranqueando {len(dados['candidatos'])} candidatos…")
            def _rank():
                n, cache = ranking.ranquear(cfg, pasta, vid, cp.get("videoTitle") or vid, dados, projeto.frases_de(trans))
                projeto.salvar(pasta, vid, dados)
                estado.log(f"ranking do {ranking.quem_ranqueou(pasta, vid) or rotulo_ia}: {n} candidatos avaliados"
                           + (" (cache)" if cache else ""))
            _tolerante("escolher", _rank)
        proj["candidatos"] = len(dados["candidatos"])
        proj["ranqueado"] = bool(dados.get("ranqueado"))
        _salvar_cp(pasta, cp)
        if (proj.get("modo") or entrada.get("selecao") or sel.get("modo") or "aprovar") == "aprovar":
            estado.etapa("escolher", "rodando", "gerando as prévias para você assistir…")
            _tolerante("escolher", lambda: _previas_candidatos(pasta, vid, dados,
                                                              lambda d: estado.etapa("escolher", detalhe=d)))
        top = dados["candidatos"][:3]
        estado.etapa("escolher", "ok", f"{len(dados['candidatos'])} candidatos · top {top[0]['score'] if top else 0}")
        for c in top:
            estado.log(f"candidato {c['id']} ({c['score']}): {int(c['start'])}s–{int(c['end'])}s · {c.get('title')}")
    estado.resumo(candidatos=len(dados.get("candidatos") or []), aprovados=projeto.resumo(dados).get("aprovado", 0))

    # ---- decisão: automático (renderiza os melhores) ou aprovar (pausa)
    modo = proj.get("modo") or entrada.get("selecao") or sel.get("modo") or "aprovar"
    proj["modo"] = modo
    if cp.get("plano"):
        estado.etapa("aprovar", "ok", f"{len(cp['plano'])} aprovado(s)")
        _salvar_cp(pasta, cp)
        return True
    if modo == "automatico":
        n = mod_cortes.quantidade_cortes(cfg, org["totalBlocos"], cp.get("qtdOverride"))
        ids = [c["id"] for c in projeto.top(dados, n)]
        projeto.decidir(pasta, vid, ids, "aprovado", lote=True)
        dados = projeto.carregar(pasta, vid)
        projeto.montar_plano(cfg, cp, dados)
        projeto.salvar(pasta, vid, dados)
        proj["status"] = "renderizando"
        _salvar_cp(pasta, cp)
        estado.etapa("aprovar", "pulado", f"automático: {len(cp['plano'])} melhores")
        for p in cp["plano"]:
            estado.log(f"corte #{p['index']} (score {p.get('score')}): {int(p['start_seconds'])}s–{int(p['end_seconds'])}s · {p['title']}")
        return True
    proj["status"] = "aguardando_aprovacao"
    _salvar_cp(pasta, cp)
    _escrever_meta(cfg, pasta, cp)
    estado.etapa("aprovar", "aguardando", f"{len(dados['candidatos'])} candidatos esperam sua revisão")
    estado.resumo(projetoStatus="aguardando_aprovacao")
    estado.log("candidatos prontos — revise na aba Candidatos e clique em 'Renderizar aprovados'")
    return False


def _executar_produzir(cfg, base, pasta, cp, entrada):
    vid = cp["videoId"]
    estado.definir_pasta(pasta)
    estado.resumo(videoId=vid, videoTitle=cp.get("videoTitle"), tipo=cp.get("tipo"), origem=cp.get("origem"))
    estado.etapa("video", "ok", (cp.get("videoTitle") or vid)[:80])

    # ---------------- baixa-video (retry 5×) / arquivo local
    if cp.get("baixado") and os.path.exists(os.path.join(pasta, f"video_{vid}.mp4")):
        estado.etapa("baixar", "ok", "aproveitado ✓")
    else:
        estado.etapa("baixar", "rodando")
        if cp.get("tipo") == "arquivo":
            video.importar_arquivo(pasta, vid, cp["fonte"])
            estado.etapa("baixar", "ok", "arquivo local importado")
        else:
            video.baixar(cfg, pasta, vid, lambda d: estado.etapa("baixar", detalhe=d))
            estado.etapa("baixar", "ok", f"video_{vid}.mp4 ({os.path.getsize(os.path.join(pasta, f'video_{vid}.mp4')) / 1e6:.0f} MB)")
        cp["baixado"] = True
        _salvar_cp(pasta, cp)

    # ---------------- extrai-audio (blocos de 10 min)
    if cp.get("audio") and transcricao.blocos_audio(pasta, vid):
        estado.etapa("audio", "ok", "aproveitado ✓")
    else:
        estado.etapa("audio", "rodando", "procurando as faixas de voz e de jogo…")
        fx = faixas.resolver(cfg, pasta, vid)
        estado.etapa("audio", "rodando", ("só a sua voz (faixa %s)" % fx["voz"] if fx.get("modo") == "separado"
                                          else "áudio misturado") + " → mp3 em blocos de 10 min…")
        blocos = transcricao.extrair_audio(pasta, vid)
        cp["audio"] = True
        _salvar_cp(pasta, cp)
        estado.etapa("audio", "ok", f"{len(blocos)} bloco(s)")

    # ---------------- transcrição (nuvem ou local) + organiza-transcricao
    trans_path = os.path.join(pasta, f"transcricao_{vid}.json")
    if cp.get("transcricao") and os.path.exists(trans_path):
        with open(trans_path, encoding="utf-8") as f:
            trans = json.load(f)
        estado.etapa("transcrever", "ok", "aproveitada ✓")
    else:
        estado.etapa("transcrever", "rodando")
        trans = transcricao.transcrever_inteiro(cfg, pasta, vid, lambda d: estado.etapa("transcrever", detalhe=d))
        cp["transcricao"] = True
        _salvar_cp(pasta, cp)
        estado.etapa("transcrever", "ok", f"{len(trans.get('segments') or [])} trechos")
    org = transcricao.organizar(trans)
    cp["duracao"], cp["blocos"] = org["durationSeconds"], org["totalBlocos"]
    estado.resumo(duracao=cp["duracao"], blocos=cp["blocos"])

    # ---------------- projeto de candidatos (fase A): sinais → candidatos → ranking → aprovação
    if cp.get("plano") and not cp.get("projeto"):
        # execução da v1.0/1.1 (plano direto do GPT): só renderiza o que falta
        for eid in ("analisar", "aprovar"):
            estado.etapa(eid, "pulado", "execução antiga")
        estado.etapa("escolher", "ok", f"aproveitado ✓ ({len(cp['plano'])} cortes)")
    else:
        if not _projeto_de_candidatos(cfg, base, pasta, cp, trans, org, entrada):
            return False   # aguardando aprovação: libera o slot
    estado.definir_cortes(_cortes_para_ui(cp))
    estado.resumo(totalCortes=len(cp["plano"]),
                  prontos=sum(1 for s in cp["cortes"].values() if s.get("final")))
    _escrever_publicacao(cfg, pasta, cp)

    # ---------------- loop por corte
    total = len(cp["plano"])
    for c in cp["plano"]:
        estado.checar_cancelado()
        try:
            _processar_corte(cfg, pasta, cp, c, total)
        except estado.Cancelado:
            raise
        except Exception:
            if cp.get("projeto"):
                projeto.marcar_render(pasta, vid, c["index"], "erro")
            raise
        if cp.get("projeto"):
            projeto.marcar_render(pasta, vid, c["index"], "pronto")
        estado.resumo(prontos=sum(1 for s in cp["cortes"].values() if s.get("final")))
        _escrever_publicacao(cfg, pasta, cp)
        _escrever_meta(cfg, pasta, cp)

    # ---------------- publica-hoje / monta-fila
    estado.etapa("publicar", "rodando")
    _publicar_producao(cfg, base, pasta, cp)

    # ---------------- limpar-arquivos → monta-historico → grava-fila
    estado.etapa("fechar", "rodando")
    n = _limpar_brutos(pasta, cp, manter_previas=bool(cp.get("projeto")))
    if cp.get("tipo") == "youtube":
        fila.registrar_historico(base, vid)
    cp["concluido"] = True
    cp["concluidoEm"] = dt.datetime.now().isoformat(timespec="seconds")
    if cp.get("projeto"):
        cp["projeto"]["status"] = "concluido"
    _salvar_cp(pasta, cp)
    _escrever_meta(cfg, pasta, cp)
    _escrever_publicacao(cfg, pasta, cp)
    estado.etapa("fechar", "ok", f"{n} temporário(s) apagado(s) · histórico atualizado")
    return True


def executar(retomar=None, canal_id=None, entrada=None):
    """Pipeline completo numa thread própria, para UM canal do hub."""
    cfg = mod_config.carregar(canal_id)
    estado.iniciar_execucao()
    estado.resumo(canal=cfg["canal"].get("nome") or cfg.get("_id"), canalId=cfg.get("_id"))
    estado.log(f"canal: {cfg['canal'].get('nome') or cfg.get('_id')}")
    pasta = None
    entrada = entrada or {}
    try:
        estado.etapa("preparar", "rodando")
        if not proc.tem_ffmpeg():
            raise RuntimeError("ffmpeg/ffprobe não encontrados no PATH — rode 'Instalar Clutch Studio.bat'.")
        base = cfg["avancado"]["pastaBase"]
        os.makedirs(base, exist_ok=True)
        _limpar_execucoes_antigas(base, None, cfg["avancado"].get("retencaoDias") or 0)

        # ---- retomada: tudo vem do checkpoint
        if retomar:
            pasta = os.path.join(base, os.path.basename(retomar))
            cp = _ler_cp(pasta)
            if not os.path.isdir(pasta) or not cp or not cp.get("videoId"):
                raise RuntimeError(f"não achei a execução para retomar ({retomar}) — rode do zero.")
            if entrada.get("publicacao") in mod_config.MODOS_PUBLICACAO:
                cp["publicacao"] = entrada["publicacao"]
                _salvar_cp(pasta, cp)
            estado.log(f"retomando {os.path.basename(pasta)} — corte já renderizado não é refeito")
            estado.etapa("preparar", "ok", f"retomada de {os.path.basename(pasta)}")
            if _executar_produzir(cfg, base, pasta, cp, entrada) is False:
                estado.terminar_execucao("aguardando")
                return
            estado.log("execução concluída ✅")
            estado.terminar_execucao("concluido")
            return

        # ---- decide-fase (com as escolhas do cliente, não com flags do n8n)
        # manual = o cliente escolheu ESTE vídeo (ou pediu "Cortar o próximo"): corta, nunca publica
        manual = bool(entrada.get("url") or entrada.get("arquivo") or entrada.get("filaId") or entrada.get("forcarCorte"))
        so_publicar = entrada.get("origem") == "publicar"
        modo_pub = cfg["publicacao"].get("modo") or "nenhuma"
        if so_publicar or (not manual and modo_pub == "fila" and fila.pendentes(base)):
            # "aos poucos": enquanto houver Short na fila, o dia é de publicar (regra do
            # MODO_PODCAST — só corta vídeo novo quando a fila esvazia)
            if so_publicar and not fila.pendentes(base):
                raise RuntimeError("não há Shorts aguardando publicação")
            _executar_postar(cfg, base, entrada.get("ids"))
            estado.log("lote publicado ✅")
            estado.terminar_execucao("concluido")
            return
        if not manual and modo_pub == "agora" and fila.pendentes(base) and youtube.conectado(cfg):
            # "assim que cortar": antes de produzir, drena o excedente de dias anteriores (até a cota)
            estado.etapa("preparar", detalhe="publicando Shorts pendentes da fila…")
            _publicar_lote(cfg, base)

        estado.etapa("video", "rodando")
        os.makedirs(os.path.join(base, "_tmp"), exist_ok=True)
        defin = _definir_video(cfg, base, entrada, os.path.join(base, "_tmp"))
        if defin is None:
            estado.etapa("video", "ok", "vídeo mais recente já foi cortado — dia ocioso")
            for eid in ETAPAS_PRODUCAO[1:] + ("publicar", "fechar"):
                estado.etapa(eid, "pulado", "nada a fazer hoje")
            estado.etapa("preparar", "ok")
            estado.log("o vídeo mais recente do canal já está no histórico — nada a cortar hoje")
            estado.terminar_execucao("concluido")
            return
        vid_pasta = re.sub(r"[^A-Za-z0-9_-]", "", defin["videoId"])[:24]
        pasta = os.path.join(base, dt.datetime.now().strftime("%Y-%m-%d_%H%M%S") + "_" + vid_pasta)
        os.makedirs(pasta, exist_ok=True)
        pub_escolha = entrada.get("publicacao") if entrada.get("publicacao") in mod_config.MODOS_PUBLICACAO else modo_pub
        selecao = entrada.get("selecao") if entrada.get("selecao") in ("aprovar", "automatico") else (cfg.get("selecao") or {}).get("modo")
        if entrada.get("origem") in ("rotina", "agendador") and selecao != "automatico":
            selecao = "automatico"   # rotina nunca fica parada esperando alguém aprovar
        cp = {"videoId": defin["videoId"], "videoTitle": defin["videoTitle"], "tipo": defin["tipo"],
              "manual": defin["manual"], "fonte": defin["fonte"], "origem": defin["origem"],
              "publicacao": pub_escolha, "qtdOverride": entrada.get("qtd") or None,
              "projeto": {"versao": 2, "modo": selecao or "aprovar", "status": "analisando"},
              "criadoEm": dt.datetime.now().isoformat(timespec="seconds"), "cortes": {}}
        _salvar_cp(pasta, cp)
        estado.resumo(publicacao=pub_escolha, selecao=cp["projeto"]["modo"])
        if pub_escolha == "agora" and not youtube.conectado(cfg):
            estado.log("aviso: 'publicar assim que cortar' sem YouTube conectado — os Shorts vão para a fila "
                       "de publicação no fim", "aviso")
        estado.etapa("preparar", "ok", f"pasta {os.path.basename(pasta)}")
        if _executar_produzir(cfg, base, pasta, cp, entrada) is False:
            estado.terminar_execucao("aguardando")
            return
        estado.log("execução concluída ✅")
        estado.terminar_execucao("concluido")

    except estado.Cancelado:
        estado.log("execução cancelada — 'Continuar de onde parou' retoma sem refazer os cortes prontos", "aviso")
        for eid, e in estado.estado["etapas"].items():
            if e["status"] == "rodando":
                estado.etapa(eid, "cancelado")
        for c in estado.estado["cortes"]:
            if c.get("status") == "rodando":
                estado.corte(c["index"], status="cancelado")
        estado.terminar_execucao("cancelado")
    except Exception as e:
        estado.log(f"ERRO: {e}", "erro")
        if pasta:
            estado.log("o progresso ficou salvo — 'Continuar de onde parou' retoma sem repetir o que já está pronto")
        for eid, et in estado.estado["etapas"].items():
            if et["status"] == "rodando":
                estado.etapa(eid, "erro", str(e)[:200])
        for c in estado.estado["cortes"]:
            if c.get("status") == "rodando":
                estado.corte(c["index"], status="erro", detalhe=str(e)[:80])
        simples = erros.explicar(e) or {"titulo": "Algo deu errado nesta execução",
                                        "fazer": "Tente 'Continuar de onde parou'. Se repetir, veja o detalhe técnico no registro.",
                                        "tecnico": str(e)[:400]}
        estado.log(f"em palavras simples: {simples['titulo']} — {simples['fazer']}", "erro")
        estado.definir_erro(simples)
        estado.terminar_execucao("erro")
