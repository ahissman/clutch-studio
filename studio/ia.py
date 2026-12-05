# -*- coding: utf-8 -*-
"""Camada de IA com DOIS provedores por função: **nuvem** (Claude, pela assinatura
do usuário) e **local** (Ollama na GPU do próprio usuário).

| função   | nuvem = Claude (assinatura) | local (Ollama)                |
|----------|-----------------------------|-------------------------------|
| texto    | sonnet / haiku / opus       | gemma4:12b, qwen3:*, llama3.1 |
| visao    | sonnet (lê os JPEGs)        | qwen3-vl:8b, llava, moondream |
| transcrição | — (o Claude não ouve áudio) | faster-whisper (studio/transcricao.py) |

Clutch Studio: a "nuvem" NÃO usa chave de API. Ela chama o programa `claude`
(Claude Code) em modo não interativo (`claude -p`), que usa o login da assinatura
Pro/Max do usuário — conta no limite do plano, sem cobrança por uso. Se existir
ANTHROPIC_API_KEY no ambiente, ela é REMOVIDA da chamada para nunca cair na API paga.

Só stdlib. Quando o provedor local está escolhido mas indisponível, cai para o
Claude se ele estiver instalado (e avisa) — nunca deixa a execução parada por isso."""
import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

from . import estado
from .apis import ErroApi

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
        # mesmo quando o Clutch Studio fecha — senão ele morreria no meio de uma execução.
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
# Clutch Studio: o qwen3-vl:8b instalado é a versão "thinking" — ele PENSA antes de responder mesmo com
# think=false (o Ollama 0.40 ignora o pedido para esse modelo). Medido no vídeo de 59 min: 600–3.500 tokens
# só de raciocínio; com 2.048 de folga, 2–4 de 15 candidatos estouravam e voltavam VAZIOS (done_reason length).
SAIDA_RESERVADA_IMAGENS = 8192
TOKENS_POR_IMAGEM = 1300     # custo aproximado de um frame no encoder de visão


