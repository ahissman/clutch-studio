# -*- coding: utf-8 -*-
"""Música dos Shorts (GameClipOS — adianta parte das Etapas 7 e 9).

Parte 1 (este arquivo): de ONDE vem a música e a lista de músicas disponíveis.
  - fonte "pasta":   as músicas de uma pasta do PC (vazio = a pasta de músicas do app)
  - fonte "youtube": o usuário cola um link; o yt-dlp baixa SÓ o áudio para a pasta de músicas do app
As opções de mixagem (volume, abaixar na fala, volume do jogo, sincronia, saídas) ficam na config
`musica` e são usadas pela Parte 2 (render) e pela Parte 3 (batida).

Direitos autorais: música famosa num Short pode levar reivindicação (Content ID) — num Short de mais de
1 minuto isso BLOQUEIA o vídeo. Por isso a interface sempre avisa. Só stdlib."""
import os
import random
import re
import subprocess

from . import config, faixas, proc

EXTENSOES = (".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac", ".webm")
FONTES = ("pasta", "youtube")
ESCOLHAS = ("aleatoria", "fixa")
SINCRONIAS = ("auto", "sempre", "so_musica")
RE_LINK_YT = re.compile(r"^https?://(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", re.I)


def pasta_app(cfg=None):
    """Pasta de músicas do app (onde caem os downloads do YouTube): <pastaBase>/_musicas."""
    base = ((cfg or {}).get("avancado") or {}).get("pastaBase") or config.TRABALHO_PADRAO
    p = os.path.join(base, "_musicas")
    os.makedirs(p, exist_ok=True)
    return p


def pasta_da_fonte(cfg):
    m = (cfg or {}).get("musica") or {}
    if m.get("fonte") == "pasta" and str(m.get("pasta") or "").strip():
        return str(m["pasta"]).strip().strip("\"'")
    return pasta_app(cfg)


def duracao(caminho):
    try:
        return round(float(proc.duracao_midia(caminho) or 0), 1)
    except Exception:
        return 0.0


def listar(cfg):
    """Músicas da pasta escolhida: [{nome, caminho, duracao, tamanhoMB}] (ordem alfabética)."""
    pasta = pasta_da_fonte(cfg)
    saida = []
    if os.path.isdir(pasta):
        for nome in sorted(os.listdir(pasta), key=str.lower):
            caminho = os.path.join(pasta, nome)
            if os.path.isfile(caminho) and nome.lower().endswith(EXTENSOES):
                saida.append({"nome": nome, "caminho": caminho, "duracao": duracao(caminho),
                              "tamanhoMB": round(os.path.getsize(caminho) / 1048576, 1)})
    return {"pasta": pasta, "existe": os.path.isdir(pasta), "musicas": saida}


def caminho_seguro(cfg, nome):
    """Caminho de uma música da lista (só o nome, nunca um caminho de fora da pasta)."""
    nome = os.path.basename(str(nome or ""))
    caminho = os.path.join(pasta_da_fonte(cfg), nome)
    if not nome.lower().endswith(EXTENSOES) or not os.path.isfile(caminho):
        raise RuntimeError("música não encontrada: " + nome)
    return caminho


