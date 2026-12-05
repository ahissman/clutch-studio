# -*- coding: utf-8 -*-
"""Vídeo de inspiração (Etapa 5 do redesenho; "assistir" automático na Etapa G).

Antes, o link de referência só era passado como TEXTO para a IA, que não assiste vídeo. Agora o app
baixa o vídeo (até 720p, só para medir), mede coisas reais com o ffmpeg e mostra o resultado:

  duração        — quanto tempo o vídeo tem
  formato        — em pé (9:16) ou deitado (16:9)
  ritmo          — quantas trocas de cena (cortes) por segundo, pelo filtro "scene" do ffmpeg (decodifica na GPU)
  pausas         — quanto do vídeo é silêncio (silencedetect)
  gancho         — em quanto tempo acontece o 1º corte e a 1ª fala
  fala           — palavras por minuto e a 1ª frase (Whisper NO PC, só nos 3 primeiros minutos)
  cenas          — uma grade com as trocas de cena (imagem pequena, fica guardada para você ver)
  o que aparece  — legenda? texto no topo? zoom? emojis? — SÓ se a IA estiver ligada E o Ollama aberto

"Assistir" roda sozinho em segundo plano assim que o link é colado (estado "👀 assistindo…"), com cache:
o mesmo link nunca é assistido duas vezes. Se um corte estiver rodando, ele espera — o corte tem prioridade
na placa de vídeo. NUNCA aplica nada sozinho: só SUGERE, e o usuário clica em "Aplicar".
Cache em <pastaBase>/_inspiracao/<id>.json. Só stdlib (ffmpeg/ffprobe/yt-dlp/Whisper por subprocess)."""
import json
import os
import re
import subprocess
import threading
import time

from . import estado, fila, ia, proc, video

LIMIAR_CENA = 0.30          # 0–1: quanto a imagem precisa mudar para contar como um corte
SILENCIO_DB = -35           # abaixo disso (dB) é silêncio
SILENCIO_MIN = 0.4          # pausa mínima (s)
MAX_SEGUNDOS = 600          # mede no máximo os 10 primeiros minutos
FALA_SEGUNDOS = 180         # o Whisper ouve só os 3 primeiros minutos
VERSAO = 2                  # cache da versão 1 (só "Medir") é assistido de novo

_jobs = {}
_trava = threading.Lock()


def _pasta(cfg):
    p = os.path.join(cfg["avancado"]["pastaBase"], "_inspiracao")
    os.makedirs(p, exist_ok=True)
    return p


