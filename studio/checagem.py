"""Checagem antes de postar (aba Revisar).

- nota em 4 partes (0–100): gancho, engajamento, valor e compartilhar — tirada dos sinais que o app já mede
  (ideia vista no NeonClipping; fórmula própria do Clutch Studio);
- "Conferir antes de postar": palavras a evitar do canal (Meu canal) no título, gancho, descrição, texto do topo
  ou na sua fala — e palavrão na fala quando o bip está desligado;
- selo "Pronto pra postar": nota boa, nenhuma parte fraca, nada para conferir e até 60 s.

Nada é gravado: é calculado na hora em que a aba Revisar pede os candidatos.
"""
import re

from . import censura

PARTES = ("gancho", "engajamento", "valor", "compartilhar")
TIPOS_COMPARTILHAVEIS = ("engracado", "fail", "bug", "clutch", "explosao")
SELO_NOTA, SELO_PARTE, SELO_DURACAO = 70, 45, 60


def _media(sinais, nomes):
    v = [float(sinais[n]) for n in nomes if n in sinais and sinais[n] is not None]
    return sum(v) / len(v) if v else None


def nota4(c):
    """{gancho, engajamento, valor, compartilhar} de 0 a 100 (parte sem sinal nenhum = None)."""
    s = c.get("sinais") or {}
    gancho = s.get("gancho")
    engaj = _media(s, ("energia", "gritos", "risadas", "entonacao", "acao", "agito", "ritmo"))
    valor = _media(s, ("texto", "gatilhos", "completude", "pausas", "impactos", "claroes", "semParada"))
    if c.get("scoreIa") is not None:
        ia = float(c["scoreIa"]) / 100.0      # a IA de texto julga se a história "entrega" algo
        valor = ia if valor is None else 0.5 * valor + 0.5 * ia
    fortes = [float(s[n]) for n in ("risadas", "gritos", "impactos", "claroes") if n in s]
    compart = (0.6 * max(fortes) + 0.4 * sum(fortes) / len(fortes)) if fortes else None
    tipo = str(c.get("tipo") or c.get("visaoTipo") or "").lower()
    if tipo in TIPOS_COMPARTILHAVEIS or (tipo and tipo != "outro"):   # tipos do perfil do jogo também contam
        compart = min(1.0, (compart or 0.5) + 0.15)
    saida = {}
    for nome, v in zip(PARTES, (gancho, engaj, valor, compart)):
        saida[nome] = None if v is None else int(round(100 * max(0.0, min(1.0, float(v)))))
    return saida


def lista_evitar(cfg):
    txt = str(((cfg or {}).get("canal") or {}).get("palavrasEvitar") or "")
    return [x.strip().lower() for x in re.split(r"[,;\n]+", txt) if x.strip()]


def _acha(texto, termo):
    return re.search(r"(?<![\wáéíóúâêôãõç])" + re.escape(termo) + r"(?![\wáéíóúâêôãõç])", texto) is not None


def conferir(cfg, c, evitar=None):
    """Lista de avisos curtos ('“polícia” no título', 'palavrão na fala sem bip')."""
    evitar = lista_evitar(cfg) if evitar is None else evitar
    campos = (("título", c.get("title")), ("gancho", c.get("hook")), ("descrição", c.get("description")),
              ("texto do topo", c.get("textoTopo")), ("fala", c.get("texto")))
    avisos = []
    for termo in evitar:
        onde = [nome for nome, txt in campos if txt and _acha(str(txt).lower(), termo)]
        if onde:
            avisos.append(f"“{termo}” em: {', '.join(onde)}")
    extras = censura.extras_de(cfg)

    def palavroes(txt):
        return sorted({censura.mascarar(p, extras) for p in str(txt or "").split() if censura.eh_palavrao(p, extras)})
    # título/gancho/descrição/topo vão escritos no post: o bip não limpa esses textos
    for nome, txt in campos[:4]:
        achados = palavroes(txt)
        if achados:
            avisos.append(f"palavrão {'na' if nome == 'descrição' else 'no'} {nome} ({', '.join(achados[:3])})")
    if not censura.opcoes(cfg)["bip"]:
        ditos = palavroes(c.get("texto"))
        if ditos:
            avisos.append("palavrão na fala e o bip está desligado (" + ", ".join(ditos[:3]) + ")")
    return avisos[:6]


def selo(c, notas, avisos):
    """{'pronto': bool, 'falta': [...]} — o que falta para o selo 'Pronto pra postar'."""
    falta = []
    if int(c.get("score") or 0) < SELO_NOTA:
        falta.append(f"nota {c.get('score')} (precisa de {SELO_NOTA}+)")
    fracas = [n for n in PARTES if notas.get(n) is not None and notas[n] < SELO_PARTE]
    if fracas:
        falta.append("parte fraca: " + ", ".join(fracas))
    if avisos:
        falta.append("tem coisa para conferir")
    dur = float(c.get("end") or 0) - float(c.get("start") or 0)
    if dur > SELO_DURACAO:
        falta.append(f"{int(dur)} s (até {SELO_DURACAO} s serve em todas as plataformas)")
    return {"pronto": not falta, "falta": falta}


def anotar(cfg, candidatos):
    """Põe nota4, conferir e selo em cada candidato da UI (in place)."""
    evitar = lista_evitar(cfg)
    for c in candidatos:
        c["nota4"] = nota4(c)
        c["conferir"] = conferir(cfg, c, evitar)
        c["selo"] = selo(c, c["nota4"], c["conferir"])
    return candidatos
