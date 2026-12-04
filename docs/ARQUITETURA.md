# Clutch Studio — Arquitetura

Resumo para consulta rápida. Feito na ETAPA 0, antes de qualquer mudança
(commit de backup `9b871ae`).

## As 3 camadas

| camada | onde | roda com | papel |
|---|---|---|---|
| **Servidor** | `app.py` | Python do sistema, só stdlib | HTTP local (porta 8479 hoje), rotas `/api/*`, SSE de progresso, rotina diária, "programado" |
| **Cérebro** | `studio/*.py` | o mesmo Python (stdlib) | pipeline, score, IA, config, fila, YouTube |
| **Motor pesado** | `motor/*.py` | `venv-cortes` (OpenCV, numpy, faster-whisper) | análise de áudio/vídeo, enquadramento, render, transcrição local |
| **Interface** | `web/index.html`, `app.js`, `style.css` | navegador | abas, cards, player de revisão, ajustes |

O `studio` chama o `motor` como **processo separado** (`pipeline._rodar_motor`).
O motor nunca responde por stdout: grava arquivos (`sinais_*.json`, `positions_*.json`,
`layout_*.json`, `short_*.mp4`) e o progresso em `progress_<id>.txt`.

## Pipeline (studio/pipeline.py → `executar`)

```
preparar → video (URL / arquivo / fila / mais recente do canal)
→ baixar (yt-dlp ≤1440p)            studio/video.py
→ audio (mp3 em blocos de 10 min)   studio/transcricao.py
→ transcrever (faster-whisper local — sempre)  transcricao.py + motor/transcribe_local.py
→ analisar  (sinais)                motor/analyze_audio.py + motor/analyze_video.py
→ escolher  (candidatos + score)    studio/projeto.py (+ ranking.py com IA)
→ aprovar   (PAUSA: aba Candidatos) projeto.decidir / ajustar / montar_plano
→ por corte: enquadrar → renderizar → legendar → finalizar   pipeline._processar_corte
→ publicar (YouTube / fila / só gerar)  youtube.py + fila.py
→ fechar (limpa temporários, histórico)
```

Cada passo grava no `checkpoint.json` da pasta da execução → "Continuar de onde parou".

## Onde fica cada coisa

### Score
- **Sinais de áudio**: `motor/analyze_audio.py` → `sinais_audio_<id>.json`
  (por 0,5 s: `rms`, `pico`, `zcr`, `flat`, `pitch`, `voz`, `riso`).
- **Sinais de vídeo**: `motor/analyze_video.py` → `sinais_video_<id>.json`
  (por amostra: `corte` de cena, `rostos`, `rostoMax`, `sorriso`, `boca`, `movimento`,
  `falante`, `faces`, `var`, `tex`).
- **Janelas candidatas**: `projeto.gerar_janelas` — começam e terminam em **frase** da
  transcrição, entre `duracaoMin` e `duracaoMax` (45–75 s).
- **14 sinais por janela**: `projeto.sinais_brutos` → normaliza em percentil
  (`_normalizar`) → `projeto.pontuar` (soma ponderada, tabela `PESOS` × pesos de grupo
  `texto/audio/rosto/cena` da config) → `scoreLocal` 0–100 + `motivos`.
- **Palavras-gatilho**: `studio/lexico.py` (listas HUMOR, TENSAO… voltadas a podcast).
- **IA**: `studio/ranking.py` manda a lista para o modelo de texto (`studio/ia.py`:
  Claude pela assinatura via `claude -p`, ou Ollama) → `scoreIa`; final = `pesoIa × IA + (1 − pesoIa) × local`.
- **Escolha final**: NMS (sobreposição > 40 %), teto por bloco de 10 min, `alvo` por hora.
- **Sparkline**: `projeto._serie_energia` + `_marcas` (riso/corte) → `app.js: sparkline()`.

### Enquadramento / layout
- `studio/layouts.py` (stdlib, usado pelo app E pelo motor): decide `foco`, `duplo`,
  `jogo` (gameplay + webcam), `tela`, `react` a partir de rostos e grade 4×4 de variação.
- Caminho 9:16 "foco": `motor/detect_face.py` (trajetória suave do rosto) →
  `motor/write_crop.py` (render).
