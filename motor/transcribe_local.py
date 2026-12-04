# -*- coding: utf-8 -*-
"""Transcrição LOCAL (grátis, sem API) com faster-whisper — porte do script do produto
"Cortes Automáticos YT Shorts" v1.12 para este app. Roda DENTRO do venv-cortes
(o app em si é stdlib pura e só chama este arquivo com o python do venv).

Diferença para o script do produto: a pasta de trabalho NÃO é fixa — vem das
variáveis de ambiente CORTES_BASE (pasta da execução, onde estão os áudios) e
CORTES_MODELOS (onde os modelos ficam guardados). CORTES_WHISPER_MODELO escolhe o
modelo (tiny/base/small/medium; padrão small).

REGRA DO PRODUTO: nunca dependa do stdout. O resultado sai por ARQUIVO, no MESMO
formato da resposta da API da OpenAI.

Modos:
  transcribe_local.py preparar
      Baixa o modelo. Sai com código 0 se ok.
  transcribe_local.py inteiro <videoId> [idioma]
      Transcreve audio_<videoId>_*.mp3 (em ordem, somando os tempos) e grava
      transcricao_<videoId>.json: { text, segments:[{start,end,text}], duration, language }
  transcribe_local.py clipe <videoId> <clipIndex> [idioma]
      Transcreve clip_audio_<videoId>_<clipIndex>.wav palavra a palavra e grava
      words_<videoId>_<clipIndex>.json: { text, words:[{word,start,end}] }

Progresso: progresso_whisper_<videoId>.txt na pasta — se o número anda, não travou.
"""
import glob
import json
import os
import sys

# Windows + GPU: as DLLs de CUDA vêm dos pacotes pip nvidia-* dentro do venv e o
# CTranslate2 não as acha sozinho ("cublas64_12.dll is not found"). Ele carrega por
# nome simples, então `os.add_dll_directory` NÃO basta — as pastas precisam entrar
# no PATH **deste processo** (não mexe no PATH do sistema) antes do import.
# sys.prefix (e não dirname(dirname(python.exe))): no venv o python fica em Scripts\,
# mas num Python instalado direto (python_path.txt do CortesAuto) ele fica na raiz e o
# dirname duplo subia uma pasta a mais — as DLLs nunca eram achadas.
_venv = sys.prefix
if os.name == "nt":
    _bins = glob.glob(os.path.join(_venv, "Lib", "site-packages", "nvidia", "*", "bin"))
    if _bins:
        os.environ["PATH"] = os.pathsep.join(_bins) + os.pathsep + os.environ.get("PATH", "")
        for _b in _bins:
            try:
                os.add_dll_directory(_b)
            except OSError:
                pass
