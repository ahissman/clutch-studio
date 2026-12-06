# -*- coding: utf-8 -*-
"""Clutch Studio — app de cortes de gameplay .

Servidor local + interface web. Rode com o launcher `Clutch Studio.bat`
ou direto: python app.py [--no-browser] [--porta 8480]
"""
import datetime as dt
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RAIZ)

# Rodando via pythonw (sem console), sys.stdout/stderr são None e qualquer
# print() explodiria — vai tudo para app.log (que também vira log de suporte).
if sys.stdout is None or sys.stderr is None:
    _arq_log = os.path.join(RAIZ, "app.log")
    try:
        if os.path.exists(_arq_log) and os.path.getsize(_arq_log) > 1_000_000:
            os.remove(_arq_log)
    except OSError:
        pass
    _log = open(_arq_log, "a", buffering=1, encoding="utf-8", errors="replace")
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log
else:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass

from studio import (NOME, VERSAO, aprendizado, atualizacoes, compilado, config, cortes as mod_cortes, encoder, estado, fila, ia,  # noqa: E402
                    instalar_deps, legenda, musica, perfis, pipeline, proc, projeto, ranking, sistema, video, youtube)
from studio import erros  # noqa: E402
from studio import previa  # noqa: E402  (Etapa 7 do redesenho)
from studio import editor  # noqa: E402  (Etapa 9 do redesenho: editor manual)
from studio import baixar  # noqa: E402  (Etapa 0b: baixar link para o editor)
from studio import icone  # noqa: E402  (ícone + atalho fixável na barra de tarefas)
from studio import instalacao  # noqa: E402  (instalação guiada na tela inicial)
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("image/x-icon", ".ico")

PASTA_WEB = os.path.join(RAIZ, "web")
PORTA_PADRAO = 8480            # Clutch Studio (8479 = app original — nunca usar)
SERVER_ID = NOME.replace(" ", "")   # Server header — é o que o takeover procura
# nome anterior deste MESMO app: uma cópia antiga ainda aberta na porta também é assumida
SERVER_IDS_ASSUMIVEIS = (SERVER_ID,)
porta_ativa = [PORTA_PADRAO]
_canal_oauth = [None]
ARQ_PROGRAMADO = os.path.join(RAIZ, "programado.json")

# arquivos da pasta da execução que a UI pode ver (evita servir caminho arbitrário)
RE_ARQUIVO_PERMITIDO = re.compile(r"^(thumb_\d+\.jpg|thumb_cand_c\d+\.jpg|previa_cand_c\d+\.mp4|"
                                  r"final_short_[A-Za-z0-9_-]+_\d+\.mp4|publicacao\.txt|"
                                  r"tiktok_reels_[A-Za-z0-9_-]+_\d+\.mp4|youtube_[A-Za-z0-9_-]+_\d+\.txt|"
                                  r"meta\.json|execucao\.log|comandos\.log|checkpoint\.json)$")
EXT_VIDEO = (".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi", ".mpg", ".mpeg", ".ts")


def _iniciar_pipeline(retomar=None, canal_id=None, entrada=None):
    if estado.rodando():
        return False
    threading.Thread(target=pipeline.executar,
                     kwargs={"retomar": retomar, "canal_id": canal_id, "entrada": entrada},
                     daemon=True).start()
    return True


# ------------------------------------------------------------------ lote ("vários vídeos": corta um atrás do outro)
_lote = {}     # canal_id -> {"ids": [ids da fila que ESTE lote colocou], "opcoes": {qtd/selecao/publicacao}}


def _tique_lote():
    """Chamado pela rotina a cada 5 s: se nada está rodando, começa o próximo vídeo do lote."""
    for cid in list(_lote):
        if estado.rodando():
            return
        lote = _lote[cid]
        try:
            base = config.carregar(cid)["avancado"]["pastaBase"]
            na_fila = {v["id"] for v in fila.videos(base)}
        except Exception:
            _lote.pop(cid, None)
            continue
        ids = [i for i in lote["ids"] if i in na_fila]
        lote["ids"] = ids
        if not ids:
            _lote.pop(cid, None)
            continue
        entrada = dict(lote["opcoes"], origem="fila", filaId=ids[0], url="", arquivo="", forcarCorte=False)
        if _iniciar_pipeline(canal_id=cid, entrada=entrada):
            lote["ids"] = ids[1:]
            print(f"lote: canal '{cid}' — começando o próximo vídeo ({len(ids) - 1} depois deste)")


def _cancelar_pipeline():
    estado.cancelar_evento.set()
    p = estado.processo_atual[0]
    if p is not None:
        try:
            p.kill()
        except OSError:
            pass


# ------------------------------------------------------------------ programado ("Quando: daqui a X")
_lock_prog = threading.Lock()
_programados = {}      # canal_id -> {"quando": epoch, "entrada": {...}, "rotulo": str, "criadoEm": iso}


def _carregar_programados():
    global _programados
    try:
        with open(ARQ_PROGRAMADO, encoding="utf-8") as f:
            dados = json.load(f)
        _programados = {k: v for k, v in dados.items() if isinstance(v, dict) and v.get("quando")}
    except (OSError, json.JSONDecodeError):
        _programados = {}


def _salvar_programados():
    try:
        tmp = ARQ_PROGRAMADO + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_programados, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ARQ_PROGRAMADO)
    except OSError as e:
        print("programado.json:", e)


def _programar(canal_id, quando, entrada, rotulo):
    with _lock_prog:
        _programados[canal_id] = {"quando": float(quando), "entrada": entrada, "rotulo": rotulo,
                                  "criadoEm": dt.datetime.now().isoformat(timespec="seconds")}
        _salvar_programados()
        return dict(_programados[canal_id])


def _cancelar_programado(canal_id):
    with _lock_prog:
        existia = _programados.pop(canal_id, None) is not None
        _salvar_programados()
        return existia


def _programados_ui():
    with _lock_prog:
        return {k: {"quando": v["quando"], "rotulo": v.get("rotulo") or "", "entrada": v.get("entrada") or {}}
                for k, v in _programados.items()}


def _quando_de(corpo):
    """'atraso' (segundos) ou 'horario' ("HH:MM", hoje ou amanhã se já passou) -> epoch."""
    atraso = corpo.get("atraso")
    horario = str(corpo.get("horario") or "").strip()
    if atraso not in (None, "", 0, "0"):
        seg = max(30, min(7 * 86400, int(float(atraso))))
        return time.time() + seg
    m = re.match(r"^(\d{1,2}):(\d{2})$", horario)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if 0 <= h <= 23 and 0 <= mi <= 59:
            alvo = dt.datetime.now().replace(hour=h, minute=mi, second=0, microsecond=0)
            if alvo <= dt.datetime.now():
                alvo += dt.timedelta(days=1)
            return alvo.timestamp()
        raise RuntimeError("horário inválido")
    return None


fila_agendada = []      # canais aguardando vez (2 canais no mesmo minuto = um após o outro)


def _rotina():
    """Tique de 5 s: (a) execuções PROGRAMADAS ("daqui a X min") por canal;
    (b) rotina DIÁRIA por canal (o cron 19h do template) — publica os pendentes
    até a cota e corta o próximo vídeo. Canais no mesmo minuto entram em fila."""
    while True:
        time.sleep(5)
        try:
            agora_ts = time.time()
            with _lock_prog:
                vencidos = [(cid, dict(v)) for cid, v in _programados.items() if float(v.get("quando") or 0) <= agora_ts]
            for cid, item in vencidos:
                if estado.rodando():
                    break   # espera a execução atual terminar; o programado continua pendente
                if cid not in [c["id"] for c in config.listar()]:
                    _cancelar_programado(cid)
                    continue
                print(f"programado: iniciando o canal '{cid}' ({item.get('rotulo')})")
                entrada = dict(item.get("entrada") or {})
                entrada.setdefault("origem", "programado")
                if _iniciar_pipeline(canal_id=cid, entrada=entrada):
                    _cancelar_programado(cid)

            _tique_lote()
            agora = dt.datetime.now().strftime("%H:%M")
            hoje = dt.date.today().isoformat()
            for resumo_canal in config.listar():
                cfg = config.carregar(resumo_canal["id"])
                rot = cfg["rotina"]
                if not rot.get("ativa") or rot.get("_ultimoDia") == hoje:
                    continue
                if agora >= str(rot.get("hora") or "19:00"):
                    rot["_ultimoDia"] = hoje
                    config.salvar(cfg)
                    fila_agendada.append(cfg["_id"])
                    print(f"rotina: canal '{resumo_canal['nome']}' entrou na fila")
            if fila_agendada and not estado.rodando():
                canal_id = fila_agendada.pop(0)
                print(f"rotina: iniciando o canal '{canal_id}'")
                _iniciar_pipeline(canal_id=canal_id, entrada={"origem": "rotina"})
        except Exception as e:
            print("rotina:", e)


def _resolver_titulo_fila(base, item):
    """Título do vídeo da fila em segundo plano (yt-dlp por arquivo, sem travar a UI)."""
    def _t():
        try:
            cfg = config.carregar()
            tmp = os.path.join(base, "_tmp")
            os.makedirs(tmp, exist_ok=True)
            titulo = video.titulo_youtube(cfg, item["videoId"], tmp)
            if titulo and titulo != item["videoId"]:
                fila.atualizar_titulo(base, item["id"], titulo)
        except Exception as e:
            print("título da fila:", e)
    threading.Thread(target=_t, daemon=True).start()


def _tamanho_pasta_mb(caminho):
    total = 0
    try:
        for nome in os.listdir(caminho):
            arq = os.path.join(caminho, nome)
            if os.path.isfile(arq):
                total += os.path.getsize(arq)
    except OSError:
        pass
    return round(total / 1e6)


def _tem_brutos(caminho):
    try:
        return any(n.startswith(pipeline.PADROES_BRUTOS) and not n.startswith("final_short_")
                   for n in os.listdir(caminho))
    except OSError:
        return False


