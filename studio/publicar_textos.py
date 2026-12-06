"""Clutch Studio Etapa 9 — textos de publicação por plataforma + pasta organizada para postar.

Para cada Short pronto, cria (Configurações → Publicação → "Pasta organizada para postar"):

    <pasta base>/<Jogo>/AAAA-MM-DD_<tema>/
        youtube_shorts.mp4      ← a versão do YouTube (com música, se ligada)
        tiktok_reels.mp4        ← a versão sem música (TikTok/Reels põem a música no app); sem música = a mesma
        titulo.txt              ← 3 opções de título
        descricao.txt           ← descrição (gancho + texto + pergunta para comentários)
        hashtags_youtube.txt / hashtags_tiktok.txt / hashtags_instagram.txt

Os textos vêm da IA de texto (Ollama local; Claude é o plano B), seguindo o Perfil do jogo e o canal (nicho/tom).
Sem IA: monta tudo a partir do título/gancho que o ranking já escreveu. Os vídeos são HARDLINKS (não ocupam
espaço de novo; apagar um não apaga o outro). O YouTube continua sendo publicado pelo app como antes;
TikTok e Instagram só ganham os arquivos.
"""
import datetime as dt
import os
import re
import shutil
import unicodedata

from . import cortes as mod_cortes, estado, ia, perfis

PLATAFORMAS = ("youtube", "tiktok", "instagram")
BASE_HASHTAGS = {"youtube": ["#shorts"], "tiktok": ["#fyp", "#foryou", "#paravoce"], "instagram": ["#reels", "#gamer"]}
MAX_HASHTAGS = {"youtube": 5, "tiktok": 6, "instagram": 15}
CONTEUDO_ROTULO = {"melhores": "melhores momentos", "engracado": "momentos engraçados", "fails": "fails",
                   "clutch": "jogadas de mestre (clutch)", "compilado": "compilados"}

SISTEMA = """Você é social media de um canal de gameplay brasileiro. Escreva textos de publicação para UM vídeo curto.
Responda SÓ com JSON neste formato:
{"titulos": ["...", "...", "..."], "descricao": "...",
 "hashtags": {"youtube": ["#..."], "tiktok": ["#..."], "instagram": ["#..."]}}
Regras:
- 3 títulos DIFERENTES em português do Brasil, até 70 caracteres, com curiosidade (sem clickbait mentiroso), 0–1 emoji.
  Estilos: 1) direto do que acontece; 2) pergunta/curiosidade; 3) reação exagerada/meme.
- descricao: 2–3 frases curtas: o gancho, o contexto e UMA pergunta para os comentários. Sem hashtags nela.
- hashtags: só minúsculas, sem acento, sem espaço, começando com #. YouTube 3–5 (inclua #shorts);
  TikTok 4–6 (nicho + 1–2 amplas como #fyp); Instagram 8–15 (nicho + jogo + gamer).
- Use o nome do jogo como hashtag quando houver. Nada de hashtags de outros jogos."""


def _slug(texto, n=40):
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    t = re.sub(r"[^\w\s-]", "", t).strip().lower()
    t = re.sub(r"[\s_-]+", "-", t).strip("-")
    return (t[:n].rstrip("-")) or "short"


def _hashtag(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^\w]", "", t)
    return ("#" + t) if len(t) > 1 else ""


def _limpar_tags(lista, plataforma, extra):
    saida = []
    for t in list(BASE_HASHTAGS[plataforma][:1]) + list(lista or []) + list(extra):
        h = _hashtag(t)
        if plataforma != "youtube" and h == "#shorts":
            continue                          # #shorts é do YouTube
        if h and h not in saida:
            saida.append(h)
    return saida[:MAX_HASHTAGS[plataforma]]


def _jogo(cfg):
    try:
        p = perfis.carregar(((cfg or {}).get("canal") or {}).get("jogo"))
        return p.get("nome") or "", p.get("conteudo") or "melhores"
    except Exception:
        return "", "melhores"


