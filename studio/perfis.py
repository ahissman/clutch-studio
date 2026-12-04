# -*- coding: utf-8 -*-
"""Perfis de JOGO do Clutch Studio (Etapa 2).

Cada jogo é um arquivo `perfis/<id>.json` na pasta do app, editável pela
interface (Configurações → Perfil do canal → Jogo atual). O canal guarda só o id
do jogo em `canal.jogo`; o perfil traz:

  gatilhos  — palavras ditas na gameplay que valem ponto ("polícia", "wasted"…)
  pesos     — peso de cada TIPO de momento (perseguição, explosão, bug…)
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
PASTA = os.path.join(RAIZ, "perfis")
PADRAO_ID = "generico"
_lock = threading.RLock()

TIPOS = ("perseguicao", "explosao", "bug", "engracado", "fail", "clutch", "outro")
ROTULOS_TIPO = {"perseguicao": "perseguição", "explosao": "explosão", "bug": "bug", "engracado": "engraçado",
                "fail": "fail", "clutch": "clutch", "outro": "outro"}
CONTEUDOS = ("melhores", "engracado", "fails", "clutch", "compilado")
ROTULOS_CONTEUDO = {"melhores": "melhores momentos", "engracado": "momentos engraçados", "fails": "fails",
                    "clutch": "clutch / jogadas decisivas", "compilado": "compilado"}
DURACAO_MIN, DURACAO_MAX = 5, 180

# Atalhos de duração (botões no editor do perfil). Clicar preenche mín/máx; o id fica em
# duracao.preset só para a tela acender o botão — quem manda são sempre os números min/max.
DURACAO_PRESETS = [
    {"id": "tiktok", "grupo": "plataforma", "rotulo": "TikTok", "min": 20, "max": 35,
     "dica": "o feed do TikTok pula rápido: entregue o momento e acabe antes da pessoa pensar em passar (aceita até 10 min)"},
    {"id": "reels", "grupo": "plataforma", "rotulo": "Reels", "min": 15, "max": 30,
     "dica": "Reels curtos repetem sozinhos (loop); acima de 3 min o Instagram não recomenda para quem não te segue"},
    {"id": "shorts", "grupo": "plataforma", "rotulo": "Shorts", "min": 20, "max": 45,
     "dica": "o YouTube Shorts aguenta um pouco mais (aceita até 3 min); histórias até 60 s ainda funcionam"},
    {"id": "todas", "grupo": "plataforma", "rotulo": "As 3", "min": 20, "max": 30,
     "dica": "meio-termo seguro para postar o mesmo corte no TikTok, Reels e Shorts"},
    {"id": "momento", "grupo": "momento", "rotulo": "Um momento só", "min": 10, "max": 20,
     "dica": "uma explosão, um fail, um grito: termina antes de pular e repete sozinho"},
    {"id": "gancho", "grupo": "momento", "rotulo": "Gancho + desfecho", "min": 20, "max": 35,
     "dica": "começa no auge e mostra o resultado (perseguição curta, clutch) — o padrão mais seguro"},
    {"id": "historia", "grupo": "momento", "rotulo": "Mini-história", "min": 35, "max": 60,
     "dica": "perseguição inteira ou sequência engraçada — só se os 2 primeiros segundos prenderem"},
    {"id": "compilado", "grupo": "momento", "rotulo": "Compilado", "min": 45, "max": 90,
     "dica": "vários momentos de 8–15 s cada (ex.: 5 fails no GTA 6)"},
]
_IDS_PRESET = {p["id"] for p in DURACAO_PRESETS}


def _p(nome, gatilhos, pesos, dmin, dmax, conteudo):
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

    pesos_in = d.get("pesos") if isinstance(d.get("pesos"), dict) else {}
    pesos = {t: _float(pesos_in.get(t, base["pesos"].get(t, 1.0)), base["pesos"].get(t, 1.0), 0.0, 3.0) for t in TIPOS}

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
    return {"nome": nome, "gatilhos": gatilhos, "pesos": pesos, "duracao": duracao, "conteudo": conteudo}


# ------------------------------------------------------------------ API do módulo
def garantir():
    """Cria os arquivos dos presets que ainda não existem (nunca sobrescreve)."""
    with _lock:
        os.makedirs(PASTA, exist_ok=True)
        for pid, dados in PRESETS.items():
            if not os.path.exists(_arquivo(pid)):
                _escrever(pid, dados)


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
            raise RuntimeError("esse jogo não existe — crie com '＋ Novo jogo'")
        perfil = validar(dados, carregar(pid))
        _escrever(pid, perfil)
        return carregar(pid)


def restaurar(pid):
    with _lock:
        if pid not in PRESETS:
            raise RuntimeError("só os jogos que vêm com o app têm 'padrão' para restaurar")
        _escrever(pid, PRESETS[pid])
        return carregar(pid)


def criar(nome, base=None):
    """Jogo novo a partir de outro perfil (padrão: genérico). Devolve o perfil criado."""
    with _lock:
        nome = " ".join(str(nome or "").split())[:40]
        if not nome:
            raise RuntimeError("dê um nome para o jogo")
        pid = slug(nome)
        n = 2
        while existe(pid):
            pid = f"{slug(nome)[:26]}-{n}"
            n += 1
        modelo = carregar(base if existe(base) else PADRAO_ID)
        dados = {k: modelo[k] for k in ("gatilhos", "pesos", "duracao", "conteudo")}
        dados["nome"] = nome
        _escrever(pid, validar(dados))
        return carregar(pid)


def excluir(pid):
    with _lock:
        if pid in PRESETS:
            raise RuntimeError("os jogos que vêm com o app não podem ser excluídos (use 'Restaurar padrão')")
        if not existe(pid):
            raise RuntimeError("esse jogo não existe")
        os.remove(_arquivo(pid))


def duracao_do_canal(cfg):
    """(mín, máx) em segundos dos cortes do canal = duração do perfil do JOGO atual."""
    d = carregar(((cfg or {}).get("canal") or {}).get("jogo"))["duracao"]
    return float(d["min"]), float(d["max"])


def para_ui():
    return {"itens": listar(), "tipos": [{"id": t, "rotulo": ROTULOS_TIPO[t]} for t in TIPOS],
            "conteudos": [{"id": c, "rotulo": ROTULOS_CONTEUDO[c]} for c in CONTEUDOS],
            "duracao": {"min": DURACAO_MIN, "max": DURACAO_MAX}, "duracaoPresets": DURACAO_PRESETS}