def _historico(cfg):
    base = cfg["avancado"]["pastaBase"]
    pendentes = {(p.get("exec"), p.get("clipIndex")): p.get("id") for p in fila.pendentes(base)}
    itens = []
    try:
        for nome in sorted(os.listdir(base), reverse=True):
            caminho = os.path.join(base, nome)
            if not os.path.isdir(caminho) or nome.lower() in pipeline.WHITELIST_LIMPEZA or nome.startswith("_"):
                continue
            cp = pipeline._ler_cp(caminho)
            if not cp:
                continue
            cortes = []
            for c in cp.get("plano") or []:
                st = (cp.get("cortes") or {}).get(str(c["index"])) or {}
                final = st.get("final") if st.get("final") and os.path.exists(os.path.join(caminho, st["final"])) else None
                cortes.append({"index": c["index"], "titulo": c.get("title"), "status": "ok" if final else "pendente",
                               "final": final, "thumb": st.get("thumb") if final else None,
                               "duracao": st.get("duracao") or (c["end_seconds"] - c["start_seconds"]),
                               "videoId": st.get("videoId"), "publishAt": st.get("publishAt"),
                               "layout": st.get("layout"), "formato": st.get("formato"),
                               # Clutch Studio (Música, parte 2)
                               "musica": st.get("musica") if final else None,
                               "sincronia": ((st.get("sincronia") or {}).get("motivo") or "") if final else "",
                               "semMusica": st.get("semMusica") if final and st.get("semMusica")
                               and os.path.exists(os.path.join(caminho, st["semMusica"])) else None,
                               "youtubeTxt": st.get("youtubeTxt") if final and st.get("youtubeTxt")
                               and os.path.exists(os.path.join(caminho, st["youtubeTxt"])) else None,
                               "publicar": bool(final and st.get("publicar") and os.path.isdir(st["publicar"])),
                               "titulos": (st.get("textos") or {}).get("titulos") if final else None,
                               "naFila": (nome, c["index"]) in pendentes, "t": 0})
            proj = cp.get("projeto") or {}
            itens.append({
                "pasta": nome,
                "titulo": cp.get("videoTitle") or cp.get("videoId") or "(inacabada)",
                "videoId": cp.get("videoId"), "tipo": cp.get("tipo"),
                "publicacao": cp.get("publicacao"),
                "projeto": {"status": proj.get("status"), "candidatos": proj.get("candidatos") or 0,
                            "modo": proj.get("modo")} if proj else None,
                "concluido": bool(cp.get("concluido")),
                "cortes": cortes,
                "publicados": sum(1 for c in cortes if c.get("videoId")),
                "estoque": sum(1 for c in cortes if c.get("naFila")),
                "tamanhoMB": _tamanho_pasta_mb(caminho),
                "liberavel": _tem_brutos(caminho),
            })
    except OSError:
        pass
    return itens[:60]


def _pasta_execucao(cfg, pasta_nome):
    base = cfg["avancado"]["pastaBase"]
    alvo = os.path.join(base, os.path.basename(pasta_nome))
    if not os.path.isdir(alvo) or os.path.basename(alvo).lower() in pipeline.WHITELIST_LIMPEZA:
        raise RuntimeError("pasta inválida")
    return alvo


def _excluir_execucao(cfg, pasta_nome):
    import shutil
    alvo = _pasta_execucao(cfg, pasta_nome)
    if estado.rodando() and (estado.estado.get("pasta") or "").lower() == alvo.lower():
        raise RuntimeError("essa execução está rodando agora — cancele antes de excluir")
    base = cfg["avancado"]["pastaBase"]
    for p in fila.posts(base):
        if p.get("exec") == os.path.basename(alvo):
            fila.remover_post(base, p["id"])
    from studio import lixeira          # vai para a lixeira (dá para desfazer por 30 dias)
    try:
        lixeira.mover_execucao(base, alvo, pipeline._ler_cp(alvo).get("videoTitle") or "")
    except OSError as e:
        raise RuntimeError(f"não consegui mover para a lixeira ({e}) — algum arquivo está aberto?")


def _excluir_corte(cfg, pasta_nome, indice):
    alvo = _pasta_execucao(cfg, pasta_nome)
    if estado.rodando() and (estado.estado.get("pasta") or "").lower() == alvo.lower():
        raise RuntimeError("essa execução está rodando agora")
    cp = pipeline._ler_cp(alvo)
    st = (cp.get("cortes") or {}).get(str(indice)) or {}
    from studio import lixeira          # os arquivos do Short vão para a lixeira (dá para desfazer)
    titulo = next((x.get("title") for x in (cp.get("plano") or []) if x.get("index") == indice), "")
    try:
        lixeira.mover_corte(cfg["avancado"]["pastaBase"], alvo, indice, st, titulo)
    except OSError as e:
        raise RuntimeError(f"não consegui mover para a lixeira ({e}) — o vídeo está aberto em algum programa?")
    for k in ("final", "thumb", "semMusica", "youtubeTxt"):
        st[k] = None
    st["excluido"] = True
    cp.setdefault("cortes", {})[str(indice)] = st
    pipeline._salvar_cp(alvo, cp)
    base = cfg["avancado"]["pastaBase"]
    for p in fila.posts(base):
        if p.get("exec") == os.path.basename(alvo) and p.get("clipIndex") == indice:
            fila.remover_post(base, p["id"])


def _publicar_corte(cfg, pasta_nome, indice, modo):
    """Histórico → "Publicar agora" / "Guardar na fila" para um Short já gerado."""
    alvo = _pasta_execucao(cfg, pasta_nome)
    base = cfg["avancado"]["pastaBase"]
    cp = pipeline._ler_cp(alvo)
    c = next((x for x in (cp.get("plano") or []) if x.get("index") == indice), None)
    st = (cp.get("cortes") or {}).get(str(indice)) or {}
    if not c or not st.get("final") or not os.path.exists(os.path.join(alvo, st["final"])):
        raise RuntimeError("esse Short não está renderizado")
    if st.get("videoId"):
        raise RuntimeError("esse Short já foi publicado")
    item = {"exec": os.path.basename(alvo), "clipIndex": indice, "finalFile": os.path.join(alvo, st["final"]),
            "title": c.get("title"), "hook": c.get("hook") or "", "description": c.get("description") or "",
            "tags": mod_cortes.tags_de(cfg), "videoOrigem": cp.get("videoTitle")}
    fila.enfileirar_posts(base, [item])
    st["enfileirado"] = True
    cp.setdefault("cortes", {})[str(indice)] = st
    pipeline._salvar_cp(alvo, cp)
    post_id = fila.id_do_post(base, item["exec"], indice)
    if modo == "agora":
        if not youtube.conectado(cfg):
            raise RuntimeError("guardei na fila, mas o YouTube não está conectado — conecte em Configurações → Publicação")
        if not _iniciar_pipeline(canal_id=cfg["_id"], entrada={"origem": "publicar", "ids": [post_id]}):
            raise RuntimeError("já existe uma execução rodando — o Short ficou na fila e sai na próxima publicação")
        return {"ok": True, "iniciado": True}
    return {"ok": True, "iniciado": False}


# ------------------------------------------------------------------ projeto de candidatos
def _projeto(cfg, pasta_nome):
    alvo = _pasta_execucao(cfg, pasta_nome)
    cp = pipeline._ler_cp(alvo)
    vid = cp.get("videoId") or ""
    dados = projeto.carregar(alvo, vid)
    return alvo, cp, vid, dados


def _projeto_ui(cfg, pasta_nome):
    alvo, cp, vid, dados = _projeto(cfg, pasta_nome)
    if not dados:
        raise RuntimeError("esta execução não tem candidatos (foi feita antes da v1.2 ou ainda está analisando)")
    ui = projeto.para_ui(dados)
    for c, bruto in zip(ui["candidatos"], dados.get("candidatos") or []):
        nome = f"previa_cand_{c['id']}.mp4"
        atual = bruto.get("_previa") == pipeline.marca_previa(c)
        c["previa"] = nome if (atual and os.path.exists(os.path.join(alvo, nome))) else None
    from studio import checagem             # nota em 4 partes + "Conferir antes de postar" + selo
    checagem.anotar(cfg, ui["candidatos"])
    ui["pasta"] = os.path.basename(alvo)
    ui["videoId"] = vid
    ui["videoTitle"] = cp.get("videoTitle")
    ui["tipo"] = cp.get("tipo")
    ui["projeto"] = cp.get("projeto") or {}
    ui["publicacao"] = cp.get("publicacao")
    ui["videoDisponivel"] = os.path.exists(os.path.join(alvo, f"video_{vid}.mp4"))
    ui["formatoCanal"] = cfg["canal"].get("formato") or "9:16"
    ui["layoutAuto"] = bool((cfg.get("selecao") or {}).get("layoutAuto", True))
    ui["layoutPadrao"] = (cfg.get("selecao") or {}).get("layoutPadrao") or "auto"
    ui["rodandoAqui"] = estado.rodando() and (estado.estado.get("pasta") or "").lower() == alvo.lower()
    return ui


def _projetos(cfg):
    """Execuções com candidatos (mais recentes primeiro) para o seletor da aba."""
    base = cfg["avancado"]["pastaBase"]
    saida = []
    try:
        for nome in sorted(os.listdir(base), reverse=True):
            caminho = os.path.join(base, nome)
            if not os.path.isdir(caminho) or nome.startswith("_"):
                continue
            cp = pipeline._ler_cp(caminho)
            if not cp or not cp.get("projeto"):
                continue
            dados = projeto.carregar(caminho, cp.get("videoId") or "")
            if not dados:
                continue
            r = projeto.resumo(dados)
            saida.append({"pasta": nome, "titulo": cp.get("videoTitle") or cp.get("videoId"),
                          "status": (cp.get("projeto") or {}).get("status"), "candidatos": r["total"],
                          "aprovados": r["aprovado"], "prontos": r["pronto"], "melhor": r["melhor"]})
    except OSError:
        pass
    return saida[:40]


