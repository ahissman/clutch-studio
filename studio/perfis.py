# -*- coding: utf-8 -*-
"""Perfis de JOGO do Clutch Studio (Etapa 2).

Cada jogo é um arquivo `<pasta de trabalho>/perfis/<id>.json` (FORA da pasta do app: uma
atualização do app nunca apaga nem sobrescreve os seus perfis). Na primeira vez, os perfis
que estavam na pasta antiga `perfis/` do app são copiados para lá. O canal guarda só o id
do jogo em `canal.jogo`; o perfil traz:

  gatilhos  — palavras ditas na gameplay que valem ponto ("polícia", "wasted"…)
  tipos     — os tipos de momento DESTE jogo [{id, rotulo, emoji, desc, nivel}],
              nivel 0 = não quero · 1 = quero · 2 = quero muito (⭐)
  pesos     — calculado dos tipos (nivel → peso), usado pelo score
  duracao   — duração padrão dos cortes {min, max} em segundos
  conteudo  — melhores | engracado | fails | clutch | compilado

Os 5 presets abaixo são criados na primeira vez (nunca sobrescrevem um arquivo
que já existe) e podem ser restaurados pelo botão "Restaurar padrão".
Quem USA os perfis: o score (Etapa 3) e a escolha da duração (Etapa 4).
Só stdlib."""
import json
import os
import re
import threading
import unicodedata

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_ANTIGA = os.path.join(RAIZ, "perfis")      # onde os perfis ficavam (dentro do app) — só lida na migração
if os.name == "nt":
    PASTA = "C:\\Users\\Public\\GameClipStudio\\perfis"
else:
    PASTA = os.path.join(os.path.expanduser("~"), "GameClipStudio", "perfis")
PADRAO_ID = "generico"
_lock = threading.RLock()

TIPOS = ("perseguicao", "explosao", "bug", "engracado", "fail", "clutch", "outro")
ROTULOS_TIPO = {"perseguicao": "perseguição", "explosao": "explosão", "bug": "bug", "engracado": "engraçado",
                "fail": "fail", "clutch": "clutch", "outro": "outro"}
NIVEL_PESO = {0: 0.1, 1: 1.0, 2: 1.6}      # ✗ não quero · ✓ quero · ⭐ quero muito
PESO_OUTRO = 0.6
MAX_TIPOS = 8


def _t(tid, rotulo, emoji, desc, nivel=1):
    return {"id": tid, "rotulo": rotulo, "emoji": emoji, "desc": desc, "nivel": nivel}


TIPOS_PRESET = {
    "gta6": [_t("perseguicao", "perseguição", "🚓", "fuga da polícia, corrida, alguém sendo caçado", 2),
             _t("explosao", "explosão", "💥", "explosão, tiroteio pesado, batida forte, destruição", 2),
             _t("bug", "bug", "🐛", "glitch, física maluca, personagem voando"),
             _t("engracado", "engraçado", "😂", "situação cômica, reação engraçada, absurdo"),
             _t("fail", "fail", "💀", "o jogador se dá mal: morre, bate, cai, erra feio"),
             _t("clutch", "clutch", "🏆", "jogada decisiva, escapou por pouco")],
    "dead-by-daylight": [_t("perseguicao", "perseguição", "🏃", "o killer atrás de você: loop em pallet e janela", 2),
                         _t("clutch", "clutch / escapada", "🏆", "escapou por pouco, abriu o portão, pegou o alçapão", 2),
                         _t("resgate", "resgate do gancho", "🪝", "salvou alguém do gancho na cara do killer"),
                         _t("susto", "susto / jumpscare", "😱", "o killer aparece do nada, grito de susto"),
                         _t("fail", "fail", "💀", "foi pego, errou o pallet, caiu no gancho"),
                         _t("engracado", "engraçado", "😂", "situação cômica, emote, killer bugado, reação engraçada")],
    "texas-chainsaw": [_t("perseguicao", "perseguição", "🏃", "a família atrás de você, fuga pelos corredores", 2),
                       _t("clutch", "clutch / fuga", "🏆", "escapou por pouco pela saída", 2),
                       _t("susto", "susto", "😱", "a motosserra aparece do nada, grito"),
                       _t("fail", "fail", "💀", "foi pego, morreu de um jeito bobo"),
                       _t("engracado", "engraçado", "😂", "situação cômica, reação engraçada")],
    "fall-guys": [_t("fail", "fail", "💀", "caiu, foi eliminado, errou o pulo", 2),
                  _t("engracado", "engraçado", "😂", "empurrão, confusão, situação absurda", 2),
                  _t("clutch", "clutch", "🏆", "classificou no último segundo, pegou a coroa"),
                  _t("bug", "bug", "🐛", "física maluca, voou longe")],
    "generico": [_t("engracado", "engraçado", "😂", "situação cômica, reação engraçada, absurdo"),
                 _t("fail", "fail", "💀", "o jogador se dá mal: morre, cai, erra feio"),
                 _t("clutch", "clutch", "🏆", "jogada decisiva, escapou por pouco, venceu no final"),
                 _t("acao", "ação", "💥", "luta, tiroteio, explosão, batida, perseguição"),
                 _t("bug", "bug", "🐛", "glitch, física maluca, coisa impossível")],
}

