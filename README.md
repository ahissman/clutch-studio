# Clutch Studio

App local (uso pessoal) que transforma **gravações de gameplay** (foco em GTA 6) em **Shorts 9:16** e
**compilados**, com legenda de gameplay, música na batida e textos prontos para YouTube, TikTok e Instagram.
Tudo roda no seu PC: Whisper local, Ollama (`gemma4:12b` texto, `qwen3-vl:8b` visão), OpenCV e ffmpeg (NVENC).

## Identidade

| | |
|---|---|
| nome | **Clutch Studio** |
| porta | **8480** |
| pasta de trabalho | **`C:\Users\Public\GameClipStudio`** (o nome da pasta ficou para os dados não mudarem de lugar) |
| atalho | **`Clutch Studio.bat`** |

## Como abrir

Duplo clique em **`Clutch Studio.bat`**. O servidor roda invisível e a janela abre sozinha; fechar a janela não
desliga nada. Para desligar: **"encerrar o app"** na tela inicial. Manual:

```
python app.py --no-browser --porta 8480
```

Instalação numa máquina nova: **`Instalar Clutch Studio.bat`** (uv + Python 3.12, ffmpeg, deno), depois, dentro do
app, **"Instalar dependências"** (cria `C:\Users\Public\GameClipStudio\venv-cortes` com OpenCV, numpy, yt-dlp e,
opcional, faster-whisper).

## O fluxo

```
vídeo (arquivo do PC ou link)  →  faixas do OBS (voz × jogo)  →  Whisper (só a voz)
→ sinais: voz (energia, risada, grito), jogo (impactos, explosões), imagem (agito, clarões), palavras-gatilho do jogo
→ candidatos (picos de ação mesmo sem fala, foco na ação, gancho)  →  IA ranqueia, IA de visão dá o tipo do momento
→ VOCÊ aprova (A), rejeita (R), ajusta (E)  [o app aprende com isso]
→ por Short: legenda (karaokê de gameplay + texto no topo) → render 9:16 com zoom que segue a ação (NVENC)
   → áudio (volume igualado, rádio do jogo abaixada) → música na batida → versões YouTube e TikTok/Reels
   → pasta organizada  <pasta base>\<jogo>\AAAA-MM-DD_tema\  com 3 títulos, descrição e hashtags por plataforma
→ YouTube: upload agendado / fila / rotina diária
```

## Abas

- **Cortar**: arquivo ou link → corta. Também **🎞️ Compilado** (veja abaixo). Painel do fluxo ao vivo, checkpoint/retomada.
- **Candidatos**: player de revisão, sparkline em 3 cores (voz, jogo, imagem), A/R/E e ← → para navegar,
  ✎ Ajustar (início/fim, layout, formato, câmera, título, gancho, **texto no topo**) com prévia 📱 9:16.
- **Histórico**: Shorts prontos; ▶ abrir, 📱 sem música, 📝 youtube.txt, **📂 postar** (pasta organizada), publicar.
- **Programação**: fila, cota e rotina diária.
- **Configurações**: perfil do jogo, IA (local/nuvem), seleção e **pesos** (com 🧠 sugestão pelo histórico),
  cortes e render, legenda (presets), texto no topo, áudio, música, publicação.

## O que cada etapa acrescentou

| etapa | o quê | onde |
|---|---|---|
| 1 | identidade própria (porta, pasta, nome) | `studio/__init__.py`, `config.py`, `.bat` |
| 2 | perfis de jogo (GTA 6 e outros): gatilhos, pesos por tipo, duração, foco | `perfis/*.json`, `studio/perfis.py` |
| 3 | score de gameplay: faixas do OBS, impactos do jogo, imagem, gatilhos, IA de visão | `studio/faixas.py`, `motor/analyze_*.py`, `studio/visao_momentos.py`, `studio/projeto.py` |
| 4 | cortes focados na ação (picos sem fala, contexto curto) | `studio/projeto.py` |
| 5 | layouts 9:16 de gameplay: inteira, zoom que segue a ação, dividida | `motor/movimento.py`, `motor/write_layout.py` |
| 6 | render rápido: NVENC com fallback x264, legenda no mesmo render | `studio/encoder.py` |
| 7 | legendas de gameplay (presets, destaque, emojis), texto no topo, loudnorm, rádio do jogo (experimental) | `studio/legenda.py`, `studio/audio_final.py`, `motor/radio.py` |
| 8 | compilados: temas, Top N, transições, Short ou vídeo longo 16:9 | `studio/compilado.py` |
| 9 | pasta organizada + 3 títulos, descrição, hashtags YouTube/TikTok/Instagram | `studio/publicar_textos.py` |
| 10 | histórico de decisões e sugestão de pesos | `studio/aprendizado.py` |
| música | música de fundo, abaixa quando você fala, drop no melhor momento | `studio/musica.py`, `motor/batida.py` |

Detalhes de cada etapa: `CHANGELOG.md`. Arquitetura: `docs/ARQUITETURA.md`.

## Compilados (aba Cortar → 🎞️ Compilado)

Junta momentos de um ou vários vídeos. **Tema** (engraçados, Top fails, Top ação, melhores da semana, sem tema)
pré-marca os momentos, escreve o título e põe uma faixa no começo; nos "Top N" cada momento ganha o número
(#5 … #1) e o melhor fecha. **Ordem** padrão: por nota, o melhor no final. **Transição**: corte seco, flash ou
escurecer (0,18 s, sem tirar as trocas da batida). **Formato**: Short até 60 s ou vídeo longo 16:9 até 15 min.

## Arquivos de trabalho (em `C:\Users\Public\GameClipStudio`)

- `AAAA-MM-DD_HHMMSS_<id>\`: um projeto por vídeo (candidatos, checkpoint, Shorts finais, logs).
- `<jogo>\AAAA-MM-DD_tema\`: pasta pronta para postar (hardlinks dos vídeos + textos).
- `historico_decisoes.json`: suas decisões (aprendizado).
- `venv-cortes\`: o motor pesado (Python 3.12 separado).

## Segredos

`canais/*.json` e `hub.json` guardam tokens do YouTube: estão no `.gitignore` e nunca vão para o git nem são
compartilhados. `cookies.txt` também é a sua sessão: nunca compartilhe.
