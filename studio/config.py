# -*- coding: utf-8 -*-
"""Configuração do Clutch Studio — HUB multi-canal (mesma arquitetura do FacelessOS).

Cada canal é um arquivo completo em `canais/<id>.json`. `hub.json` guarda o canal
ativo. Desde a v1.1 o modelo é o do CLIENTE (não o do nó PERSONALIZE AQUI):
"quantos Shorts" e "publicação" são escolhas separadas e nomeadas; o config v1.0
(modoPodcast/quantidadeCortes/uploadsPorDia/agendador) migra sozinho na carga.
"""
import json
import time
import os
import re
import shutil
import threading
import unicodedata

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_CANAIS = os.path.join(RAIZ, "canais")
ARQ_HUB = os.path.join(RAIZ, "hub.json")

# pasta de trabalho do Clutch Studio — NUNCA a CortesStudio (app original) nem a CortesAuto
# Sem espaço no nome de propósito (o ffmpeg recebe esses caminhos dentro de filtros).
if os.name == "nt":
    TRABALHO_NOVO = "C:\\Users\\Public\\ClutchStudio"
    TRABALHO_ANTIGO = "C:\\Users\\Public\\" + "GameClip" + "Studio"    # nome antigo: só para a migração
    # Clutch Studio: não reaproveita nada de outros apps (nem cookies, nem o Python do CortesAuto)
    PASTA_PRODUTO_N8N = ""
else:
    TRABALHO_NOVO = os.path.join(os.path.expanduser("~"), "ClutchStudio")
    TRABALHO_ANTIGO = os.path.join(os.path.expanduser("~"), "GameClip" + "Studio")
    PASTA_PRODUTO_N8N = ""
# enquanto a pasta antiga não foi renomeada (o app renomeia ao abrir: migrar_pasta_antiga), continua usando ela
TRABALHO_PADRAO = (TRABALHO_ANTIGO if os.path.isdir(TRABALHO_ANTIGO) and not os.path.exists(TRABALHO_NOVO)
                   else TRABALHO_NOVO)

_lock = threading.RLock()

MODOS_PUBLICACAO = ("nenhuma", "agora", "fila")
MODOS_CORTES = ("fixo", "auto")