CONTEUDOS = ("melhores", "engracado", "fails", "clutch", "compilado")
ROTULOS_CONTEUDO = {"melhores": "melhores momentos", "engracado": "momentos engraçados", "fails": "fails",
                    "clutch": "clutch / jogadas decisivas", "compilado": "compilado"}
DURACAO_MIN, DURACAO_MAX = 5, 180

# Atalhos de duração (botões no editor do perfil). Clicar preenche mín/máx; o id fica em
# duracao.preset só para a tela acender o botão — quem manda são sempre os números min/max.
DURACAO_PRESETS = [
    {"id": "shorts", "grupo": "plataforma", "rotulo": "YouTube Shorts", "min": 20, "max": 45,
     "dica": "o Shorts aguenta um pouco mais (aceita até 3 min); histórias até 60 s ainda funcionam"},
    {"id": "tiktok", "grupo": "plataforma", "rotulo": "TikTok", "min": 20, "max": 35,
     "dica": "o feed do TikTok pula rápido: entregue o momento e acabe antes da pessoa pensar em passar"},
    {"id": "reels", "grupo": "plataforma", "rotulo": "Reels", "min": 15, "max": 30,
     "dica": "Reels curtos repetem sozinhos (loop) e são mais recomendados"},
    {"id": "todas", "grupo": "plataforma", "rotulo": "As 3", "min": 20, "max": 30,
     "dica": "meio-termo seguro para postar o mesmo corte no Shorts, TikTok e Reels"},
]
_IDS_PRESET = {p["id"] for p in DURACAO_PRESETS}


def _p(nome, gatilhos, pesos, dmin, dmax, conteudo):
    # `pesos` antigo fica só como referência; quem manda agora são os `tipos` do jogo
    return {"nome": nome, "gatilhos": gatilhos, "pesos": pesos,
            "duracao": {"min": dmin, "max": dmax}, "conteudo": conteudo}


PRESETS = {
    "gta6": _p("GTA 6",
               ["polícia", "viatura", "perseguição", "fuga", "foge", "explodiu", "explosão", "bomba", "wasted",
                "busted", "procurado", "estrelas", "tiro", "atirou", "bateu", "batida", "capotou", "helicóptero",
                "avião", "caiu", "morri", "morreu", "corre", "socorro", "meu deus", "nossa", "caramba", "kkkk",
                "bug", "voando", "não acredito"],
               {"perseguicao": 1.5, "explosao": 1.4, "bug": 1.2, "engracado": 1.2, "fail": 1.1, "clutch": 1.0,
                "outro": 0.6},
               20, 45, "melhores"),
    "dead-by-daylight": _p("Dead by Daylight",
                           ["killer", "assassino", "gancho", "hook", "gerador", "gen", "escapei", "escapou", "portão",
                            "saída", "chase", "perseguição", "pallet", "lanterna", "salvei", "salvou", "unhook",
                            "me pegou", "morri", "sacrifício", "entidade", "campando", "tunelando", "hatch",
                            "alçapão", "corre", "socorro", "kkkk", "não acredito"],
                           {"perseguicao": 1.4, "explosao": 0.3, "bug": 0.9, "engracado": 1.1, "fail": 1.1,
                            "clutch": 1.5, "outro": 0.6},
                           20, 50, "clutch"),
    "texas-chainsaw": _p("Texas Chainsaw",
                         ["motosserra", "serra", "leatherface", "família", "vovô", "avô", "grandpa", "porão",
                          "fuga", "escapei", "escapou", "portão", "válvula", "gerador", "sangue", "me pegou",
                          "morri", "escondido", "corre", "socorro", "kkkk", "não acredito"],
                         {"perseguicao": 1.4, "explosao": 0.3, "bug": 0.9, "engracado": 1.1, "fail": 1.1,
                          "clutch": 1.4, "outro": 0.6},
                         20, 45, "melhores"),
    "fall-guys": _p("Fall Guys",
                    ["caí", "cai", "eliminado", "eliminada", "classificado", "classifiquei", "coroa", "crown",
                     "ganhei", "venci", "final", "gosma", "slime", "empurrou", "agarrou", "pulo", "quase",
                     "por pouco", "bug", "kkkk", "não acredito", "rodada"],
                    {"perseguicao": 0.3, "explosao": 0.3, "bug": 1.0, "engracado": 1.5, "fail": 1.5,
                     "clutch": 1.3, "outro": 0.6},
                    15, 35, "engracado"),
    "generico": _p("Genérico (qualquer jogo)",
                   ["morri", "morreu", "ganhei", "venci", "perdi", "bug", "kkkk", "caramba", "meu deus", "nossa",
                    "socorro", "corre", "explodiu", "quase", "por pouco", "impossível", "não acredito", "clutch"],
                   {"perseguicao": 1.0, "explosao": 1.0, "bug": 1.0, "engracado": 1.0, "fail": 1.0, "clutch": 1.0,
                    "outro": 0.6},
                   15, 45, "melhores"),
}