- Outros layouts/formatos: `motor/layout_cena.py` (trajetórias) → `motor/write_layout.py`.
- Escolha do caminho: `pipeline._processar_corte` (`usar_prisma`).

### Render
- `motor/write_crop.py` e `motor/write_layout.py`: frames do OpenCV por pipe →
  ffmpeg **libx264 preset slow CRF 18**. Prévias: `pipeline.previa_candidato` (ultrafast).
- Formatos em `layouts.FORMATOS` (9:16, 1:1, 4:5, 16:9).

### Legenda
- Palavras do corte: `transcricao.palavras_corte` (Whisper palavra a palavra).
- `studio/legenda.py`: `montar_ass` → .ass queimado no próprio render (Etapa 6).
- Etapa 7: `estilo(cfg)` = preset (`PRESETS`: classico, gameplay, impacto, minimo, ou os do usuário em
  `legenda.meusPresets`) + campos; grupos de N palavras (`_grupos`, quebra em pausa > 0,6 s), a falada com
  `corDestaque` e 112 %; maiúsculas; emojis (`EMOJIS`, fonte Segoe UI Emoji); estilo **Topo** = texto de gancho
  nos `textoTopo.segundos` iniciais. O texto vem do ✎ Ajustar (`topoManual`), da IA (`ranking`, campo `topo`) ou
  de `texto_topo_auto` (1ª frase do gancho + emoji do tipo). Rota GET `/api/legenda/presets`.

### Áudio final (Etapa 7)
- `studio/audio_final.py`: depois do render (vídeo copiado) e antes da música. `loudnorm=I=-14:TP=-1.5:LRA=11`
  se `audio.normalizar`; `audio.radio` = abaixar (15 %) / silenciar só a faixa do JOGO nos trechos que
  `motor/radio.py` acusa (batida 70–180 BPM ≥ 0,5 por ≥ 5 s; EXPERIMENTAL, precisa das faixas separadas).
  `musica.mixar(..., radio=)` aplica o mesmo filtro e o loudnorm na versão com música.

### Faixas de áudio (Etapa 3a)
- `studio/faixas.py` decide voz/jogo por vídeo (`faixas_<id>.json`), usando `motor/faixas_audio.py` no modo automático.
- Quem usa: `transcricao.extrair_audio`/`extrair_wav_corte` (`faixas.mapa_voz`) e `analyze_audio.py`
  (`faixas.args_motor` → `voz=N jogo=M`). Sinais novos: `grito`, `jogo`, `impacto`.

### Imagem da gameplay (Etapa 3b)
- `motor/analyze_video.py` grava também `movTela` (fluxo óptico Farneback num quadro 160×90, tela inteira),
  `luz` (brilho médio) e `clarao` (0–1: brilho subiu > 8 níveis acima da mediana dos 2 s anteriores).
  Em gameplay o `corte` (troca de cena) dispara com a câmera girando rápido — não confiar nele como "edição".
- `studio/projeto.py`: `agito` (movimento ÷ mediana do vídeo + fração de amostras > 1,8× a mediana),
  `claroes` e `semParada` (absoluto: 1 − fração de amostras com movimento < 30% da mediana ÷ 0,4), todos no
  grupo de peso `cena`. `semParada` não vira "motivo" no card (`SEM_MOTIVO`). Vídeo antigo sem `movTela` = ignora.
- Etapa 3c: `lexico.achar_gatilhos(texto, gatilhos)` (início de palavra; palavra ≤ 4 letras = inteira, menos
  risada "kkkk"; acento ignorado e duplicatas sem acento contam 1×). `projeto.gatilhos_do_canal(cfg)` lê o perfil
  do jogo; `_globais(sa, sv, cfg)` leva a lista. Sinal relativo `gatilhos` (por minuto, grupo `texto`, peso 1,3)
  + 0,25 no `gancho` se um gatilho sair nos 3 primeiros s. O motivo vira `gatilho: “morri”` (`gatilhosAchados`).
