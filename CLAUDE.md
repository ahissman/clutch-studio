# Clutch Studio — instruções para o Claude

## Regras do usuário (obrigatórias)

- Responda sempre em **português do Brasil**, de forma simples. O usuário é iniciante: em cada etapa mostre um
  fluxo visual (setas), onde mudou (arquivo e o que é novo), como testar (botão, o que aparece), erros explicados
  de forma simples e 1 quiz de múltipla escolha no fim.
- **Interface**: o usuário aprovou o overhaul (prévia em `previa/index.html`, plano em `replica/plano.md`). Mudar o
  visual é permitido, mas as FUNÇÕES continuam: fluxo de aprovação (A aprova, R rejeita, E ajusta, ← → navegam),
  player de revisão, sparkline, checkpoint/retomada, fila, rotina diária e upload para o YouTube.
- **Código de outros apps (reelsaw, ClipForge, autoclipper, NeonClipping)**: o usuário liberou copiar código (projeto
  pessoal, uso só dele). Ao copiar: manter o aviso de licença/autor no topo do trecho, registrar a origem no
  CHANGELOG, e adaptar à arquitetura (stdlib no `studio/`, numpy/cv2 no `motor/`). reelsaw e NeonClipping são AGPL:
  se o app um dia for distribuído, vendido ou oferecido online a outras pessoas, o código todo teria de ser aberto
  sob AGPL — avisar o usuário antes disso. Mapa em `replica/recon.md`.
- **Mantenha a arquitetura**: `app.py` (servidor stdlib) + `studio/` + `motor/` + `web/`. O motor pesado roda no
  venv separado (`C:\Users\Public\GameClipStudio\venv-cortes`: numpy, cv2, faster-whisper; sem librosa/scipy).
- **Identidade**: nome **"Clutch Studio"** (sem "ClipOS" nem nomes de pessoas nos textos), porta **8480**, pasta de
  trabalho `C:\Users\Public\GameClipStudio` (o nome da pasta ficou para não mover os dados do usuário).
- **Nunca** mexa na pasta do app de origem (`..\ClipOS_Kenzo`) nem em `C:\Users\Public\CortesStudio`.
- **Não instale nada** sem mostrar o comando e o usuário aprovar.
- **Backup antes de cada mudança** (git commit). Uma etapa por vez: implementar → testar → mostrar → esperar OK.
- Segredos: `canais/*.json`, `hub.json`, `cookies.txt` estão no `.gitignore` — nunca commitar nem mostrar.
  `perfis/gta6.json` tem edições do próprio usuário: não fazer `git add` dele sem ele pedir.
- Commits: `git -c user.name="Clutch Studio" -c user.email="local@clutchstudio" commit`, adicionando arquivos
  específicos (nunca `git add -A`).

## Arquitetura

```
app.py                  servidor HTTP (stdlib) + rotas /api/*  · porta 8480
studio/                 lógica (stdlib, roda no Python do app)
  pipeline.py           orquestra: baixar → faixas → transcrever → sinais → candidatos → ranking → cortes
  projeto.py            candidatos, score (PESOS por grupo), decidir/ajustar (A/R/E)
  ranking.py            IA de texto ranqueia e escreve título/gancho/topo
  visao_momentos.py     IA de visão (qwen3-vl) dá o tipo do momento
  faixas.py             qual faixa do OBS é voz e qual é jogo
  layouts.py            layouts 9:16 (foco, jogo, react, inteiro, centro, dividido…) e formatos
  encoder.py            NVENC / x264 (um lugar só) + fallback
  legenda.py            .ass karaokê: presets, destaque, emojis, texto no topo
  audio_final.py        loudnorm + rádio do jogo (abaixar/silenciar) depois do render
  musica.py             música de fundo, sidechain na voz, sincronia com a batida, youtube.txt
  compilado.py          compilados (temas, Top N, transições, Short ou longo 16:9)
  publicar_textos.py    pasta <base>/<jogo>/AAAA-MM-DD_tema/ + 3 títulos/descrição/hashtags por plataforma
  aprendizado.py        historico_decisoes.json + sugestão de pesos
  perfis.py             perfis de jogo (perfis/*.json)
  ia.py                 Ollama local (gemma4:12b / qwen3-vl:8b) e Claude CLI como plano B · ia.permitida = chave 🤖 Usar IA
  config.py             padrões + validação da config do canal
  inspiracao.py         "assiste" vídeos de inspiração em 2º plano (ritmo, pausas, fala 3 min, cenas, visão opcional)
  previa.py             quadro do vídeo do usuário para a prévia da legenda (celular estilo Shorts)
  editor.py             editor manual: proxy 540p + forma de onda + EDL → render ffmpeg (pasta Editados/), fala/pausas
  cor.py                filtros de cor + vinheta (FilmCraft effects.rs) → tabela .cube (lut3d)
  animacao.py           pontos de animação (keyframes) + transições (FilmCraft) → expressões/xfade do ffmpeg
  baixar.py             baixar link para o editor (yt-dlp, até 1080p, pedaço, cancelar)
  icone.py              logo .ico em Python puro + atalhos fixáveis na barra de tarefas
  instalacao.py         instalação guiada da tela inicial (FFmpeg, motor, Whisper, IA, YouTube) · winget/uv
motor/                  scripts pesados (venv-cortes): analyze_audio/video, movimento, write_layout/crop,
                        radio, batida, faixas_audio, transcribe_local, detect_face
web/                    index.html + app.js + editor.js (editor manual) + edicao.js (núcleo do editor, FilmCraft)
                        + style.css (sem framework) · testes: node web/testes/edicao.test.js
docs/ARQUITETURA.md     detalhes técnicos por etapa
CHANGELOG.md            o que mudou em cada etapa (mais novo em cima)
```

Ordem dentro de um corte (`pipeline._processar_corte`): layout → legenda (.ass, do vídeo original) → render com
a legenda queimada (`render_vertical`, motor) → `audio_final.finalizar` → `_musica_no_corte` →
`publicar_textos.escrever`.

## Como testar sem mexer nos dados do usuário

- Vídeo de teste: `C:\Users\Alexandre Oliveira\Videos\2026-12-01 07-37-51.mp4` (59 min, 4 faixas). Nunca
  alterar: usar hardlink numa pasta de teste.
- App de teste numa pasta isolada: um launcher que troca `config.carregar()["avancado"]["pastaBase"]` e roda
  `app.py --no-browser --porta 8481`; parar com `POST /api/sair`.
- Verificação rápida: `python -c "import ast; ast.parse(open(f).read())"` nos .py e `node --check web/app.js`.
