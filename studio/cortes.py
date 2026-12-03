# -*- coding: utf-8 -*-
"""Escolha dos cortes pela IA — porte dos nós `monta-prompt`, `AI Agent` (+ `OpenAI
Chat Model` gpt-4o) e `separar-clips` do template v1.12.0.

O prompt abaixo é o MESMO texto embutido no nó `monta-prompt` (v1.12: o prompt voltou
para dentro do template). Os placeholders __NICHO__ etc. vêm do PERSONALIZE AQUI;
__QTD__ é resolvido por último (no podcast depende do total de blocos)."""
import datetime as dt
import re

from . import ia, perfis
from .apis import ErroApi

PROMPT = ("Você é um especialista em crescimento de canais no YouTube, focado no nicho e no estilo do canal abaixo.\n\n"
          "PERFIL DO CANAL (preenchido automaticamente pelo nó PERSONALIZE AQUI):\n"
          "- Nicho: __NICHO__\n- Público: __PUBLICO__\n- Tom: __TOM__\n- Linguagem: __LINGUAGEM__\n"
          "- Temas recorrentes: __TEMAS__\n\n"
          "Seu trabalho é analisar a transcrição de um vídeo e identificar __QTD__ trechos ideais para YouTube Shorts "
          "virais e/ou polêmicos. Se o vídeo for longo, distribua os trechos ao longo do vídeo INTEIRO (começo, meio e fim).\n\n"
          "Critérios obrigatórios para selecionar os trechos:\n"
          "- Duração entre __DMIN__ e __DMAX__ segundos\n"
          "- Começo impactante: uma afirmação forte, dado surpreendente, pergunta provocadora ou revelação — algo que prenda em 2 segundos\n"
          "- Conteúdo completo e independente: funciona sem contexto do vídeo principal\n"
          "- Entrega uma dica prática, um insight ou uma virada de mentalidade\n"
          "- Preferência por momentos com comparações do cotidiano, números concretos ou que desmontam mitos\n\n"
          "Evite trechos que:\n"
          "- Começam com \"como eu falei antes...\" ou referências a partes anteriores do vídeo\n"
          "- São apenas introdução ou encerramento\n"
          "- Dependem de gráficos ou imagens para fazer sentido\n"
          "- São muito técnicos sem explicação acessível\n\n"
          "Responda APENAS com JSON válido, sem markdown, neste formato exato:\n"
          "{\n  \"clips\": [\n    {\n      \"start_seconds\": 120,\n      \"end_seconds\": 175,\n"
          "      \"title\": \"Título chamativo no estilo do canal (máx 60 chars, sem clickbait vazio)\",\n"
          "      \"description\": \"Descrição com CTA e hashtags (máx 200 chars) __HASHTAGS__\",\n"
          "      \"hook\": \"Frase de abertura do trecho que vai prender o espectador\",\n"
          "      \"scheduled_hours_from_now\": 3\n    }\n  ]\n}")


def quantidade_cortes(cfg, total_blocos, override=None):
    """`__QTD__`: auto = min(40, por10min × totalBlocos) (regra do MODO_PODCAST);
    fixo = porVideo (QUANTIDADE_CORTES). `override` = escolha feita na hora de cortar:
    "auto", ou um número."""
    c = cfg["cortes"]
    modo = c.get("modo") or "fixo"
    fixo = int(c.get("porVideo") or 5)
    if override not in (None, "", "padrao"):
        if str(override) == "auto":
            modo = "auto"
        else:
            try:
                modo, fixo = "fixo", int(override)
            except (TypeError, ValueError):
                pass
    if modo == "auto":
        return min(40, max(1, int(c.get("por10min") or 2)) * max(1, int(total_blocos or 1)))
    return max(1, min(40, fixo))