def num_ctx_para(mensagens, imagens=None, reserva=None):
    """Janela de contexto necessária, em tokens.

    POR QUE isto existe: o Ollama usa uma janela pequena por padrão e, quando o prompt
    não cabe, ele **corta a entrada em silêncio** e devolve conteúdo VAZIO com
    `done_reason: "length"`. Medido no ranking (12 candidatos): sem `num_ctx` o modelo
    viu 2.990 dos 10.471 tokens e respondeu nada; com 16.384 respondeu o JSON inteiro."""
    chars = sum(len(str(m.get("content") or "")) for m in mensagens)
    if reserva is None:
        reserva = SAIDA_RESERVADA_IMAGENS if imagens else SAIDA_RESERVADA
    precisa = chars / 3.0 + reserva + TOKENS_POR_IMAGEM * len(imagens or [])
    passo = 2048
    return max(CTX_MIN, min(CTX_MAX, int(-(-precisa // passo) * passo)))


def _ollama_chat(cfg, modelo, mensagens, json_saida=True, timeout=600, imagens=None,
                 temperatura=0.3):
    corpo = {"model": modelo, "messages": mensagens, "stream": False,
             "options": {"temperature": float(temperatura),
                         "num_ctx": num_ctx_para(mensagens, imagens)}}
    if json_saida:
        corpo["format"] = "json"
        # Clutch Studio (3d): modelos que "pensam" antes de responder (qwen3-vl) gastavam toda a resposta pensando e
        # devolviam VAZIO (done_reason "length"). Para JSON não precisa pensar: desliga (medido: 19 s, JSON certo).
        corpo["think"] = False
    if imagens:
        corpo["messages"][-1]["images"] = imagens

    def _post(c):
        req = urllib.request.Request(url_ollama(cfg) + "/api/chat", data=json.dumps(c).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    try:
        try:
            resp = _post(corpo)
        except urllib.error.HTTPError as e:
            corpo_erro = e.read()[:300].decode("utf-8", "replace")
            if "think" not in corpo or "think" not in corpo_erro.lower():
                raise ErroApi(f"Ollama HTTP {e.code}: {corpo_erro}")
            corpo.pop("think")          # modelo/versão do Ollama que não aceita o campo: tenta sem
            resp = _post(corpo)
        pensou = len(((resp.get("message") or {}).get("thinking") or ""))
        if (not ((resp.get("message") or {}).get("content") or "").strip() and resp.get("done_reason") == "length"
                and pensou and corpo["options"]["num_ctx"] < CTX_MAX):
            # pensou tanto que não sobrou espaço para a resposta: tenta UMA vez com o dobro de espaço
            corpo["options"]["num_ctx"] = min(CTX_MAX, corpo["options"]["num_ctx"] * 2)
            resp = _post(corpo)
    except urllib.error.HTTPError as e:
        corpo_erro = e.read()[:300].decode("utf-8", "replace")
        raise ErroApi(f"Ollama HTTP {e.code}: {corpo_erro}")
    except OSError as e:
        raise ErroApi(f"Ollama não respondeu ({e}) — o serviço está rodando?")
    saida = ((resp.get("message") or {}).get("content") or "").strip()
    if not saida:
        # vazio nunca é resposta: levanta para o plano B (nuvem) entrar em ação
        pensou = len(((resp.get("message") or {}).get("thinking") or ""))
        dica = (f"ele pensou demais ({pensou} letras de raciocínio) e não sobrou espaço para a resposta"
                if pensou and resp.get("done_reason") == "length" else "texto grande demais para ele?")
        raise ErroApi(f"o modelo local '{modelo}' devolveu resposta vazia "
                      f"(motivo: {resp.get('done_reason') or 'desconhecido'}) — {dica}")
    return saida


# ------------------------------------------------------------------ Claude (assinatura)
MODELOS_CLAUDE = ("sonnet", "haiku", "opus")
MODELO_CLAUDE_PADRAO = "sonnet"
FLAGS_SEM_JANELA = 0x08000000 if os.name == "nt" else 0


def exe_claude():
    """Caminho do `claude` (Claude Code). None = não instalado."""
    import shutil
    exe = shutil.which("claude")
    if exe:
        return exe
    casa = os.path.expanduser("~")
    cands = [os.path.join(casa, ".local", "bin", "claude.exe" if os.name == "nt" else "claude"),
             os.path.join(casa, "AppData", "Roaming", "npm", "claude.cmd")]
    return next((c for c in cands if os.path.exists(c)), None)


def modelo_claude(cfg):
    m = str((cfg.get("ia") or {}).get("modelo") or "").lower()
    return m if m in MODELOS_CLAUDE else MODELO_CLAUDE_PADRAO


def _claude_chat(cfg, sistema, usuario, json_saida=True, timeout=600, imagens_jpeg=None, web=False):
    """Uma pergunta ao Claude pelo `claude -p` (login da assinatura). Devolve (texto, uso).

    - prompt vai pelo stdin e o sistema por arquivo (sem limite de linha de comando);
    - sem ferramentas, sem MCP, sem configurações do usuário e sem salvar sessão;
    - com imagens: grava os JPEGs numa pasta temporária e libera SÓ a ferramenta Read
      (o Claude abre os arquivos e vê as imagens)."""
    import shutil
    import tempfile
    exe = exe_claude()
    if not exe:
        raise ErroApi("o Claude Code (programa 'claude') não está instalado neste PC")
    pasta = tempfile.mkdtemp(prefix="gameclip_claude_")
    try:
        arq_sistema = os.path.join(pasta, "sistema.txt")
        if json_saida:
            sistema = (sistema or "") + ("\n\nIMPORTANTE: responda SOMENTE com um objeto JSON válido, "
                                         "sem texto antes ou depois e sem cercas de código.")
        with open(arq_sistema, "w", encoding="utf-8") as f:
            f.write(sistema or "")
        args = [exe, "-p", "--output-format", "json", "--model", modelo_claude(cfg),
                "--system-prompt-file", arq_sistema, "--no-session-persistence",
                "--setting-sources", "", "--strict-mcp-config"]
        if imagens_jpeg:
            nomes = []
            for i, b in enumerate(imagens_jpeg):
                nome = os.path.join(pasta, f"quadro_{i + 1}.jpg")
                with open(nome, "wb") as f:
                    f.write(b)
                nomes.append(nome)
            usuario = (usuario + "\n\nAbra e olhe estas imagens com a ferramenta Read, na ordem:\n"
                       + "\n".join(nomes))
            args += ["--tools", "Read", "--allowedTools", "Read", "--add-dir", pasta]
        elif web:   # Overhaul 6: só a busca na internet (sugestões do Meu canal) — nada de arquivos nem comandos
            args += ["--tools", "WebSearch", "--allowedTools", "WebSearch"]
        else:
            args += ["--tools", ""]
        env = dict(os.environ)
        for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):   # nunca cair na API paga
            env.pop(k, None)
        try:
            r = subprocess.run(args, input=usuario.encode("utf-8"), capture_output=True, cwd=pasta,
                               env=env, timeout=timeout, creationflags=FLAGS_SEM_JANELA)
        except subprocess.TimeoutExpired:
            raise ErroApi(f"o Claude não respondeu em {timeout} s")
        except OSError as e:
            raise ErroApi(f"não consegui abrir o 'claude' ({e})")
        bruto = r.stdout.decode("utf-8", "replace").strip()
        try:
            dados = json.loads(bruto)
        except json.JSONDecodeError:
            erro = (r.stderr.decode("utf-8", "replace") or bruto).strip()
            raise ErroApi("o Claude falhou: " + (erro[:300] or f"código {r.returncode}"))
        saida = str(dados.get("result") or "").strip()
        if dados.get("is_error") or not saida:
            dica = ""
            if re.search(r"log ?in|auth|credential", saida, re.I):
                dica = " — abra um terminal, digite 'claude' e faça login com a sua assinatura"
            elif re.search(r"limit|usage", saida, re.I):
                dica = " — o limite de uso da sua assinatura acabou por agora; tente mais tarde"
            raise ErroApi("o Claude devolveu erro: " + (saida[:300] or "resposta vazia") + dica)
        u = dados.get("usage") or {}
        return saida, {"entrada": u.get("input_tokens", 0), "saida": u.get("output_tokens", 0)}
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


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
    return "claude-" + modelo_claude(cfg)


def permitida(cfg):
    """Chave "🤖 Usar IA" do canal (selecao.usarIa). Desligada = o app inteiro funciona SEM IA: ranking pelos
    sinais medidos no PC, títulos de modelos prontos, legenda sem tradução. O Whisper (fala → texto, no PC)
    continua, porque sem ele não existe legenda."""
    return bool(((cfg or {}).get("selecao") or {}).get("usarIa", True))


def _barrar(cfg):
    if not permitida(cfg):
        raise ErroApi("a IA está desligada neste canal (chave 🤖 Usar IA)")


def disponivel(cfg, funcao):
    """(ok, motivo) — a UI usa para avisar antes de rodar."""
    if not permitida(cfg):
        return False, "IA desligada (chave 🤖 Usar IA)"
    if provedor(cfg, funcao) == "local":
        if not ollama_vivo(cfg):
            return False, "Ollama não está respondendo (o app do Ollama precisa estar aberto)"
        modelos = ollama_modelos(cfg)
        alvo = modelo_local(cfg, funcao)
        if modelos and alvo not in modelos and alvo.split(":")[0] not in [m.split(":")[0] for m in modelos]:
            return False, f"modelo '{alvo}' não está instalado no Ollama"
        return True, ""
    if not exe_claude():
        return False, "o Claude Code (programa 'claude') não está instalado"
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
    _barrar(cfg)
    mensagens = [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}]
    if provedor(cfg, "texto") == "local":
        if ollama_vivo(cfg) or ollama_iniciar(cfg):
            modelo = modelo_local(cfg, "texto")
            try:
                saida = _ollama_chat(cfg, modelo, mensagens, json_saida=json_saida,
                                     timeout=timeout, temperatura=temperatura)
                return saida, {"provedor": "local", "modelo": modelo, "uso": {}, "fallback": False}
            except ErroApi as e:
                estado.log(f"IA local falhou ({str(e)[:120]}) — tentando o Claude", "aviso")
        else:
            estado.log("Ollama indisponível — tentando o Claude", "aviso")
        if not exe_claude():
            raise ErroApi("IA local indisponível e o Claude não está instalado para o plano B")
        conteudo, uso = _claude_chat(cfg, sistema, usuario, json_saida, timeout)
        return conteudo, {"provedor": "nuvem", "modelo": "claude-" + modelo_claude(cfg),
                          "uso": uso, "fallback": True}
    conteudo, uso = _claude_chat(cfg, sistema, usuario, json_saida, timeout)
    return conteudo, {"provedor": "nuvem", "modelo": "claude-" + modelo_claude(cfg),
                      "uso": uso, "fallback": False}


def pesquisar(cfg, sistema, usuario, timeout=420):
    """Overhaul 6: pergunta que precisa da internet. Usa o Claude (sua assinatura) com a ferramenta de busca;
    sem o Claude, cai na IA de texto escolhida (sem internet — responde pelo que já sabe). Devolve (json, info)."""
    _barrar(cfg)
    if exe_claude():
        try:
            conteudo, uso = _claude_chat(cfg, sistema, usuario, True, timeout, web=True)
            return extrair_json(conteudo), {"provedor": "nuvem", "internet": True, "uso": uso}
        except ErroApi as e:
            estado.log(f"busca na internet pelo Claude falhou ({str(e)[:120]}) — usando a IA sem internet", "aviso")
    conteudo, info = texto(cfg, sistema, usuario, json_saida=True, timeout=timeout)
    info["internet"] = False
    return extrair_json(conteudo), info


def visao(cfg, sistema, usuario, imagens_jpeg, json_saida=True, timeout=600, detalhe="low"):
    """Chamada com IMAGENS (bytes JPEG) no provedor escolhido. Mesmo retorno de `texto`."""
    _barrar(cfg)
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
                estado.log(f"visão local falhou ({str(e)[:120]}) — tentando o Claude", "aviso")
        else:
            estado.log("Ollama indisponível para a visão — tentando o Claude", "aviso")
        if not exe_claude():
            raise ErroApi("visão local indisponível e o Claude não está instalado para o plano B")
    texto_resp, uso = _claude_chat(cfg, sistema, usuario, json_saida, timeout, imagens_jpeg=imagens_jpeg)
    return texto_resp, {"provedor": "nuvem", "modelo": "claude-" + modelo_claude(cfg),
                        "uso": uso, "fallback": prov == "local"}
