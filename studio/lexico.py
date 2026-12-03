# -*- coding: utf-8 -*-
"""Léxico pt-BR para os sinais de TEXTO do score de viralidade (fase A).

Tudo em minúsculas, sem acento obrigatório (o texto é normalizado antes). São
listas curtas e explicáveis — o objetivo é dar um empurrão ao ranking local, não
substituir a leitura editorial do GPT."""
import re
import unicodedata

HUMOR = ["kkk", "kkkk", "haha", "hahaha", "rsrs", "risos", "piada", "engracado", "engraçado", "zoeira",
         "hilario", "hilário", "morri", "rindo", "gargalh", "brincadeira", "palhaçada", "palhacada"]
TENSAO = ["absurdo", "mentira", "briga", "treta", "polemica", "polêmica", "escandalo", "escândalo", "vergonha",
          "perigo", "medo", "raiva", "odio", "ódio", "golpe", "fraude", "crime", "morreu", "morte", "chocante",
          "insano", "loucura", "surreal", "revolta", "traiu", "traicao", "traição", "exposed", "denuncia",
          "denúncia", "proibido", "segredo", "verdade", "nunca", "jamais", "ninguem", "ninguém", "pior", "errado"]
NUMEROS = ["mil", "milhao", "milhão", "milhoes", "milhões", "bilhao", "bilhão", "por cento", "%", "r$", "reais",
           "dolar", "dólar", "dolares", "dólares", "vezes", "dobro", "triplo", "metade"]
PESSOAL = ["aconteceu comigo", "eu vivi", "minha historia", "minha história", "quando eu", "eu era", "eu tinha",
           "eu perdi", "eu ganhei", "eu descobri", "eu fiz", "confesso", "sinceramente", "vou contar", "olha so",
           "olha só", "presta atencao", "presta atenção", "escuta", "anota isso"]
CONTRASTE = ["mas ", "so que", "só que", "porem", "porém", "na verdade", "o problema", "a diferenca", "a diferença",
             "ao contrario", "ao contrário", "enquanto", "em vez de", "ninguem fala", "ninguém fala", "todo mundo acha"]
DICA = ["dica", "segredo", "truque", "passo a passo", "como fazer", "faca isso", "faça isso", "voce precisa",
        "você precisa", "regra", "metodo", "método", "estrategia", "estratégia", "funciona", "resultado", "erro"]
_RE_NUM = re.compile(r"\d")
_RE_PERGUNTA = re.compile(r"\?")
_RE_NEGACAO = re.compile(r"\b(nao|não|nunca|jamais|ninguem|ninguém|nada)\b")


def normalizar(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _contar(texto_norm, lista):
    return sum(texto_norm.count(normalizar(p)) for p in lista)


def sinais_texto(texto):
    """Contagens brutas por categoria + total de palavras (normaliza quem chama)."""
    t = normalizar(texto)
    palavras = max(1, len(t.split()))
    return {
        "palavras": palavras,
        "humor": _contar(t, HUMOR),
        "tensao": _contar(t, TENSAO),
        "numeros": _contar(t, NUMEROS) + len(_RE_NUM.findall(t)) * 0.5,
        "pessoal": _contar(t, PESSOAL),
        "contraste": _contar(t, CONTRASTE),
        "dica": _contar(t, DICA),
        "perguntas": len(_RE_PERGUNTA.findall(t)),
        "negacoes": len(_RE_NEGACAO.findall(t)),
    }


def achar_gatilhos(texto, gatilhos):
    """Clutch Studio (Etapa 3c): palavras-gatilho do perfil do jogo ditas no texto.
    Sem acento/maiúscula; casa no INÍCIO da palavra ("explodi" pega "explodiu", "tiro" não pega "retirou").
    Palavra curta (até 4 letras) precisa ser a palavra inteira ("cai" não pega "caixa"), menos risada ("kkkk").
    Gatilhos iguais sem acento ("caí"/"cai") contam uma vez só.
    Devolve (total de ocorrências, lista dos gatilhos achados na ordem do perfil)."""
    t = normalizar(texto)
    total, achados, vistos = 0, [], set()
    for g in gatilhos or []:
        gn = normalizar(g).strip()
        if not gn or gn in vistos:
            continue
        vistos.add(gn)
        fim = r"(?!\w)" if len(gn) <= 4 and len(set(gn)) > 2 else ""   # "kkkk"/"haha" pegam "kkkkkk"
        n = len(re.findall(r"(?<!\w)" + re.escape(gn) + fim, t))
        if n:
            total += n
            achados.append(str(g))
    return total, achados


def forca_gancho(texto_inicial):
    """0–1: quão forte é a abertura (primeiros ~3 s): pergunta, número, negação forte,
    palavra do léxico, frase curta e direta."""
    t = normalizar(texto_inicial)
    if not t.strip():
        return 0.0
    pontos = 0.0
    if _RE_PERGUNTA.search(t):
        pontos += 0.3
    if _RE_NUM.search(t) or _contar(t, NUMEROS):
        pontos += 0.25
    if _RE_NEGACAO.search(t):
        pontos += 0.15
    if _contar(t, TENSAO) or _contar(t, HUMOR) or _contar(t, DICA) or _contar(t, PESSOAL):
        pontos += 0.3
    n = len(t.split())
    if 3 <= n <= 14:
        pontos += 0.15
    return min(1.0, pontos)
