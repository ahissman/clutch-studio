# Plano: GameClipOS → Clutch Studio

Base: `replica/recon.md` e `replica/features.csv` (ideias dos 4 apps, nenhum código copiado).
Prévia visual para aprovar: `previa/index.html`.

## Nova estrutura (barra lateral)

| área | o que tem | vem de |
| --- | --- | --- |
| Início | novo vídeo (soltar arquivo/colar link), rascunho para continuar, "Aprendido com você", prontos para postar | aba Cortar + Histórico |
| Novo vídeo (6 passos) | 1 Vídeo (gravação longa ou clipes editados, links de referência) · 2 Trechos (fita de momentos) · 3 Cortes · 4 Legenda (prévia ao vivo + zonas seguras) · 5 Música · 6 Publicação + rotina diária | aba Cortar + metade da Configurações |
| Revisar | mesmo fluxo A/R/E/← →, player, sparkline, nota com "por quê" | aba Candidatos |
| Prontos | Shorts prontos, pasta para postar, copiar textos | aba Histórico |
| Agenda | fila do YouTube, cota, rotina diária | aba Programação |
| Meu canal | perfil do canal e do jogo, "Aprendido com você" (aplicar/esquecer) | Configurações → Perfil + pesos |
| Programa | transcrição, IA (mostra Claude Sonnet), avançado, atualizações | Configurações → Transcrição e IA / Avançado |
| Tutorial + Assistente | tutorial de 5 telas; assistente "Me guia" que ilumina o próximo passo | novo |

## Etapas (uma por vez, cada uma com commit, teste e seu OK)

1. **Nome e cores**: Clutch Studio em tudo que aparece; tirar "ClipOS"/"Kenzo"; nova paleta e fontes. Pasta de
   trabalho e porta 8480 continuam iguais (os dados não mudam de lugar).
2. **Nova navegação**: barra lateral com as 7 áreas, reaproveitando o HTML/JS que já funciona.
3. **Novo vídeo em 6 passos** + rascunho automático.
4. **Legenda com prévia ao vivo** e zonas seguras Shorts/TikTok/Reels.
5. **Tutorial e Assistente**.
6. **Funções novas do recon**: corte que termina em frase completa; "por que esse momento"; tipo de momento
   (equilibrado/ação/falas); links de referência; modo "clipes já editados" (compilado ou tirar sobras);
   tirar "é/hã" e silêncios; aprendizado ampliado (duração, início/fim, legenda, layout).
7. **Teste completo** com o vídeo de teste (hardlink, porta 8481) e entrega.
