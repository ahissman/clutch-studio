# CHANGELOG — GameClipOS

Cada etapa tem um commit próprio no git. Para voltar atrás:
`git log --oneline` (ver a lista) e `git checkout <commit> -- <arquivo>` (voltar um arquivo).

## Correção — botão do suporte à placa NVIDIA
- `web/app.js` (`renderInstalacaoDeps`): com o motor e o Whisper já instalados, o botão de
  instalação sumia mesmo faltando o CUDA do Whisper. Agora ele aparece como
  "⬇️ Instalar o suporte à placa NVIDIA (~700 MB)", com a caixa da GPU já marcada.

## Etapa 2 — Perfis de jogo
- **Novo** `studio/perfis.py`: lê, valida, salva, restaura, cria e exclui perfis de jogo.
- **Novo** `perfis/*.json`: GTA 6, Dead by Daylight, Texas Chainsaw, Fall Guys, Genérico.
  Cada um tem palavras-gatilho, peso por tipo de momento (perseguição, explosão, bug,
  engraçado, fail, clutch, outro), duração padrão (mín/máx) e tipo de conteúdo.
- `studio/config.py`: campo novo `canal.jogo` (padrão `generico`; jogo inexistente volta ao genérico).
- `app.py`: rotas `GET /api/perfis`, `GET /api/perfil`, `POST /api/perfil/salvar|restaurar|criar|excluir`.
- Interface: bloco "🎮 Jogo atual" no topo do Perfil do canal, com editor do perfil
  (botões Salvar perfil do jogo / Restaurar padrão / Novo jogo / excluir jogo) e
  exemplos dos campos do perfil trocados para gameplay.
- Os perfis ainda não mudam o score nem a duração: isso entra nas Etapas 3 e 4.

## Etapa 1 — Identidade e base (v0.1.0)
- Nome do app: **GameClipOS** (`studio/__init__.py`, título e textos da interface).
- Porta **8480** (`app.py`). A 8479 continua sendo só do ClipOS original.
- Pasta de trabalho **`C:\Users\Public\GameClipStudio`** (`studio/config.py`).
- Não reaproveita mais nada do `CortesAuto` (nem Python, nem cookies): `PASTA_PRODUTO_N8N = ""`.
- Padrões 100% locais para canais novos: transcrição faster-whisper na GPU
  (`device: cuda` → float16), IA de texto Ollama `gemma4:12b`, visão Ollama `qwen3-vl:8b`.
  A OpenAI continua como opção, desligada.
- Categoria padrão do YouTube: **20 = Jogos** (opção adicionada na lista).
- Launchers: `ClipOS.bat` → `GameClipOS.bat`, `Instalar ClipOS.bat` → `Instalar GameClipOS.bat`;
  atalho `GameClipOS.lnk` na área de trabalho.
- Canais copiados (`canais/*.json`, fora do git): pasta trocada de `CortesStudio` para
  `GameClipStudio\<canal>`, transcrição/IA locais, categoria 20. Cópia do antes em
  `canais/*.json.antes-gameclip.bak`.
- Texto de boas-vindas falando de gameplay.

## Etapa 0 — Leitura e backup
- `git init` + commit da cópia original do ClipOS v1.4.1.
- `docs/ARQUITETURA.md` com o mapa do código.
