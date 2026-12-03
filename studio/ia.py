# -*- coding: utf-8 -*-
"""Camada de IA com DOIS provedores por função: **nuvem** (OpenAI) e **local**
(Ollama na GPU do próprio usuário). Regra do produto (Kenzo, 2026-09-11): toda
função que usa IA precisa oferecer os dois.

| função   | nuvem                     | local (Ollama)                |
|----------|---------------------------|-------------------------------|
| texto    | gpt-4o / gpt-4o-mini      | gemma4:12b, qwen3:*, llama3.1 |
| visao    | gpt-4o (imagens)          | qwen3-vl:8b, llava, moondream |
| transcrição | whisper-1              | faster-whisper (studio/transcricao.py) |

Só stdlib: a API do Ollama é HTTP local (http://127.0.0.1:11434). Quando o
provedor local está escolhido mas indisponível, cai para a nuvem se houver chave
(e avisa) — nunca deixa a execução parada por causa disso."""
import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

from . import estado
from .apis import ErroApi, http_json

OLLAMA_PADRAO = "http://127.0.0.1:11434"
FUNCOES = ("texto", "visao")
PROVEDORES = ("nuvem", "local")


# ------------------------------------------------------------------ Ollama
def url_ollama(cfg):
    return str(((cfg.get("ia") or {}).get("ollamaUrl") or OLLAMA_PADRAO)).rstrip("/")


def ollama_vivo(cfg, timeout=1.5):
    try:
        with urllib.request.urlopen(url_ollama(cfg) + "/api/tags", timeout=timeout) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def ollama_modelos(cfg, timeout=3):
    """Modelos instalados (nomes com tag). [] quando o serviço está parado."""
    try:
        with urllib.request.urlopen(url_ollama(cfg) + "/api/tags", timeout=timeout) as r:
            dados = json.loads(r.read().decode("utf-8"))
        return sorted(str(m.get("name") or "") for m in (dados.get("models") or []))
    except (OSError, ValueError):
        return []


def _exe_ollama():
    import shutil
    exe = shutil.which("ollama")
    if exe:
        return exe
    if os.name == "nt":
        cands = [os.path.expandvars("%LOCALAPPDATA%\\Programs\\Ollama\\ollama.exe")]
    else:   # o app do Mac guarda o binário dentro do bundle; no Linux o instalador usa /usr/local
        cands = ["/Applications/Ollama.app/Contents/Resources/ollama",
                 "/usr/local/bin/ollama", "/opt/homebrew/bin/ollama", "/usr/bin/ollama"]
    return next((c for c in cands if os.path.exists(c)), None)


def ollama_iniciar(cfg, espera=12):
    """Sobe o serviço do Ollama (o app dele roda em segundo plano, sem janela).
    Devolve True se ficou de pé."""
    if ollama_vivo(cfg):
        return True
    exe = _exe_ollama()
    if not exe:
        return False
    try:
        # DETACHED_PROCESS (0x08) + CREATE_NO_WINDOW: o serviço do Ollama fica de pé
        # mesmo quando o GameClipOS fecha — senão ele morreria no meio de uma execução.
        flags = (0x08000000 | 0x00000008) if os.name == "nt" else 0
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, creationflags=flags,
                         start_new_session=(os.name != "nt"))
    except OSError:
        return False
    for _ in range(int(espera * 2)):
        time.sleep(0.5)
        if ollama_vivo(cfg):
            return True
    return False


CTX_MIN, CTX_MAX = 4096, 32768
SAIDA_RESERVADA = 2048       # tokens que a resposta pode ocupar
TOKENS_POR_IMAGEM = 1300     # custo aproximado de um frame no encoder de visão


