# -*- coding: utf-8 -*-
"""IA de visão olha cada candidato e diz o TIPO do momento (Clutch Studio, Etapa 3d).

Para cada candidato tira 4 quadros (início, meio, pico de ação, fim), manda para a IA de visão
(Ollama qwen3-vl no PC; se falhar, Claude pela assinatura) junto com a fala do jogador e recebe:
  tipo   — perseguicao | explosao | bug | engracado | fail | clutch | outro
  nota   — 0–10 (quanto o trecho prende quem está rolando o feed)
  motivo — 1 frase curta dizendo o que aparece na tela
O tipo usa o peso do PERFIL DO JOGO (ex.: GTA 6 perseguição 1,5): scoreVisao = nota × 10 × peso (máx. 100).
Cache em visao_<videoId>.json (mesmo trecho + mesmo modelo = não pergunta de novo).
Só stdlib (ffmpeg extrai os quadros)."""
import datetime as dt
import json
import os
import subprocess

from . import estado, ia, perfis, proc

MAX_CANDIDATOS = 15        # os de maior score local; o resto fica sem tipo (economiza tempo de GPU)
TIPOS = perfis.TIPOS

SISTEMA = (
    "Você é editor de cortes curtos (Shorts/TikTok/Reels) de gameplay de __JOGO__.\n"
    "Você recebe 4 quadros EM ORDEM de um trecho de __DUR__ segundos (início, meio, pico de ação, fim) e o que o "
    "jogador falou no microfone. Classifique o momento:\n"
    "- perseguicao: fuga, polícia atrás, corrida, alguém sendo caçado\n"
    "- explosao: explosão, tiroteio pesado, batida forte, destruição\n"
    "- bug: glitch, física maluca, personagem voando, coisa impossível\n"
    "- engracado: situação cômica, reação engraçada, absurdo\n"
    "- fail: o jogador se dá mal (morre, cai, bate, erra feio)\n"
    "- clutch: jogada decisiva/impressionante, escapou por pouco, venceu no final\n"
    "- outro: nada disso (andar, menu, mapa, loading, conversa sem ação)\n"
    "nota de 0 a 10: quanto o trecho prende quem está rolando o feed (ação, surpresa, humor). "
    "Tela parada, menu, mapa ou loading = 0 a 3.\n"
    "motivo: 1 frase curta em português dizendo o que aparece na tela (ex.: \"carro capota fugindo da polícia\").\n"
    "Responda APENAS com JSON válido: {\"tipo\": \"\", \"nota\": 0, \"motivo\": \"\"}"
)


def _arquivo(pasta, vid):
    return os.path.join(pasta, f"visao_{vid}.json")


def _quadro(video, t):
    """Um quadro JPEG (640 px de largura) no instante t, em bytes (b"" se falhar)."""
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", video, "-frames:v", "1",
                            "-vf", "scale=640:-2", "-q:v", "5", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
                           capture_output=True, timeout=60, creationflags=proc.FLAGS_SEM_JANELA)
        return r.stdout if r.returncode == 0 else b""
    except (OSError, subprocess.SubprocessError):
        return b""


def _instante_pico(sa, sv, ini, fim):
    """Onde está a maior ação do trecho: impacto do jogo, clarão ou tela mais agitada; senão o meio."""
    melhor, t_melhor = 0.0, (ini + fim) / 2.0
    for fonte, chave, hop in ((sa, "impacto", (sa or {}).get("hop") or 0.5),
                              (sv, "clarao", 1.0 / float((sv or {}).get("fps") or 2.0)),
                              (sv, "movTela", 1.0 / float((sv or {}).get("fps") or 2.0))):
        arr = (fonte or {}).get(chave) or []
        i0, i1 = int(ini / hop), int(fim / hop)
        for k in range(max(0, i0), min(len(arr), i1)):
            v = float(arr[k] or 0)
            if chave == "movTela":
                v = v / 10.0          # movimento só desempata (impacto/clarão valem mais)
            if v > melhor:
                melhor, t_melhor = v, k * float(hop)
    return min(max(t_melhor, ini + 0.5), fim - 0.5)