def baixar_link(cfg, link):
    """Baixa SÓ o áudio de um link do YouTube (m4a) para a pasta de músicas do app. Devolve o item da lista."""
    link = str(link or "").strip()
    if not RE_LINK_YT.match(link):
        raise RuntimeError("cole um link do YouTube (youtube.com/… ou youtu.be/…)")
    exe = proc.exe_ytdlp(cfg)
    if not exe:
        raise RuntimeError("yt-dlp não encontrado — use 'Instalar dependências'")
    pasta = pasta_app(cfg)
    marca = os.path.join(pasta, "_ultimo_download.txt")
    args = [exe, "--no-warnings", "--no-playlist", "-x", "--audio-format", "m4a", "--audio-quality", "0",
            "--restrict-filenames", "--max-filesize", "60M", "--match-filter", "duration < 900",
            "-o", os.path.join(pasta, "%(title).80s.%(ext)s"),
            "--print-to-file", "after_move:filepath", marca, link]
    cookies = proc.cookies_path(cfg)
    if cookies:
        args[1:1] = ["--cookies", cookies]
    try:
        r = subprocess.run(args, capture_output=True, timeout=600, creationflags=proc.FLAGS_SEM_JANELA)
    except subprocess.TimeoutExpired:
        raise RuntimeError("o download demorou demais (mais de 10 min)")
    caminho = ""
    try:
        with open(marca, encoding="utf-8", errors="replace") as f:
            linhas = [l.strip() for l in f if l.strip()]
        caminho = linhas[-1] if linhas else ""
        os.remove(marca)
    except OSError:
        pass
    if r.returncode != 0 or not caminho or not os.path.isfile(caminho):
        erro = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("não consegui baixar: " + ((erro[-1] if erro else "") or "o yt-dlp não gerou o arquivo")[:200]
                           + " (vídeo longo demais? o limite é 15 min)")
    nome = os.path.basename(caminho)
    return {"nome": nome, "caminho": caminho, "duracao": duracao(caminho),
            "tamanhoMB": round(os.path.getsize(caminho) / 1048576, 1)}


def escolher(cfg, semente=None):
    """A música que vai para um Short (Parte 2): a fixa escolhida ou uma aleatória da pasta. None = nenhuma."""
    m = (cfg or {}).get("musica") or {}
    if not m.get("ativa"):
        return None
    lista = listar(cfg)["musicas"]
    if not lista:
        return None
    if m.get("escolha") == "fixa" and m.get("arquivo"):
        for it in lista:
            if it["nome"] == os.path.basename(str(m["arquivo"])):
                return it
    return random.Random(semente).choice(lista)


# ------------------------------------------------------------------ Parte 2: mixagem e saídas
def _f(v):
    return f"{float(v):.3f}"