def _projeto_renderizar(cfg, pasta_nome, publicacao):
    alvo, cp, vid, dados = _projeto(cfg, pasta_nome)
    if not dados:
        raise RuntimeError("sem candidatos nesta execução")
    if estado.rodando():
        raise RuntimeError("já existe uma execução rodando — espere terminar")
    n = projeto.montar_plano(cfg, cp, dados)
    if n == 0:
        raise RuntimeError("aprove pelo menos um candidato antes de renderizar")
    projeto.salvar(alvo, vid, dados)
    cp.setdefault("projeto", {})["status"] = "renderizando"
    cp["concluido"] = False
    if publicacao in config.MODOS_PUBLICACAO:
        cp["publicacao"] = publicacao
    pipeline._salvar_cp(alvo, cp)
    if not _iniciar_pipeline(retomar=os.path.basename(alvo), canal_id=cfg["_id"], entrada={"origem": "renderizar"}):
        raise RuntimeError("já existe uma execução rodando")
    return n


def _projeto_previa(cfg, pasta_nome, cid):
    alvo, cp, vid, dados = _projeto(cfg, pasta_nome)
    c = projeto._achar(dados, cid)
    if not c:
        raise RuntimeError("candidato não encontrado")
    nome = pipeline.previa_candidato(alvo, vid, c)
    projeto.salvar(alvo, vid, dados)
    return nome


def _projeto_reranquear(cfg, pasta_nome):
    alvo, cp, vid, dados = _projeto(cfg, pasta_nome)
    if not dados:
        raise RuntimeError("sem candidatos nesta execução")
    trans_path = os.path.join(alvo, f"transcricao_{vid}.json")
    with open(trans_path, encoding="utf-8") as f:
        trans = json.load(f)
    n, cache = ranking.ranquear(cfg, alvo, vid, cp.get("videoTitle") or vid, dados, projeto.frases_de(trans))
    projeto.salvar(alvo, vid, dados)
    return {"avaliados": n, "cache": cache}


def _projeto_ajustar(cfg, pasta_nome, corpo):
    alvo, cp, vid, dados = _projeto(cfg, pasta_nome)
    trans = None
    try:
        with open(os.path.join(alvo, f"transcricao_{vid}.json"), encoding="utf-8") as f:
            trans = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    sa, sv = pipeline._sinais(alvo, vid)
    start = corpo.get("start")
    end = corpo.get("end")
    c = projeto.ajustar(alvo, vid, str(corpo.get("id") or ""),
                        start=float(start) if start not in (None, "") else None,
                        end=float(end) if end not in (None, "") else None,
                        title=corpo.get("title"), hook=corpo.get("hook"), description=corpo.get("description"),
                        trans=trans, sa=sa, sv=sv, cfg=cfg,
                        layout=corpo.get("layout") if "layout" in corpo else None,
                        formato=(corpo.get("formato") or None) if "formato" in corpo else None,
                        caixa=corpo.get("caixa"), usar_caixa=("caixa" in corpo),
                        cam=corpo.get("cam"), usar_cam=("cam" in corpo),
                        texto_topo=corpo.get("textoTopo") if "textoTopo" in corpo else None)
    return {k: v for k, v in c.items() if not k.startswith("_")}


def _projeto_novo_corte(cfg, pasta_nome, corpo):
    """Corte escolhido por você: {texto: '1h35m até 1h36m'} ou {inicio, fim} (segundos ou '1:35:00')."""
    alvo, cp, vid, dados = _projeto(cfg, pasta_nome)
    if corpo.get("texto"):
        ini, fim = projeto.ler_trecho(corpo.get("texto"))
    else:
        ini, fim = projeto.ler_trecho(str(corpo.get("inicio") or ""), str(corpo.get("fim") or ""))
    trans = None
    try:
        with open(os.path.join(alvo, f"transcricao_{vid}.json"), encoding="utf-8") as f:
            trans = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    sa, sv = pipeline._sinais(alvo, vid)
    c = projeto.adicionar_manual(alvo, vid, ini, fim, trans, sa, sv, cfg)
    return {k: v for k, v in c.items() if not k.startswith("_")}


def _projeto_limpar(cfg, pasta_nome=None, concluidos=False):
    """Tira projetos da aba Candidatos: apaga candidatos/ranking/prévias/miniaturas/layouts.
    Os Shorts renderizados, o checkpoint, o histórico e a fila NÃO são tocados."""
    base = cfg["avancado"]["pastaBase"]
    if concluidos:
        alvos = [p["pasta"] for p in _projetos(cfg) if p.get("status") != "aguardando_aprovacao"]
    else:
        alvos = [os.path.basename(str(pasta_nome or ""))] if pasta_nome else []
    if not alvos:
        raise RuntimeError("nenhum projeto para limpar")
    limpos = apagados = 0
    for nome in alvos:
        caminho = os.path.join(base, nome)
        if not os.path.isdir(caminho) or nome.lower() in pipeline.WHITELIST_LIMPEZA:
            continue
        if estado.rodando() and (estado.estado.get("pasta") or "").lower() == caminho.lower():
            raise RuntimeError("esse projeto está rodando agora — cancele antes de limpar")
        for arq in os.listdir(caminho):
            if arq.startswith(("candidatos_", "ranking_", "previa_cand_", "thumb_cand_", "layout_", "movimento_cand_", "radio_")):
                try:
                    os.remove(os.path.join(caminho, arq))
                    apagados += 1
                except OSError:
                    pass
        cp = pipeline._ler_cp(caminho)
        if cp.get("projeto"):
            cp["projeto"]["status"] = "limpo"
            cp["projeto"]["candidatos"] = 0
            pipeline._salvar_cp(caminho, cp)
        limpos += 1
    return {"projetos": limpos, "arquivos": apagados}


def _projetos_pendentes(cfg):
    if not cfg.get("_id"):
        return 0
    return sum(1 for p in _projetos(cfg) if p.get("status") == "aguardando_aprovacao")


def _pasta_rodando():
    return (estado.estado.get("pasta") or "") if estado.rodando() else ""


def _liberar_espaco(cfg, pasta_nome):
    alvo = _pasta_execucao(cfg, pasta_nome)
    if estado.rodando() and (estado.estado.get("pasta") or "").lower() == alvo.lower():
        raise RuntimeError("essa execução está rodando agora")
    return pipeline._limpar_brutos(alvo, pipeline._ler_cp(alvo))


def _texto_meta(cfg, pasta_nome, corte=None):
    alvo = _pasta_execucao(cfg, pasta_nome)
    cp = pipeline._ler_cp(alvo)
    plano = cp.get("plano") or []
    if not plano:
        raise RuntimeError("esta execução ainda não tem trechos escolhidos")
    tags = ", ".join(mod_cortes.tags_de(cfg))
    blocos = []
    for c in plano:
        if corte and c["index"] != corte:
            continue
        blocos.append(f"TÍTULO:\n{c.get('title') or ''}\n\nDESCRIÇÃO:\n{(c.get('hook') or '')}{(c.get('description') or '')}\n\nTAGS:\n{tags}")
    if not blocos:
        raise RuntimeError("corte não encontrado")
    return "\n\n==========\n\n".join(blocos)


def _ia_status(cfg):
    """Retrato das duas opcoes de IA (nuvem = Claude pela assinatura, e local) para as Configuracoes."""
    modelos = ia.ollama_modelos(cfg)
    saida = {"ollama": {"url": ia.url_ollama(cfg), "vivo": bool(modelos) or ia.ollama_vivo(cfg),
                        "instalado": bool(ia._exe_ollama()), "modelos": modelos},
             "nuvem": {"claude": bool(ia.exe_claude()), "modelo": ia.modelo_claude(cfg)},
             "funcoes": {}}
    for f in ia.FUNCOES:
        ok, motivo = ia.disponivel(cfg, f)
        saida["funcoes"][f] = {"provedor": ia.provedor(cfg, f), "modelo": ia.modelo_em_uso(cfg, f),
                               "ok": ok, "motivo": motivo}
    tr = cfg.get("transcricao") or {}
    saida["funcoes"]["transcricao"] = {   # sempre local: o Claude nao transcreve audio
        "provedor": "local",
        "modelo": str(tr.get("modeloLocal") or "small"),
        "ok": bool(instalar_deps.tem_whisper_local(cfg)),
        "motivo": "" if instalar_deps.tem_whisper_local(cfg)
                  else "o faster-whisper ainda nao esta instalado (botao Instalar dependencias)",
    }
    return saida


def _testar_chaves(cfg):
    resultados = {}
    if ia.exe_claude():   # pergunta minuscula ao Claude: confere instalacao + login da assinatura
        try:
            resp, _uso = ia._claude_chat(cfg, "Responda apenas: ok", "teste", json_saida=False, timeout=90)
            resultados["claude"] = f"ok (assinatura, modelo {ia.modelo_claude(cfg)})" if resp else "erro: resposta vazia"
        except Exception as e:
            resultados["claude"] = f"erro: {str(e)[:200]}"
    else:
        resultados["claude"] = "nao instalado (so precisa se alguma funcao estiver 'no Claude')"
    py = proc.python_motor(cfg)
    if py:
        try:
            r = subprocess.run([py, "-c", "import cv2,sys; sys.exit(0 if hasattr(cv2,'FaceDetectorYN_create') else 3)"],
                               capture_output=True, timeout=60, creationflags=proc.FLAGS_SEM_JANELA)
            resultados["opencv"] = "ok (YuNet disponível)" if r.returncode == 0 else f"erro: OpenCV sem FaceDetectorYN (exit {r.returncode})"
        except Exception as e:
            resultados["opencv"] = f"erro: {str(e)[:120]}"
    return resultados


# ------------------------------------------------------------------ navegador de arquivos (Arquivo do PC)
def _atalhos_arquivos():
    home = os.path.expanduser("~")
    nomes = [("Vídeos", "Videos"), ("Downloads", "Downloads"), ("Área de Trabalho", "Desktop"),
             ("Documentos", "Documents"), ("OneDrive", "OneDrive")]
    saida = []
    for rotulo, sub in nomes:
        p = os.path.join(home, sub)
        if os.path.isdir(p):
            saida.append({"nome": rotulo, "caminho": p})
    if os.name == "nt":
        import string
        for letra in string.ascii_uppercase:
            d = f"{letra}:\\"
            if os.path.isdir(d):
                saida.append({"nome": f"Disco {letra}:", "caminho": d})
    else:
        saida.append({"nome": "/", "caminho": "/"})
    return saida


