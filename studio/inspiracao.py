# -*- coding: utf-8 -*-
"""Vídeo de inspiração (Etapa 5 do redesenho).

Antes, o link de referência só era passado como TEXTO para a IA, que não assiste vídeo. Agora o app
baixa o vídeo (até 720p, só para medir), mede coisas reais com o ffmpeg e mostra o resultado:

  duração        — quanto tempo o vídeo tem
  formato        — em pé (9:16) ou deitado (16:9)
  ritmo          — quantas trocas de cena (cortes) por segundo, pelo filtro "scene" do ffmpeg
  pausas         — quanto do vídeo é silêncio (silencedetect)

Com isso sugere ajustes que o usuário aplica (ou não): duração dos cortes e "tirar silêncios" (jump cut).
O resumo medido vai junto com o link para a IA de texto ("Shorts de 28 s, troca de cena a cada 1,8 s…").
Cache em <pastaBase>/_inspiracao/<id>.json. Só stdlib (ffmpeg/ffprobe/yt-dlp por subprocess)."""
import json
import os
import re
import subprocess

from . import fila, proc, video

LIMIAR_CENA = 0.30          # 0–1: quanto a imagem precisa mudar para contar como um corte
SILENCIO_DB = -35           # abaixo disso (dB) é silêncio
SILENCIO_MIN = 0.4          # pausa mínima (s)
MAX_SEGUNDOS = 600          # mede no máximo os 10 primeiros minutos


def _pasta(cfg):
    p = os.path.join(cfg["avancado"]["pastaBase"], "_inspiracao")
    os.makedirs(p, exist_ok=True)
    return p


def _rodar(args, timeout=600):
    r = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=proc.FLAGS_SEM_JANELA)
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
        raise RuntimeError("não consegui baixar o vídeo de inspiração (link privado? cookies.txt vencido?) — "
                           + saida.strip()[-200:])
    return destino


def _tamanho(arq):
    cod, saida = _rodar(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0:s=x", arq], timeout=60)
    m = re.search(r"(\d+)x(\d+)", saida)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _cortes(arq, dur):
    cod, saida = _rodar(["ffmpeg", "-hide_banner", "-t", str(MAX_SEGUNDOS), "-i", arq, "-an",
                         "-vf", f"scale=320:-2,select='gt(scene\\,{LIMIAR_CENA})',showinfo", "-f", "null", "-"])
    return len(re.findall(r"pts_time:", saida))


def _silencio(arq, dur):
    cod, saida = _rodar(["ffmpeg", "-hide_banner", "-t", str(MAX_SEGUNDOS), "-i", arq, "-vn",
                         "-af", f"silencedetect=noise={SILENCIO_DB}dB:d={SILENCIO_MIN}", "-f", "null", "-"])
    total = sum(float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", saida))
    return min(1.0, total / dur) if dur else 0.0


def _texto_medido(m):
    partes = [f"{'Short' if m['vertical'] else 'vídeo deitado'} de {round(m['duracao'])} s"]
    if m["segPorCena"]:
        partes.append(f"troca de cena a cada {m['segPorCena']:.1f} s".replace(".", ","))
    partes.append("quase sem pausas" if m["silencioPct"] < 8 else f"{m['silencioPct']}% de pausas")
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
    rapido = (m["segPorCena"] and m["segPorCena"] < 2.5) or m["silencioPct"] < 8
    if rapido:
        s.append({"id": "jumpcut", "rotulo": "Tirar silêncios (jump cut)",
                  "explica": "ele é rápido: " + ("troca de cena a cada " + f"{m['segPorCena']:.1f}".replace(".", ",") + " s"
                                                 if m["segPorCena"] and m["segPorCena"] < 2.5 else "quase não tem pausa"),
                  "aplicar": {"tirarSilencios": True}})
    if m["segPorCena"] and m["segPorCena"] < 2.5:
        s.append({"id": "texto", "rotulo": "Escrever “cortes rápidos” no Como eu quero a edição",
                  "explica": "a IA passa a preferir trechos com muita ação", "aplicar": {"descricao": "cortes rápidos, sem enrolar"}})
    if not m["vertical"]:
        s.append({"id": "aviso", "rotulo": "Esse vídeo é deitado (16:9)",
                  "explica": "para Shorts, o ideal é um vídeo de inspiração em pé (9:16)", "aplicar": None})
    return s


def analisar(cfg, url, novo=False):
    vid = fila.extrair_id(url)
    pasta = _pasta(cfg)
    cache = os.path.join(pasta, f"{vid}.json")
    if not novo:
        try:
            with open(cache, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    arq = _baixar(cfg, vid, pasta)
    dur = proc.duracao_midia(arq)
    if dur <= 0:
        raise RuntimeError("o vídeo baixado está vazio ou quebrado")
    w, h = _tamanho(arq)
    cortes = _cortes(arq, dur)
    medido_dur = min(dur, MAX_SEGUNDOS)
    titulo = ""
    try:
        with open(os.path.join(pasta, f"{vid}.titulo.txt"), encoding="utf-8", errors="replace") as f:
            titulo = f.read().strip().splitlines()[0][:120]
    except (OSError, IndexError):
        pass
    m = {"id": vid, "url": url, "titulo": titulo, "duracao": round(dur, 1), "largura": w, "altura": h,
         "vertical": h > w, "cortes": cortes,
         "segPorCena": round(medido_dur / (cortes + 1), 1) if cortes else 0.0,
         "silencioPct": int(round(_silencio(arq, medido_dur) * 100))}
    m["resumo"] = _texto_medido(m)
    m["sugestoes"] = _sugestoes(m)
    try:
        os.remove(arq)          # só precisava medir — não guarda o vídeo dos outros
    except OSError:
        pass
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    return m