def peso_tipo(cfg, tipo):
    try:
        perfil = perfis.carregar(((cfg or {}).get("canal") or {}).get("jogo"))
        return float((perfil.get("pesos") or {}).get(tipo, 1.0))
    except Exception:
        return 1.0


def aplicar_no_candidato(cfg, c, item):
    """Copia tipo/nota/motivo para o candidato e calcula scoreVisao com o peso do tipo no perfil."""
    tipo = item.get("tipo") if item.get("tipo") in TIPOS else "outro"
    try:
        nota = max(0.0, min(10.0, float(item.get("nota"))))
    except (TypeError, ValueError):
        return False
    peso = peso_tipo(cfg, tipo)
    c["tipo"] = tipo
    c["tipoRotulo"] = perfis.ROTULOS_TIPO.get(tipo, tipo)
    c["notaVisao"] = round(nota, 1)
    c["pesoTipo"] = round(peso, 2)
    c["motivoVisao"] = str(item.get("motivo") or "").strip()[:160]
    c["scoreVisao"] = int(max(0, min(100, round(nota * 10.0 * peso))))
    return True


def classificar(cfg, pasta, vid, dados, sa=None, sv=None, detalhe_cb=None):
    """Roda a visão nos melhores candidatos. Devolve (n_classificados, modelo_usado). Nunca lança por
    candidato: um que falhar só fica sem tipo."""
    video = os.path.join(pasta, f"video_{vid}.mp4")
    if not os.path.exists(video):
        raise RuntimeError("o vídeo original já foi limpo — a visão precisa dele")
    perfil = perfis.carregar(((cfg or {}).get("canal") or {}).get("jogo"))
    jogo = perfil.get("nome") or "um jogo"
    try:
        with open(_arquivo(pasta, vid), encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    itens = cache.setdefault("itens", {})
    cands = sorted([c for c in dados.get("candidatos") or [] if c.get("status") in ("sugerido", "aprovado", None)],
                   key=lambda c: -int(c.get("scoreLocal") or 0))[:MAX_CANDIDATOS]
    modelo_usado = cache.get("modelo") or ""
    n = 0
    for k, c in enumerate(cands, 1):
        estado.checar_cancelado()
        chave = f"{c['start']}-{c['end']}"
        item = itens.get(c["id"])
        if not item or item.get("chave") != chave:
            if detalhe_cb:
                detalhe_cb(f"visão: olhando o candidato {k}/{len(cands)}…")
            ini, fim = float(c["start"]), float(c["end"])
            tempos = [ini + 1.0, (ini + fim) / 2.0, _instante_pico(sa, sv, ini, fim), fim - 1.0]
            fotos = [b for b in (_quadro(video, t) for t in tempos) if b]
            if not fotos:
                continue
            fala = " ".join(str(c.get("texto") or "").split()[:80]) or "(o jogador não falou nada)"
            sistema = SISTEMA.replace("__JOGO__", jogo).replace("__DUR__", str(int(fim - ini)))
            try:
                resp, info = ia.visao(cfg, sistema, f"Fala do jogador neste trecho: {fala}", fotos,
                                      json_saida=True, timeout=300)
                item = ia.extrair_json(resp)
            except Exception as e:   # um candidato que falhar não derruba os outros
                estado.log(f"visão falhou no {c['id']} ({str(e)[:100]})", "aviso")
                continue
            if not isinstance(item, dict):
                continue
            item["chave"] = chave
            itens[c["id"]] = item
            modelo_usado = info.get("modelo") or modelo_usado
            cache.update(modelo=modelo_usado, provedor=info.get("provedor"),
                         quando=dt.datetime.now().isoformat(timespec="seconds"))
            try:
                with open(_arquivo(pasta, vid), "w", encoding="utf-8") as f:
                    json.dump(cache, f, ensure_ascii=False)
            except OSError:
                pass
        if aplicar_no_candidato(cfg, c, item):
            n += 1
    return n, modelo_usado