def _listar_arquivos(pasta, tipo="video"):
    exts = musica.EXT_AUDIO if tipo == "audio" else (".png",) if tipo == "imagem" else EXT_VIDEO
    pasta = str(pasta or "").strip().strip('"')
    if not pasta:
        pasta = os.path.join(os.path.expanduser("~"), {"audio": "Music", "imagem": "Pictures"}.get(tipo, "Videos"))
        if not os.path.isdir(pasta):
            pasta = os.path.expanduser("~")
    pasta = os.path.abspath(pasta)
    if not os.path.isdir(pasta):
        raise RuntimeError("pasta não encontrada: " + pasta)
    pastas, arquivos = [], []
    try:
        for nome in sorted(os.listdir(pasta), key=str.lower):
            if nome.startswith((".", "$")) or nome.lower() in ("system volume information",):
                continue
            cam = os.path.join(pasta, nome)
            try:
                if os.path.isdir(cam):
                    pastas.append({"nome": nome, "caminho": cam})
                elif nome.lower().endswith(exts):
                    arquivos.append({"nome": nome, "caminho": cam, "tamanhoMB": round(os.path.getsize(cam) / 1e6)})
            except OSError:
                continue
    except PermissionError:
        raise RuntimeError("sem permissão para abrir essa pasta")
    pai = os.path.dirname(pasta.rstrip("\\/"))
    if pai == pasta or not pai:
        pai = None
    return {"pasta": pasta, "pai": pai, "atalhos": _atalhos_arquivos(), "pastas": pastas[:400], "arquivos": arquivos[:400]}



# ─────────── Overhaul 6: sugestões do Meu canal (nicho, tom, hashtags, palavras de ouro) para um jogo ───────────
CAMPOS_SUGESTAO = {"nicho": "nichos/ângulos de canal (frases curtas)", "publico": "públicos (quem assiste)",
                   "tom": "tons de voz (1–3 palavras cada)", "linguagem": "jeitos de falar/linguagem (1–3 palavras cada)",
                   "temas": "temas recorrentes de cortes que funcionam",
                   "hashtags": "hashtags (com #, sem espaço, misture grandes e de nicho)",
                   "palavras": "palavras que valem ouro em títulos e buscas (termos que o público procura)"}