def montar_prompt(cfg, qtd):
    c = cfg["canal"]
    p = PROMPT
    for chave, campo in (("__NICHO__", "nicho"), ("__PUBLICO__", "publico"), ("__TOM__", "tom"),
                         ("__LINGUAGEM__", "linguagem"), ("__TEMAS__", "temas"), ("__HASHTAGS__", "hashtags")):
        p = p.replace(chave, str(c.get(campo) or ""))
    dmin, dmax = perfis.duracao_do_canal(cfg)   # GameClipOS: duração do perfil do jogo
    p = p.replace("__DMIN__", str(int(dmin))).replace("__DMAX__", str(int(dmax)))
    return p.replace("__QTD__", str(qtd))


def _extrair_json(texto):
    """`separar-clips`: JSON.parse com fallback no maior bloco {...} da resposta
    (o modelo local às vezes embrulha em cerca de código)."""
    try:
        return ia.extrair_json(texto)
    except ErroApi as e:
        raise RuntimeError(str(e))


def escolher(cfg, video_title, formatted_transcript, qtd, duracao_total):
    """Chama o modelo de TEXTO no provedor escolhido (nuvem = Claude pela assinatura, local = Ollama)
    com o systemMessage do agente e o texto do nó.
    Devolve a lista de clips já numerada (`clipIndex` 1-based), cortada em `qtd`."""
    ok, motivo = ia.disponivel(cfg, "texto")
    if not ok and not ia.exe_claude():
        raise RuntimeError("IA de texto indisponível: " + motivo)
    try:
        conteudo, _info = ia.texto(
            cfg, montar_prompt(cfg, qtd),
            f"Título do vídeo: {video_title}\n\nTranscrição com timestamps:\n{formatted_transcript}",
            json_saida=True, timeout=600, temperatura=0.7)
    except ErroApi as e:
        raise RuntimeError(str(e))
    parsed = _extrair_json(conteudo)
    clips = parsed.get("clips") if isinstance(parsed, dict) else None
    if not isinstance(clips, list) or not clips:
        raise RuntimeError("a IA não devolveu 'clips' — resposta: " + conteudo[:200])

    saida = []
    for clip in clips[:qtd]:
        try:
            ini = float(clip.get("start_seconds"))
            fim = float(clip.get("end_seconds"))
        except (TypeError, ValueError, AttributeError):
            continue
        if duracao_total:
            fim = min(fim, float(duracao_total))
        if fim - ini < 5:
            continue
        saida.append({
            "index": len(saida) + 1,
            "start_seconds": round(ini, 2),
            "end_seconds": round(fim, 2),
            "title": str(clip.get("title") or f"Corte {len(saida) + 1}").strip()[:100],
            "description": str(clip.get("description") or "").strip(),
            "hook": str(clip.get("hook") or "").strip(),
        })
    if not saida:
        raise RuntimeError("nenhum trecho válido na resposta da IA (start/end fora do vídeo?)")
    return saida


def horarios_publicacao(cfg, quantidade, base_dia=None):
    """`separar-clips`/`prepara-lote`: amanhã às HH:MM (horaPrimeiroPost) + intervalo × i,
    em horário local, devolvido como ISO UTC (formato que a API do YouTube aceita)."""
    hora = str(cfg["publicacao"].get("horaPrimeiroPost") or "06:00")
    m = re.match(r"^(\d{1,2}):(\d{2})$", hora)
    h, mi = (int(m.group(1)), int(m.group(2))) if m else (6, 0)
    passo = max(1, int(cfg["publicacao"].get("intervaloHoras") or 3))
    dia = base_dia or (dt.date.today() + dt.timedelta(days=1))
    inicio = dt.datetime.combine(dia, dt.time(h, mi)).astimezone()
    return [(inicio + dt.timedelta(hours=passo * i)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            for i in range(quantidade)]


def tags_de(cfg):
    """Tags para o YouTube/publicacao.txt: as hashtags do canal sem o '#'."""
    return [t.lstrip("#") for t in str(cfg["canal"].get("hashtags") or "").split() if t.lstrip("#")][:30]