# Modelos prontos de título (sem IA) pelo tipo do momento (perfis.TIPOS). {j} = " no <jogo>" ou "".
MODELOS = {
    "perseguicao": ["Fugi por MUITO pouco{j} 😱", "Ele não desistia de me seguir{j}", "A perseguição mais tensa{j}"],
    "explosao": ["Explodiu TUDO{j} 💥", "Não sobrou nada{j}", "Olha o tamanho dessa explosão{j}"],
    "bug": ["O jogo bugou na minha cara{j} 🤣", "Isso NÃO era pra acontecer{j}", "O bug mais estranho{j}"],
    "engracado": ["Não aguentei de rir{j} 😂", "Isso foi muito engraçado{j}", "Ninguém esperava isso{j} 😂"],
    "fail": ["Deu tudo errado{j} 💀", "O maior vacilo da minha vida{j}", "Eu só queria uma coisa…{j}"],
    "clutch": ["A jogada mais insana{j} 🔥", "Virei sozinho{j}", "Ninguém acreditou nessa jogada{j}"],
    "outro": ["Olha o que aconteceu{j} 😳", "Isso foi real{j}", "Você não vai acreditar{j}"],
}


def _modelos(c, jogo):
    lista = MODELOS.get(str(c.get("tipo") or "outro"), MODELOS["outro"])
    k = sum(map(ord, str(c.get("id") or c.get("title") or ""))) % len(lista)   # varia entre cortes, sem sorteio
    j = f" no {jogo}" if jogo else ""
    return [t.format(j=j) for t in lista[k:] + lista[:k]]


def textos_padrao(cfg, c):
    """Sem IA: os 3 títulos saem do título, do gancho e do texto do topo; hashtags do canal + jogo."""
    jogo, _ = _jogo(cfg)
    jogo = "" if jogo == "Genérico" else jogo
    titulo = str(c.get("title") or "").strip()
    hook = str(c.get("hook") or "").strip()
    topo = str(c.get("textoTopo") or "").strip()
    opcoes = []
    for t in (titulo, (hook.split(".")[0] + "?") if hook and not hook.endswith("?") else hook,
              (topo.capitalize() + (f" | {jogo}" if jogo else "")) if topo else ""):
        t = t.strip()[:70]
        if t and t not in opcoes:
            opcoes.append(t)
    for t in _modelos(c, jogo):            # completa com os modelos prontos do tipo do momento
        if len(opcoes) >= 3:
            break
        if t not in opcoes:
            opcoes.append(t)
    desc = " ".join(x for x in (hook, str(c.get("description") or "").strip()) if x).strip()
    desc = re.sub(r"\s*#\w+", "", desc).strip()            # hashtags vão nos arquivos próprios
    if "?" not in desc:
        desc = (desc + " O que você faria no meu lugar? 👇").strip()
    canal = mod_cortes.tags_de(cfg)
    extra = ([jogo] if jogo else []) + canal
    return {"titulos": opcoes[:3], "descricao": desc[:600],
            "hashtags": {p: _limpar_tags([], p, extra) for p in PLATAFORMAS}, "fonte": "padrão (sem IA)"}


def gerar(cfg, c, duracao=None):
    """{titulos[3], descricao, hashtags{youtube,tiktok,instagram}, fonte}. Nunca lança."""
    base = textos_padrao(cfg, c)
    ok, _ = ia.disponivel(cfg, "texto")
    if not ia.permitida(cfg) or (not ok and not ia.exe_claude()):
        return base
    jogo, conteudo = _jogo(cfg)
    canal = (cfg or {}).get("canal") or {}
    usuario = (f"Jogo: {jogo or 'não informado'} · foco do canal: {CONTEUDO_ROTULO.get(conteudo, conteudo)}\n"
               f"Nicho do canal: {canal.get('nicho') or '-'} · tom: {canal.get('tom') or 'divertido'}\n"
               f"Hashtags do canal: {' '.join(mod_cortes.tags_de(cfg)) or '-'}\n"
               f"Tipo do momento: {c.get('tipoRotulo') or c.get('tipo') or '-'}"
               f"{f' · duração {int(duracao)} s' if duracao else ''}\n"
               f"Título atual: {c.get('title') or '-'}\nGancho: {c.get('hook') or '-'}\n"
               f"Texto no topo do vídeo: {c.get('textoTopo') or '-'}\n"
               f"O que é falado (trecho): {' '.join(str(c.get('texto') or '').split()[:120]) or '-'}")
    try:
        conteudo_ia, info = ia.texto(cfg, SISTEMA, usuario, json_saida=True, timeout=300, temperatura=0.7)
        r = ia.extrair_json(conteudo_ia) or {}
    except Exception as e:
        estado.log(f"textos de publicação: IA falhou ({str(e)[:100]}) — usei os textos do ranking", "aviso")
        return base
    titulos = [str(t).strip()[:100] for t in (r.get("titulos") or []) if str(t).strip()]
    for t in base["titulos"]:
        if len(titulos) >= 3:
            break
        if t not in titulos:
            titulos.append(t)
    jogo_tag = [jogo] if jogo and jogo != "Genérico" else []
    hs = r.get("hashtags") if isinstance(r.get("hashtags"), dict) else {}
    desc = re.sub(r"\s*#\w+", "", str(r.get("descricao") or "")).strip()
    return {"titulos": titulos[:3], "descricao": (desc or base["descricao"])[:600],
            "hashtags": {p: _limpar_tags(hs.get(p) or [], p, jogo_tag + mod_cortes.tags_de(cfg)[:2])
                         for p in PLATAFORMAS},
            "fonte": f"IA ({info.get('modelo') or '?'})"}