def _sugestoes_canal(corpo):
    """Pesquisa na internet (Claude + busca) o que funciona em Shorts do jogo. Só SUGERE: nada é gravado aqui.
    Guarda um cache por jogo em <pastaBase>/_sugestoes/ (buscar de novo = novo=true)."""
    cfg = config.carregar()
    jogo = str(corpo.get("jogo") or "").strip()[:80]
    if not jogo:
        raise RuntimeError("escreva o nome do jogo primeiro")
    campos = [c for c in (corpo.get("campos") or list(CAMPOS_SUGESTAO)) if c in CAMPOS_SUGESTAO]
    pasta = os.path.join(cfg["avancado"]["pastaBase"], "_sugestoes")
    arq = os.path.join(pasta, re.sub(r"[^\w-]+", "_", jogo.lower())[:60] + ".json")
    cache = {}
    try:
        with open(arq, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        pass
    if not corpo.get("novo") and all(cache.get(c) for c in campos):
        return {"ok": True, "jogo": jogo, "sugestoes": {c: cache[c] for c in campos},
                "internet": cache.get("_internet"), "cache": True}
    sistema = ("Você é um estrategista de canais de cortes de gameplay (YouTube Shorts, TikTok e Reels) no Brasil. "
               "Pesquise na internet o que está funcionando AGORA em vídeos curtos do jogo pedido (títulos, hashtags, "
               "termos buscados, estilos de canais que crescem) e devolva SUGESTÕES curtas em português do Brasil. "
               "Cada item é curto e NÃO tem vírgula nem ponto e vírgula dentro (eles separam os itens). "
               "Responda só com JSON.")
    pedidos = "\n".join(f'- "{c}": lista de 6 a 10 {CAMPOS_SUGESTAO[c]}' for c in campos)
    usuario = (f"Jogo: {jogo}\nIdioma do canal: {cfg['canal'].get('idioma') or 'pt'}\n\n"
               f"Devolva um objeto JSON com:\n{pedidos}")
    resp, info = ia.pesquisar(cfg, sistema, usuario)
    sug = {}
    for c in campos:
        v = (resp or {}).get(c) or []
        if isinstance(v, str):
            v = re.split(r"[,\n]+", v)
        lista = []
        for x in v:
            x = str(x).strip().strip("-•").strip()
            if c == "hashtags" and x and not x.startswith("#"):
                x = "#" + x.replace(" ", "")
            if x and x not in lista:
                lista.append(x[:80])
        sug[c] = lista[:12]
    cache.update(sug)
    cache["_internet"] = bool(info.get("internet"))
    try:
        os.makedirs(pasta, exist_ok=True)
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return {"ok": True, "jogo": jogo, "sugestoes": sug, "internet": bool(info.get("internet")), "cache": False}

def _ideias_edicao(corpo):
    """Poucas ideias curtas de COMO editar Shorts do jogo (e no estilo das inspirações medidas). Só sugere."""
    cfg = config.carregar()
    jogo = str(corpo.get("jogo") or "").strip()[:80] or "gameplay"
    estilos = [str(x)[:200] for x in (corpo.get("inspiracoes") or [])][:5]
    sistema = ("Você é editor de Shorts/TikTok/Reels de gameplay no Brasil. Pesquise como os cortes mais vistos do jogo "
               "são editados e devolva SÓ JSON em português do Brasil.")
    usuario = (f"Jogo: {jogo}\n" + (f"Vídeos de inspiração do criador (medidos): {' · '.join(estilos)}\n" if estilos else "")
               + 'Devolva {"ideias": [6 instruções curtas de edição, até 8 palavras cada, sem vírgula, '
                 'ex.: "começar no grito do susto"]}')
    resp, info = ia.pesquisar(cfg, sistema, usuario, timeout=240)
    ideias = []
    for x in (resp or {}).get("ideias") or []:
        x = re.sub(r"[,;]+", " ", str(x)).strip().strip(".")
        if x and x not in ideias:
            ideias.append(x[:80])
    return {"ok": True, "ideias": ideias[:8], "internet": bool(info.get("internet"))}


class Servidor(ThreadingHTTPServer):
    # No Windows, SO_REUSEADDR permite DUAS instâncias na MESMA porta (tráfego
    # caindo ora numa ora noutra). Desligado: porta ocupada = erro.
    allow_reuse_address = False
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    server_version = SERVER_ID + "/" + VERSAO

    def log_message(self, formato, *args):
        try:
            linha = str(args[0]) if args else ""
            if linha.startswith("POST"):
                print(f"[{time.strftime('%H:%M:%S')}] {linha}")
        except Exception:
            pass

    # ------------------------------------------------------------ helpers
    def _json(self, obj, status=200):
        corpo = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _ler_corpo(self):
        tamanho = int(self.headers.get("Content-Length") or 0)
        if tamanho <= 0 or tamanho > 2_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(tamanho).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _arquivo_estatico(self, rel):
        caminho = os.path.normpath(os.path.join(PASTA_WEB, rel.lstrip("/")))
        if not caminho.startswith(PASTA_WEB) or not os.path.isfile(caminho):
            self.send_error(404)
            return
        tipo = mimetypes.guess_type(caminho)[0] or "application/octet-stream"
        with open(caminho, "rb") as f:
            dados = f.read()
        self.send_response(200)
        self.send_header("Content-Type", tipo + ("; charset=utf-8" if tipo.startswith("text/") or tipo.endswith("javascript") else ""))
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(dados)

    # ------------------------------------------------------------ GET
    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        rota = url.path
        try:
            if rota == "/":
                return self._arquivo_estatico("index.html")
            if rota.startswith("/static/"):
                return self._arquivo_estatico(rota[len("/static/"):])
            if rota == "/favicon.ico":
                icone.caminho_ico()
                return self._arquivo_estatico("icones/clutch.ico")
            if rota == "/manifest.webmanifest":
                return self._arquivo_estatico("manifest.webmanifest")

            if rota == "/api/baixar/estado":
                st = baixar.estado((urllib.parse.parse_qs(url.query).get("id") or [""])[0])
                return self._json(st or {"erro": "download não encontrado"}, 200 if st else 404)
            if rota == "/api/estado":
                cfg = config.carregar()
                retomavel = None
                if cfg.get("_id") and not estado.rodando():
                    retomavel = pipeline.execucao_retomavel(cfg["avancado"]["pastaBase"])
                deps = proc.dependencias(cfg)
                deps["whisperLocal"] = instalar_deps.tem_whisper_local(cfg)
                deps["whisperGpu"] = instalar_deps.tem_whisper_gpu(cfg)
                deps["ollama"] = ia.ollama_vivo(cfg)
                progs = _programados_ui()
                return self._json({
                    "nome": NOME,
                    "versao": VERSAO,
                    "agora": time.time(),
                    "config": config.para_ui(cfg),
                    "execucao": estado.estado,
                    "deps": deps,
                    "retomavel": retomavel,
                    "canais": config.listar(),
                    "canalAtivo": config.canal_ativo(),
                    "filaAgendada": list(fila_agendada),
                    "instalacaoDeps": dict(instalar_deps.estado_deps),
                    "programado": progs.get(cfg.get("_id") or ""),
                    "programados": progs,
                    "pendentes": len(fila.pendentes(cfg["avancado"]["pastaBase"])) if cfg.get("_id") else 0,
                    "usadosHoje": fila.usados_hoje(cfg["avancado"]["pastaBase"]) if cfg.get("_id") else 0,
                    "projetosPendentes": _projetos_pendentes(cfg),
                    "atualizacoes": atualizacoes.resumo(),
                })
            if rota == "/api/projetos":
                return self._json({"itens": _projetos(config.carregar())})
            if rota == "/api/projeto":
                q = urllib.parse.parse_qs(url.query)
                return self._json(_projeto_ui(config.carregar(), (q.get("pasta") or [""])[0]))
            if rota == "/api/eventos":
                return self._sse()
            if rota == "/api/historico":
                return self._json({"itens": _historico(config.carregar())})
            if rota == "/api/lixeira":
                from studio import lixeira
                base = config.carregar()["avancado"]["pastaBase"]
                lixeira.limpar_antigos(base)
                return self._json({"itens": lixeira.listar(base), "dias": lixeira.DIAS})
            if rota == "/api/fila":
                cfg = config.carregar()
                base = cfg["avancado"]["pastaBase"]
                previsao = fila.previsao_dias(cfg, base)
                posts = []
                for p in fila.posts(base):
                    q = dict(p)
                    q["agendadoDia"] = previsao.get(p.get("id"))
                    posts.append(q)
                return self._json({
                    "videos": fila.videos(base),
                    "posts": posts,
                    "cota": {"porDia": int(cfg["publicacao"].get("porDia") or 5),
                             "usadosHoje": fila.usados_hoje(base),
                             "modo": cfg["publicacao"].get("modo") or "nenhuma",
                             "conectado": youtube.conectado(cfg)},
                    "rotina": {"ativa": bool(cfg["rotina"].get("ativa")), "hora": cfg["rotina"].get("hora") or "19:00",
                               "channelId": bool(str(cfg["canal"].get("channelId") or "").strip())},
                    "programado": _programados_ui().get(cfg.get("_id") or ""),
                    "agora": time.time(),
                })
            if rota == "/api/arquivos":
                q = urllib.parse.parse_qs(url.query)
                return self._json(_listar_arquivos((q.get("pasta") or [""])[0], (q.get("tipo") or ["video"])[0]))
            if rota == "/api/execucao/meta":
                q = urllib.parse.parse_qs(url.query)
                pasta_nome = (q.get("pasta") or [""])[0]
                corte = int((q.get("corte") or ["0"])[0] or 0)
                return self._json({"texto": _texto_meta(config.carregar(), pasta_nome, corte or None)})
            if rota == "/api/atualizacoes":
                q = urllib.parse.parse_qs(url.query)
                forcar = (q.get("forcar") or ["0"])[0] in ("1", "true", "sim")
                return self._json(atualizacoes.verificar(config.carregar(), forcar=forcar))
            if rota == "/api/ia/status":
                return self._json(_ia_status(config.carregar()))
            if rota == "/api/instalacao/estado":          # instalação guiada (tela inicial)
                return self._json(instalacao.estado(config.carregar()))
            if rota == "/api/sistema/checar":            # Overhaul 8: checagem do sistema
                return self._json(sistema.checar(config.carregar()))
            if rota == "/api/armazenamento":              # Overhaul 8
                q = urllib.parse.parse_qs(url.query)
                return self._json(sistema.armazenamento(config.carregar(), _pasta_rodando(),
                                                        forcar=(q.get("forcar") or [""])[0] == "1"))
            if rota == "/api/render/status":
                return self._json(encoder.estado_ui(config.carregar()))
            if rota == "/api/aprendizado/resumo":        # Overhaul 6: "Aprendido com você" ampliado
                cfg = config.carregar()
                return self._json(aprendizado.resumo(cfg, cfg["avancado"]["pastaBase"]))
            if rota == "/api/aprendizado/sugestao":      # Clutch Studio Etapa 10 (só sugere; quem salva é você)
                cfg = config.carregar()
                return self._json(aprendizado.sugerir(cfg, cfg["avancado"]["pastaBase"]))
            if rota == "/api/editor/estado":             # Etapa 9: editor manual
                q = urllib.parse.parse_qs(url.query)
                return self._json(editor.estado(config.carregar(), (q.get("eid") or [""])[0]))
            if rota == "/api/editor/proxy":
                q = urllib.parse.parse_qs(url.query)
                return self._enviar_arquivo(editor.caminho_proxy(config.carregar(), (q.get("eid") or [""])[0]))
            if rota == "/api/editor/previa-transicao":     # vídeo curto feito pelo POST de mesmo nome
                q = urllib.parse.parse_qs(url.query)
                eid = re.sub(r"[^\w-]", "", (q.get("eid") or [""])[0])
                k = int(re.sub(r"\D", "", (q.get("k") or ["0"])[0]) or 0)
                return self._enviar_arquivo(os.path.join(editor._pasta(config.carregar(), eid), f"previa_trans_{k}.mp4"))
            if rota == "/api/inspiracao/estado":         # Etapa G
                from studio import inspiracao
                q = urllib.parse.parse_qs(url.query)
                try:
                    return self._json(inspiracao.estado_assistir(config.carregar(), (q.get("url") or [""])[0]))
                except RuntimeError as e:
                    return self._json({"erro": str(e)}, 400)
            if rota == "/api/inspiracao/cenas":          # Etapa G: grade com as cenas do vídeo de inspiração
                from studio import inspiracao
                q = urllib.parse.parse_qs(url.query)
                try:
                    return self._enviar_arquivo(inspiracao.caminho_grade(config.carregar(), (q.get("nome") or [""])[0]))
                except RuntimeError as e:
                    return self._json({"erro": str(e)}, 400)
            if rota == "/api/editor/demo-transicao":
                q = urllib.parse.parse_qs(url.query)
                try:
                    return self._enviar_arquivo(editor.demo_transicao(config.carregar(), (q.get("tipo") or [""])[0]))
                except RuntimeError as e:
                    return self._json({"erro": str(e)}, 400)
            if rota == "/api/legenda/quadro":            # Etapa 7: foto do vídeo do usuário para a prévia
                q = urllib.parse.parse_qs(url.query)
                cfg = config.carregar()
                if not cfg.get("_id"):
                    return self.send_error(404)
                foto = previa.quadro(cfg, (q.get("arquivo") or [""])[0], (q.get("pos") or ["0.35"])[0])
                return self._enviar_arquivo(foto) if foto else self.send_error(404)
            if rota == "/api/legenda/presets":          # Clutch Studio Etapa 7
                lg = config.carregar().get("legenda") or {}
                return self._json({"fontes": list(legenda.FONTES), "presets": legenda.PRESETS,
                                   "meus": lg.get("meusPresets") or {}, "campos": list(legenda.CAMPOS_ESTILO)})
            # Clutch Studio (Etapa 2): perfis de jogo
            if rota == "/api/perfis":
                return self._json(perfis.para_ui())
            if rota == "/api/perfil":
                q = urllib.parse.parse_qs(url.query)
                return self._json(perfis.carregar((q.get("id") or [""])[0]))
            if rota == "/api/arquivo":
                return self._servir_arquivo(url)
            # Clutch Studio (Música, parte 1)
            if rota == "/api/musicas":
                return self._json(musica.listar(config.carregar()))
            if rota == "/api/compilado/momentos":
                cfg = config.carregar()
                return self._json({"itens": compilado.listar(cfg), "temas": compilado.TEMAS,
                                   "maxShort": int(compilado.TOTAL_MAX // compilado.PECA_MIN),
                                   "maxLongo": compilado.LONGO_MAX_ITENS,
                                   "musicaAtiva": bool((cfg.get("musica") or {}).get("ativa")),
                                   "musicas": [m["nome"] for m in musica.listar(cfg)["musicas"]]})
            if rota == "/api/musica/ouvir":
                q = urllib.parse.parse_qs(url.query)
                try:
                    caminho = musica.caminho_seguro(config.carregar(), (q.get("nome") or [""])[0])
                except RuntimeError:
                    return self.send_error(404)
                return self._enviar_arquivo(caminho)
            if rota == "/oauth2/callback":
                return self._oauth_callback(url)
            self.send_error(404)
        except (ConnectionAbortedError, BrokenPipeError):
            pass
        except RuntimeError as e:
            try:
                self._json({"erro": str(e)}, 400)
            except (ConnectionAbortedError, BrokenPipeError):
                pass
        except Exception as e:
            try:
                self._json({"erro": erros.frase(e), "erroTecnico": str(e)[:400]}, 500)
            except (ConnectionAbortedError, BrokenPipeError):
                pass

    def _sse(self):
        fila_sse = estado.assinar()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while True:
                try:
                    snap = fila_sse.get(timeout=15)
                    dados = json.dumps(snap, ensure_ascii=False)
                    self.wfile.write(f"data: {dados}\n\n".encode("utf-8"))
                except Exception as e:
                    if isinstance(e, (ConnectionAbortedError, BrokenPipeError, OSError)):
                        raise
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except (ConnectionAbortedError, BrokenPipeError, OSError):
            pass
        finally:
            estado.desassinar(fila_sse)

    def _servir_arquivo(self, url):
        q = urllib.parse.parse_qs(url.query)
        pasta_nome = os.path.basename((q.get("exec") or [""])[0])
        nome = (q.get("nome") or [""])[0]
        if not RE_ARQUIVO_PERMITIDO.match(nome):
            return self.send_error(403)
        base = config.carregar()["avancado"]["pastaBase"]
        caminho = os.path.join(base, pasta_nome, nome)
        return self._enviar_arquivo(caminho)

    def _enviar_arquivo(self, caminho):
        if not os.path.isfile(caminho):
            return self.send_error(404)
        tipo = mimetypes.guess_type(caminho)[0] or "application/octet-stream"
        tamanho = os.path.getsize(caminho)
        # Range (206): o <video> da prévia/editor precisa buscar (seek) dentro do arquivo
        inicio, fim = 0, tamanho - 1
        faixa = self.headers.get("Range") or ""
        m = re.match(r"bytes=(\d*)-(\d*)$", faixa.strip())
        parcial = False
        if m and tamanho > 0:
            a, b = m.group(1), m.group(2)
            if a:
                inicio = min(int(a), tamanho - 1)
                fim = min(int(b), tamanho - 1) if b else tamanho - 1
            elif b:
                inicio = max(0, tamanho - int(b))
            parcial = True
        self.send_response(206 if parcial else 200)
        self.send_header("Content-Type", tipo)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(fim - inicio + 1))
        if parcial:
            self.send_header("Content-Range", f"bytes {inicio}-{fim}/{tamanho}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(caminho, "rb") as f:
            f.seek(inicio)
            restante = fim - inicio + 1
            while restante > 0:
                bloco = f.read(min(256 * 1024, restante))
                if not bloco:
                    break
                self.wfile.write(bloco)
                restante -= len(bloco)

    def _oauth_callback(self, url):
        q = urllib.parse.parse_qs(url.query)
        code = (q.get("code") or [None])[0]
        state = (q.get("state") or [None])[0]
        erro = (q.get("error") or [None])[0]
        if erro or not code:
            corpo = f"<h2>Conexão cancelada ({erro or 'sem code'})</h2><p>Volte ao {NOME}.</p>"
        else:
            try:
                cfg_alvo = config.carregar(_canal_oauth[0])
                youtube.trocar_code(cfg_alvo, code, state, porta_ativa[0])
                corpo = (f"<h2>✅ YouTube conectado ao canal "
                         f"\"{cfg_alvo['canal'].get('nome')}\"!</h2>"
                         f"<p>Pode fechar esta aba e voltar ao {NOME}.</p>")
            except Exception as e:
                corpo = f"<h2>Falhou: {e}</h2>"
        dados = ("<html><body style='font-family:sans-serif;background:#0B0E14;color:#F8FAFC;"
                 "display:grid;place-items:center;height:100vh'><div>" + corpo
                 + "</div></body></html>").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    # ------------------------------------------------------------ POST
    def do_POST(self):
        rota = urllib.parse.urlparse(self.path).path
        try:
            if rota == "/api/config":
                novo = config.atualizar(self._ler_corpo())
                return self._json({"ok": True, "config": config.para_ui(novo)})
            if rota == "/api/rodar":
                return self._rodar(self._ler_corpo())
            # Clutch Studio: compilado engraçado
            if rota == "/api/compilado/montar":
                corpo = self._ler_corpo()
                cfg = config.carregar()
                if estado.rodando():
                    return self._json({"erro": "o app já está trabalhando em outro corte — espere terminar"})
                itens = [{"pasta": str(x.get("pasta") or ""), "id": str(x.get("id") or "")}
                         for x in (corpo.get("itens") or []) if isinstance(x, dict)]
                longo = corpo.get("formato") == "longo"
                maximo = compilado.LONGO_MAX_ITENS if longo else int(compilado.TOTAL_MAX // compilado.PECA_MIN)
                if not 2 <= len(itens) <= maximo:
                    return self._json({"erro": f"marque de 2 a {maximo} momentos"})
                compilado.pecas_de(cfg, itens)          # valida já (vídeo limpo, momento sumiu…)
                threading.Thread(target=compilado.montar, args=(cfg, itens),
                                 kwargs={"ordem": corpo.get("ordem") if corpo.get("ordem") in compilado.ORDENS else "crescente",
                                         "musica_nome": str(corpo.get("musica") or "canal"),
                                         "titulo": str(corpo.get("titulo") or "")[:100],
                                         "tema": corpo.get("tema") if corpo.get("tema") in compilado.TEMAS else "livre",
                                         "formato_saida": "longo" if longo else "short",
                                         "transicao": corpo.get("transicao") if corpo.get("transicao") in compilado.TRANSICOES
                                         else "corte"}, daemon=True).start()
                return self._json({"ok": True})
            # Clutch Studio (Etapa 2): perfis de jogo
            if rota == "/api/perfil/salvar":
                corpo = self._ler_corpo()
                return self._json({"ok": True, "perfil": perfis.salvar(str(corpo.get("id") or ""), corpo.get("perfil") or {})})
            if rota == "/api/perfil/restaurar":
                return self._json({"ok": True, "perfil": perfis.restaurar(str(self._ler_corpo().get("id") or ""))})
            if rota == "/api/perfil/criar":
                corpo = self._ler_corpo()
                return self._json({"ok": True, "perfil": perfis.criar(corpo.get("nome"), corpo.get("base"),
                                                                     corpo.get("dados"))})
            if rota == "/api/perfil/buscar":            # Etapa 3: acha o jogo na internet e devolve um rascunho
                corpo = self._ler_corpo()
                return self._json({"ok": True, **perfis.buscar_jogo(config.carregar(), corpo.get("nome"))})
            if rota == "/api/perfil/excluir":
                perfis.excluir(str(self._ler_corpo().get("id") or ""))
                return self._json({"ok": True})
            if rota == "/api/projeto/decidir":
                corpo = self._ler_corpo()
                cfg = config.carregar()
                alvo, cp, vid, dados = _projeto(cfg, str(corpo.get("pasta") or ""))
                n = projeto.decidir(alvo, vid, [str(i) for i in (corpo.get("ids") or [])], str(corpo.get("status") or ""))
                return self._json({"ok": True, "alterados": n})
            if rota == "/api/projeto/aprovar-top":
                corpo = self._ler_corpo()
                alvo, cp, vid, dados = _projeto(config.carregar(), str(corpo.get("pasta") or ""))
                return self._json({"ok": True, "alterados": projeto.aprovar_top(alvo, vid, int(corpo.get("n") or 5))})
            if rota == "/api/projeto/rejeitar-abaixo":
                corpo = self._ler_corpo()
                alvo, cp, vid, dados = _projeto(config.carregar(), str(corpo.get("pasta") or ""))
                return self._json({"ok": True, "alterados": projeto.rejeitar_abaixo(alvo, vid, int(corpo.get("minimo") or 50))})
            if rota == "/api/projeto/ajustar":
                corpo = self._ler_corpo()
                return self._json({"ok": True, "candidato": _projeto_ajustar(config.carregar(), str(corpo.get("pasta") or ""), corpo)})
            if rota == "/api/projeto/renderizar":
                corpo = self._ler_corpo()
                n = _projeto_renderizar(config.carregar(), str(corpo.get("pasta") or ""), str(corpo.get("publicacao") or ""))
                return self._json({"ok": True, "cortes": n})
            if rota == "/api/projeto/previa":
                corpo = self._ler_corpo()
                nome = _projeto_previa(config.carregar(), str(corpo.get("pasta") or ""), str(corpo.get("id") or ""))
                return self._json({"ok": True, "nome": nome})
            if rota == "/api/projeto/movimento":
                corpo = self._ler_corpo()
                alvo, cp, vid, dados = _projeto(config.carregar(), str(corpo.get("pasta") or ""))
                c = projeto._achar(dados, str(corpo.get("id") or ""))
                if not c:
                    raise RuntimeError("candidato não encontrado")
                d = pipeline.movimento_previa(config.carregar(), alvo, vid, c)
                return self._json({"ok": True, "hop": d.get("hop"), "cx": d.get("cx"), "cy": d.get("cy")})
            if rota == "/api/projeto/novo-corte":       # corte por tempo digitado ou arrastado na linha do tempo
                corpo = self._ler_corpo()
                return self._json({"ok": True, "candidato": _projeto_novo_corte(config.carregar(),
                                                                                str(corpo.get("pasta") or ""), corpo)})
            if rota == "/api/projeto/layout-todos":
                corpo = self._ler_corpo()
                alvo, cp, vid, dados = _projeto(config.carregar(), str(corpo.get("pasta") or ""))
                n = projeto.definir_layout_todos(alvo, vid, layout=corpo.get("layout"),
                                                 formato=(corpo.get("formato") or None),
                                                 caixa=corpo.get("caixa"), usar_caixa=("caixa" in corpo),
                                                 cam=corpo.get("cam"), usar_cam=("cam" in corpo))
                return self._json({"ok": True, "alterados": n})
            if rota == "/api/projeto/limpar":
                corpo = self._ler_corpo()
                return self._json({"ok": True, **_projeto_limpar(config.carregar(), corpo.get("pasta"),
                                                                 bool(corpo.get("concluidos")))})
            if rota == "/api/projeto/reranquear":
                corpo = self._ler_corpo()
                return self._json({"ok": True, **_projeto_reranquear(config.carregar(), str(corpo.get("pasta") or ""))})
            if rota == "/api/atualizacoes/aplicar":
                corpo = self._ler_corpo()
                atualizacoes.aplicar(config.carregar(), str(corpo.get("pacote") or ""))
                return self._json({"ok": True})
            if rota == "/api/atualizacoes/reverter":
                corpo = self._ler_corpo()
                v = atualizacoes.reverter(config.carregar(), str(corpo.get("pacote") or ""))
                return self._json({"ok": True, "versao": v})
            if rota == "/api/ia/ollama":
                cfg = config.carregar()
                vivo = ia.ollama_iniciar(cfg)
                return self._json({"ok": vivo, **_ia_status(cfg)})
            if rota == "/api/programado/cancelar":
                cid = config.canal_ativo()
                return self._json({"ok": True, "cancelado": _cancelar_programado(cid) if cid else False})
            if rota == "/api/cancelar":
                _lote.pop(config.canal_ativo() or "", None)   # cancelar para o lote inteiro (não pula para o próximo)
                _cancelar_pipeline()
                return self._json({"ok": True})
            if rota == "/api/fila/adicionar":
                corpo = self._ler_corpo()
                cfg = config.carregar()
                if not cfg.get("_id"):
                    return self._json({"erro": "crie um canal primeiro"}, 400)
                base = cfg["avancado"]["pastaBase"]
                item, pos = fila.adicionar_video(base, url=corpo.get("url"), arquivo=corpo.get("arquivo"))
                if item.get("tipo") == "youtube":
                    _resolver_titulo_fila(base, item)
                return self._json({"ok": True, "posicao": pos, "item": item})
            if rota == "/api/fila/remover":
                cfg = config.carregar()
                fila.remover_video(cfg["avancado"]["pastaBase"], str(self._ler_corpo().get("id") or ""))
                return self._json({"ok": True})
            if rota == "/api/fila/posts/remover":
                cfg = config.carregar()
                fila.remover_post(cfg["avancado"]["pastaBase"], str(self._ler_corpo().get("id") or ""))
                return self._json({"ok": True})
            if rota == "/api/fila/publicar":
                cfg = config.carregar()
                if not cfg.get("_id"):
                    return self._json({"erro": "crie um canal primeiro"}, 400)
                if not fila.pendentes(cfg["avancado"]["pastaBase"]):
                    return self._json({"erro": "não há Shorts aguardando publicação"}, 400)
                if not youtube.conectado(cfg):
                    return self._json({"erro": "conecte o YouTube em Configurações → Publicação antes de publicar"}, 400)
                if not _iniciar_pipeline(canal_id=cfg["_id"], entrada={"origem": "publicar"}):
                    return self._json({"erro": "já existe uma execução rodando"}, 409)
                return self._json({"ok": True})
            if rota == "/api/testar-chaves":
                return self._json({"resultados": _testar_chaves(config.carregar())})
            if rota == "/api/instalacao/instalar":
                try:
                    instalacao.instalar(config.carregar(), self._ler_corpo().get("id"))
                except RuntimeError as e:
                    return self._json({"erro": str(e)})
                return self._json({"ok": True})
            if rota == "/api/deps/instalar":
                corpo = self._ler_corpo()
                if not instalar_deps.iniciar(com_whisper=bool(corpo.get("whisper")),
                                             com_gpu=bool(corpo.get("gpu"))):
                    return self._json({"erro": "a instalação já está em andamento"})
                return self._json({"ok": True})
            if rota == "/api/canal/criar":
                corpo = self._ler_corpo()
                cid = config.criar(str(corpo.get("nome") or "").strip() or "Novo canal")
                return self._json({"ok": True, "id": cid})
            if rota == "/api/canal/selecionar":
                config.selecionar(str(self._ler_corpo().get("id") or ""))
                return self._json({"ok": True})
            if rota == "/api/canal/excluir":
                cid = str(self._ler_corpo().get("id") or "")
                config.excluir(cid)
                _cancelar_programado(cid)
                return self._json({"ok": True})
            if rota in ("/api/lixeira/restaurar", "/api/lixeira/apagar"):
                from studio import lixeira
                base = config.carregar()["avancado"]["pastaBase"]
                item = str(self._ler_corpo().get("id") or "")
                if rota.endswith("restaurar"):
                    info = lixeira.restaurar(base, item, pipeline._ler_cp, pipeline._salvar_cp)
                else:
                    info = lixeira.apagar(base, item)
                return self._json({"ok": True, "titulo": info.get("titulo")})
            if rota == "/api/execucao/excluir":
                _excluir_execucao(config.carregar(), str(self._ler_corpo().get("pasta") or ""))
                return self._json({"ok": True})
            if rota == "/api/execucao/excluir-corte":
                corpo = self._ler_corpo()
                _excluir_corte(config.carregar(), str(corpo.get("pasta") or ""), int(corpo.get("index") or 0))
                return self._json({"ok": True})
            if rota == "/api/execucao/publicar-corte":
                corpo = self._ler_corpo()
                modo = "agora" if str(corpo.get("modo") or "") == "agora" else "fila"
                return self._json(_publicar_corte(config.carregar(), str(corpo.get("pasta") or ""),
                                                  int(corpo.get("index") or 0), modo))
            if rota == "/api/armazenamento/limpar":       # Overhaul 8: só temporários de execuções concluídas
                return self._json({"ok": True, **sistema.limpar_temporarios(config.carregar(), _pasta_rodando(),
                                                                            pasta=self._ler_corpo().get("pasta") or None)})
            if rota == "/api/execucao/liberar":
                n = _liberar_espaco(config.carregar(), str(self._ler_corpo().get("pasta") or ""))
                return self._json({"ok": True, "apagados": n})
            if rota == "/api/youtube/conectar":
                cfg = config.carregar()
                url_auth = youtube.url_autorizacao(cfg, porta_ativa[0])
                _canal_oauth[0] = cfg["_id"]
                webbrowser.open(url_auth)
                return self._json({"ok": True, "url": url_auth})
            if rota == "/api/youtube/desconectar":
                cfg = config.carregar()
                cfg["youtube"]["tokens"] = None
                config.salvar(cfg)
                return self._json({"ok": True})
            if rota == "/api/musica/baixar":
                cfg = config.carregar()
                item = musica.baixar_link(cfg, self._ler_corpo().get("link"))
                return self._json({"ok": True, "musica": item, "lista": musica.listar(cfg)})
            if rota == "/api/musica/importar":           # Overhaul 6: uma música do PC
                cfg = config.carregar()
                nome = musica.importar_arquivo(cfg, self._ler_corpo().get("caminho"))
                return self._json({"ok": True, "nome": nome, "lista": musica.listar(cfg)})
            if rota == "/api/aprendizado/esquecer":      # Overhaul 6
                cfg = config.carregar()
                aprendizado.esquecer(cfg["avancado"]["pastaBase"])
                return self._json({"ok": True})
            if rota == "/api/inspiracao/analisar":       # Etapa 5: baixa o vídeo de inspiração e MEDE (ffmpeg)
                from studio import inspiracao
                corpo = self._ler_corpo()
                return self._json({"ok": True, **inspiracao.analisar(config.carregar(), corpo.get("url"), bool(corpo.get("novo")))})
            if rota == "/api/inspiracao/assistir":       # Etapa G: "assiste" sozinho em segundo plano (cache por link)
                from studio import inspiracao
                corpo = self._ler_corpo()
                return self._json({"ok": True, **inspiracao.assistir(config.carregar(), corpo.get("url"), bool(corpo.get("novo")))})
            if rota == "/api/edicao/ideias":             # Etapa 5: ideias da internet para "como eu quero a edição"
                return self._json(_ideias_edicao(self._ler_corpo()))
            if rota == "/api/canal/sugestoes":           # Overhaul 6: sugestões da internet para o jogo
                return self._json(_sugestoes_canal(self._ler_corpo()))
            if rota == "/api/musica/abrir-pasta":
                _abrir_no_sistema(musica.pasta_da_fonte(config.carregar()))
                return self._json({"ok": True})
            if rota == "/api/baixar/iniciar":
                corpo = self._ler_corpo()
                cfg = config.carregar()
                if not cfg.get("_id"):
                    return self._json({"erro": "crie um canal primeiro"}, 400)
                try:
                    jid = baixar.iniciar(cfg, corpo.get("url"), corpo.get("inicio"), corpo.get("fim"))
                except (ValueError, RuntimeError) as e:
                    return self._json({"erro": str(e)}, 400)
                return self._json({"ok": True, "id": jid})
            if rota == "/api/baixar/cancelar":
                return self._json({"ok": baixar.cancelar(self._ler_corpo().get("id"))})
            if rota == "/api/editor/abrir":
                corpo = self._ler_corpo()
                cfg = config.carregar()
                if not cfg.get("_id"):
                    return self._json({"erro": "crie um canal primeiro"}, 400)
                eid = editor.abrir(cfg, str(corpo.get("exec") or ""), str(corpo.get("id") or ""),
                                   str(corpo.get("arquivo") or "").strip().strip('"'))
                return self._json({"ok": True, "eid": eid})
            if rota == "/api/editor/transcrever":
                editor.transcrever(config.carregar(), str(self._ler_corpo().get("eid") or ""))
                return self._json({"ok": True})
            if rota == "/api/editor/silencios":
                corpo = self._ler_corpo()
                try:
                    return self._json({"ok": True, "silencios": editor.silencios(
                        config.carregar(), str(corpo.get("eid") or ""), float(corpo.get("minimo") or 0.6),
                        float(corpo.get("limiar") or -35))})
                except (RuntimeError, ValueError) as e:
                    return self._json({"erro": str(e)}, 400)
            if rota == "/api/editor/previa-transicao":
                corpo = self._ler_corpo()
                try:
                    editor.previa_transicao(config.carregar(), str(corpo.get("eid") or ""), corpo.get("edl") or {}, corpo.get("k") or 0)
                except (RuntimeError, ValueError) as e:
                    return self._json({"erro": str(e)}, 400)
                return self._json({"ok": True})
            if rota == "/api/editor/salvar":
                corpo = self._ler_corpo()
                editor.salvar(config.carregar(), str(corpo.get("eid") or ""), corpo.get("edl") or {})
                return self._json({"ok": True})
            if rota == "/api/editor/exportar":
                corpo = self._ler_corpo()
                editor.exportar(config.carregar(), str(corpo.get("eid") or ""), corpo.get("edl") or {})
                return self._json({"ok": True})
            if rota == "/api/abrir-pasta":
                corpo = self._ler_corpo()
                base = config.carregar()["avancado"]["pastaBase"]
                alvo = os.path.join(base, os.path.basename(str(corpo.get("pasta") or "")))
                alvo = alvo if os.path.isdir(alvo) else base
                os.makedirs(alvo, exist_ok=True)
                _abrir_no_sistema(alvo)
                return self._json({"ok": True})
            if rota == "/api/abrir-publicar":            # Clutch Studio Etapa 9: a pasta organizada do Short
                corpo = self._ler_corpo()
                base = config.carregar()["avancado"]["pastaBase"]
                pasta_p = os.path.join(base, os.path.basename(str(corpo.get("pasta") or "")))
                st = ((pipeline._ler_cp(pasta_p) or {}).get("cortes") or {}).get(str(corpo.get("index"))) or {}
                alvo = str(st.get("publicar") or "")
                dentro = os.path.abspath(alvo).lower().startswith(os.path.abspath(base).lower() + os.sep)
                if not alvo or not dentro or not os.path.isdir(alvo):
                    return self._json({"erro": "este Short ainda não tem a pasta organizada"})
                _abrir_no_sistema(alvo)
                return self._json({"ok": True})
            if rota == "/api/diagnostico":              # Relatar problema: .txt sem segredos, nada é enviado
                from studio import diagnostico
                caminho = diagnostico.gerar(config.carregar())
                _abrir_no_sistema(caminho)
                return self._json({"ok": True, "caminho": caminho})
            if rota == "/api/extras":                   # Prontos: .srt, GIF de reação, pacote Premiere/DaVinci
                corpo = self._ler_corpo()
                cfg = config.carregar()
                alvo = _pasta_execucao(cfg, str(corpo.get("pasta") or ""))
                cp = pipeline._ler_cp(alvo)
                idx = int(corpo.get("index") or 0)
                tipo = str(corpo.get("tipo") or "")
                from studio import extras
                if tipo == "srt":
                    nome = extras.srt(cfg, alvo, cp, idx)
                elif tipo == "gif":
                    nome = extras.gif(cfg, alvo, cp, idx)
                elif tipo == "edicao":
                    r = extras.pacote_edicao(cfg, alvo, cp, idx)
                    _abrir_no_sistema(r["pasta"])
                    return self._json({"ok": True, **r})
                else:
                    raise RuntimeError("extra desconhecido")
                _abrir_no_sistema(os.path.join(alvo, nome))
                return self._json({"ok": True, "nome": nome})
            if rota == "/api/abrir-arquivo":
                corpo = self._ler_corpo()
                nome = str(corpo.get("nome") or "")
                if not RE_ARQUIVO_PERMITIDO.match(nome):
                    return self._json({"erro": "arquivo não permitido"}, 403)
                base = config.carregar()["avancado"]["pastaBase"]
                alvo = os.path.join(base, os.path.basename(str(corpo.get("pasta") or "")), nome)
                if not os.path.isfile(alvo):
                    return self._json({"erro": "arquivo não encontrado"}, 404)
                _abrir_no_sistema(alvo)
                return self._json({"ok": True})
            if rota == "/api/atalho":
                try:
                    return self._json({"ok": True, "atalhos": icone.criar_atalhos()})
                except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                    return self._json({"erro": f"não consegui criar o atalho: {e}"}, 500)
            if rota == "/api/sair":
                self._json({"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
                return
            self.send_error(404)
        except (ConnectionAbortedError, BrokenPipeError):
            pass
        except RuntimeError as e:      # erro de validação/regra: 400 (sem "500" no console do front)
            try:
                self._json({"erro": str(e)}, 400)
            except (ConnectionAbortedError, BrokenPipeError):
                pass
        except Exception as e:
            try:
                self._json({"erro": erros.frase(e), "erroTecnico": str(e)[:400]}, 500)
            except (ConnectionAbortedError, BrokenPipeError):
                pass

    def _rodar(self, corpo):
        """Cortar agora / programado / rotina manual / retomada / do zero."""
        cid = config.canal_ativo()
        if not cid:
            return self._json({"erro": "crie um canal primeiro"}, 400)
        cfg = config.carregar()
        retomar = os.path.basename(str(corpo.get("retomar") or "")) or None
        if corpo.get("zero"):
            r = pipeline.execucao_retomavel(cfg["avancado"]["pastaBase"])
            if r:   # "do zero" descarta a inacabada: marca como concluída sem apagar os Shorts prontos
                alvo = os.path.join(cfg["avancado"]["pastaBase"], r["pasta"])
                cp = pipeline._ler_cp(alvo)
                cp["concluido"] = True
                cp["abandonada"] = True
                pipeline._salvar_cp(alvo, cp)
            return self._json({"ok": True, "descartada": bool(r)})
        entrada = {"origem": str(corpo.get("origem") or "manual"),
                   "url": str(corpo.get("url") or "").strip(),
                   "arquivo": str(corpo.get("arquivo") or "").strip().strip('"'),
                   "filaId": str(corpo.get("filaId") or "").strip(),
                   "forcarCorte": bool(corpo.get("forcarCorte"))}
        qtd = str(corpo.get("qtd") or "").strip()
        if qtd == "aprovar":                      # "escolher eu mesmo": para na aba Candidatos
            entrada["selecao"] = "aprovar"
        elif qtd and qtd != "padrao":
            entrada["qtd"] = "auto" if qtd == "auto" else max(1, min(40, int(qtd)))
            entrada["selecao"] = "automatico"
        pub = str(corpo.get("publicacao") or "").strip()
        if pub in config.MODOS_PUBLICACAO:
            entrada["publicacao"] = pub
        if entrada["url"]:
            fila.extrair_id(entrada["url"])   # valida ANTES de iniciar (erro claro na hora)
        if entrada["arquivo"] and not os.path.isfile(entrada["arquivo"]):
            return self._json({"erro": "arquivo não encontrado: " + entrada["arquivo"]}, 400)
        if entrada["arquivo"] and not entrada["arquivo"].lower().endswith(EXT_VIDEO):
            return self._json({"erro": "escolha um arquivo de vídeo (mp4, mkv, mov, webm…)"}, 400)
        if corpo.get("lote"):                     # Etapa 5: vários vídeos — vão para a fila e são cortados em sequência
            ids = [str(i) for i in (corpo.get("lote") or []) if str(i).strip()][:50]
            opcoes = {k: v for k, v in entrada.items() if k in ("qtd", "selecao", "publicacao")}
            _lote[cid] = {"ids": ids, "opcoes": opcoes}
            _tique_lote()
            return self._json({"ok": True, "lote": len(ids)})
        quando = None if retomar else _quando_de(corpo)
        if quando:
            rotulo = (entrada["url"] or os.path.basename(entrada["arquivo"]) or
                      ("próximo da fila" if not entrada["filaId"] else "vídeo da fila"))
            prog = _programar(cid, quando, entrada, rotulo)
            return self._json({"ok": True, "programado": prog})
        if not _iniciar_pipeline(retomar=retomar, canal_id=cid, entrada=entrada):
            return self._json({"erro": "já existe uma execução rodando"}, 409)
        return self._json({"ok": True})


def _abrir_no_sistema(alvo):
    if os.name == "nt":
        os.startfile(alvo)  # noqa: S606 — abre pasta no Explorer ou o .mp4 no player padrão
    elif sys.platform == "darwin":
        subprocess.Popen(["open", alvo])
    else:
        subprocess.Popen(["xdg-open", alvo])


def _abrir_janela(porta):
    url = f"http://127.0.0.1:{porta}"
    if os.name == "nt":
        # Procura o .exe de verdade (o "start msedge" do cmd não falha no Python: o Windows
        # é que mostra "cannot find 'msedge'" e o plano B nunca rodava).
        import shutil
        bases = [os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        relativos = [r"Microsoft\Edge\Application\msedge.exe",
                     r"Google\Chrome\Application\chrome.exe",
                     r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        caminhos = [os.path.join(b, r) for r in relativos for b in bases if b]
        caminhos += [shutil.which(n) for n in ("msedge", "chrome", "brave")]
        for caminho in caminhos:
            if caminho and os.path.exists(caminho):
                try:
                    subprocess.Popen([caminho, f"--app={url}"], creationflags=proc.FLAGS_SEM_JANELA)
                    return
                except OSError:
                    continue
    else:
        import shutil
        nomes = ["google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"]
        caminhos = [shutil.which(n) for n in nomes]
        if sys.platform == "darwin":    # no Mac os navegadores ficam dentro do .app, fora do PATH
            caminhos = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"] + caminhos
        for caminho in caminhos:
            if caminho and os.path.exists(caminho):
                try:
                    subprocess.Popen([caminho, f"--app={url}"])
                    return
                except OSError:
                    continue
    webbrowser.open(url)


def _instancia_existente(porta):
    """Se já houver um Clutch Studio nesta porta, retorna o /api/estado dele.
    Outro app da família (Server header diferente) NÃO é tocado."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/api/estado", timeout=2) as r:
            if not (r.headers.get("Server") or "").startswith(tuple(i + "/" for i in SERVER_IDS_ASSUMIVEIS)):
                return None
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def _assumir_porta(porta):
    """Instância antiga parada = código possivelmente desatualizado em memória:
    pede para ela sair e assume a porta. Se ela estiver cortando, não mata."""
    info = _instancia_existente(porta)
    if not info:
        return True
    if (info.get("execucao") or {}).get("status") == "rodando":
        print("já existe uma execução EM ANDAMENTO nessa porta — abrindo a janela dela")
        _abrir_janela(porta)
        return False
    try:
        urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{porta}/api/sair", data=b"{}", method="POST"), timeout=3)
    except OSError:
        pass
    for _ in range(20):
        time.sleep(0.4)
        if _instancia_existente(porta) is None:
            print("instância anterior encerrada (o app abre sempre com o código atual)")
            return True
    print("aviso: a instância anterior não saiu — vou usar a próxima porta livre")
    return True


def main():
    porta = PORTA_PADRAO
    if "--porta" in sys.argv:
        porta = int(sys.argv[sys.argv.index("--porta") + 1])
    if not _assumir_porta(porta):
        return
    if "--no-browser" not in sys.argv:   # só o app de verdade (o de teste nunca mexe na pasta do usuário)
        msg = config.migrar_pasta_antiga()   # pasta antiga -> ClutchStudio (uma vez só)
        if msg:
            print(msg)
            from studio import perfis as _perfis
            _perfis.PASTA = os.path.join(config.TRABALHO_PADRAO, "perfis")
    servidor = None
    for tentativa in range(10):
        try:
            servidor = Servidor(("127.0.0.1", porta + tentativa), Handler)
            porta = porta + tentativa
            break
        except OSError:
            continue
    if servidor is None:
        sys.exit(f"nenhuma porta livre entre {PORTA_PADRAO}-{PORTA_PADRAO + 9}")
    porta_ativa[0] = porta
    proc.garantir_path()
    if "--no-browser" not in sys.argv:   # app de teste (--no-browser) não mexe nos atalhos do usuário
        threading.Thread(target=icone.atualizar_atalhos_uma_vez, daemon=True).start()
    _carregar_programados()
    try:
        _cfg0 = config.carregar()
        if _cfg0.get("_id") and _cfg0["avancado"].get("verificarAtualizacoes", True):
            atualizacoes.verificar_em_segundo_plano(_cfg0)
    except Exception as e:      # abrir o app nunca pode depender disso
        print(f"aviso: verificacao de atualizacoes nao iniciou ({e})")
    threading.Thread(target=_rotina, daemon=True).start()
    print(f"{NOME} v{VERSAO} — http://127.0.0.1:{porta}")
    if "--no-browser" not in sys.argv:
        threading.Thread(target=lambda: (time.sleep(0.6), _abrir_janela(porta)), daemon=True).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