elif sys.platform.startswith("linux"):
    # No Linux o LD_LIBRARY_PATH teria de estar pronto ANTES do processo subir; o jeito
    # que funciona de dentro do script é pré-carregar as .so em modo global (é o que o
    # PyTorch faz). Sem isso: "libcublas.so.12: cannot open shared object file".
    import ctypes
    for _so in sorted(glob.glob(os.path.join(_venv, "lib", "python3.*", "site-packages",
                                             "nvidia", "*", "lib", "*.so*"))):
        try:
            ctypes.CDLL(_so, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            pass

BASE = os.environ.get("CORTES_BASE") or os.getcwd()
MODELOS = os.environ.get("CORTES_MODELOS") or os.path.join(BASE, "modelos-whisper")
MODELO = os.environ.get("CORTES_WHISPER_MODELO", "small")
DEVICE = os.environ.get("CORTES_WHISPER_DEVICE", "auto").lower()   # auto | cuda | cpu


def _progresso(video_id, texto):
    try:
        with open(os.path.join(BASE, f"progresso_whisper_{video_id}.txt"), "w",
                  encoding="utf-8") as f:
            f.write(texto)
    except OSError:
        pass


def _falha(video_id, msg):
    if video_id:
        _progresso(video_id, "ERRO: " + msg)
    sys.exit("transcribe_local: " + msg)


def _carrega_modelo(video_id):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        _falha(video_id, "biblioteca faster-whisper nao instalada. Use o botao "
                         "'Instalar dependencias' do app (opcao Whisper local).")
    # GPU NVIDIA (float16) quando pedido/auto e as libs CUDA estiverem no venv; senão
    # int8 em CPU: leve (~1 GB de RAM no small) e roda em qualquer processador
    if DEVICE in ("auto", "cuda"):
        try:
            return WhisperModel(MODELO, device="cuda", compute_type="float16", download_root=MODELOS)
        except Exception as e:
            if DEVICE == "cuda":
                _falha(video_id, f"GPU pedida mas nao disponivel para o Whisper ({str(e)[:120]}). "
                                 "Instale a opcao 'usar placa NVIDIA' ou troque para CPU nas Configuracoes.")
            if video_id:
                _progresso(video_id, "GPU indisponivel para o Whisper - usando CPU")
    try:
        return WhisperModel(MODELO, device="cpu", compute_type="int8",
                            download_root=MODELOS)
    except Exception as e:  # sem internet na 1ª vez, disco cheio etc.
        _falha(video_id, f"nao consegui carregar/baixar o modelo '{MODELO}': {e}. "
                         "Confira internet e espaco em disco e rode de novo.")


def modo_preparar():
    os.makedirs(MODELOS, exist_ok=True)
    _carrega_modelo(None)
    print("MODELO_OK")


def modo_inteiro(video_id, idioma):
    blocos = sorted(glob.glob(os.path.join(BASE, f"audio_{video_id}_*.mp3")))
    if not blocos:
        _falha(video_id, f"nenhum bloco audio_{video_id}_*.mp3 em {BASE} "
                         "(o passo extrair audio rodou?)")
    _progresso(video_id, f"carregando modelo '{MODELO}'...")
    model = _carrega_modelo(video_id)

    segmentos, palavras, offset = [], [], 0.0
    lingua = None if idioma == "auto" else idioma     # "auto": o Whisper descobre no 1º bloco e mantém
    for b, mp3 in enumerate(blocos):
        _progresso(video_id, f"transcrevendo bloco {b + 1}/{len(blocos)} "
                             f"({offset / 60:.0f} min prontos)")
        # word_timestamps: as palavras alimentam o score de viralidade (ritmo, pausas, gancho)
        segs, info = model.transcribe(mp3, language=lingua, vad_filter=False, word_timestamps=True)
        if lingua is None:
            lingua = info.language or "pt"
            _progresso(video_id, f"idioma detectado: {lingua}")
        for s in segs:  # generator: transcreve de verdade aqui
            segmentos.append({"start": round(s.start + offset, 2),
                              "end": round(s.end + offset, 2),
                              "text": s.text})
            for w in (s.words or []):
                palavras.append({"word": w.word.strip(), "start": round(w.start + offset, 2),
                                 "end": round(w.end + offset, 2)})
            _progresso(video_id, f"bloco {b + 1}/{len(blocos)}: "
                                 f"{(offset + s.end) / 60:.1f} min transcritos")
        offset += float(info.duration or 0.0)

    saida = {"task": "transcribe", "language": lingua or idioma,
             "duration": round(offset, 2),
             "text": " ".join(s["text"].strip() for s in segmentos).strip(),
             "segments": segmentos, "words": palavras}
    with open(os.path.join(BASE, f"transcricao_{video_id}.json"), "w",
              encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False)
    _progresso(video_id, f"CONCLUIDO: {len(segmentos)} trechos, "
                         f"{offset / 60:.0f} min de audio")


def modo_clipe(video_id, clip_index, idioma):
    wav = os.path.join(BASE, f"clip_audio_{video_id}_{clip_index}.wav")
    if not os.path.exists(wav):
        _falha(video_id, f"clipe nao encontrado: {wav} (o passo da legenda rodou?)")
    _progresso(video_id, f"legenda do corte {clip_index}: carregando modelo...")
    model = _carrega_modelo(video_id)

    segs, _info = model.transcribe(wav, language=None if idioma == "auto" else idioma, vad_filter=False,
                                   word_timestamps=True)
    words, textos = [], []
    for s in segs:
        textos.append(s.text.strip())
        for w in (s.words or []):
            words.append({"word": w.word.strip(), "start": round(w.start, 2),
                          "end": round(w.end, 2)})
    # sem fala (trecho só música): words fica [] e a legenda sai vazia — igual à nuvem
    saida = {"task": "transcribe", "language": (_info.language if idioma == "auto" else idioma),
             "text": " ".join(textos), "words": words}
    with open(os.path.join(BASE, f"words_{video_id}_{clip_index}.json"), "w",
              encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False)
    _progresso(video_id, f"CONCLUIDO: legenda do corte {clip_index} "
                         f"({len(words)} palavras)")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    modo = sys.argv[1].lower().lstrip("-")
    if modo == "preparar":
        modo_preparar()
    elif modo == "inteiro":
        if len(sys.argv) < 3:
            sys.exit("uso: transcribe_local.py inteiro <videoId> [idioma]")
        modo_inteiro(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "pt")
    elif modo == "clipe":
        if len(sys.argv) < 4:
            sys.exit("uso: transcribe_local.py clipe <videoId> <clipIndex> [idioma]")
        modo_clipe(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "pt")
    else:
        sys.exit(f"modo desconhecido: {modo} (use preparar | inteiro | clipe)")


if __name__ == "__main__":
    main()