PADRAO = {
    "canal": {
        "nome": "Meu canal",
        "channelId": "",              # opcional: "acompanhar o canal" (busca o vídeo mais recente)
        "nicho": "",
        "publico": "",
        "tom": "",
        "linguagem": "",
        "temas": "",
        "hashtags": "#shorts",
        "idioma": "pt",               # idioma da fala (Whisper)
        "tipoVideoCanal": "qualquer", # qualquer | curto | medio | longo — só com channelId
        "formato": "9:16",            # 9:16 | 1:1 | 4:5 | 16:9 — formato padrão dos cortes (fase E)
        "jogo": "generico",           # id do perfil de jogo (<pasta de trabalho>/perfis/<id>.json)
        "palavrasOuro": "",           # Overhaul 6: palavras que valem ouro nos títulos/descrições do jogo
        "palavrasEvitar": "",         # palavras a evitar: o card ganha a etiqueta "Conferir antes de postar"
    },
    # Overhaul 6: como é o vídeo e como você quer a edição (passo 1 do Novo vídeo)
    "vinheta": {"intro": "", "outro": ""},   # vídeos curtos no começo/fim de cada Short (caminho no PC)
    "marca": {                        # marca d'água: texto (vazio = @nome do canal) ou logo PNG
        "ativa": False, "texto": "", "logo": "", "posicao": "te", "tamanho": 16, "opacidade": 70,
    },
    "edicao": {
        "tipo": "longo",              # longo = gravação longa (o app acha os momentos) | clipes = já editados
        "clipes": "limpar",           # com clipes: limpar (padrão) | compilado (tira sobras do começo/fim e "hã")
        "referencias": [],            # [{"url", "uso": "estilo" | "usar", "medido": "Short de 28 s, troca de cena a cada 1,8 s…"}]
        "descricao": "",              # "como eu quero a edição" (vai para a IA)
    },
    "cortes": {
        "modo": "fixo",               # fixo = porVideo por vídeo | auto = por10min × blocos (máx. 40)
        "porVideo": 5,
        "por10min": 2,
        "rosto": True,                # False = corte fixo no centro (rápido)
        "plataformas": ["shorts", "tiktok", "reels"],   # Overhaul 4: zonas seguras da legenda e tempos sugeridos
        "tirarSilencios": False,      # jump cut: tira pausas longas da fala onde o jogo está parado
        "pausaMax": 0.75,             # pausa maior que isso (s) é cortada (fica 0,15 s)
        "zoomEnfase": False,          # zoom curto nas palavras fortes e picos de ação
        "zoomForca": 10,              # % do zoom (5–15)
        "efeitos": {"barra": False, "loop": False, "sons": False, "flash": False},   # NeonClipping (AGPL, uso pessoal)
        # palavrão: bip no áudio, *** na legenda e facecam desfocada na hora (protege a monetização)
        "censura": {"bip": False, "mascarar": False, "desfocar": False, "extras": ""},
        "moldura": {"tipo": "nenhuma", "texto": ""},   # nenhuma | post | noticia | cartao
        "render": "rapido",           # Clutch Studio Etapa 6: rapido = NVENC na RTX (x264 se não houver) | qualidade = x264 slow CRF 17
    },
    "legenda": {
        "ativa": True,
        "cor": "#FFFFFF",
        "tamanho": 96,
        "corContorno": "#000000",
        "contorno": 8,
        "posicao": "baixo",           # baixo | centro | topo (Overhaul 4: respeita a zona segura das plataformas)
        "ajuste": 0,                  # ajuste fino da altura, em % da tela (−12…12; + sobe)
        "fundo": False,               # caixa atrás do texto (no lugar do contorno)
        "fundoCor": "#000000",
        "fundoOpacidade": 60,
        "sombra": 0,
        "brilho": False,
        "emojisNivel": "sem",         # sem | poucos | muitos
        "idioma": "original",         # original | en (tradução da sua fala) | ambos
        # Clutch Studio Etapa 7: estilo (o preset preenche os campos; dá para salvar os seus em meusPresets)
        "preset": "classico",
        "fonte": "Arial Black",
        "palavrasPorVez": 1,
        "maiusculas": False,
        "corDestaque": "",            # "" = sem destaque | "#FFE600" = palavra falada em amarelo
        "emojis": False,
        "tirarVicios": True,          # Overhaul 6: tira "hã", "ahn", "hum" da legenda
        "meusPresets": {},
    },
    # Etapa 7: texto do gancho no topo da tela nos primeiros segundos (IA escreve; dá para editar no Ajustar)
    "textoTopo": {"ativo": True, "segundos": 2.0, "cor": "#FFE600"},
    "transcricao": {
        "modo": "local",              # Clutch Studio: sempre local (faster-whisper, grátis) — o Claude não transcreve áudio
        "modeloLocal": "small",
        "device": "cuda",             # Clutch Studio: GPU NVIDIA em float16 | auto (GPU se der, senão CPU) | cpu
    },
    "selecao": {
        "modo": "aprovar",            # aprovar = eu reviso os candidatos | automatico = renderiza os melhores direto
        "candidatosPorHora": 22,      # 15–30 (Real Oficial: ~15 por 30 min)
        "duracaoMin": 45,             # s — critério do prompt do produto (45–73 s)
        "duracaoMax": 75,
        "usarIa": True,               # a IA (Ollama ou Claude) ranqueia e escreve títulos (False = só sinais locais)
        "visaoMomentos": True,
        "focarAcao": True,            # Clutch Studio Etapa 4: corta a parte parada e começa perto do pico
        "contextoAcao": 2.5,          # segundos de contexto antes do pico (2–3 s)        # Clutch Studio 3d: a IA de visão olha os quadros e diz o tipo do momento
        "pesoIa": 0.5,                # score = pesoIa × IA + (1 − pesoIa) × local
        "pesos": {"texto": 1.0, "audio": 1.0, "rosto": 0.7, "cena": 0.4, "jogo": 1.0},   # jogo = impactos/som do jogo (Etapa 3)
        "fraseCompleta": True,        # Overhaul 6: o corte termina na frase inteira
        "layoutPadrao": "auto",       # Etapa 6: layout de todos os cortes ("auto" = o app decide pela cena)
        "layoutAuto": True,           # fase E: usar o layout sugerido pela análise da cena (False = sempre foco)
    },
    "audio": {
        # Clutch Studio (Etapa 3a): faixas do OBS — voz (microfone) e jogo separados
        "faixas": "auto",             # auto = descobre sozinho | manual = usa os números abaixo | misturado = ignora
        "faixaVoz": 2,                # padrão do OBS do usuário: 1 = mistura, 2 = microfone, 3 = jogo
        "faixaJogo": 3,
        # Etapa 7: áudio final — volume igualado (loudnorm, padrão do YouTube) e rádio do jogo
        "normalizar": True,
        "radio": "normal",            # normal | abaixar | silenciar (trechos com música de rádio no som do jogo)
    },
    "musica": {
        # Clutch Studio (Música, parte 1): música de fundo dos Shorts — desligada por padrão
        "ativa": False,
        "fonte": "pasta",             # pasta = músicas de uma pasta do PC | youtube = baixa o áudio de um link
        "pasta": "",                  # vazio = <pastaBase>/_musicas (onde também caem os downloads)
        "escolha": "aleatoria",       # aleatoria = sorteia uma por Short | fixa = sempre `arquivo`
        "arquivo": "",
        "volume": 25,                 # % do volume da música por baixo da gameplay
        "abaixarNaFala": True,        # abaixa a música quando você fala (usa a faixa da voz)
        "volumeJogo": 100,            # % do som do jogo (0 = tira o som do jogo, inclusive a rádio do GTA)
        "sincronia": "auto",          # auto = o app decide | sempre = sincroniza com a batida | so_musica = só fundo
        "saidaShorts": True,          # gera a versão YouTube Shorts COM música + youtube.txt
        "saidaSemMusica": True,       # gera a versão TikTok/Reels SEM música e sem texto
    },
    "ia": {
        # cada função de IA escolhe onde roda: nuvem (Claude pela assinatura) ou local (Ollama, GPU do usuário)
        "texto": "local",             # Clutch Studio: Ollama por padrão (nuvem = Claude, opcional e desligada)
        "visao": "local",             # leitura da cena (layout) — barato de rodar local
        "modelo": "sonnet",           # nuvem = Claude: sonnet (padrão) | haiku (mais rápido) | opus (mais caprichado)
        "modeloLocal": "gemma4:12b",  # local: modelo de texto no Ollama
        "visaoModeloLocal": "qwen3-vl:8b",
        "ollamaUrl": "http://127.0.0.1:11434",
    },
    "chaves": {
        "openai": "",                 # legado da versão antiga: não é mais usada (fica só para mascarar chaves antigas)
    },
    "motor": {
        "python": "",                 # python.exe do venv com OpenCV (vazio = detecção automática)
    },
    "publicacao": {
        "modo": "nenhuma",            # nenhuma = só gerar | agora = sobe ao cortar (até a cota) | fila = aos poucos
        "porDia": 5,                  # publica até N por dia (1 upload = 1.600 de 10.000 unidades → máx. 6)
        "horaPrimeiroPost": "06:00",  # publishAt do 1º Short do lote (amanhã)
        "intervaloHoras": 3,
        "categoria": "20",            # Clutch Studio: 20 = Jogos (no app original era 27 = Educação)
        "pastaOrganizada": True,      # Etapa 9: <base>/<jogo>/AAAA-MM-DD_tema/ com vídeos + textos por plataforma
    },
    "youtube": {
        "clientId": "",
        "clientSecret": "",
        "tokens": None,
    },
    "rotina": {
        "ativa": False,               # roda sozinho todo dia (com o app aberto)
        "hora": "19:00",              # cron do template = 19h
        "_ultimoDia": "",
    },
    "avancado": {
        "pastaBase": TRABALHO_PADRAO,
        "cookies": "",                # cookies.txt do yt-dlp (vazio = procura na pasta de trabalho)
        "retencaoDias": 0,
        # o yt-dlp quebra sozinho quando o YouTube muda: o app olha 1x por dia se saiu versao nova
        "verificarAtualizacoes": True,
    },
}