def mixar(cfg, pasta, vid, ini, fim, video_entrada, saida, musica_item, offset=0.0, log_arquivo=None):
    """Grava `saida` = imagem de `video_entrada` (copiada, sem re-render) + áudio novo:
       voz (faixa do microfone) + jogo (× volumeJogo) + música (× volume, abaixa quando você fala).
    Sem faixas separadas: áudio original + música (sem abaixar na fala — não dá para saber quem é a voz).
    `offset` = de que segundo da música começar (a Parte 3, sincronia, escolhe esse número)."""
    m = (cfg or {}).get("musica") or {}
    dur = max(1.0, float(fim) - float(ini))
    vol_m = max(0, min(100, int(m.get("volume", 25)))) / 100.0
    vol_j = max(0, min(100, int(m.get("volumeJogo", 100)))) / 100.0
    fx = faixas.ler(pasta, vid)
    separado = fx.get("modo") == "separado" and fx.get("voz") and fx.get("jogo")
    original = os.path.join(pasta, f"video_{vid}.mp4")
    if separado and not os.path.exists(original):
        separado = False                     # vídeo original já limpo: usa o áudio do próprio corte
    fmt = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    corte = f"atrim=start={_f(ini)}:end={_f(fim)},asetpts=PTS-STARTPTS,{fmt}"
    fade_out = max(0.0, dur - 1.5)
    musica = (f"[2:a]atrim=start={_f(offset)},asetpts=PTS-STARTPTS,{fmt},atrim=end={_f(dur)},"
              f"volume={_f(vol_m)},afade=t=in:d=0.4,afade=t=out:st={_f(fade_out)}:d=1.5[mus]")
    if separado:
        partes = [f"[1:a:{int(fx['voz']) - 1}]{corte},asplit=2[voz][vozsc]",
                  f"[1:a:{int(fx['jogo']) - 1}]{corte},volume={_f(vol_j)}[jogo]", musica]
        if m.get("abaixarNaFala", True):
            # sidechain: quando a SUA voz toca, a música desce ~10–15 dB (calibrado no clipe de 19/11: fala normal
            # rms 0,02–0,07 na faixa do microfone) e volta em ~0,5 s depois que você para
            partes.append("[mus][vozsc]sidechaincompress=threshold=0.01:ratio=3:level_sc=3:attack=20:release=450[musd]")
        else:
            partes.append("[vozsc]anullsink;[mus]anull[musd]")
        partes.append("[voz][jogo][musd]amix=inputs=3:normalize=0:duration=first,alimiter=limit=0.95[aout]")
        entradas = ["-i", video_entrada, "-i", original]
    else:
        partes = [f"[0:a:0]{fmt}[base]", musica,
                  "[base][mus]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95[aout]"]
        entradas = ["-i", video_entrada, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    args = (["ffmpeg", "-y", "-v", "error"] + entradas + ["-stream_loop", "-1", "-i", musica_item["caminho"],
            "-filter_complex", ";".join(partes), "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", _f(dur), "-movflags", "+faststart", saida])
    proc.rodar(args, log_arquivo=log_arquivo, timeout=1800)
    if not os.path.exists(saida) or os.path.getsize(saida) == 0:
        raise RuntimeError("o ffmpeg não gerou o Short com música")
    return {"separado": bool(separado), "abaixou": bool(separado and m.get("abaixarNaFala", True))}


def nome_sem_musica(vid, i):
    return f"tiktok_reels_{vid}_{i}.mp4"


def nome_youtube_txt(vid, i):
    return f"youtube_{vid}_{i}.txt"


def escrever_youtube_txt(cfg, pasta, vid, i, c, tags, musica_item, duracao_s, arquivo_final):
    """youtube_<id>_<N>.txt: título, descrição, hashtags e dicas para postar o Short COM música."""
    jogo = ""
    try:
        from . import perfis
        jogo = perfis.carregar(((cfg or {}).get("canal") or {}).get("jogo")).get("nome") or ""
    except Exception:
        pass
    hashtags = []
    for t in ["#shorts"] + [("#" + re.sub(r"[^\w]", "", jogo.lower())) if jogo and jogo != "Genérico" else ""] + \
            ["#" + re.sub(r"[^\w]", "", str(x).lower()) for x in (tags or [])]:
        if t and len(t) > 1 and t not in hashtags:
            hashtags.append(t)
    dicas = []
    if duracao_s > 60:
        dicas.append(f"⚠️ Este Short tem {int(duracao_s)} s. Se a música tiver direitos autorais, Shorts com mais de "
                     "1 minuto e reivindicação (Content ID) são BLOQUEADOS. Use uma música sem direitos ou corte para até 60 s.")
    else:
        dicas.append(f"✅ {int(duracao_s)} s — dentro de 1 minuto (mesmo com reivindicação de música, o Short não é bloqueado).")
    dicas += ["Se a música pedir crédito (NCS, Biblioteca de áudio do YouTube…), cole o crédito no fim da descrição.",
              "Poste no YouTube a versão COM música (este arquivo de vídeo); no TikTok/Reels use a versão SEM música "
              "e escolha uma música do próprio app (licenciada).",
              "Primeiro comentário fixado com uma pergunta ('vocês teriam fugido?') ajuda o engajamento."]
    texto = (f"ARQUIVO: {arquivo_final}\n"
             f"MÚSICA: {musica_item.get('nome') if musica_item else '(sem música)'}\n\n"
             f"TÍTULO:\n{(c.get('title') or '').strip()}\n\n"
             f"DESCRIÇÃO:\n{(c.get('hook') or '').strip()}\n{(c.get('description') or '').strip()}\n\n"
             f"HASHTAGS:\n{' '.join(hashtags[:8])}\n\n"
             "DICAS:\n" + "\n".join("- " + d for d in dicas) + "\n")
    caminho = os.path.join(pasta, nome_youtube_txt(vid, i))
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(texto)
    return caminho
