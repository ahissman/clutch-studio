# CHANGELOG — GameClipOS

Cada etapa tem um commit próprio no git. Para voltar atrás:
`git log --oneline` (ver a lista) e `git checkout <commit> -- <arquivo>` (voltar um arquivo).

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