def _rodar(args, timeout=600, env=None):
    r = subprocess.run(args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, env=env,
                       creationflags=proc.FLAGS_SEM_JANELA)
    return r.returncode, (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")


def _baixar(cfg, vid, pasta):
    destino = os.path.join(pasta, f"{vid}.mp4")
    if os.path.exists(destino) and os.path.getsize(destino) > 0:
        return destino
    titulo_arq = os.path.join(pasta, f"{vid}.titulo.txt")
    args = video._ytdlp_base(cfg) + [
        "-f", "best[height<=720][ext=mp4]/bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]/b",
        "--merge-output-format", "mp4", "--print-to-file", "%(title)s", titulo_arq,
        "-o", destino, f"https://www.youtube.com/watch?v={vid}"]
    cod, saida = _rodar(args, timeout=900)
    if not (os.path.exists(destino) and os.path.getsize(destino) > 0):
        from . import baixar
        raise RuntimeError("vídeo de inspiração: " + baixar._erro_legivel(saida))
    return destino


def _tamanho(arq):
    cod, saida = _rodar(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0:s=x", arq], timeout=60)
    m = re.search(r"(\d+)x(\d+)", saida)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _tempos_cortes(arq):
    """Segundos de cada troca de cena. Tenta decodificar na placa (NVDEC) e cai para o processador."""
    filtro = "scale=320:-2,select='gt(scene\\," + str(LIMIAR_CENA) + ")',showinfo"
    for hw in (["-hwaccel", "cuda"], []):
        cod, saida = _rodar(["ffmpeg", "-nostdin", "-hide_banner", *hw, "-t", str(MAX_SEGUNDOS), "-i", arq, "-an",
                             "-vf", filtro, "-f", "null", "-"])
        if cod == 0:
            return [float(x) for x in re.findall(r"pts_time:([\d.]+)", saida)]
    return []


def _cortes(arq, dur):
    return len(_tempos_cortes(arq))


def _silencio(arq, dur):
    cod, saida = _rodar(["ffmpeg", "-nostdin", "-hide_banner", "-t", str(MAX_SEGUNDOS), "-i", arq, "-vn",
                         "-af", f"silencedetect=noise={SILENCIO_DB}dB:d={SILENCIO_MIN}", "-f", "null", "-"])
    total = sum(float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", saida))
    return min(1.0, total / dur) if dur else 0.0


def _grade(arq, tempos, dur, destino, vertical):
    """Grade 4×2 com 8 cenas (nas trocas de cena; se tiver poucas, espalhadas no vídeo) — JPEG pequeno."""
    pontos = list(tempos[:8])
    if len(pontos) < 8:
        extra = [dur * (k + 0.5) / 8 for k in range(8)]
        pontos = sorted(set(round(x, 2) for x in pontos + extra))[:8]
    pontos = [min(max(0.0, t + 0.15), max(0.0, dur - 0.1)) for t in pontos]
    larg = 160 if vertical else 240
    quadros = []
    for k, t in enumerate(pontos):
        q = destino + f".q{k}.jpg"
        _rodar(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", arq,
                "-frames:v", "1", "-vf", f"scale={larg}:-2", q], timeout=60)
        if os.path.isfile(q):
            quadros.append(q)
    if not quadros:
        return None
    entradas = []
    for q in quadros:
        entradas += ["-i", q]
    n = len(quadros)
    if n > 1:
        fc = ("".join(f"[{k}:v]" for k in range(n)) + f"xstack=inputs={n}:layout="
              + "|".join(_pos(k) for k in range(n)) + ":fill=black[v]")
    else:
        fc = "[0:v]null[v]"
    _rodar(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *entradas, "-filter_complex", fc,
            "-map", "[v]", "-frames:v", "1", "-q:v", "4", destino], timeout=60)
    for q in quadros:
        try:
            os.remove(q)
        except OSError:
            pass
    return destino if os.path.isfile(destino) else None


def _pos(k):
    """Posição do quadro k na grade 4 colunas × 2 linhas (sintaxe do xstack)."""
    col, lin = k % 4, k // 4
    x = "+".join(["w0"] * col) if col else "0"
    y = "h0" if lin else "0"
    return f"{x}_{y}"


def _ouvir(cfg, arq, pasta, vid):
    """Whisper LOCAL só nos primeiros FALA_SEGUNDOS. Devolve a lista de palavras [{word,start,end}] (ou [])."""
    from . import transcricao
    trab = os.path.join(pasta, f"_ouvir_{vid}")
    os.makedirs(trab, exist_ok=True)
    wav = os.path.join(trab, "clip_audio_insp_0.wav")
    try:
        cod, _ = _rodar(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-t", str(FALA_SEGUNDOS), "-i", arq,
                         "-vn", "-ar", "16000", "-ac", "1", wav], timeout=300)
        if cod != 0 or not os.path.isfile(wav):
            return []
        py = transcricao._python_local(cfg)
        idioma = str((cfg.get("canal") or {}).get("idioma") or "pt")
        motor = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "motor", "transcribe_local.py")
        _rodar([py, motor, "clipe", "insp", "0", idioma], timeout=1800, env=transcricao._env_local(cfg, trab))
        try:
            with open(os.path.join(trab, "words_insp_0.json"), encoding="utf-8") as f:
                return [w for w in (json.load(f).get("words") or []) if "start" in w and str(w.get("word") or "").strip()]
        except (OSError, ValueError):
            return []
    finally:
        for n in os.listdir(trab) if os.path.isdir(trab) else []:
            try:
                os.remove(os.path.join(trab, n))
            except OSError:
                pass
        try:
            os.rmdir(trab)
        except OSError:
            pass


