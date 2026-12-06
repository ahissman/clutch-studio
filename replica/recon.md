# Recon: 4 apps de cortes (vídeo longo → Shorts) para o Clutch Studio

Escopo: o ciclo principal "vídeo longo → momentos → corte 9:16 com legenda → revisão → publicação",
mais aprendizado, compilados e ajuda ao iniciante.
Para: o próprio usuário (canal de gameplay, GTA 6), app local de uso pessoal.
Data: 2026-12-03

**Regra clean-room:** só documentação pública (README, docs/, CHANGELOG). Nenhum código-fonte foi lido nem
copiado. reelsaw e neonclipping são AGPL: daqui saem só ideias, escritas do zero no nosso código.

## Fontes

| # | app | fonte | licença | o que deu |
| --- | --- | --- | --- | --- |
| 1 | reelsaw | github.com/osbytes/reelsaw · README, docs/SELECTION, SELF-IMPROVEMENT, specs/decision-log, transitions, range-clipping, library, layer-templates | AGPL-3.0 | seleção em 3 passos, frases completas, registro de decisões, trechos, biblioteca, transições, lixeira com desfazer |
| 2 | ClipForge | github.com/Lunar0769/ClipForge · README, CHANGELOG | MIT | nota 0–100 com "por que é viral", pacote SEO, remoção de "é…/hã" e silêncio, zoom de ênfase, editor por chat |
| 3 | autoclipper | github.com/heyshantanugupta/autoclipper · README | MIT | 4 passos bem simples, preset por plataforma, rascunho copiado por plataforma, "nunca posta por você" |
| 4 | NeonClipping | github.com/iamajmeena/neonclipping · README, CHANGELOG | AGPL-3.0 | modo rápido (só áudio), estrelas que ensinam, 11 layouts com facecam, 5 estilos de legenda, título de abertura, zona segura, "Relatar problema", guia passo a passo |

## Ciclo principal (o que todos fazem)

Colar link ou soltar vídeo → o app acha os melhores momentos → corta em 9:16 com legenda e gancho →
você revisa → baixa ou publica com título/descrição/hashtags prontos.

## Telas (somando os 4)

| ID | tela | como chega | para quê | componentes | estados |
| --- | --- | --- | --- | --- | --- |
| S01 | Início / Novo vídeo | abrir o app | colar link, soltar arquivo, escolher plataforma | campo de link, área de soltar, botão principal | vazio, baixando, erro de link |
| S02 | Linha do tempo de trechos | após colar link longo | escolher só as partes que importam | régua, faixas arrastáveis, "mais vistos" | sem duração, trecho inválido |
| S03 | Progresso | depois de "Fazer cortes" | ver etapas e tempo restante | barra por etapa, log, parar/retomar | rodando, parado, falhou, retomado |
| S04 | Galeria de cortes | fim do processamento | ver cortes chegando um a um | cartão com nota, layout, copiar texto, baixar | chegando, pronto, erro |
| S05 | Editor do corte | abrir um cartão | aparar, layout, legenda, camadas | prévia 9:16, linha do tempo, zona segura | editado, renderizando |
| S06 | Estilo de legenda | aba do editor | preset, fonte, cores, palavras por vez | prévia ao vivo | — |
| S07 | Biblioteca | menu | intro/outro, logo, música, efeitos | grade de mídia, busca | vazia |
| S08 | Publicar / rascunho | cartão do corte | título/descrição/hashtags por plataforma | botões YouTube/TikTok/Instagram/X, copiar | copiado |
| S09 | Meus clipes / Histórico | menu | tudo que já saiu, estrelas | lista, filtros, ⭐ | vazio |
| S10 | Configurações | menu | IA, transcrição, pasta, atualizações | seções, testar conexão | erro de chave |
| S11 | Aprendizado | Configurações | ver/apagar o que o app aprendeu | lista, desligar, esquecer | sem dados |
| S12 | Lixeira | menu da conta | desfazer exclusões | lista, restaurar | vazia |
| S13 | Relatar problema / Ajuda | botão fixo no canto | guia, diagnóstico | modal com passos | — |