for _pid, _tipos in TIPOS_PRESET.items():
    PRESETS[_pid]["tipos"] = _tipos


# ------------------------------------------------------------------ utilidades
def slug(nome):
    t = unicodedata.normalize("NFD", str(nome or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:30]
    return t or "jogo"


def _id_valido(pid):
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,29}", str(pid or "")))


def _arquivo(pid):
    if not _id_valido(pid):
        raise RuntimeError("id de jogo inválido: " + str(pid))
    return os.path.join(PASTA, pid + ".json")


def _escrever(pid, dados):
    os.makedirs(PASTA, exist_ok=True)
    caminho = _arquivo(pid)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.replace(tmp, caminho)


def _float(v, padrao, minimo, maximo):
    try:
        return round(max(minimo, min(maximo, float(v))), 2)
    except (TypeError, ValueError):
        return padrao


def validar(dados, base=None):
    """Perfil limpo e completo. Campo ruim/ausente volta ao valor de `base` (ou do genérico)."""
    base = base or PRESETS[PADRAO_ID]
    d = dados if isinstance(dados, dict) else {}
    nome = str(d.get("nome") or base["nome"]).strip()[:40] or base["nome"]

    brutos = d.get("gatilhos", base["gatilhos"])
    if isinstance(brutos, str):
        brutos = brutos.replace("\n", ",").split(",")
    gatilhos, vistos = [], set()
    for g in brutos or []:
        g = " ".join(str(g).split())[:40]
        if g and g.lower() not in vistos:
            vistos.add(g.lower())
            gatilhos.append(g)
    gatilhos = gatilhos[:200]

    tipos = _validar_tipos(d, base, nome)
    pesos = {t["id"]: NIVEL_PESO[t["nivel"]] for t in tipos}
    pesos["outro"] = PESO_OUTRO

    dur = d.get("duracao") if isinstance(d.get("duracao"), dict) else {}
    dmin = int(_float(dur.get("min", base["duracao"]["min"]), base["duracao"]["min"], DURACAO_MIN, DURACAO_MAX - 5))
    dmax = int(_float(dur.get("max", base["duracao"]["max"]), base["duracao"]["max"], DURACAO_MIN + 5, DURACAO_MAX))
    if dmax < dmin + 5:
        dmax = min(DURACAO_MAX, dmin + 5)

    preset = dur.get("preset") if dur.get("preset") in _IDS_PRESET else ""
    if preset:   # números editados à mão depois do clique = personalizado
        p = next(x for x in DURACAO_PRESETS if x["id"] == preset)
        if (p["min"], p["max"]) != (dmin, dmax):
            preset = ""

    conteudo = d.get("conteudo") if d.get("conteudo") in CONTEUDOS else base["conteudo"]
    duracao = {"min": dmin, "max": dmax}
    if preset:
        duracao["preset"] = preset
    saida = {"nome": nome, "gatilhos": gatilhos, "tipos": tipos, "pesos": pesos, "duracao": duracao, "conteudo": conteudo}
    info = d.get("info") if isinstance(d.get("info"), dict) else (base.get("info") or {})
    if info:
        saida["info"] = {k: str(info.get(k) or "")[:300] for k in ("ano", "genero", "resumo") if info.get(k)}
    return saida


def _nivel_do_peso(peso):
    """Perfil antigo (barras de 0 a 3) → nível novo."""
    try:
        peso = float(peso)
    except (TypeError, ValueError):
        return 1
    return 0 if peso < 0.5 else 2 if peso >= 1.3 else 1