def _fala(palavras, dur_ouvida):
    if not palavras:
        return {"palavrasPorMin": 0, "falaComecaEm": None, "primeiraFrase": ""}
    ini, fim = float(palavras[0]["start"]), float(palavras[-1]["end"])
    minutos = max(0.1, min(dur_ouvida, fim) - ini) / 60
    frase = []
    for w in palavras:
        frase.append(str(w["word"]).strip())
        if re.search(r"[.!?]$", frase[-1]) or len(frase) >= 14:
            break
    return {"palavrasPorMin": int(round(len(palavras) / minutos)), "falaComecaEm": round(ini, 1),
            "primeiraFrase": " ".join(frase)[:120]}


def _olhar(cfg, grade):
    """IA de visão (opcional): só com a chave 🤖 Usar IA ligada e o Ollama ABERTO no PC. Senão, pula."""
    if not grade or not ia.permitida(cfg):
        return None
    if ia.provedor(cfg, "visao") != "local" or not ia.ollama_vivo(cfg):
        return None
    sistema = ("Você olha uma grade com 8 cenas de um vídeo curto de gameplay e diz o ESTILO DE EDIÇÃO. "
               "Responda só JSON: {\"legenda\": bool (tem legenda grande da fala?), \"textoNoTopo\": bool "
               "(tem um título fixo no topo?), \"zoom\": bool (usa zoom/aproximação forte?), \"emojis\": bool, "
               "\"camera\": bool (aparece a câmera/rosto do jogador?), \"estilo\": \"frase curta em português\"}")
    try:
        with open(grade, "rb") as f:
            img = f.read()
        bruto, _ = ia.visao(cfg, sistema, "Como esse vídeo foi editado?", [img], json_saida=True, timeout=180)
        r = ia.extrair_json(bruto) or {}
        return {k: bool(r.get(k)) for k in ("legenda", "textoNoTopo", "zoom", "emojis", "camera")} | {
            "estilo": str(r.get("estilo") or "")[:120]}
    except Exception as e:  # noqa: BLE001 — opcional: nunca derruba o "assistir"
        estado.log(f"inspiração: a IA de visão não conseguiu olhar as cenas ({str(e)[:100]})", "aviso")
        return None


def _texto_medido(m):
    partes = [f"{'Short' if m['vertical'] else 'vídeo deitado'} de {round(m['duracao'])} s"]
    if m["segPorCena"]:
        partes.append(f"troca de cena a cada {m['segPorCena']:.1f} s".replace(".", ","))
    partes.append("quase sem pausas" if m["silencioPct"] < 8 else f"{m['silencioPct']}% de pausas")
    if m.get("palavrasPorMin"):
        partes.append(f"fala {m['palavrasPorMin']} palavras/min")
    if m.get("falaComecaEm") is not None and m.get("palavrasPorMin"):
        partes.append(f"começa a falar em {m['falaComecaEm']:.1f} s".replace(".", ","))
    v = m.get("visto") or {}
    tem = [n for k, n in (("legenda", "legenda"), ("textoNoTopo", "texto no topo"), ("zoom", "zoom"),
                          ("emojis", "emojis"), ("camera", "câmera")) if v.get(k)]
    if tem:
        partes.append("tem " + ", ".join(tem))
    return ", ".join(partes)


