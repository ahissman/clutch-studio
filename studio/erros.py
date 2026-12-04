# -*- coding: utf-8 -*-
"""Overhaul 8: troca a mensagem técnica de um erro por uma frase simples + o que fazer.

`explicar(texto)` devolve {"titulo", "fazer", "tecnico"} quando reconhece o erro, ou None
(aí a mensagem original continua valendo — muitas já são frases em português do próprio app)."""
import re

# (padrão, título curto, o que fazer) — a primeira regra que bater vale; as mais específicas primeiro.
_REGRAS = [
    (r"no space left|errno 28|winerror 112|disk full|espa[çc]o insuficiente",
     "O disco está cheio",
     "Abra Programa › Armazenamento e clique em 'Limpar temporários', ou libere espaço no disco e continue de onde parou."),
    (r"confirm you.?re not a bot|sign in to confirm",
     "O YouTube pediu login (checagem de robô)",
     "Gere o cookies.txt (explicado em Início › Preparar o computador) e continue de onde parou."),
    (r"age.?restricted|confirm your age|inappropriate for some users",
     "O vídeo tem restrição de idade",
     "Esse vídeo só baixa com o cookies.txt de uma conta adulta logada."),
    (r"private video|video is private|v[íi]deo privado",
     "O vídeo é privado",
     "Deixe o vídeo como público ou não listado no YouTube, ou use o arquivo do PC."),
    (r"not (made )?available in your country|geo.?restrict|blocked it in your country",
     "O vídeo está bloqueado no seu país",
     "Use o arquivo do PC (a gravação original) em vez do link."),
    (r"video unavailable|has been removed|been terminated|video.{0,40}does not exist",
     "O vídeo não existe mais no YouTube",
     "Confira o link ou use a gravação do PC."),
    (r"members.?only|join this channel",
     "O vídeo é só para membros do canal",
     "Use a gravação do PC."),
    (r"unsupported url|is not a valid url|link inv[áa]lido|n[ãa]o reconheci o link",
     "Esse link não é de um vídeo",
     "Cole o link de um vídeo do YouTube (youtube.com/watch?v=… ou youtu.be/…)."),
    (r"\bhttp error 429\b|too many requests",
     "O YouTube limitou os downloads por um tempo",
     "Espere uns 30 minutos ou use o cookies.txt, e continue de onde parou."),
    (r"getaddrinfo|name or service not known|failed to resolve|temporary failure in name resolution|"
     r"no route to host|network is unreachable|urlopen error|connection (reset|aborted)|winerror 1003[0-9]|"
     r"remote end closed",
     "Sem internet (ou a conexão caiu)",
     "Confira a internet e clique em 'Continuar de onde parou' — o que já ficou pronto não é refeito."),
    (r"read timed out|timed out|tempo esgotado|timeout",
     "Demorou demais e o app desistiu",
     "Tente de novo com 'Continuar de onde parou'. Se repetir, feche outros programas pesados."),
    (r"11434|ollama.{0,80}(refused|recusad|respond|offline|conex|connect)",
     "A IA do PC (Ollama) não respondeu",
     "Abra Programa › Checagem do sistema e clique em 'Ligar o Ollama', ou mude a função para o Claude."),
    (r"usage limit|rate limit|limite de uso|overloaded",
     "O Claude atingiu o limite do seu plano",
     "Espere o limite voltar ou mude a função para 'no meu PC (Ollama)' em Programa › Transcrição e IA."),
    (r"cuda out of memory|out of memory|memoryerror|cannot allocate|bad_alloc",
     "Faltou memória (RAM ou da placa de vídeo)",
     "Feche jogos e outros programas pesados e continue de onde parou."),
    (r"invalid data found|moov atom not found|could not find codec|corrupt",   # antes do FFmpeg: a mensagem cita "ffmpeg"
     "O arquivo de vídeo parece estar corrompido",
     "Se a gravação foi interrompida, tente remuxar no OBS (Arquivo › Remuxar gravações) e use o arquivo novo."),
    (r"nvenc|nvcuda|no capable devices found",
     "A placa de vídeo não conseguiu codificar",
     "O app já tenta de novo pelo processador. Se repetir, atualize o driver da NVIDIA."),
    (r"ff(mpeg|probe)(\.exe)?['\"]?:? ?(not found|n[ãa]o encontrado|is not recognized|n[ãa]o [ée] reconhecido)|"
     r"winerror 2\b[^\n]{0,80}ff(mpeg|probe)|ff(mpeg|probe)[^\n]{0,40}winerror 2\b",
     "O FFmpeg não foi encontrado",
     "Rode o 'Instalar Clutch Studio.bat' de novo (ele instala o FFmpeg) e abra o app."),
    (r"python do motor|venv-cortes|no module named '?(cv2|numpy|faster_whisper)",
     "Falta a parte pesada do app (Python do motor)",
     "Abra Início › Preparar o computador e clique em 'Instalar automaticamente'."),
    (r"winerror 32|being used by another process|permission denied|permissionerror|acesso negado",
     "Um arquivo está aberto em outro programa",
     "Feche o vídeo no player/editor (e o Explorer na pasta) e tente de novo."),
    (r"filenotfounderror|no such file|winerror 3\b",
     "Um arquivo sumiu no meio do caminho",
     "Confira se o vídeo ainda está na pasta (e se o HD externo está ligado) e tente de novo."),
]
_COMPILADAS = [(re.compile(p, re.I), t, f) for p, t, f in _REGRAS]


def explicar(texto):
    bruto = str(texto or "").strip()
    if not bruto:
        return None
    for rx, titulo, fazer in _COMPILADAS:
        if rx.search(bruto):
            return {"titulo": titulo, "fazer": fazer, "tecnico": bruto[:400]}
    return None


def frase(texto):
    """Uma linha só para avisos curtos (toast): 'Título — o que fazer.' ou o texto original."""
    e = explicar(texto)
    return f"{e['titulo']} — {e['fazer']}" if e else str(texto or "")