CHAVES_SECRETAS = [("chaves", "openai"), ("youtube", "clientSecret")]
CAMPOS_CAMINHO = [("motor", "python"), ("avancado", "pastaBase"), ("avancado", "cookies"), ("musica", "pasta")]


def _merge(base, extra):
    saida = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(saida.get(k), dict):
            saida[k] = _merge(saida[k], v)
        else:
            saida[k] = v
    return saida


def _normalizar(valor):
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, dict):
        return {k: _normalizar(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_normalizar(v) for v in valor]
    return valor


def _slug(nome):
    t = unicodedata.normalize("NFD", str(nome or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:30]
    return t or "canal"


def _escrever_json(caminho, dados):
    import time
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    for tentativa in range(5):   # Windows: replace falha se outro processo está lendo o arquivo
        try:
            os.replace(tmp, caminho)
            return
        except PermissionError:
            if tentativa == 4:
                raise
            time.sleep(0.05 * (tentativa + 1))


def _ler_canal(cid):
    """(dados, leitura_ok). Arquivo inexistente = ({}, True); falha de leitura = ({}, False)."""
    import time
    caminho = _arquivo_canal(cid)
    if not os.path.exists(caminho):
        return {}, True
    ultimo = None
    for tentativa in range(4):
        try:
            with open(caminho, encoding="utf-8") as f:
                dados = json.load(f)
            return (dados if isinstance(dados, dict) else {}), isinstance(dados, dict)
        except (OSError, json.JSONDecodeError) as e:
            ultimo = e
            time.sleep(0.05 * (tentativa + 1))
    print(f"config: não consegui ler {os.path.basename(caminho)} ({ultimo}) — usando padrão SEM gravar")
    return {}, False


def _arquivo_canal(canal_id):
    return os.path.join(PASTA_CANAIS, canal_id + ".json")


def _ids():
    try:
        return sorted(n[:-5] for n in os.listdir(PASTA_CANAIS) if n.endswith(".json"))
    except OSError:
        return []


def _garantir_pasta():
    os.makedirs(PASTA_CANAIS, exist_ok=True)


def _hub():
    try:
        with open(ARQ_HUB, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def canal_ativo():
    """Id do canal ativo; None quando o hub está vazio (home sem canais)."""
    with _lock:
        _garantir_pasta()
        ids = _ids()
        if not ids:
            return None
        ativo = _hub().get("canalAtivo")
        if ativo in ids:
            return ativo
        _escrever_json(ARQ_HUB, {"canalAtivo": ids[0]})
        return ids[0]


# ------------------------------------------------------------ migração v1.0 → v1.1
def _migrar_v1(s):
    """Config da v1.0 (espelho do PERSONALIZE AQUI) → modelo do cliente. Sem perder nada."""
    canal = s.get("canal") or {}
    yt = s.get("youtube") or {}
    av = s.get("avancado") or {}
    antigo = any(k in canal for k in ("modoPodcast", "quantidadeCortes", "cortesPorBloco", "detectarRosto", "duracaoVideo")) \
        or any(k in yt for k in ("ativo", "uploadsPorDia", "horaPrimeiroPost", "intervaloHoras", "categoria")) \
        or any(k in av for k in ("agendador", "horaExecucao", "_ultimoDiaAgendado"))
    if not antigo:
        return False
    podcast = bool(canal.get("modoPodcast"))
    qtd = int(canal.get("quantidadeCortes") or 5)
    cortes = s.setdefault("cortes", {})
    cortes.setdefault("modo", "auto" if podcast else "fixo")
    cortes.setdefault("porVideo", 5 if podcast else qtd)
    cortes.setdefault("por10min", int(canal.get("cortesPorBloco") or 2))
    cortes.setdefault("rosto", bool(canal.get("detectarRosto", True)))
    pub = s.setdefault("publicacao", {})
    pub.setdefault("modo", "fila" if podcast else ("agora" if yt.get("ativo") else "nenhuma"))
    pub.setdefault("porDia", qtd if podcast else int(yt.get("uploadsPorDia") or 5))
    for k in ("horaPrimeiroPost", "intervaloHoras", "categoria"):
        if k in yt:
            pub.setdefault(k, yt[k])
    rot = s.setdefault("rotina", {})
    rot.setdefault("ativa", bool(av.get("agendador")))
    rot.setdefault("hora", av.get("horaExecucao") or "19:00")
    rot.setdefault("_ultimoDia", av.get("_ultimoDiaAgendado") or "")
    canal.setdefault("tipoVideoCanal", canal.get("duracaoVideo") or "qualquer")
    for k in ("modoPodcast", "quantidadeCortes", "cortesPorBloco", "detectarRosto", "duracaoVideo"):
        canal.pop(k, None)
    for k in ("ativo", "uploadsPorDia", "horaPrimeiroPost", "intervaloHoras", "categoria"):
        yt.pop(k, None)
    for k in ("agendador", "horaExecucao", "_ultimoDiaAgendado"):
        av.pop(k, None)
    return True


def _migrar_v2(s):
    """v1.1 → v1.2: canal com rotina ligada não pode parar esperando aprovação."""
    if int(s.get("_versaoConfig") or 0) >= 2:
        return False
    if "selecao" not in s:
        s["selecao"] = {}
        if (s.get("rotina") or {}).get("ativa"):
            s["selecao"]["modo"] = "automatico"
    s["_versaoConfig"] = 2
    return True


def _ler_json_lista(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def resumo_pasta(base):
    """(Shorts prontos, execuções, vídeos na fila de entrada, Shorts no estoque)."""
    shorts = execucoes = 0
    try:
        for nome in os.listdir(base):
            pasta = os.path.join(base, nome)
            if os.path.isdir(pasta) and os.path.exists(os.path.join(pasta, "checkpoint.json")):
                execucoes += 1
                shorts += sum(1 for a in os.listdir(pasta)
                              if a.startswith("final_short_") and a.endswith(".mp4"))
    except OSError:
        pass
    fila = len(_ler_json_lista(os.path.join(base, "fila_videos.json")))
    estoque = sum(1 for p in _ler_json_lista(os.path.join(base, "fila_posts.json"))
                  if (p or {}).get("status", "aguardando") == "aguardando")
    return shorts, execucoes, fila, estoque


def precisa_nuvem(cfg):
    """O Claude (assinatura) só é OBRIGATÓRIO se alguma função de IA estiver na nuvem.
    Com tudo no PC (Ollama + Whisper local) o app roda sem ele."""
    ia = cfg.get("ia") or {}
    if str(ia.get("texto") or "nuvem") != "local" and (cfg.get("selecao") or {}).get("usarIa", True):
        return True
    return str(ia.get("visao") or "local") != "local"


def _tem_claude():
    from . import ia   # import tardio: ia -> estado não pode importar config no topo
    return bool(ia.exe_claude())


def pronto(cfg):
    """Checklist dos "Primeiros passos" que só depende da config (o app junta com as deps)."""
    return {
        "perfil": bool(str(cfg["canal"].get("nicho") or "").strip()),
        "chave": _tem_claude(),
        "precisaNuvem": precisa_nuvem(cfg),
        "youtube": bool(((cfg.get("youtube") or {}).get("tokens") or {}).get("refresh_token")),
    }


def listar():
    """Resumo leve de cada canal (para os cards do hub)."""
    with _lock:
        _garantir_pasta()
        saida = []
        for cid in _ids():
            cfg = carregar(cid)
            shorts, execucoes, fila, estoque = resumo_pasta(cfg["avancado"].get("pastaBase") or "")
            p = pronto(cfg)
            saida.append({
                "id": cid,
                "nome": cfg["canal"].get("nome") or cid,
                "nicho": cfg["canal"].get("nicho") or "",
                "idioma": cfg["canal"].get("idioma") or "pt",
                "publicacao": cfg["publicacao"].get("modo") or "nenhuma",
                "cortesModo": cfg["cortes"].get("modo") or "fixo",
                "porVideo": int(cfg["cortes"].get("porVideo") or 5),
                "rotina": bool(cfg["rotina"].get("ativa")),
                "hora": cfg["rotina"].get("hora") or "19:00",
                "youtube": p["youtube"],
                "pronto": p["perfil"] and p["chave"],
                "shorts": shorts,
                "execucoes": execucoes,
                "fila": fila,
                "estoque": estoque,
            })
        return saida


def carregar(canal_id=None):
    with _lock:
        _garantir_pasta()
        cid = canal_id or canal_ativo()
        if not cid:
            cfg = _normalizar(json.loads(json.dumps(PADRAO)))
            cfg["_id"] = ""
            return cfg
        salvo, leitura_ok = _ler_canal(cid)
        # REGRA: só migra/persiste quando a leitura deu certo — uma leitura falha
        # (arquivo sendo trocado por outra instância, disco ocupado) NUNCA pode
        # virar um config vazio gravado por cima do real.
        if leitura_ok and salvo:
            migrou1 = _migrar_v1(salvo)
            migrou2 = _migrar_v2(salvo)
            if migrou1 or migrou2:
                try:
                    shutil.copyfile(_arquivo_canal(cid), _arquivo_canal(cid) + (".v1.bak" if migrou1 else ".v11.bak"))
                except OSError:
                    pass
                _escrever_json(_arquivo_canal(cid), salvo)
        cfg = _normalizar(_merge(PADRAO, salvo))
        # Clutch Studio: a nuvem agora é o Claude — canal antigo com gpt-4o/whisper-1 vira Claude/local na leitura
        if str(cfg["ia"].get("modelo") or "").lower() not in ("sonnet", "haiku", "opus"):
            cfg["ia"]["modelo"] = PADRAO["ia"]["modelo"]
        cfg["transcricao"]["modo"] = "local"
        cfg["_id"] = cid
        return cfg


def salvar(cfg):
    with _lock:
        cid = cfg.get("_id") or canal_ativo()
        if not cid:
            raise RuntimeError("nenhum canal para salvar — crie um canal primeiro")
        dados = {k: v for k, v in cfg.items() if not str(k).startswith("_")}
        dados["_versaoConfig"] = 2
        _escrever_json(_arquivo_canal(cid), dados)


def _int(v, padrao, minimo, maximo):
    try:
        return max(minimo, min(maximo, int(v)))
    except (TypeError, ValueError):
        return padrao


def atualizar(parcial, canal_id=None):
    """Merge do que veio da UI por cima do salvo. Campos secretos vazios ("")
    significam 'manter o atual' (a UI nunca recebe o valor real de volta)."""
    with _lock:
        atual = carregar(canal_id)
        if not atual.get("_id"):
            raise RuntimeError("nenhum canal selecionado")
        parcial = _normalizar(parcial)
        novo = _merge(atual, parcial)
        for secao, campo in CAMPOS_CAMINHO:
            v = str(novo.get(secao, {}).get(campo) or "")
            novo[secao][campo] = v.strip("\"'")
        for secao, campo in CHAVES_SECRETAS:
            enviado = (parcial.get(secao) or {}).get(campo)
            if enviado is not None and str(enviado).strip() == "":
                novo[secao][campo] = atual[secao][campo]
        if "youtube" in parcial:   # tokens nunca vêm da UI
            novo["youtube"]["tokens"] = atual["youtube"]["tokens"]
        c = novo["cortes"]
        c["modo"] = c.get("modo") if c.get("modo") in MODOS_CORTES else "fixo"
        c["porVideo"] = _int(c.get("porVideo"), 5, 1, 40)
        c["por10min"] = _int(c.get("por10min"), 2, 1, 10)
        c["rosto"] = bool(c.get("rosto", True))
        c["render"] = c.get("render") if c.get("render") in ("rapido", "qualidade") else "rapido"
        c["tirarSilencios"] = bool(c.get("tirarSilencios", False))
        c["zoomEnfase"] = bool(c.get("zoomEnfase", False))
        c["zoomForca"] = _int(c.get("zoomForca"), 10, 5, 15)
        mc = novo.setdefault("marca", {})
        mc["ativa"] = bool(mc.get("ativa", False))
        mc["texto"] = str(mc.get("texto") or "")[:40]
        mc["logo"] = str(mc.get("logo") or "").strip()[:400]
        mc["posicao"] = mc.get("posicao") if mc.get("posicao") in ("te", "td", "be", "bd") else "te"
        mc["tamanho"] = _int(mc.get("tamanho"), 16, 8, 30)
        mc["opacidade"] = _int(mc.get("opacidade"), 70, 20, 100)
        ef = c.get("efeitos") if isinstance(c.get("efeitos"), dict) else {}
        c["efeitos"] = {k: bool(ef.get(k, False)) for k in ("barra", "loop", "sons", "flash")}
        cs = c.get("censura") if isinstance(c.get("censura"), dict) else {}
        mo = c.get("moldura") if isinstance(c.get("moldura"), dict) else {}
        c["moldura"] = {"tipo": mo.get("tipo") if mo.get("tipo") in ("nenhuma", "post", "noticia", "cartao") else "nenhuma",
                        "texto": str(mo.get("texto") or "")[:90]}
        vn = novo.setdefault("vinheta", {})
        for k in ("intro", "outro"):
            vn[k] = str(vn.get(k) or "").strip()[:400]
        c["censura"] = {"bip": bool(cs.get("bip", False)), "mascarar": bool(cs.get("mascarar", False)),
                        "desfocar": bool(cs.get("desfocar", False)), "extras": str(cs.get("extras") or "")[:600]}
        try:
            c["pausaMax"] = round(max(0.4, min(3.0, float(c.get("pausaMax") or 0.75))), 2)
        except (TypeError, ValueError):
            c["pausaMax"] = 0.75
        pl = c.get("plataformas")
        if isinstance(pl, str):
            pl = [x for x in pl.split(",") if x]
        c["plataformas"] = [x for x in ("shorts", "tiktok", "reels") if x in (pl or [])] or ["shorts", "tiktok", "reels"]
        p = novo["publicacao"]
        p["modo"] = p.get("modo") if p.get("modo") in MODOS_PUBLICACAO else "nenhuma"
        p["porDia"] = _int(p.get("porDia"), 5, 1, 6)
        p["intervaloHoras"] = _int(p.get("intervaloHoras"), 3, 1, 12)
        p["pastaOrganizada"] = bool(p.get("pastaOrganizada", True))
        lg = novo["legenda"]
        lg["tamanho"] = _int(lg.get("tamanho"), 96, 24, 200)
        lg["contorno"] = _int(lg.get("contorno"), 8, 0, 30)
        lg["palavrasPorVez"] = _int(lg.get("palavrasPorVez"), 1, 1, 5)
        lg["maiusculas"] = bool(lg.get("maiusculas", False))
        lg["emojisNivel"] = lg.get("emojisNivel") if lg.get("emojisNivel") in ("sem", "poucos", "muitos")             else ("poucos" if lg.get("emojis") else "sem")
        lg["emojis"] = lg["emojisNivel"] != "sem"
        lg["posicao"] = lg.get("posicao") if lg.get("posicao") in ("baixo", "centro", "topo") else "baixo"
        lg["idioma"] = lg.get("idioma") if lg.get("idioma") in ("original", "en", "ambos") else "original"
        try:
            lg["ajuste"] = max(-12.0, min(12.0, float(lg.get("ajuste") or 0)))
        except (TypeError, ValueError):
            lg["ajuste"] = 0.0
        lg["fundo"] = bool(lg.get("fundo", False))
        lg["brilho"] = bool(lg.get("brilho", False))
        lg["fundoOpacidade"] = _int(lg.get("fundoOpacidade"), 60, 0, 100)
        lg["sombra"] = _int(lg.get("sombra"), 0, 0, 12)
        lg["fundoCor"] = lg.get("fundoCor") if re.match(r"^#[0-9a-fA-F]{6}$", str(lg.get("fundoCor") or "")) else "#000000"
        lg["fonte"] = lg.get("fonte") if lg.get("fonte") in ("Arial Black", "Impact", "Bahnschrift", "Segoe UI Black")             else "Arial Black"
        lg["corDestaque"] = lg.get("corDestaque") if re.match(r"^#[0-9a-fA-F]{6}$", str(lg.get("corDestaque") or "")) else ""
        lg["preset"] = str(lg.get("preset") or "classico")[:50]
        lg["meusPresets"] = {str(k)[:40]: v for k, v in (lg.get("meusPresets") or {}).items()
                             if isinstance(v, dict)} if isinstance(lg.get("meusPresets"), dict) else {}
        tt = novo.setdefault("textoTopo", {})
        tt["ativo"] = bool(tt.get("ativo", True))
        try:
            tt["segundos"] = max(1.0, min(6.0, float(tt.get("segundos", 2.0))))
        except (TypeError, ValueError):
            tt["segundos"] = 2.0
        au = novo.setdefault("audio", {})
        au["normalizar"] = bool(au.get("normalizar", True))
        au["radio"] = au.get("radio") if au.get("radio") in ("normal", "abaixar", "silenciar") else "normal"
        se = novo["selecao"]
        se["modo"] = se.get("modo") if se.get("modo") in ("aprovar", "automatico") else "aprovar"
        se["candidatosPorHora"] = _int(se.get("candidatosPorHora"), 22, 5, 60)
        se["duracaoMin"] = _int(se.get("duracaoMin"), 45, 15, 170)
        se["duracaoMax"] = max(se["duracaoMin"] + 10, _int(se.get("duracaoMax"), 75, 20, 180))
        se["usarIa"] = bool(se.get("usarIa", True))
        se["visaoMomentos"] = bool(se.get("visaoMomentos", True))
        se["focarAcao"] = bool(se.get("focarAcao", True))
        try:
            se["contextoAcao"] = max(1.0, min(5.0, float(se.get("contextoAcao", 2.5))))
        except (TypeError, ValueError):
            se["contextoAcao"] = 2.5
        try:
            se["pesoIa"] = max(0.0, min(1.0, float(se.get("pesoIa", 0.5))))
        except (TypeError, ValueError):
            se["pesoIa"] = 0.5
        pesos = se.get("pesos") if isinstance(se.get("pesos"), dict) else {}
        se["pesos"] = {g: (max(0.0, min(2.0, float(pesos.get(g, d)))) if str(pesos.get(g, d)).replace(".", "", 1).isdigit() else d)
                       for g, d in (("texto", 1.0), ("audio", 1.0), ("rosto", 0.7), ("cena", 0.4), ("jogo", 1.0))}
        au = novo["audio"]
        au["faixas"] = au.get("faixas") if au.get("faixas") in ("auto", "manual", "misturado") else "auto"
        au["faixaVoz"] = _int(au.get("faixaVoz"), 2, 1, 6)
        au["faixaJogo"] = _int(au.get("faixaJogo"), 3, 1, 6)
        mu = novo["musica"]
        mu["ativa"] = bool(mu.get("ativa", False))
        mu["fonte"] = mu.get("fonte") if mu.get("fonte") in ("pasta", "youtube") else "pasta"
        mu["escolha"] = mu.get("escolha") if mu.get("escolha") in ("aleatoria", "fixa") else "aleatoria"
        mu["arquivo"] = os.path.basename(str(mu.get("arquivo") or ""))
        mu["volume"] = _int(mu.get("volume"), 25, 0, 100)
        mu["volumeJogo"] = _int(mu.get("volumeJogo"), 100, 0, 100)
        mu["abaixarNaFala"] = bool(mu.get("abaixarNaFala", True))
        mu["sincronia"] = mu.get("sincronia") if mu.get("sincronia") in ("auto", "sempre", "so_musica") else "auto"
        mu["saidaShorts"] = bool(mu.get("saidaShorts", True))
        mu["saidaSemMusica"] = bool(mu.get("saidaSemMusica", True))
        tr = novo["transcricao"]
        tr["device"] = tr.get("device") if tr.get("device") in ("auto", "cuda", "cpu") else "auto"
        tr["modo"] = "local"     # Clutch Studio: não existe mais transcrição na nuvem
        ia = novo["ia"]
        if str(ia.get("modelo") or "").lower() not in ("sonnet", "haiku", "opus"):
            ia["modelo"] = PADRAO["ia"]["modelo"]   # ex.: gpt-4o de canais antigos → sonnet
        for f in ("texto", "visao"):
            ia[f] = ia.get(f) if ia.get(f) in ("nuvem", "local") else PADRAO["ia"][f]
        if not str(ia.get("ollamaUrl") or "").strip():
            ia["ollamaUrl"] = PADRAO["ia"]["ollamaUrl"]
        av = novo["avancado"]
        av["verificarAtualizacoes"] = bool(av.get("verificarAtualizacoes", True))
        lp = str(se.get("layoutPadrao") or "")
        if lp not in ("auto", "foco", "duplo", "jogo", "tela", "react", "inteiro", "centro", "dividido"):
            lp = "auto" if bool(se.get("layoutAuto", True)) else "foco"   # configs antigas: só tinham liga/desliga
        se["layoutPadrao"] = lp
        se["layoutAuto"] = lp == "auto"
        se["fraseCompleta"] = bool(se.get("fraseCompleta", True))
        lg["tirarVicios"] = bool(lg.get("tirarVicios", True))
        ed = novo.setdefault("edicao", {})
        ed["tipo"] = ed.get("tipo") if ed.get("tipo") in ("longo", "clipes") else "longo"
        ed["clipes"] = ed.get("clipes") if ed.get("clipes") in ("compilado", "limpar") else "limpar"
        refs = ed.get("referencias")
        if isinstance(refs, str):
            try:
                refs = json.loads(refs or "[]")
            except ValueError:
                refs = []
        ed["referencias"] = [{"url": str(r.get("url") or "").strip()[:400], "uso": r.get("uso") if r.get("uso") in ("estilo", "usar") else "estilo",
                              "medido": str(r.get("medido") or "")[:200]}
                             for r in (refs if isinstance(refs, list) else []) if isinstance(r, dict) and str(r.get("url") or "").strip()][:8]
        ed["descricao"] = str(ed.get("descricao") or "")[:2000]
        novo["canal"]["palavrasOuro"] = str(novo["canal"].get("palavrasOuro") or "")[:600]
        novo["canal"]["palavrasEvitar"] = str(novo["canal"].get("palavrasEvitar") or "")[:600]
        c2 = novo["canal"]
        c2["formato"] = c2.get("formato") if c2.get("formato") in ("9:16", "1:1", "4:5", "16:9") else "9:16"
        from . import perfis   # Clutch Studio (Etapa 2): jogo inexistente volta para o genérico
        c2["jogo"] = c2.get("jogo") if perfis.existe(c2.get("jogo")) else perfis.PADRAO_ID
        novo["avancado"]["retencaoDias"] = _int(novo["avancado"].get("retencaoDias"), 0, 0, 3650)
        if not str(novo["avancado"].get("pastaBase") or "").strip():
            novo["avancado"]["pastaBase"] = os.path.join(TRABALHO_PADRAO, novo["_id"])
        salvar(novo)
        return novo


def criar(nome):
    """Canal novo com config padrão e pasta de trabalho própria. Vira o ativo."""
    with _lock:
        _garantir_pasta()
        base = _slug(nome)
        cid = base
        n = 2
        while cid in _ids():
            cid = f"{base}-{n}"
            n += 1
        nome_limpo = str(nome or "").strip()
        for outro in _ids():
            dados, ok = _ler_canal(outro)
            if ok and str(((dados or {}).get("canal") or {}).get("nome") or "").strip().lower() == nome_limpo.lower():
                raise RuntimeError(f'já existe um canal chamado "{nome_limpo}" — use o botão Entrar nele')
        # canal novo começa ZERADO: o usuário preenche tudo (nada herdado de outro canal)
        cfg = json.loads(json.dumps(PADRAO))
        cfg["canal"]["nome"] = nome_limpo or cid
        cfg["canal"]["hashtags"] = ""
        cfg["avancado"]["pastaBase"] = os.path.join(TRABALHO_PADRAO, cid)
        _escrever_json(_arquivo_canal(cid), cfg)
        _escrever_json(ARQ_HUB, {"canalAtivo": cid})
        return cid


def selecionar(canal_id):
    with _lock:
        if canal_id not in _ids():
            raise RuntimeError("canal não existe: " + str(canal_id))
        _escrever_json(ARQ_HUB, {"canalAtivo": canal_id})


def excluir(canal_id):
    """Remove só a CONFIG do canal (a pasta de Shorts fica no disco)."""
    with _lock:
        ids = _ids()
        if canal_id not in ids:
            raise RuntimeError("canal não existe: " + str(canal_id))
        # não apaga de vez: guarda uma cópia .excluido-<data>.bak na pasta canais (dá para recuperar)
        os.replace(_arquivo_canal(canal_id),
                   _arquivo_canal(canal_id) + time.strftime(".excluido-%Y%m%d-%H%M%S.bak"))
        restantes = [i for i in ids if i != canal_id]
        _escrever_json(ARQ_HUB, {"canalAtivo": restantes[0] if restantes else ""})


def para_ui(cfg):
    """Cópia sem segredos: chaves viram máscara '•••1234' (ou '')."""
    copia = json.loads(json.dumps({k: v for k, v in cfg.items() if not str(k).startswith("_")}))
    for secao, campo in CHAVES_SECRETAS:
        valor = str(copia.get(secao, {}).get(campo) or "")
        copia[secao][campo] = ("•••" + valor[-4:]) if valor else ""
    yt = copia.get("youtube", {})
    yt["conectado"] = bool(((cfg.get("youtube") or {}).get("tokens") or {}).get("refresh_token"))
    yt.pop("tokens", None)
    copia["id"] = cfg.get("_id") or ""
    copia["pronto"] = pronto(cfg)
    return copia


def migrar_pasta_antiga():
    """Renomeia a pasta de trabalho antiga para ClutchStudio (mesmo disco = instantaneo, nada e copiado) e
    conserta os caminhos que apontavam para ela: canais/*.json e hub.json (pastaBase, cookies, motor.python)
    e o venv-cortes (pyvenv.cfg, activate e os .exe do Scripts, que guardam o caminho do python dentro).
    So roda no app de verdade, antes de abrir o servidor. Se algum arquivo estiver em uso, o Windows recusa o
    rename: nada muda e o app continua usando a pasta antiga. Devolve uma frase do que fez (ou "")."""
    global TRABALHO_PADRAO
    if not os.path.isdir(TRABALHO_ANTIGO) or os.path.exists(TRABALHO_NOVO):
        return ""
    try:
        os.rename(TRABALHO_ANTIGO, TRABALHO_NOVO)
    except OSError as e:
        return f"pasta antiga mantida (algum arquivo em uso: {e})"
    TRABALHO_PADRAO = TRABALHO_NOVO
    velho, novo = TRABALHO_ANTIGO, TRABALHO_NOVO
    barra = (velho.replace("\\", "/"), novo.replace("\\", "/"))

    def trocar_txt(caminho, pares):
        try:
            with open(caminho, encoding="utf-8") as f:
                t = f.read()
            t2 = t
            for a, b in pares:
                t2 = t2.replace(a, b)
            if t2 != t:
                with open(caminho, "w", encoding="utf-8") as f:
                    f.write(t2)
        except (OSError, UnicodeDecodeError):
            pass

    # no JSON o caminho aparece com a barra escapada
    pares_json = [(json.dumps(velho)[1:-1], json.dumps(novo)[1:-1]), barra]
    arquivos = [ARQ_HUB]
    if os.path.isdir(PASTA_CANAIS):
        arquivos += [os.path.join(PASTA_CANAIS, n) for n in os.listdir(PASTA_CANAIS) if n.endswith(".json")]
    for arq in arquivos:
        if os.path.isfile(arq):
            trocar_txt(arq, pares_json)
    venv = os.path.join(novo, "venv-cortes")
    trocar_txt(os.path.join(venv, "pyvenv.cfg"), [(velho, novo)])
    scripts = os.path.join(venv, "Scripts")
    if os.path.isdir(scripts):
        for n in os.listdir(scripts):
            c = os.path.join(scripts, n)
            low = n.lower()
            if low.startswith("activate"):
                trocar_txt(c, [(velho, novo), barra])
            elif low.endswith(".exe") and low not in ("python.exe", "pythonw.exe"):
                # lancadores do pip: "#!<venv>\Scripts\python.exe" antes do zip — trocar o tamanho nao estraga
                try:
                    with open(c, "rb") as f:
                        b = f.read()
                    alvo = b"#!" + velho.encode("utf-8")
                    if alvo in b:
                        with open(c, "wb") as f:
                            f.write(b.replace(alvo, b"#!" + novo.encode("utf-8")))
                except OSError:
                    pass
    return f"pasta de trabalho renomeada para {novo}"