def num_ctx_para(mensagens, imagens=None):
    """Janela de contexto necessária, em tokens.

    POR QUE isto existe: o Ollama usa uma janela pequena por padrão e, quando o prompt
    não cabe, ele **corta a entrada em silêncio** e devolve conteúdo VAZIO com
    `done_reason: "length"`. Medido no ranking (12 candidatos): sem `num_ctx` o modelo
    viu 2.990 dos 10.471 tokens e respondeu nada; com 16.384 respondeu o JSON inteiro."""
    chars = sum(len(str(m.get("content") or "")) for m in mensagens)
    precisa = chars / 3.0 + SAIDA_RESERVADA + TOKENS_POR_IMAGEM * len(imagens or [])
    passo = 2048
    return max(CTX_MIN, min(CTX_MAX, int(-(-precisa // passo) * passo)))


def _ollama_chat(cfg, modelo, mensagens, json_saida=True, timeout=600, imagens=None,
                 temperatura=0.3):
    corpo = {"model": modelo, "messages": mensagens, "stream": False,
             "options": {"temperature": float(temperatura),
                         "num_ctx": num_ctx_para(mensagens, imagens)}}
    if json_saida:
        corpo["format"] = "json"
    if imagens:
        corpo["messages"][-1]["images"] = imagens
    dados = json.dumps(corpo).encode("utf-8")
    req = urllib.request.Request(url_ollama(cfg) + "/api/chat", data=dados,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            resp = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        corpo_erro = e.read()[:300].decode("utf-8", "replace")
        raise ErroApi(f"Ollama HTTP {e.code}: {corpo_erro}")
    except OSError as e:
        raise ErroApi(f"Ollama não respondeu ({e}) — o serviço está rodando?")
    saida = ((resp.get("message") or {}).get("content") or "").strip()
    if not saida:
        # vazio nunca é resposta: levanta para o plano B (nuvem) entrar em ação
        raise ErroApi(f"o modelo local '{modelo}' devolveu resposta vazia "
                      f"(motivo: {resp.get('done_reason') or 'desconhecido'}) — "
                      "texto grande demais para ele?")
    return saida


# ------------------------------------------------------------------ OpenAI
def _openai_chat(cfg, mensagens, json_saida=True, timeout=300, modelo=None, temperatura=0.4):
    chave = str((cfg.get("chaves") or {}).get("openai") or "").strip()
    if not chave:
        raise ErroApi("sem chave da OpenAI")
    corpo = {"model": modelo or str((cfg.get("ia") or {}).get("modelo") or "gpt-4o"),
             "temperature": float(temperatura), "messages": mensagens}
    if json_saida:
        corpo["response_format"] = {"type": "json_object"}
    r = http_json("https://api.openai.com/v1/chat/completions", "POST", corpo,
                  {"Authorization": f"Bearer {chave}"}, timeout=timeout, tentativas=3, espera=5)
    return (((r.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip(), r.get("usage") or {}


# ------------------------------------------------------------------ escolha do provedor
def provedor(cfg, funcao):
    p = str(((cfg.get("ia") or {}).get(funcao) or "nuvem")).lower()
    return p if p in PROVEDORES else "nuvem"


def modelo_local(cfg, funcao):
    ia = cfg.get("ia") or {}
    padrao = "gemma4:12b" if funcao == "texto" else "qwen3-vl:8b"
    return str(ia.get("modeloLocal" if funcao == "texto" else "visaoModeloLocal") or padrao)


def modelo_em_uso(cfg, funcao):
    if provedor(cfg, funcao) == "local":
        return modelo_local(cfg, funcao)
    return str((cfg.get("ia") or {}).get("modelo") or "gpt-4o")


def disponivel(cfg, funcao):
    """(ok, motivo) — a UI usa para avisar antes de rodar."""
    if provedor(cfg, funcao) == "local":
        if not ollama_vivo(cfg):
            return False, "Ollama não está respondendo (o app do Ollama precisa estar aberto)"
        modelos = ollama_modelos(cfg)
        alvo = modelo_local(cfg, funcao)
        if modelos and alvo not in modelos and alvo.split(":")[0] not in [m.split(":")[0] for m in modelos]:
            return False, f"modelo '{alvo}' não está instalado no Ollama"
        return True, ""
    if not str((cfg.get("chaves") or {}).get("openai") or "").strip():
        return False, "sem chave da OpenAI"
    return True, ""


def extrair_json(texto):
    """JSON da resposta (modelos locais às vezes embrulham em ``` ou texto)."""
    try:
        return json.loads(texto)
    except (json.JSONDecodeError, TypeError):
        pass
    m = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", texto or "")
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    m = re.search(r"\{[\s\S]*\}", texto or "")
    if not m:
        raise ErroApi("a IA não devolveu JSON: " + str(texto)[:200])
    return json.loads(m.group(0))


# ------------------------------------------------------------------ API pública
def texto(cfg, sistema, usuario, json_saida=True, timeout=600, temperatura=0.4):
    """Chamada de TEXTO no provedor escolhido. Devolve (conteúdo, info).
    info = {"provedor", "modelo", "uso", "fallback"}."""
    mensagens = [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}]
    if provedor(cfg, "texto") == "local":
        if ollama_vivo(cfg) or ollama_iniciar(cfg):
            modelo = modelo_local(cfg, "texto")
            try:
                saida = _ollama_chat(cfg, modelo, mensagens, json_saida=json_saida,
                                     timeout=timeout, temperatura=temperatura)
                return saida, {"provedor": "local", "modelo": modelo, "uso": {}, "fallback": False}
            except ErroApi as e:
                estado.log(f"IA local falhou ({str(e)[:120]}) — tentando a nuvem", "aviso")
        else:
            estado.log("Ollama indisponível — tentando a nuvem", "aviso")
        if not str((cfg.get("chaves") or {}).get("openai") or "").strip():
            raise ErroApi("IA local indisponível e sem chave da OpenAI para o plano B")
        conteudo, uso = _openai_chat(cfg, mensagens, json_saida, timeout, temperatura=temperatura)
        return conteudo, {"provedor": "nuvem", "modelo": (cfg.get("ia") or {}).get("modelo"),
                          "uso": uso, "fallback": True}
    conteudo, uso = _openai_chat(cfg, mensagens, json_saida, timeout, temperatura=temperatura)
    return conteudo, {"provedor": "nuvem", "modelo": (cfg.get("ia") or {}).get("modelo"),
                      "uso": uso, "fallback": False}


def visao(cfg, sistema, usuario, imagens_jpeg, json_saida=True, timeout=600, detalhe="low"):
    """Chamada com IMAGENS (bytes JPEG) no provedor escolhido. Mesmo retorno de `texto`."""
    prov = provedor(cfg, "visao")
    b64 = [base64.b64encode(b).decode("ascii") for b in imagens_jpeg]
    if prov == "local":
        if ollama_vivo(cfg) or ollama_iniciar(cfg):
            modelo = modelo_local(cfg, "visao")
            try:
                saida = _ollama_chat(cfg, modelo,
                                     [{"role": "system", "content": sistema},
                                      {"role": "user", "content": usuario}],
                                     json_saida=json_saida, timeout=timeout, imagens=b64)
                return saida, {"provedor": "local", "modelo": modelo, "uso": {}, "fallback": False}
            except ErroApi as e:
                estado.log(f"visão local falhou ({str(e)[:120]}) — tentando a nuvem", "aviso")
        else:
            estado.log("Ollama indisponível para a visão — tentando a nuvem", "aviso")
        if not str((cfg.get("chaves") or {}).get("openai") or "").strip():
            raise ErroApi("visão local indisponível e sem chave da OpenAI para o plano B")
    conteudo = [{"type": "text", "text": usuario}]
    for b in b64:
        conteudo.append({"type": "image_url",
                         "image_url": {"url": "data:image/jpeg;base64," + b, "detail": detalhe}})
    texto_resp, uso = _openai_chat(cfg, [{"role": "system", "content": sistema},
                                         {"role": "user", "content": conteudo}], json_saida, timeout)
    return texto_resp, {"provedor": "nuvem", "modelo": (cfg.get("ia") or {}).get("modelo"),
                        "uso": uso, "fallback": prov == "local"}
