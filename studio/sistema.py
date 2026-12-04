# -*- coding: utf-8 -*-
"""Overhaul 8: checagem do sistema (com o conserto de cada item) e armazenamento da pasta de trabalho.

- `checar(cfg)`: lista de itens {id, nome, estado: ok|aviso|erro, detalhe, conserto}. `conserto` diz à tela
  o que oferecer: {"acao": "instalar-deps" | "ligar-ollama" | "armazenamento" | "ia", "rotulo"} ou {"texto"}.
- `armazenamento(cfg)`: espaço do disco + quanto cada execução ocupa (Shorts prontos x temporários). Um vídeo
  ligado por hardlink ao original conta como "compartilhado" (não ocupa espaço extra nem libera ao apagar).
- `limpar_temporarios(cfg, rodando_em)`: apaga só os temporários das execuções CONCLUÍDAS. Shorts prontos,
  miniaturas, textos, checkpoint, projetos aguardando aprovação e a execução em andamento nunca são tocados."""
import os
import shutil
import threading
import time

from . import config, encoder, ia, instalar_deps, pipeline, proc

GB = 1024 ** 3
DISCO_ERRO_GB = 5       # abaixo disso um vídeo de 1 h pode não caber (download + áudios + render)
DISCO_AVISO_GB = 15

_cache = {"armaz": None, "t": 0.0}
_trava = threading.Lock()


def _item(id_, nome, estado, detalhe, conserto=None):
    return {"id": id_, "nome": nome, "estado": estado, "detalhe": detalhe, "conserto": conserto}


def _livre_gb(caminho):
    alvo = caminho
    while alvo and not os.path.exists(alvo):        # pasta ainda não criada: mede o disco dela mesmo assim
        pai = os.path.dirname(alvo)
        if pai == alvo:
            break
        alvo = pai
    try:
        u = shutil.disk_usage(alvo or ".")
        return u.free / GB, u.total / GB
    except OSError:
        return None, None