- Etapa 3d: **novo** `studio/visao_momentos.py` — 4 quadros por candidato (início, meio, pico de
  `impacto`/`clarao`/`movTela`, fim; 640 px) → `ia.visao` (qwen3-vl; plano B Claude) → `tipo` (TIPOS do perfil),
  `notaVisao` 0–10, `motivoVisao`. `scoreVisao = nota × 10 × peso do tipo no perfil` (máx. 100). Só os 15 de maior
  score local; cache em `visao_<id>.json`. Roda ANTES do ranking de texto (`pipeline._projeto_de_candidatos`), que
  recebe "na tela (tipo, nota): motivo" em `_linha_sinais`. `ranking.combinar`: score = pesoIa × média(scoreIa,
  scoreVisao) + (1 − pesoIa) × local. Config `selecao.visaoMomentos` (padrão ligado).
- `cortes.PROMPT` virou prompt de GAMEPLAY (`__JOGO__`, `__GATILHOS__` do perfil); o antigo pedia "dica prática /
  insight" e mandava evitar trechos que dependem de imagem — por isso a IA dava nota 10 para ação sem fala.
- `ia._ollama_chat`: pedidos JSON mandam `think: false` (qwen3-vl pensava até estourar e devolvia vazio).
- Card: `serieJogo` (som do jogo) + `marcas.impacto/grito/riso/corte` → sparkline vermelho/âmbar/azul; selo
  `tipo-momento` na miniatura; badge "👁️ visão N".
- Música: `studio/musica.py` (lista/baixa/escolhe; `mixar` = `-c:v copy` + filter_complex voz/jogo/música com
  `sidechaincompress` threshold 0,01 ratio 3 level_sc 3) chamado por `pipeline._musica_no_corte` depois do
  `legenda.queimar`. Saídas `final_short_*` (com música), `tiktok_reels_*` (sem), `youtube_*.txt`.
  Compilado: `compilado.listar` (momentos de todas as pastas) → `pecas_de` (pico na fonte) → `planejar`
  (ordem, durações em compassos, offset da música para o drop cair no melhor momento) → por peça
  `pipeline.render_vertical` + `pipeline.legenda_trecho` + `legenda.queimar` → `_emendar` (imagem concat com
  trim exato, áudio voz/jogo das faixas do OBS ou som da peça, mixagem com sidechain) → pasta `<data>_compilado`
  com checkpoint `tipo: "compilado"` (aparece no Histórico como um Short comum).
  Câmera manual (Ajustar): candidato `camManual` [x,y,w,h] → `pipeline` força layout `jogo`, grava no
  `layout_<vid>_<i>.json` `regioes.cam` + `regioes.camManual=True` + `janela=None` → `write_layout.recorte_fixo`.
  A prévia 📱 do `web/app.js` (`desenharCelular`) replica `recorte_cam`/`recorte_jogo` no canvas.
  Parte 3: `motor/batida.py` → `musica.analisar_batida` (cache `_musicas/_batidas/<sha1>.json`) →
  `plano_sincronia(cfg, analise, pico_do_corte(sa, sv, ini, fim), dur)` → `offset` do `mixar`.
  Limiares: `CLAREZA_MARCADA = 0.6`, `PICO_FORTE = 0.4` (calibrados em músicas geradas; ajustar com músicas reais).
- Etapa 4 (`studio/projeto.py`): `curva_acao(sa, sv)` (impacto, clarão, grito, risada; hop `ACAO_HOP`=0,5 s)
  → `janelas_de_acao` (picos ≥ `PICO_ACAO`=0,45 viram janelas MESMO SEM FALA, `origem: "acao"`) +
  `focar_na_acao` (corta começo parado/sem fala deixando `selecao.contextoAcao` s antes do pico e a cauda
  parada; nunca abaixo do mínimo do perfil; grava `foco{antes,pico,motivo}`). Gancho = máx(texto, ação nos 3 s).

### Perfis de jogo (Etapa 2)
- `studio/perfis.py` + `perfis/<id>.json`. O canal guarda só `canal.jogo`.
- `perfis.carregar(id)` devolve `{nome, gatilhos, pesos{tipo}, duracao{min,max}, conteudo}`
  já validado — é o que o score (Etapa 3) e a duração (Etapa 4) devem usar.