def _sugestoes(m):
    """O que o app sugere mudar para ficar parecido. Cada item tem `aplicar` (a UI aplica só se o usuário clicar)."""
    s = []
    d = m["duracao"]
    if m["vertical"] and 8 <= d <= 180:
        dmin, dmax = max(5, int(round(d * 0.8))), min(180, int(round(d * 1.2)))
        if dmax < dmin + 5:
            dmax = min(180, dmin + 5)
        s.append({"id": "duracao", "rotulo": f"Cortes de {dmin} a {dmax} s",
                  "explica": f"o vídeo de inspiração tem {round(d)} s", "aplicar": {"duracao": [dmin, dmax]}})
    rapido = (m["segPorCena"] and m["segPorCena"] < 2.5) or m["silencioPct"] < 8 or m.get("palavrasPorMin", 0) >= 170
    if rapido:
        motivo = ("troca de cena a cada " + f"{m['segPorCena']:.1f}".replace(".", ",") + " s"
                  if m["segPorCena"] and m["segPorCena"] < 2.5 else
                  f"fala rápida ({m['palavrasPorMin']} palavras/min)" if m.get("palavrasPorMin", 0) >= 170 else "quase não tem pausa")
        s.append({"id": "jumpcut", "rotulo": "Tirar silêncios (jump cut)", "explica": "ele é rápido: " + motivo,
                  "aplicar": {"tirarSilencios": True}})
    if m["segPorCena"] and m["segPorCena"] < 2.5:
        s.append({"id": "texto", "rotulo": "Escrever “cortes rápidos” no Como eu quero a edição",
                  "explica": "a escolha passa a preferir trechos com muita ação", "aplicar": {"descricao": "cortes rápidos, sem enrolar"}})
    gancho = [x for x in (m.get("primeiroCorte"), m.get("falaComecaEm") if m.get("palavrasPorMin") else None) if x is not None]
    if gancho and min(gancho) <= 1.0:
        s.append({"id": "gancho", "rotulo": "Começar direto na ação",
                  "explica": f"ele já prende em {min(gancho):.1f} s".replace(".", ","), "aplicar": {"descricao": "começar direto na ação"}})
    v = m.get("visto") or {}
    if v.get("legenda"):
        s.append({"id": "legenda", "rotulo": "Ligar a legenda", "explica": "ele usa legenda da fala", "aplicar": {"legenda": True}})
    if v.get("textoNoTopo"):
        s.append({"id": "topo", "rotulo": "Ligar o texto no topo", "explica": "ele tem um título fixo em cima",
                  "aplicar": {"textoTopo": True}})
    if v.get("zoom"):
        s.append({"id": "zoom", "rotulo": "Pedir zoom na hora da jogada", "explica": "ele aproxima nos momentos fortes",
                  "aplicar": {"descricao": "zoom na hora da jogada"}})
    if not m["vertical"]:
        s.append({"id": "aviso", "rotulo": "Esse vídeo é deitado (16:9)",
                  "explica": "para Shorts, o ideal é um vídeo de inspiração em pé (9:16)", "aplicar": None})
    return s


def _ler_cache(cache):
    try:
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def analisar(cfg, url, novo=False):
    """Medição rápida (sem fala nem visão) — o botão antigo "📏 Medir". O "assistir" faz isso e mais."""
    vid = fila.extrair_id(url)
    pasta = _pasta(cfg)
    cache = os.path.join(pasta, f"{vid}.json")
    if not novo:
        c = _ler_cache(cache)
        if c:
            return c
    return _medir_tudo(cfg, url, vid, pasta, {"fase": ""}, ouvir=False)


def _esperar_gpu(job):
    """O corte tem prioridade na placa de vídeo: enquanto ele roda, o "assistir" espera."""
    while estado.rodando() and not job.get("_cancelar"):
        job["fase"] = "esperando o corte terminar (ele tem prioridade na placa de vídeo)…"
        time.sleep(5)