def checar(cfg):
    itens = []
    instalar = {"acao": "instalar-deps", "rotulo": "Instalar automaticamente"}

    itens.append(_item("ffmpeg", "FFmpeg (corta e junta o vídeo)",
                       "ok" if proc.tem_ffmpeg() else "erro",
                       "pronto" if proc.tem_ffmpeg() else "não encontrado — sem ele nada é cortado",
                       None if proc.tem_ffmpeg() else
                       {"texto": "Rode o 'Instalar Clutch Studio.bat' de novo (ele instala o FFmpeg) e reabra o app."}))

    py = proc.python_motor(cfg)
    itens.append(_item("motor", "Python do motor (enquadrar e renderizar)", "ok" if py else "erro",
                       "pronto" if py else "não instalado", None if py else instalar))

    yt = bool(proc.exe_ytdlp(cfg))
    itens.append(_item("ytdlp", "yt-dlp (baixar do YouTube)", "ok" if yt else "aviso",
                       "pronto" if yt else "não instalado — só arquivos do PC funcionam", None if yt else instalar))

    yunet = os.path.exists(os.path.join(config.RAIZ, "motor", "face_detection_yunet_2023mar.onnx"))
    itens.append(_item("yunet", "Modelo de rosto (facecam)", "ok" if yunet else "erro",
                       "pronto" if yunet else "arquivo do modelo sumiu da pasta motor/", None if yunet else instalar))

    if ((cfg.get("transcricao") or {}).get("modo") or "") == "local":
        w = instalar_deps.tem_whisper_local(cfg)
        itens.append(_item("whisper", "Transcrição no PC (Whisper)", "ok" if w else "erro",
                           "pronta" if w else "a transcrição está 'no meu PC', mas o Whisper não está instalado",
                           None if w else instalar))

    try:
        enc = encoder.estado_ui(cfg)
        if enc["nvenc"]:
            itens.append(_item("encoder", "Placa de vídeo (NVENC)", "ok", "renderiza pela placa — mais rápido"))
        else:
            itens.append(_item("encoder", "Placa de vídeo (NVENC)", "aviso",
                               "indisponível — usando o processador (funciona, só demora mais)"
                               + (f" · {enc['motivo']}" if enc.get("motivo") else ""),
                               {"texto": "Atualize o driver da NVIDIA e reabra o app. Enquanto isso o app usa o processador."}))
    except Exception as e:      # ffmpeg ausente etc. — o item do FFmpeg já explica
        itens.append(_item("encoder", "Placa de vídeo (NVENC)", "aviso", f"não deu para testar ({str(e)[:80]})"))

    for funcao, nome in (("texto", "IA que escolhe os momentos"), ("visao", "IA que olha as imagens")):
        ok, motivo = ia.disponivel(cfg, funcao)
        local = ia.provedor(cfg, funcao) == "local"
        onde = f"no PC ({ia.modelo_local(cfg, funcao)})" if local else "no Claude (assinatura)"
        conserto = None
        if not ok:
            if local and "não está respondendo" in motivo:
                conserto = {"acao": "ligar-ollama", "rotulo": "Ligar o Ollama"}
            else:
                conserto = {"acao": "ia", "rotulo": "Abrir Transcrição e IA"}
        itens.append(_item("ia-" + funcao, nome, "ok" if ok else "erro",
                           onde if ok else motivo, conserto))

    base = (cfg.get("avancado") or {}).get("pastaBase") or ""
    livre, total = _livre_gb(base)
    if livre is None:
        itens.append(_item("disco", "Espaço em disco", "aviso", "não consegui medir o disco da pasta de trabalho"))
    else:
        est = "erro" if livre < DISCO_ERRO_GB else "aviso" if livre < DISCO_AVISO_GB else "ok"
        itens.append(_item("disco", "Espaço em disco", est,
                           f"{livre:.0f} GB livres de {total:.0f} GB" +
                           (" — pode não caber um vídeo longo" if est != "ok" else ""),
                           None if est == "ok" else {"acao": "armazenamento", "rotulo": "Ver armazenamento"}))

    gravavel = False
    try:
        os.makedirs(base, exist_ok=True)
        teste = os.path.join(base, ".teste_escrita")
        with open(teste, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(teste)
        gravavel = True
    except OSError:
        pass
    itens.append(_item("pasta", "Pasta de trabalho", "ok" if gravavel else "erro",
                       base if gravavel else f"não consigo gravar em {base}",
                       None if gravavel else {"texto": "Escolha outra pasta em Programa › Avançado › Pasta de trabalho."}))

    resumo = {"erro": sum(1 for i in itens if i["estado"] == "erro"),
              "aviso": sum(1 for i in itens if i["estado"] == "aviso")}
    return {"itens": itens, "resumo": resumo, "em": time.time()}


# ------------------------------------------------------------------ armazenamento
def _tamanho(caminho):
    total = 0
    pilha = [caminho]
    while pilha:
        atual = pilha.pop()
        try:
            with os.scandir(atual) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            pilha.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            t = e.stat(follow_symlinks=False).st_size
                            if t > 1_000_000 and _tamanho_real(e.path)[1]:
                                continue    # hardlink (ex.: Short ligado na pasta de postar): já contado no outro nome
                            total += t
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def _eh_temporario(nome):
    return nome.startswith(pipeline.PADROES_BRUTOS) and not nome.startswith("final_short_")


def _tamanho_real(caminho):
    """(bytes, compartilhado): um hardlink (o vídeo do PC "ligado" na pasta, sem cópia) aponta para os mesmos dados
    do original — apagar esse nome não libera nada. os.stat (não o DirEntry): no Windows só ele traz st_nlink."""
    try:
        st = os.stat(caminho)
    except OSError:
        return 0, False
    return st.st_size, st.st_nlink > 1


def _eh_pronto(nome):
    return nome.startswith(("final_short_", "tiktok_reels_"))


def _pode_limpar(cp, caminho, rodando_em):
    if rodando_em and os.path.normcase(rodando_em) == os.path.normcase(caminho):
        return False, "rodando agora"
    if not cp.get("concluido"):
        proj = cp.get("projeto") or {}
        if proj.get("status") == "aguardando_aprovacao":
            return False, "aguardando a sua revisão"
        return False, "ainda não terminou (dá para continuar de onde parou)"
    return True, ""


def armazenamento(cfg, rodando_em=None, forcar=False):
    with _trava:
        if not forcar and _cache["armaz"] and time.time() - _cache["t"] < 60:
            return _cache["armaz"]
    base = (cfg.get("avancado") or {}).get("pastaBase") or ""
    livre, total = _livre_gb(base)
    execucoes, outros = [], []
    try:
        nomes = sorted(os.listdir(base), reverse=True)
    except OSError:
        nomes = []
    for nome in nomes:
        caminho = os.path.join(base, nome)
        if not os.path.isdir(caminho):
            continue
        cp = pipeline._ler_cp(caminho) if nome.lower() not in pipeline.WHITELIST_LIMPEZA else None
        if not cp:
            outros.append({"pasta": nome, "bytes": _tamanho(caminho)})
            continue
        prontos = temporarios = compartilhados = resto = 0
        try:
            with os.scandir(caminho) as it:
                for e in it:
                    try:
                        if not e.is_file(follow_symlinks=False):
                            resto += _tamanho(e.path) if e.is_dir(follow_symlinks=False) else 0
                            continue
                        t = e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
                    if _eh_pronto(e.name):
                        prontos += t
                    elif _eh_temporario(e.name):
                        t, comp = _tamanho_real(e.path)
                        if comp:
                            compartilhados += t      # mesmo arquivo do original: não ocupa espaço extra
                        else:
                            temporarios += t
                    else:
                        resto += t
        except OSError:
            pass
        pode, motivo = _pode_limpar(cp, caminho, rodando_em)
        execucoes.append({"pasta": nome, "titulo": cp.get("videoTitle") or cp.get("videoId") or nome,
                          "prontos": prontos, "temporarios": temporarios, "compartilhados": compartilhados,
                          "outros": resto, "bytes": prontos + temporarios + resto, "podeLimpar": pode and temporarios > 0,
                          "motivo": motivo})
    soma = lambda lista, k: sum(x.get(k, 0) for x in lista)
    saida = {
        "pastaBase": base,
        "disco": {"livreGB": round(livre, 1) if livre is not None else None,
                  "totalGB": round(total, 1) if total is not None else None},
        "total": soma(execucoes, "bytes") + soma(outros, "bytes"),
        "prontos": soma(execucoes, "prontos"),
        "temporarios": soma(execucoes, "temporarios"),
        "compartilhados": soma(execucoes, "compartilhados"),
        "liberavel": sum(x["temporarios"] for x in execucoes if x["podeLimpar"]),
        "execucoes": sorted(execucoes, key=lambda x: -x["bytes"]),
        "outros": sorted(outros, key=lambda x: -x["bytes"]),
    }
    with _trava:
        _cache["armaz"], _cache["t"] = saida, time.time()
    return saida


def limpar_temporarios(cfg, rodando_em=None, pasta=None):
    """Apaga os temporários das execuções concluídas (ou só de `pasta`). Devolve quanto liberou."""
    base = (cfg.get("avancado") or {}).get("pastaBase") or ""
    alvos = [os.path.basename(str(pasta))] if pasta else os.listdir(base) if os.path.isdir(base) else []
    liberado = arquivos = execs = 0
    pulados = []
    for nome in alvos:
        caminho = os.path.join(base, nome)
        if not os.path.isdir(caminho) or nome.lower() in pipeline.WHITELIST_LIMPEZA:
            continue
        cp = pipeline._ler_cp(caminho)
        if not cp:
            continue
        pode, motivo = _pode_limpar(cp, caminho, rodando_em)
        if not pode:
            pulados.append({"pasta": nome, "motivo": motivo})
            continue
        antes = 0
        try:
            for n in os.listdir(caminho):
                if _eh_temporario(n):
                    t, comp = _tamanho_real(os.path.join(caminho, n))
                    antes += 0 if comp else t
        except OSError:
            pass
        n = pipeline._limpar_brutos(caminho, cp)
        if n:
            arquivos += n
            execs += 1
            liberado += antes
    with _trava:
        _cache["armaz"] = None
    return {"liberadoBytes": liberado, "arquivos": arquivos, "execucoes": execs, "pulados": pulados}