def _linkar(origem, destino):
    if os.path.exists(destino):
        os.remove(destino)
    try:
        os.link(origem, destino)          # hardlink: mesmo arquivo, sem ocupar espaço de novo
    except OSError:
        shutil.copy2(origem, destino)


def pasta_destino(cfg, c, quando=None):
    jogo, _ = _jogo(cfg)
    jogo = re.sub(r'[<>:"/\\|?*]', "", jogo).strip() or "Jogo"
    data = (quando or dt.date.today()).strftime("%Y-%m-%d")
    raiz = os.path.join(cfg["avancado"]["pastaBase"], jogo)
    nome = f"{data}_{_slug(c.get('title') or c.get('textoTopo') or 'short')}"
    destino, k = os.path.join(raiz, nome), 2
    while os.path.exists(destino):
        destino = os.path.join(raiz, f"{nome}_{k}")
        k += 1
    return destino


def escrever(cfg, pasta, c, st, rot=""):
    """Cria a pasta organizada do Short. Devolve o caminho (ou None). Nunca derruba o corte."""
    pub = (cfg or {}).get("publicacao") or {}
    if not pub.get("pastaOrganizada", True):
        return None
    try:
        final = os.path.join(pasta, st["final"])
        destino = st.get("publicar") if st.get("publicar") and os.path.isdir(st["publicar"]) else pasta_destino(cfg, c)
        os.makedirs(destino, exist_ok=True)
        with open(os.path.join(destino, ".clutchstudio"), "w", encoding="utf-8") as f:
            f.write(f"{os.path.basename(pasta)}|{c.get('index')}\n")   # marca: esta pasta é deste Short
        estado.log(f"{rot}: escrevendo títulos, descrição e hashtags (YouTube/TikTok/Instagram)…")
        tx = gerar(cfg, c, st.get("duracao"))
        _linkar(final, os.path.join(destino, "youtube_shorts.mp4"))
        sem = os.path.join(pasta, st["semMusica"]) if st.get("semMusica") else final
        _linkar(sem if os.path.exists(sem) else final, os.path.join(destino, "tiktok_reels.mp4"))
        with open(os.path.join(destino, "titulo.txt"), "w", encoding="utf-8") as f:
            f.write("3 opções de título (escolha uma):\n\n"
                    + "\n".join(f"{k}) {t}" for k, t in enumerate(tx["titulos"], 1)) + "\n")
        with open(os.path.join(destino, "descricao.txt"), "w", encoding="utf-8") as f:
            f.write(tx["descricao"] + "\n")
        for p in PLATAFORMAS:
            with open(os.path.join(destino, f"hashtags_{p}.txt"), "w", encoding="utf-8") as f:
                f.write(" ".join(tx["hashtags"][p]) + "\n")
        st["publicar"] = destino
        st["textos"] = {"titulos": tx["titulos"], "fonte": tx["fonte"]}
        estado.log(f"{rot}: 📂 pronto para postar em {destino} (textos: {tx['fonte']})")
        return destino
    except Exception as e:
        estado.log(f"{rot}: não consegui montar a pasta de publicação ({str(e)[:160]})", "aviso")
        return None