def _medir_tudo(cfg, url, vid, pasta, job, ouvir=True):
    job["fase"] = "baixando (720p)…"
    arq = _baixar(cfg, vid, pasta)
    try:
        dur = proc.duracao_midia(arq)
        if dur <= 0:
            raise RuntimeError("o vídeo baixado está vazio ou quebrado")
        _esperar_gpu(job)
        job["fase"] = "medindo o ritmo e as pausas…"
        w, h = _tamanho(arq)
        tempos = _tempos_cortes(arq)
        medido_dur = min(dur, MAX_SEGUNDOS)
        titulo = ""
        try:
            with open(os.path.join(pasta, f"{vid}.titulo.txt"), encoding="utf-8", errors="replace") as f:
                titulo = f.read().strip().splitlines()[0][:120]
        except (OSError, IndexError):
            pass
        m = {"id": vid, "url": url, "titulo": titulo, "duracao": round(dur, 1), "largura": w, "altura": h,
             "vertical": h > w, "cortes": len(tempos),
             "segPorCena": round(medido_dur / (len(tempos) + 1), 1) if tempos else 0.0,
             "primeiroCorte": round(tempos[0], 1) if tempos else None,
             "silencioPct": int(round(_silencio(arq, medido_dur) * 100))}
        if ouvir:
            job["fase"] = "tirando as fotos das cenas…"
            grade = _grade(arq, tempos, dur, os.path.join(pasta, f"{vid}_cenas.jpg"), m["vertical"])
            m["grade"] = os.path.basename(grade) if grade else ""
            _esperar_gpu(job)
            job["fase"] = "ouvindo os 3 primeiros minutos (Whisper no seu PC)…"
            try:
                m.update(_fala(_ouvir(cfg, arq, pasta, vid), min(dur, FALA_SEGUNDOS)))
            except Exception as e:  # noqa: BLE001 — sem Whisper o resto continua valendo
                estado.log(f"inspiração: não consegui ouvir a fala ({str(e)[:100]})", "aviso")
            _esperar_gpu(job)
            if ia.permitida(cfg) and ia.provedor(cfg, "visao") == "local" and ia.ollama_vivo(cfg):
                job["fase"] = "olhando as cenas (IA de visão no seu PC)…"
            m["visto"] = _olhar(cfg, grade)
            m["versao"] = VERSAO
        m["resumo"] = _texto_medido(m)
        m["sugestoes"] = _sugestoes(m)
        with open(os.path.join(pasta, f"{vid}.json"), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
        return m
    finally:
        try:
            os.remove(arq)          # só precisava medir — não guarda o vídeo dos outros
        except OSError:
            pass


# ───────────────────────── "assistir" em segundo plano ─────────────────────────
def assistir(cfg, url, novo=False):
    """Começa (ou devolve) o "assistir" deste link. Resposta: {id, status: assistindo|pronto|erro, fase, ...}."""
    vid = fila.extrair_id(url)
    pasta = _pasta(cfg)
    if not novo:
        c = _ler_cache(os.path.join(pasta, f"{vid}.json"))
        if c and c.get("versao") == VERSAO:
            return {"id": vid, "status": "pronto", **c}
    with _trava:
        job = _jobs.get(vid)
        if job and job["status"] == "assistindo":
            return _publico(job)
        job = {"id": vid, "status": "assistindo", "fase": "na fila…", "erro": ""}
        _jobs[vid] = job
    threading.Thread(target=_rodar_job, args=(cfg, url, vid, pasta, job), daemon=True).start()
    return _publico(job)


def _rodar_job(cfg, url, vid, pasta, job):
    try:
        m = _medir_tudo(cfg, url, vid, pasta, job, ouvir=True)
        job.update(status="pronto", fase="pronto", resultado=m)
    except Exception as e:  # noqa: BLE001 — erro vira mensagem na tela
        job.update(status="erro", erro=str(e)[:300])


def _publico(job):
    out = {k: v for k, v in job.items() if not k.startswith("_") and k != "resultado"}
    if job.get("resultado"):
        out.update(job["resultado"])
    return out


def estado_assistir(cfg, url):
    vid = fila.extrair_id(url)
    job = _jobs.get(vid)
    if job:
        return _publico(job)
    c = _ler_cache(os.path.join(_pasta(cfg), f"{vid}.json"))
    if c and c.get("versao") == VERSAO:
        return {"id": vid, "status": "pronto", **c}
    return {"id": vid, "status": "nada"}


def caminho_grade(cfg, nome):
    nome = os.path.basename(str(nome or ""))
    if not re.fullmatch(r"[\w-]+_cenas\.jpg", nome):
        raise RuntimeError("imagem inválida")
    return os.path.join(_pasta(cfg), nome)