- Interface: `app.js` → `carregarPerfis`, `renderSelJogo`, `preencherPerfilJogo`,
  `coletarPerfilJogo`; os campos do editor NÃO têm `name` (não entram no `coletarConfig`).

### Configuração
- `studio/config.py`: `PADRAO` (todas as chaves), `atualizar` (validação), por canal em
  `canais/<id>.json`; canal ativo em `hub.json`. Pasta de trabalho: `TRABALHO_PADRAO`.
- Identidade: `studio/__init__.py` (`NOME`, `VERSAO`), `app.py` (`PORTA_PADRAO`),
  `Clutch Studio.bat`, `Instalar Clutch Studio.bat`.

### Interface (web/)
- Abas: `index.html` (`aba-cortar`, `aba-candidatos`, `aba-programacao`, `aba-config`,
  `aba-historico`).
- Candidatos: `app.js` `renderCandidatos`, `sparkline`, `abrirPlayer`, `playerDecidir`,
  atalhos A/R/E/←/→ (~linha 1762), `abrirAjuste`/`pularFrase` (snap em frases).
- Configurações: `preencherConfig` / `coletarConfig` (campos com `name="secao.campo"`).

## Arquivos por etapa do Clutch Studio

| etapa | arquivos principais |
|---|---|
| 1 Identidade | `studio/__init__.py`, `app.py`, `studio/config.py` (pasta, padrões locais), `Clutch Studio.bat`, `Instalar Clutch Studio.bat`, textos em `web/index.html`/`app.js`, `studio/instalar_deps.py`, `studio/ia.py` (mensagens), docstrings do `motor/` que citam CortesStudio |
| 2 Perfis de jogo | **novo** `perfis/*.json` + `studio/perfis.py`; `config.py` (`canal.jogo`), `app.py` (rotas), `index.html`/`app.js` (Perfil do canal) |
| 3 Score de gameplay | `motor/analyze_audio.py` (impactos/picos do jogo vs. voz), `motor/analyze_video.py` (movimento global, scdet), `studio/projeto.py` (sinais/PESOS/ROTULOS/marcas), `studio/lexico.py` (gatilhos do perfil), **novo** `studio/visao_momentos.py` (qwen3-vl), `studio/ranking.py` (prompt de gameplay), `config.py` (pesos), `app.js` (card + sparkline 3 cores) |
| 4 Duração e gancho | `studio/projeto.py` (janelas por picos sem fala, ajuste de gancho), `config.py` (15–45 s, máx. 180), `app.js` (`pularFrase` → também picos) |
| 5 Layouts 9:16 | `studio/layouts.py` (novos: crop-movimento, dividida, blur), `motor/layout_cena.py`, `motor/write_layout.py`, `pipeline._processar_corte`, `app.js` (opções no ✎ Ajustar) |
| 6 Render rápido | `motor/write_crop.py`, `motor/write_layout.py`, `studio/legenda.py` (queimar), `pipeline.previa_candidato`, `config.py` (`render.modo`), Configurações na UI |
| 7 Legendas e áudio | `studio/legenda.py` (presets, destaque, emojis, texto no topo), **novo** `studio/audio_final.py` + `motor/radio.py`, `musica.mixar(radio=)`, `config.py` (`legenda.*`, `textoTopo`, `audio.normalizar/radio`), UI |
| 8 Compilados | `studio/compilado.py` (TEMAS, ordem crescente, `_transicao`, `_sobreposicao`, `_planejar_longo`), `app.py` (`/api/compilado/*`), botão 🎞️ na aba Cortar + modal |
| 9 Publicação | **novo** `studio/publicar_textos.py` (`<base>/<jogo>/AAAA-MM-DD_tema/`, hardlinks, IA → 3 títulos/descrição/hashtags), `pipeline._processar_corte`, `compilado.montar`, `/api/abrir-publicar`, botão 📂 postar |
| 10 Aprender | **novo** `studio/aprendizado.py` (`historico_decisoes.json`, `sugerir`), `projeto.decidir(lote=)`/`ajustar`, `/api/aprendizado/sugestao`, botão 🧠 nas Configurações |
| Overhaul 8 Sistema | **novo** `studio/sistema.py` (`checar`, `armazenamento`, `limpar_temporarios` — só execuções concluídas), **novo** `studio/erros.py` (`explicar`/`frase`: regex → título + o que fazer), `estado.definir_erro` + `pipeline` (except), `app.py` (`/api/sistema/checar`, `/api/armazenamento[/limpar]`, 500 → frase simples), `app.js` (`renderSistema`, `carregarArmazenamento`, `renderErroSimples`), chip `#sistema-chip` |
| Final | `README.md`, `LEIAME-PRIMEIRO.txt`, `CLAUDE.md`, `CHANGELOG.md` |