def _validar_tipos(d, base, nome):
    """Tipos de momento do jogo. Perfil antigo (só `pesos`) é convertido sozinho: usa os tipos do preset
    do mesmo jogo (pelo nome) e o nível vem da barra antiga."""
    brutos = d.get("tipos")
    if not isinstance(brutos, list) or not brutos:
        modelo = TIPOS_PRESET.get(slug(nome)) or base.get("tipos") or TIPOS_PRESET[PADRAO_ID]
        pesos_antigos = d.get("pesos") if isinstance(d.get("pesos"), dict) else {}
        brutos = [dict(t, nivel=_nivel_do_peso(pesos_antigos[t["id"]]) if t["id"] in pesos_antigos else t["nivel"])
                  for t in modelo]
    tipos, vistos = [], set()
    for t in brutos:
        if not isinstance(t, dict):
            continue
        rotulo = " ".join(str(t.get("rotulo") or "").split())[:30]
        tid = slug(t.get("id") or rotulo).replace("-", "")[:20]
        if not rotulo or not tid or tid in vistos or tid == "outro":
            continue
        vistos.add(tid)
        try:
            nivel = max(0, min(2, int(t.get("nivel", 1))))
        except (TypeError, ValueError):
            nivel = 1
        tipos.append({"id": tid, "rotulo": rotulo, "emoji": str(t.get("emoji") or "🎮")[:4],
                      "desc": " ".join(str(t.get("desc") or "").split())[:160], "nivel": nivel})
        if len(tipos) >= MAX_TIPOS:
            break
    return tipos or [dict(t) for t in TIPOS_PRESET[PADRAO_ID]]


# ------------------------------------------------------------------ API do módulo
def garantir():
    """Cria os arquivos dos presets que ainda não existem (nunca sobrescreve)."""
    with _lock:
        if not os.path.isdir(PASTA):
            _migrar_pasta_antiga()
        os.makedirs(PASTA, exist_ok=True)
        for pid, dados in PRESETS.items():
            if not os.path.exists(_arquivo(pid)):
                _escrever(pid, dados)


def _migrar_pasta_antiga():
    """Primeira vez com a pasta nova: copia os perfis que estavam dentro do app (com as suas edições)."""
    import shutil
    os.makedirs(PASTA, exist_ok=True)
    try:
        nomes = [n for n in os.listdir(PASTA_ANTIGA) if n.endswith(".json") and _id_valido(n[:-5])]
    except OSError:
        return
    for n in nomes:
        try:
            shutil.copyfile(os.path.join(PASTA_ANTIGA, n), os.path.join(PASTA, n))
        except OSError:
            pass


def _ids():
    try:
        return sorted(n[:-5] for n in os.listdir(PASTA) if n.endswith(".json") and _id_valido(n[:-5]))
    except OSError:
        return []


def existe(pid):
    return _id_valido(pid) and os.path.exists(_arquivo(pid))


def carregar(pid=None):
    """Perfil do jogo (validado). Id inexistente ou arquivo quebrado = genérico."""
    with _lock:
        garantir()
        pid = pid if existe(pid) else PADRAO_ID
        try:
            with open(_arquivo(pid), encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, json.JSONDecodeError):
            dados = {}
        perfil = validar(dados, PRESETS.get(pid))
        perfil["id"] = pid
        perfil["preset"] = pid in PRESETS
        return perfil


def listar():
    with _lock:
        garantir()
        ids = _ids()
        # GTA 6 primeiro (foco atual), genérico por último, o resto em ordem alfabética
        ordem = sorted(ids, key=lambda i: (i != "gta6", i == PADRAO_ID, carregar(i)["nome"].lower()))
        return [{"id": i, "nome": carregar(i)["nome"], "preset": i in PRESETS} for i in ordem]


def salvar(pid, dados):
    with _lock:
        if not existe(pid):
            raise RuntimeError("esse perfil não existe — crie com '＋ Novo perfil'")
        perfil = validar(dados, carregar(pid))
        _escrever(pid, perfil)
        return carregar(pid)


def restaurar(pid):
    with _lock:
        if pid not in PRESETS:
            raise RuntimeError("só os jogos que vêm com o app têm 'padrão' para restaurar")
        _escrever(pid, PRESETS[pid])
        return carregar(pid)


def criar(nome, base=None, dados_prontos=None):
    """Perfil novo. Com `dados_prontos` (busca na internet) usa eles; senão copia outro perfil (padrão: genérico)."""
    with _lock:
        nome = " ".join(str(nome or "").split())[:40]
        if not nome:
            raise RuntimeError("dê um nome para o jogo")
        pid = slug(nome)
        n = 2
        while existe(pid):
            pid = f"{slug(nome)[:26]}-{n}"
            n += 1
        if isinstance(dados_prontos, dict) and dados_prontos:
            dados = dict(dados_prontos)              # veio da busca na internet (o usuário confirmou)
        else:
            modelo = carregar(base if existe(base) else PADRAO_ID)
            dados = {k: modelo[k] for k in ("gatilhos", "tipos", "duracao", "conteudo")}
        dados["nome"] = nome
        _escrever(pid, validar(dados))
        return carregar(pid)