## Fluxos

```
F01 Fazer Shorts de uma gravação  (o principal)
    S01 -> S03 -> S04 -> S05 (opcional) -> S08
    cliques no caminho feliz: autoclipper 4, NeonClipping 2 ("colar" + "Make clips")
    edge: link bloqueado pelo YouTube, vídeo de 3 h, sem GPU, sem fala
F02 Cortar só uma parte de um vídeo muito longo
    S01 -> S02 (marcar trechos) -> S03 -> S04
F03 Ajustar um corte já pronto sem refazer tudo
    S09 -> S05 -> "aplicar a este" ou "a todos deste vídeo"
F04 Ensinar o app do que gosto
    S04/S09 estrelas ou aprovar/rejeitar -> S11 (ver o que mudou)
F05 Publicar
    S08 -> copiar rascunho da plataforma -> colar no app da rede (ou upload direto)
F06 Desfazer um erro
    apagar -> aviso com "Desfazer" -> S12
```

Número a bater: **2–4 cliques** do vídeo até os cortes prontos (hoje o app antigo tem uns 3, mas as opções
estão espalhadas em uma Configurações muito longa).

## Componentes repetidos

| componente | variações | estados | onde |
| --- | --- | --- | --- |
| Botão | principal, secundário, perigo, ícone | normal, hover, foco, desligado, carregando | tudo |
| Escolha segmentada | 2–3 opções (no lugar de select) | selecionado | estilos, formato, modo |
| Cartão de corte | com nota, layout, duração | chegando, pronto, erro, aprovado/rejeitado | S04, S09 |
| Prévia 9:16 | com zona segura por plataforma | tocando, pausado | S05, S06 |
| Linha do tempo | régua, trechos, palavras | arrastando | S02, S05 |
| Aviso (toast) | info, sucesso, erro, com "Desfazer" | — | tudo |
| Passo a passo | etapas numeradas 1-2-3-4 | atual, feito | S01, ajuda |
| Modal | confirmar, ajuda | — | tudo |

## Modelo de dados inferido

```
Projeto    id, fonte (link|arquivo), trechos[], status, criado, perfil do jogo
           evidência: S01–S03 dos 4 apps · confiança: alta
Corte      id, projeto, início, fim, nota 0–100, porquê, título, gancho, layout, estilo, status
           evidência: S04/S05, ClipForge "virality score" · confiança: alta
Decisão    id, tipo (aprovar|rejeitar|editar|estrelas), antes, depois, contexto, quando — sobrevive ao projeto
           evidência: reelsaw decision-log, NeonClipping feedback.jsonl · confiança: alta
Estilo     preset, fonte, cores, palavras por vez, maiúsculas, posição, zoom de ênfase, fades
           evidência: S06 · confiança: alta
Mídia      tipo (intro|outro|logo|música|efeito), arquivo  · evidência: reelsaw Library · confiança: alta
Rascunho   plataforma, títulos[], descrição, hashtags · evidência: autoclipper, ClipForge SEO pack · confiança: alta
```

## Matriz de funções

Ver `features.csv` (coluna `clone` = `yes` quando o app antigo JÁ tem). Must: 14, should: 14, could: 9, skip: 7.

## Fora do escopo (não dá ou não vale copiar)

- Contas, planos, cobrança, multiusuário, webhooks, S3, Docker (é app pessoal e local).
- Clipagem ao vivo por pico de chat e controle pelo celular (outro produto; fica para depois se quiser).
- Bancos de mídia pagos (Pexels/Giphy etc.) e dublagem por IA.
- Upload direto para TikTok/Instagram (exige app aprovado pelas plataformas): só arquivos e textos prontos.
- Qualquer código, logo, nome ou texto dos 4 apps.

## Tamanho

Telas ~10 no Clutch Studio, fluxos 6, entidades 6. Partes difíceis: (1) remover "é…/hã" e silêncio sem
estragar a legenda; (2) prévia de legenda ao vivo igual ao render; (3) reorganizar a interface sem quebrar o
que já funciona. Tamanho: **M** (algumas semanas, em etapas).