## Ordem combinada com o usuário (2026-12-03)

1. Terminar a Etapa 3: 3b (cenas/movimento) → 3c (palavras-gatilho do perfil) → 3d (IA de visão: tipo do
   momento + card com sparkline 3 cores).
2. **Música** (adianta parte das Etapas 7 e 9):
   - liga/desliga; fonte = pasta do PC **ou** link do YouTube (yt-dlp baixa só o áudio, com aviso de direitos);
   - volume, abaixar quando o usuário fala (faixa da voz), silenciar a rádio do GTA (faixa do jogo);
   - **sincronia com a batida: "automático (recomendado) | sempre sincronizar | só a música"** — no automático o
     app mede se a música tem batida marcada: tem → desliza a música para o drop cair no maior "bum"
     (`impacto`); não tem (lo-fi/calma) → só música de fundo, e avisa;
   - 2 saídas por corte, renderizando a imagem 1 vez só: **YouTube Shorts com música + `youtube.txt`**
     (título, descrição, hashtags, dicas: ≤ 60 s se a música tiver direitos) e **TikTok/Reels sem música**
     (a música é posta no próprio app, licenciada). Sem texto para TikTok/Reels.
3. **Compilado engraçado** (adianta a Etapa 8): momentos tipo "engraçado" (3d) de 8–15 s, ≤ 60 s no total, uma
   música; no automático as trocas de cena caem nas batidas e o melhor momento no drop.
4. Etapas 4 e 5 FEITAS (5: `motor/movimento.py` + layouts `centro`/`dividido`/`inteiro`; `pipeline._lay_gameplay`
   grava `trajetorias.movimento` {hop, cx, cy} que o `write_layout.mov_x(f)` lê).
   Etapa 6 FEITA: `studio/encoder.py` (`args_video`, `rodar_ffmpeg` com fallback); os motores recebem
   `GAMECLIP_VCODEC` (encoder) e `GAMECLIP_VF` (legenda `ass=`) pelo ambiente; quadros em yuv420p no pipe.
   Ordem do corte: legenda → render (com legenda) → final (cópia) → música. Depois: 7
   (legendas), 9 (resto), 10, FINAL.
- Regra do usuário para a Etapa 4 (2026-12-03): quando a ação (ex.: perseguição) vale o corte, o trecho
  **foca na ação** e corta a parte parada (mapa, menu); no máximo **2–3 s de contexto** antes do pico,
  para quem assiste entender a cena.
- Ideia anotada para a Etapa 9: selo "serve para ✅ TikTok ✅ Reels ✅ Shorts" no card, pela duração.

## Pontos de atenção encontrados na Etapa 0

- `canais/yogui.json` e `yogui-3.json` apontam `pastaBase` para
  `C:\Users\Public\CortesStudio\...` (pasta do app original — proibida). A Etapa 1
  precisa trocar isso (ou recriar os canais) antes de rodar o app.
- O `venv-cortes` mora dentro da pasta de trabalho. O Clutch Studio terá o seu em
  `C:\Users\Public\GameClipStudio\venv-cortes` → instalação nova (precisa de aprovação).
- O Ollama está instalado, mas `ollama list` não mostrou modelos: `gemma4:12b` e
  `qwen3-vl:8b` precisarão ser baixados (precisa de aprovação).
- O ffmpeg já tem `h264_nvenc` (bom para a Etapa 6).
- `canais/`, `hub.json`, `programado.json` e `cookies.txt` ficam fora do git
  (`.gitignore`): guardam tokens do YouTube (e a chave OpenAI antiga, que não é mais usada).
- Clutch Studio: a "nuvem" é o Claude pela assinatura (`ia._claude_chat` → `claude -p`), sem chave.