def excluir(pid):
    with _lock:
        if pid in PRESETS:
            raise RuntimeError("os perfis que vêm com o app não podem ser excluídos (use 'Restaurar padrão')")
        if not existe(pid):
            raise RuntimeError("esse perfil não existe")
        os.replace(_arquivo(pid), _arquivo(pid) + ".excluido.bak")   # guarda uma cópia (dá para recuperar)


def tipos_do_canal(cfg):
    """Lista de tipos do perfil do jogo do canal (para a IA de visão classificar)."""
    return carregar(((cfg or {}).get("canal") or {}).get("jogo"))["tipos"]


def rotulo_tipo(cfg, tid):
    for t in tipos_do_canal(cfg):
        if t["id"] == tid:
            return t["rotulo"]
    return ROTULOS_TIPO.get(tid, tid)


def buscar_jogo(cfg, nome):
    """Pesquisa o jogo na internet (Claude + busca; sem ele, a IA local pelo que já sabe) e devolve um
    RASCUNHO de perfil para o usuário confirmar. Não grava nada."""
    from . import ia
    nome = " ".join(str(nome or "").split())[:60]
    if not nome:
        raise RuntimeError("escreva o nome do jogo")
    sistema = ("Você ajuda um criador de cortes de gameplay (Shorts/TikTok/Reels) no Brasil a configurar o app para um "
               "jogo. Pesquise o jogo na internet e responda SÓ com JSON, em português do Brasil.")
    usuario = (f'Jogo digitado pelo usuário: "{nome}"\n\nDevolva:\n'
               '{"encontrado": true/false, "nome": "nome oficial do jogo", "ano": "ano de lançamento", '
               '"genero": "gênero em poucas palavras", "resumo": "1 frase do que é o jogo", '
               '"gatilhos": [20 a 30 palavras/expressões curtas que o JOGADOR FALA ou grita jogando isso, em pt-BR, '
               'incluindo termos do jogo], '
               '"tipos": [5 ou 6 tipos de MOMENTO que viram bons cortes NESTE jogo: '
               '{"rotulo": "1-3 palavras", "emoji": "1 emoji", "desc": "o que aparece na tela", "prioridade": true/false}], '
               '"duracao": {"min": segundos, "max": segundos}}\n'
               "Não invente tipos de outros jogos (ex.: nada de explosão num jogo de terror sem explosões). "
               "Se não tiver certeza de qual jogo é, encontrado=false e sugira o nome mais provável.")
    resp, info = ia.pesquisar(cfg, sistema, usuario, timeout=300)
    if not isinstance(resp, dict):
        raise RuntimeError("a IA não devolveu um resultado — tente de novo")
    tipos = []
    for t in resp.get("tipos") or []:
        if isinstance(t, dict) and t.get("rotulo"):
            tipos.append({"rotulo": t.get("rotulo"), "emoji": t.get("emoji") or "🎮", "desc": t.get("desc") or "",
                          "nivel": 2 if t.get("prioridade") else 1})
    dur = resp.get("duracao") if isinstance(resp.get("duracao"), dict) else {}
    rascunho = validar({"nome": resp.get("nome") or nome, "gatilhos": resp.get("gatilhos") or [], "tipos": tipos,
                        "duracao": {"min": dur.get("min", 20), "max": dur.get("max", 45)},
                        "info": {"ano": resp.get("ano"), "genero": resp.get("genero"), "resumo": resp.get("resumo")}})
    return {"encontrado": bool(resp.get("encontrado", True)), "internet": bool(info.get("internet")),
            "perfil": rascunho}


def duracao_do_canal(cfg):
    """(mín, máx) em segundos dos cortes do canal = duração do perfil do JOGO atual."""
    d = carregar(((cfg or {}).get("canal") or {}).get("jogo"))["duracao"]
    return float(d["min"]), float(d["max"])


def para_ui():
    return {"itens": listar(), "pasta": PASTA, "niveis": NIVEL_PESO,
            "conteudos": [{"id": c, "rotulo": ROTULOS_CONTEUDO[c]} for c in CONTEUDOS],
            "duracao": {"min": DURACAO_MIN, "max": DURACAO_MAX}, "duracaoPresets": DURACAO_PRESETS}
