# -*- coding: utf-8 -*-
"""Ranking dos candidatos pela IA (Ollama ou Claude) (a metade "IA" do score híbrido).

Uma chamada por projeto: recebe os critérios editoriais do produto (o mesmo PROMPT
do nó monta-prompt), um contexto curto do vídeo e a lista compacta de candidatos
com os sinais locais em 1 linha; devolve scoreIa 0–100, o "por que", título, hook e
descrição por candidato. Resposta é cacheada em ranking_<id>.json (re-ranquear o
mesmo lote é grátis)."""
import datetime as dt
import hashlib
import json
import os

from . import cortes as mod_cortes
from . import ia
from .apis import ErroApi

INSTRUCOES = (
    "\n\nAGORA A TAREFA É DIFERENTE: em vez de escolher trechos na transcrição inteira, você recebe uma lista de "
    "CANDIDATOS de gameplay já cortados, cada um com sinais medidos automaticamente (grito, risada, explosão/impacto "
    "no som do jogo, tela em ação, clarão, palavras-gatilho do jogo, gancho) e, quando houver, o que a IA de VISÃO viu "
    "na tela (tipo do momento + descrição). A fala é só a reação do jogador: um trecho com pouca fala mas muita ação "
    "na tela PODE pontuar alto. Avalie cada candidato pelos critérios acima, pela tela e pela fala, "
    "e devolva para TODOS eles: scoreIa (0–100, potencial de viralizar como Short), motivo (1 frase curta em "
    "português dizendo por que funciona ou não), title (máx. 60 chars, no estilo do canal, sem clickbait vazio), "
    "hook (frase de abertura que prende), topo (texto CURTÍSSIMO que aparece no topo da tela nos 2 primeiros "
    "segundos: 2 a 5 palavras em MAIÚSCULAS + 1 emoji no fim, ex.: \"ELE NÃO ESPERAVA ISSO 😂\") "
    "e description (máx. 200 chars, com CTA e as hashtags). Use os sinais como "
    "apoio, não como regra: menu, mapa, loading ou conversa sem nada acontecendo deve pontuar baixo.\n\n"
    "Responda APENAS com JSON válido: {\"ranking\": [{\"id\": \"c01\", \"scoreIa\": 0, \"motivo\": \"\", "
    "\"title\": \"\", \"hook\": \"\", \"topo\": \"\", \"description\": \"\"}]}"
)


def _mmss(t):
    t = int(round(float(t)))
    return f"{t // 60:02d}:{t % 60:02d}"


def _linha_sinais(c):
    s = c.get("sinais") or {}
    partes = []
    if s.get("energia", 0) >= 0.7:
        partes.append("energia alta")
    if s.get("risadas", 0) >= 0.7:
        partes.append("risadas")
    if s.get("rostos", 0) >= 0.7:
        partes.append("rosto em close")
    if s.get("expressao", 0) >= 0.7:
        partes.append("sorriso")
    if s.get("fala", 0) >= 0.7:
        partes.append("conversa animada")
    if s.get("cenas", 0) >= 0.7:
        partes.append("cortes de câmera")
    if s.get("gancho", 0) >= 0.6:
        partes.append("gancho forte")
    # Clutch Studio (3a–3c): sinais de gameplay
    for nome, rot in (("gritos", "grito/reação forte"), ("impactos", "explosão/impacto no som do jogo"),
                      ("agito", "tela em ação"), ("claroes", "clarão na tela"), ("gatilhos", "palavra-gatilho")):
        if s.get(nome, 0) >= 0.7:
            partes.append(rot)
    if s.get("semParada", 1) <= 0.4:
        partes.append("tela parada (menu/mapa)")
    linha = " · ".join(partes) or "sem destaque"
    if c.get("tipo"):   # 3d: o que a IA de visão viu
        linha += f"\n   na tela ({c.get('tipoRotulo') or c['tipo']}, nota {c.get('notaVisao')}/10): {c.get('motivoVisao') or ''}"
    return linha


def combinar(cfg, c):
    """Score final = pesoIa × (média das IAs: texto e visão) + (1 − pesoIa) × score local."""
    peso_ia = max(0.0, min(1.0, float((cfg.get("selecao") or {}).get("pesoIa", 0.5))))
    partes = [int(v) for v in (c.get("scoreIa"), c.get("scoreVisao")) if v is not None]
    local = int(c.get("scoreLocal") or 0)
    c["score"] = int(round(peso_ia * (sum(partes) / len(partes)) + (1 - peso_ia) * local)) if partes else local
    return c["score"]


def _hash_lote(cands, modelo):
    base = modelo + "|" + "|".join(f"{c['id']}:{c['start']}-{c['end']}:{c.get('tipo') or ''}" for c in cands)
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]


def contexto_de(frases, dur_total):
    """1ª frase de cada bloco de 10 min (≤ 120 chars cada)."""
    linhas = []
    vistos = set()
    for f in frases:
        b = int(f["start"] // 600)
        if b in vistos:
            continue
        vistos.add(b)
        linhas.append(f"[{_mmss(f['start'])}] {f['texto'][:120]}")
    return "\n".join(linhas[:60])


def ranquear(cfg, pasta, vid, video_title, dados, frases):
    """Chama o modelo de texto (nuvem ou local, conforme as Configurações) e aplica
    scoreIa/motivo/título/hook/descrição nos candidatos.
    Devolve (n_avaliados, cache_usado). Lança RuntimeError quando não há IA nenhuma."""
    ok, motivo = ia.disponivel(cfg, "texto")
    if not ia.permitida(cfg) or (not ok and not ia.exe_claude()):
        raise RuntimeError(f"IA indisponível ({motivo}) — ranking ficou só com o score local")
    # o modelo entra no hash do cache: trocar nuvem<->local re-ranqueia de verdade
    modelo = ia.modelo_em_uso(cfg, "texto")
    cands = [c for c in dados.get("candidatos") or [] if c.get("status") in ("sugerido", "aprovado")]
    if not cands:
        return 0, False
    h = _hash_lote(cands, modelo)
    cache_path = os.path.join(pasta, f"ranking_{vid}.json")
    resp = None
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
        if cache.get("hash") == h:
            resp = cache.get("resposta")
    except (OSError, json.JSONDecodeError):
        pass
    usou_cache = resp is not None
    if resp is None:
        linhas = []
        for c in cands:
            texto = " ".join(str(c.get("texto") or "").split()[:160])
            linhas.append(f"## {c['id']} · {_mmss(c['start'])}–{_mmss(c['end'])} · {int(c['end'] - c['start'])} s · "
                          f"sinais: {_linha_sinais(c)}\n{texto}")
        user = (f"Título do vídeo: {video_title}\n\nContexto (1ª frase de cada bloco de 10 min):\n"
                f"{contexto_de(frases, dados.get('duracao'))}\n\nCANDIDATOS ({len(cands)}):\n\n" + "\n\n".join(linhas))
        try:
            conteudo, info = ia.texto(cfg, mod_cortes.montar_prompt(cfg, len(cands)) + INSTRUCOES,
                                      user, json_saida=True, timeout=900, temperatura=0.4)
        except ErroApi as e:
            raise RuntimeError(str(e))
        resp = ia.extrair_json(conteudo)
        try:
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump({"hash": h, "modelo": info.get("modelo") or modelo,
                           "provedor": info.get("provedor"),
                           "quando": dt.datetime.now().isoformat(timespec="seconds"),
                           "uso": info.get("uso"), "resposta": resp}, f, ensure_ascii=False)
        except OSError:
            pass
    return aplicar(cfg, dados, resp), usou_cache


def quem_ranqueou(pasta, vid):
    """Quem REALMENTE ranqueou (o plano B pode ter trocado o Ollama pelo Claude): 'claude-sonnet (Claude)'."""
    try:
        with open(os.path.join(pasta, f"ranking_{vid}.json"), encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return ""
    prov = {"nuvem": "Claude", "local": "no PC"}.get(c.get("provedor"), "")
    return f"{c.get('modelo') or '?'}" + (f" ({prov})" if prov else "")


def aplicar(cfg, dados, resp):
    """Mistura scoreIa com scoreLocal (pesoIa) e copia os textos. Devolve nº avaliados."""
    itens = (resp or {}).get("ranking") if isinstance(resp, dict) else None
    if not isinstance(itens, list):
        raise RuntimeError("resposta do ranking sem 'ranking'")
    peso_ia = float((cfg.get("selecao") or {}).get("pesoIa", 0.5))
    peso_ia = max(0.0, min(1.0, peso_ia))
    por_id = {str(it.get("id")): it for it in itens if isinstance(it, dict)}
    n = 0
    for c in dados.get("candidatos") or []:
        it = por_id.get(c["id"])
        if not it:
            continue
        try:
            s_ia = int(max(0, min(100, float(it.get("scoreIa")))))
        except (TypeError, ValueError):
            continue
        c["scoreIa"] = s_ia
        c["motivoIa"] = str(it.get("motivo") or "").strip()[:200]
        for campo, lim in (("title", 100), ("hook", 200), ("description", 500)):
            v = str(it.get(campo) or "").strip()
            if v:
                c[campo] = v[:lim]
        topo = str(it.get("topo") or "").strip()
        if topo and not c.get("topoManual"):          # Etapa 7: nunca passa por cima do texto escrito à mão
            c["textoTopo"] = topo[:60]
        combinar(cfg, c)
        n += 1
    dados["candidatos"] = sorted(dados.get("candidatos") or [], key=lambda c: (-int(c.get("score") or 0), c["start"]))
    dados["ranqueado"] = n > 0
    dados["promptVersao"] = "rank-gameplay-v1"
    return n
