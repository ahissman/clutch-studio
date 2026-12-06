# CHANGELOG — Clutch Studio

Cada etapa tem um commit próprio no git. Para voltar atrás:
`git log --oneline` (ver a lista) e `git checkout <commit> -- <arquivo>` (voltar um arquivo).

## Correção - janela do app abre em qualquer PC (2026-12-06)
- `app.py` `_abrir_janela`: no Windows, procurava o navegador com `cmd /c start msedge`, que nunca falha dentro do Python; num PC sem `msedge` registrado o Windows mostrava "cannot find 'msedge'" e o plano B não rodava. Agora procura o `.exe` do Edge, Chrome ou Brave nas pastas de instalação e, se não achar nenhum, abre no navegador padrão.

## Licença AGPL-3.0 (2026-12-06)
- `LICENSE`: o projeto passa a ser AGPL-3.0 (texto oficial). Necessário para compartilhar com outras pessoas, porque há código copiado do reelsaw e do NeonClipping (AGPL). Os avisos de autor nos trechos copiados continuam no topo de cada um.

## Etapa I2 - Atalhos se consertam quando a pasta do app muda (2026-12-06)
- `studio/icone.py`: a marca `.atalho_v1` agora guarda `raiz=<pasta do app>`. Se a pasta for renomeada ou movida, o app refaz os atalhos da Area de trabalho e do Menu Iniciar (e o fixado na barra de tarefas, se existir) na proxima abertura.
- Preparacao para renomear `Documents\Programas\GameClipOS` para `ClutchStudio`.

## Etapa I — Fim do nome antigo: pasta de trabalho vira `C:\Users\Public\ClutchStudio` (2026-12-06)
- Ao abrir, o app **renomeia sozinho** a pasta antiga para `ClutchStudio` (mesmo disco: instantâneo, nada é copiado) e conserta os caminhos: canais, hub, venv-cortes (`pyvenv.cfg`, `activate` e os `.exe` do Scripts, como o yt-dlp). Uma vez só. Se algum arquivo estiver em uso, não mexe em nada e tenta de novo na próxima abertura. O app de teste (`--no-browser`) nunca renomeia.
- Nome sem espaço de propósito: o ffmpeg recebe esses caminhos dentro de filtros (legenda).
- Variáveis internas `GAMECLIP_VF`/`GAMECLIP_VCODEC` → `CLUTCH_VF`/`CLUTCH_VCODEC`; marcador `.gameclip` → `.clutchstudio`; pasta temporária do Claude `clutch_claude_*`; o servidor não reconhece mais o nome antigo.
- Textos da tela, README, LEIAME, docs, prévia e CLAUDE.md com o nome novo. (As entradas antigas deste CHANGELOG ficam como estavam: são histórico.)

## Etapa H — Instalação guiada na tela inicial (2026-12-06)
- Nova caixa **🧰 Instalação** acima de "Seus canais": mostra os 3 passos obrigatórios (**Programas básicos** = FFmpeg, **Motor de vídeo** = Python 3.12 + OpenCV + yt-dlp, **Legenda** = Whisper no PC) e 2 opcionais (**IA**: Sem IA / Ollama / Claude; **YouTube**: deno + cookies.txt).
- Cada item tem **⬇️ Instalar** (o app instala sozinho, um por vez, em segundo plano, com barra de progresso) e o **comando para copiar** no PowerShell. Botão **⬇️ Instalar tudo que falta** e **🔄 Conferir de novo**.
- Quando os 3 obrigatórios ficam prontos: caixa verde **✅ Tudo instalado — pode começar** (fechada; "ver detalhes" abre) + aviso na tela.
- Ollama: instala pelo winget, liga o serviço e baixa os modelos do canal (gemma4:12b, qwen3-vl:8b) mostrando os GB. Claude: só o comando (precisa da assinatura da própria pessoa).
- `studio/instalacao.py` (novo, stdlib) + rotas `GET /api/instalacao/estado` e `POST /api/instalacao/instalar`.
- **Correção**: o padrão do Whisper era "cuda" (só placa NVIDIA) — num PC sem NVIDIA a legenda falhava. Agora usa o processador sozinho (`transcricao._env_local`). As bibliotecas da NVIDIA (~700 MB) só são baixadas se tiver NVIDIA.
- `Instalar Clutch Studio.bat`: a mensagem final aponta para a caixa de instalação (tirada a menção antiga à chave OpenAI/manual).

## Etapa G — O app "assiste" os vídeos de inspiração sozinho (2026-12-05)
- Colou o link em **✨ Vídeos de inspiração** → em 1 s o app começa a **assistir em segundo plano** ("👀 assistindo… baixando / medindo / ouvindo…"). Não precisa mais clicar em Medir; o botão virou **👀 Assistir de novo**.
- `studio/inspiracao.py`: além de duração, ritmo e pausas, agora mede **o gancho** (1º corte e 1ª fala), **a fala** (palavras/min e a 1ª frase — Whisper **no PC**, só nos 3 primeiros minutos), tira **8 fotos das cenas** numa grade (fica guardada, o vídeo não) e, **só se a 🤖 IA estiver ligada e o Ollama aberto**, a IA de visão diz se tem legenda, texto no topo, zoom, emojis, câmera.
- Cena: o ffmpeg decodifica na **placa de vídeo** (NVDEC) e cai para o processador se não der. Se um **corte estiver rodando, ele espera** — o corte tem prioridade na placa.
- Cache por link (`_inspiracao/<id>.json`, versão 2): o mesmo vídeo não é assistido duas vezes. Rotas `POST /api/inspiracao/assistir`, `GET /api/inspiracao/estado`, `GET /api/inspiracao/cenas`.
- **Só sugere**: novas sugestões (começar direto na ação, ligar legenda, ligar texto no topo, pedir zoom) — nada muda sem clicar em **Aplicar**.

## Etapa F — Chave 🤖 Usar IA (2026-12-05)
- A chave do passo Trechos virou **🤖 Usar IA**. Desligada, o app **inteiro** roda sem IA: o ranking fica só com os sinais medidos no PC, os títulos saem de **modelos prontos por tipo de momento** (bug, fail, clutch, engraçado… + o nome do jogo), a legenda em inglês é pulada e a "IA olha a tela" fica desligada junto. O Whisper (fala → legenda, no PC) continua.
- Um lugar só decide: `ia.permitida(cfg)`; `ia.texto/visao/pesquisar` recusam quando está desligada (nenhum caminho escapa pelo Claude).

## Etapas U + A–E — Editor fácil com as ferramentas do FilmCraft (2026-12-05)
- **Código copiado/adaptado do FilmCraft** (https://github.com/storytold/filmcraft — © 2026 ArtCraft Team and the FilmCraft contributors, **MIT OR Apache-2.0**; aviso no topo de cada arquivo):
  - `web/edicao.js` ← `crates/edit/src/transcript.rs` (palavras na sequência, busca, parágrafos, pausas, vícios de fala, apagar intervalos), `crates/edit/src/lib.rs` (aparar com ripple, rolar, trocar o pedaço/slip, deslizar/slide, esticar/rate stretch, dividir), `crates/project/src/keyframe.rs` (pontos de animação com curva bezier);
  - `studio/cor.py` ← `crates/render/src/effects.rs` (os 8 looks, contraste, saturação/vibração, vinheta) — vira tabela 3D `.cube` aplicada pelo ffmpeg (`lut3d`);
  - `studio/animacao.py` ← `keyframe.rs` (mesma conta em Python, vira expressão do ffmpeg) + `transitions/legacy.rs` e `lights.rs` (dissolver, preto, branco, flash, empurrar, deslizar, cortina, zoom → `xfade`);
  - `web/testes/edicao.test.js` + `interview.transcript.json` ← testes do FilmCraft (rodar: `node web/testes/edicao.test.js`).
- **Editor para leigo** (referências: CapCut, Clipchamp, Descript): modo **Simples/Avançado**; **guia de 3 passos** (Corte → Legenda/texto → Exporte, com "Pular"); **🪄 Receitas** (Short de jogada, Tirar as pausas, Cara de cinema, Cortes suaves); barra que **muda com o que está escolhido**; palavras simples ("apagar e juntar", "trocar o pedaço", "entrar/sair suave", "filtro", "animação"); dicas no primeiro uso; **↶ Desfazer** sempre à vista; salva sozinho; não deixa apagar tudo nem exportar vazio; **🧲 ímã**.
- **💬 Fala**: transcrever com o Whisper no PC; **editar pelo texto** (selecionar palavras → apagar do vídeo), procurar palavra, corrigir a legenda com duplo clique; **🤫 Tirar pausas** pelo volume da faixa da VOZ (sem IA); **🗣️ Tirar "éé", "né", "tipo assim"** ("é" sozinho fica: é verbo).
- **🎨 Filtros** com miniatura do SEU vídeo e prévia na **placa de vídeo** (WebGL com a mesma conta da exportação) + vinheta. **✨ Transições** com prévia animada ao passar o mouse e "▶ ver de verdade" (2 s feitos pelo mesmo código da exportação). **👊 Animação**: zoom suave (entra rápido, segura, volta) e zoom lento; no Avançado, os pontos com o jeito de mudar (reto, suave, suave na chegada/saída, pular).
- Exportação: decodifica na placa (NVDEC, `-hwaccel cuda`) e grava com NVENC; se falhar, tenta sem e depois x264.

## Etapa 0b — Baixar o link sozinho quando você escolhe "✏️ Eu edito" (2026-12-05)
- Novo `studio/baixar.py` + rotas `POST /api/baixar/iniciar`, `GET /api/baixar/estado`, `POST /api/baixar/cancelar`.
- Com um **link** (YouTube, Twitch, Kick… o que o yt-dlp aceitar) e "Eu edito no editor", o botão **✏️ Abrir no editor** abre a janela **⬇️ Baixar para editar**: vídeo inteiro ou **só um pedaço** (de mm:ss até mm:ss), barra com %, MB e tempo que falta, **Cancelar** (apaga os pedaços `.part`). Terminou → o editor abre sozinho.
- Até **1080p**, preferindo H.264 (abre em qualquer player e pula rápido). Salva em `<pasta de trabalho>/Baixados/<site>_<id>[_inicio-fim].mp4`: o mesmo link não baixa duas vezes.
- Erros em português simples (login/cookies, vídeo privado, só membros, site não aceito, bloqueio 403).

## Etapa 0a — Ícone do Clutch + atalho que dá para fixar na barra de tarefas (2026-12-05)
- Novo `studio/icone.py`: desenha o logo (o mesmo do favicon) com Python puro e grava `web/icones/clutch.ico` (16–256 px) + PNGs 32/192/512.
- Atalho **Clutch Studio** na Área de trabalho e no Menu Iniciar agora aponta direto para o `pythonw.exe` + `app.py` (o Windows não deixa fixar `.bat`) e usa o logo. O app troca o atalho antigo sozinho no primeiro boot (marca `.atalho_v1`) e há o botão **📌 fixar na barra de tarefas** no rodapé da tela inicial (rota `POST /api/atalho`).
- A janela mostra o logo (favicon PNG + `manifest.webmanifest`) e, ao abrir uma janela nova do app, as antigas se fecham sozinhas (uma janela só).
- O instalador cria o atalho já com o ícone novo.

## Etapa 9 do redesenho — Editor manual (tipo CapCut) dentro do app (2026-12-04)
- Novo **editor** em tela cheia (`web/editor.js` + `studio/editor.py` + rotas `/api/editor/*`). Abre por:
  - **Revisar → ✏️ Editar no editor** (em cada momento): já vem com o trecho, 20 s de sobra antes/depois e a **legenda automática** (as palavras da transcrição);
  - **Novo vídeo → ✋ Quem edita? → ✏️ Eu edito no editor**: o botão do fim vira "✏️ Abrir no editor" e abre o arquivo do PC inteiro.
- Prévia rápida: o app faz um **proxy 540p** só do trecho (com barra de progresso) e a **forma de onda** do som, desenhada nos trechos da linha do tempo.
- Ferramentas: **dividir (S)**, **apagar (Delete)**, aparar arrastando as pontas, **mudar a ordem** arrastando, **velocidade** 0,5×–2×, **enquadramento 9:16** arrastando o vídeo na prévia (por trecho ou "em todos"), **zoom de ênfase (Z)**, **volume da voz e do jogo separados** (quando o OBS grava em faixas), **surgir/sumir no preto**, **textos (T)** com cor/tamanho/tempo e arrastar na prévia, **legenda** com correção palavra por palavra, **sons de impacto/whoosh**, **música** da sua pasta, formato 9:16 recortado / 9:16 inteiro / 16:9, **desfazer/refazer** (Ctrl+Z / Ctrl+Shift+Z), **J/K/L**, ←/→ quadro a quadro. Salva sozinho.
- **Exportar**: 1 comando ffmpeg com o vídeo original em qualidade cheia (encoder do app, NVENC → x264 se a placa falhar), sai em `<pasta de trabalho>/Editados/`. Sessões do editor ficam em `_editor/` e somem depois de 7 dias.
- Detalhes técnicos: ffmpeg 9 usa `-/filter_complex <arquivo>`; os processos do editor usam `-nostdin` e mandam os avisos para um log (antes travavam esperando o teclado).

## Etapa 8 do redesenho — Música, Publicação e o botão Cortar (2026-12-04)
- **Rádio do GTA** (aviso na Música e o "abaixar/silenciar a rádio" no Áudio) só aparece quando o perfil do jogo é GTA. Em outro jogo, se estava ligado, volta para "deixar como está".
- **Tudo pronto?** virou cartões: vídeo (ou "N vídeos → compilado"), jogo, quem edita, trechos (tipo + segundos antes do pico), cortes (duração · layout · plataformas), legenda (estilo · idioma), música e publicação — cada um com "mudar". Mostra o **tempo estimado**.
- Botão **✂️ Cortar** grande, no centro, **pulsando** (para quem pediu menos movimento no Windows, não pulsa). No modo vários vídeos vira "Cortar os N vídeos". Depois de cortar, o app continua levando para a **Produção** (etapas + log).

## Etapa 7 do redesenho — Legenda com prévia num celular estilo Shorts (2026-12-04)
- A prévia virou um **celular estilo Shorts** (botões curtir/comentar/compartilhar, @canal + Inscrever-se, descrição, som, barra de progresso) com **uma cena do SEU vídeo** no fundo: o vídeo escolhido no passo 1 (arquivo do PC), a capa do vídeo do link do YouTube, ou o último vídeo que o app cortou. Botão **🎲 outra cena**. Novo `studio/previa.py` + rota `GET /api/legenda/quadro` (ffmpeg tira 1 quadro, cache em `<pastaBase>/_previa/`).
- **Texto da prévia** escrito por você (só a prévia, não muda os vídeos; fica lembrado).
- As zonas vermelhas viraram opcionais ("mostrar as áreas que o app cobre"); o aviso de legenda coberta continua.
- **Idioma da fala** saiu do Meu canal e veio para cá, com a opção nova **✨ Automático**: o Whisper descobre a língua no 1º bloco do áudio e mantém (`motor/transcribe_local.py`).

## Etapa 6 do redesenho — Trechos e Cortes mais simples, com prévias (2026-12-04)
- **Trechos**: saíram "candidatos por hora" e "peso da IA" (ficam no padrão: 22 e 0,5). "Que tipo de momento" virou 3 cartões. "Contexto antes do pico" virou 3 cartões: ⚡ direto na ação (1,5 s), 👍 equilibrado (2,5 s), 📖 com contexto (4 s). "Quem escolhe os cortes" agora fica só no passo 1 (Quem edita?).
- **Cortes**: a **duração de cada corte** se escolhe aqui (de __ a __ s) e continua salva no perfil do jogo. Novo **layout padrão** com **mini-prévias desenhadas** (automático, gameplay com zoom, gameplay inteira, jogo + zoom, gameplay + webcam, foco no rosto, 2 pessoas, tela + apresentador, react). Config nova `selecao.layoutPadrao` (o antigo `layoutAuto` é calculado a partir dele; configs antigas continuam iguais). No motor (`pipeline.decidir_layout`): escolha manual no Ajustar > layout padrão > automático; tela/react sem a caixa do conteúdo voltam para o automático.
- **Moldura e vinheta** foram para um bloco recolhido "🎨 Moldura e vinheta" (vão para o editor manual na Etapa 9; continuam funcionando).
- A revisão (Revisar) mostra no selo o layout padrão quando ele vale para o corte. Tour do Assistente com os passos novos.

## Etapa 5 do redesenho — Novo vídeo: perguntas novas e vídeo de inspiração de verdade (2026-12-04)
- **Um vídeo × vários vídeos** (no "Arquivo do meu PC"): escolha vários arquivos (a janela fica aberta e marca "✓ na lista") e diga o que fazer: ✂️ cortar cada um, 🎞️ compilado (Short) ou 🖥️ resumo longo 16:9. Os vídeos vão para a fila e o app corta **um atrás do outro** sozinho (`_lote` + `_tique_lote` no `app.py`). No compilado/resumo, a Produção mostra o botão **Montar o compilado** já no formato certo. **Cancelar** para o lote inteiro.
- **✋ Quem edita?**: 🤖 o app faz tudo / 👀 o app sugere e eu reviso (recomendado) / ✏️ eu edito no editor (em breve, Etapa 9). É o mesmo ajuste "Quem escolhe os cortes" do passo Trechos.
- **✨ Vídeos de inspiração** (antes "vídeos de referência"): botão **📏 Medir** baixa o vídeo (até 720p), mede duração, formato, ritmo de cortes (filtro `scene` do ffmpeg) e pausas (`silencedetect`), apaga o vídeo e mostra sugestões com **Aplicar** (duração dos cortes no perfil do jogo, tirar silêncios, texto na edição). O que foi medido vai para a IA ao escolher trechos — antes ela só recebia o link (e IA não assiste vídeo). Novo: `studio/inspiracao.py`, rota `/api/inspiracao/analisar`.
- **💡 ideias da internet** em "Como eu quero a edição": a IA pesquisa dicas de edição para o jogo do perfil (e usa o que foi medido na inspiração). Rota `/api/edicao/ideias`.
- "Clipe curto já editado" ficou simples (cada clipe vira um Short); o compilado agora vem pelo "vários vídeos". Tour do Assistente ganhou os passos novos.

## Etapa 4 do redesenho — botões "Sugerir" e "O que o app aprendeu" (2026-12-04)
- Cada campo (Nicho, Público, Tom, Linguagem, Temas, Hashtags, Palavras de ouro) tem o seu **✨ sugerir**; as ideias aparecem **logo embaixo do campo** (saiu a caixa de sugestões lá do fim da página).
- Clicar numa ideia põe na caixa (fica verde com ✓ e a caixa pisca); clicar de novo tira. Nicho e Público são "escolha 1" (troca o texto). "usar todas" e "retirar todas" funcionam; escrever ou apagar à mão também acende/apaga as ideias.
- Bug corrigido: ideias com vírgula dentro (ex.: "jogadas, mortes e sustos") quebravam em pedaços na caixa e por isso o "retirar" não achava. Agora a vírgula dentro de uma ideia vira espaço e a IA é pedida para não usar vírgula.
- "procurando…" com ícone girando no botão e no painel; botão fica laranja no hover, faz um "clique" animado e fica verde quando chega; cada painel minimiza (▾/▸) e tem ↻ para buscar de novo. Linguagem ganhou sugestões. O Tom mostra os tons rápidos no mesmo painel.
- **O que o app aprendeu com você**: explicação em 3 passos animados (você revisa → o app percebe → você decide), contador de decisões com barra até as primeiras dicas, e cada dica mostra "O app percebeu" × "Se você aplicar". Dica nova por tipo de momento ("você rejeitou 3 de 3 sustos" → vira ✗ no perfil). Os pesos técnicos foram para "Ajuste fino (avançado)".

## Etapa 3 do redesenho — perfis de jogo (2026-12-04)
- Os perfis agora ficam em `C:\Users\Public\GameClipStudio\perfis` (fora da pasta do app): atualizações não apagam nem sobrescrevem. Na primeira vez, os perfis da pasta antiga `perfis/` do app são copiados para lá com as suas edições.
- **＋ Novo perfil**: digita só o nome do jogo → o app busca na internet (Claude com busca; sem ele, a IA local) → mostra "Achei: X (ano) · gênero — é esse?" → cria o perfil com palavras-gatilho, tipos de momento e duração do próprio jogo. Sem internet: "Criar sem a internet".
- **Tipos de momento por jogo** com chips de 3 estados (✗ não quero → ✓ quero → ⭐ quero muito), dá para tirar (×) e adicionar ("＋ outro tipo"). Ex.: Dead by Daylight tem perseguição, clutch/escapada, resgate do gancho, susto, fail, engraçado (sem "explosão").
- Perfis antigos são convertidos sozinhos: a barra antiga vira nível (≥ 1,3 = ⭐; < 0,5 = ✗).
- A IA de visão classifica nos tipos do perfil do jogo (antes eram 7 tipos fixos de GTA).
- **Para qual plataforma?**: Shorts, TikTok, Reels, As 3 e ✏️ Personalizado (mostra mínimo/máximo). Saiu a linha "pelo tipo de momento" e o seletor "Tipo de conteúdo".
- Novo vídeo › passo 1: "🎮 Qual perfil de jogo?" para escolher o perfil na hora de cortar.
- "Salvar configurações" também salva o perfil; restaurar e excluir perfil pedem confirmação (pop-up); excluir guarda cópia `.excluido.bak`.

## Etapa 2 do redesenho — menu novo e Assistente-guia (2026-12-04)
- Menu: nova aba **Produção** (etapas do corte + execução atual + log ao vivo), saiu do Início. O app vai para lá sozinho depois de Cortar; bolinha piscando no menu enquanto corta; o chip de status leva para lá.
- **Início** ficou só com os primeiros passos, o "começar um vídeo" e o rascunho.
- **Programa → Configurações** (só o nome; os campos são os mesmos).
- Compilado escondido do menu (volta depois como opção de "vários vídeos").
- **Assistente-guia**: o "Me guia" explica a aba aberta e faz um tour que escurece a tela e ilumina item por item (Voltar/Próximo, setas ← →, Esc fecha). No Novo vídeo, o tour troca de passo sozinho. Itens escondidos são pulados. Primeira visita a cada aba: o botão pisca.
- Tela de canais: botões Entrar/Excluir com pop-up, canal novo em branco, nome repetido barrado, exclusão guarda cópia `.bak`.

## 🟢 Lote de extras: exportar, lixeira, molduras, vinheta, Ctrl+K e relatar problema

- **Prontos › cada Short**: **💬 .srt** (legenda separada, no tempo do Short final, palavrão mascarado se o bip/máscara
  estiver ligado), **🎞️ GIF** (3 s do momento mais forte, 360 px, para Discord/X) e **✂️ Premiere/DaVinci** (pasta
  `edicao_<N>/` com o trecho em 16:9, a facecam recortada quando o app sabe onde ela está, voz e som do jogo em faixas
  separadas, `legenda.srt` e `timeline.xml` — Arquivo › Importar). Sem o vídeo original (já limpo), vai o Short pronto.
  `studio/extras.py`.
- **Lixeira com desfazer**: 🗑 num vídeo ou num Short agora MOVE para `<pastaBase>/_lixeira` (30 dias). Em Prontos,
  "🗑 Lixeira (n)" mostra os itens com **↩ Desfazer** e **apagar de vez**. O que estava na fila de publicação não volta
  para a fila sozinho. `studio/lixeira.py`.
- **Novo vídeo › 3 · Cortes › 🖼️ Moldura**: post de rede social (nome + texto em cima, fundo branco), notícia urgente
  (faixa vermelha "URGENTE") ou cartão arredondado (vídeo menor sobre o fundo desfocado). Texto vazio = título do corte.
- **🎬 Vinheta**: um vídeo seu no começo (intro) e/ou no fim (outro) de cada Short, nas duas versões (com e sem música).
  Conta no tempo do Short. `studio/moldura.py`. A logo já existia (marca d'água).
- **Ctrl+K**: busca um vídeo ou Short pelo nome e leva direto a ele (Revisar, se estiver esperando você; senão Prontos).
- **Programa › 🆘 Relatar problema**: gera `_diagnostico/diagnostico_<data>.txt` com a checagem do sistema, a config sem
  chaves/tokens/cookies/e-mail e o fim dos logs. Nada é enviado. `studio/diagnostico.py`.
- Ideias vistas no NeonClipping/reelsaw; código próprio. Ficou de fora: "avisar modelo de IA que vai sair do ar".

## 🟢 Lote: palavrão, conferir antes de postar, nota em 4 partes e linha do tempo

- **Novo vídeo › 3 · Cortes › 🤐 Palavrão** (tudo desligado por padrão): **bip** (a sua voz some e entra um "piii";
  o som do jogo continua), **esconder na legenda** ("porra" → "p****") e **desfocar a facecam** naquele instante
  (layouts gameplay + webcam, foco no rosto e 2 pessoas). Lista comum PT/EN pronta + "palavras a mais".
  Roda depois do corte de silêncios e antes dos efeitos/música; com as faixas do OBS a música também silencia a voz
  no palavrão. Ideia vista no NeonClipping, código próprio (`studio/censura.py`).
- **Meu canal › 🚫 Palavras a evitar**: no Revisar, o card ganha "⚠️ Conferir antes de postar" quando elas aparecem no
  título, gancho, descrição, texto do topo ou na fala. Palavrão no título/gancho sempre avisa (o bip não limpa texto).
- **Nota em 4 partes** no card (gancho, engajamento, valor, compartilhar) e selo **✅ Pronto pra postar** (nota 70+,
  nenhuma parte abaixo de 45, nada para conferir, até 60 s). O card diz o que falta para o selo. `studio/checagem.py`.
- **Revisar › 🕒 Linha do tempo do vídeo**: os candidatos em blocos (verde = aprovado, azul = pronto, vermelho =
  rejeitado); clicar abre o player; **arrastar** marca um trecho seu. Ou **digitar**: `1:35:00 até 1:36:00`,
  `1h35m até 1h36m`, `95:00 - 96:10`. O corte entra já aprovado (id `m01`, `m02`…), com nota e sparkline.
- Já existia: "usar em todos" (botão no Ajustar). Ficou de fora: baixar só o áudio primeiro (só ajuda link do YouTube).

## 🟢 Marca d'água

- **Novo vídeo › 4 · Legenda › ©️ Marca d'água** (desligada por padrão): texto (vazio = `@nome do canal`) ou **logo PNG**
  ("🖼️ Escolher logo…"), canto (topo/baixo × esquerda/direita), tamanho e opacidade — aparece na prévia do celular.
- Fica fora das zonas cobertas pelo app (topo a 14 %, rodapé a 22 %, longe da coluna de botões) e, se cair do mesmo
  lado que a legenda, **troca de lado sozinha** (a prévia avisa).
- Texto entra no próprio .ass (sem render extra, não sofre zoom); o logo entra no mesmo render, por cima do zoom.
- Logo adaptado de **NeonClipping** (`styling.py`, watermark, © 2026 Ajay K Meena, **AGPL-3.0**) — uso pessoal.

## 🟢 Efeitos: barra de progresso, final em loop, sons e flash

- **Novo vídeo › 3 · Cortes › ✨ Efeitos** (todos desligados por padrão):
  - **Barra de progresso** no topo (no rodapé brigaria com a barra do próprio Shorts/TikTok);
  - **Final em loop**: os últimos 0,3 s fundem no primeiro quadro — o vídeo "dá a volta" sem emenda;
  - **Sons de impacto e whoosh**: impacto nos picos de ação (até 6, a cada 4 s+), whoosh em cada emenda do corte de
    silêncios (até 8). Sons sintetizados, sem arquivo;
  - **Flash** branco rápido no momento mais forte (até 2).
- Entram depois do corte de silêncios (tempos do Short final) e antes da música; com faixas separadas do OBS os sons
  são remixados junto com a música. Se falhar, o Short sai sem efeitos e o log avisa.
- Código adaptado de **NeonClipping** (`clip_effects.py`, © 2026 Ajay K Meena, **AGPL-3.0**) — uso pessoal liberado.
  Se o app um dia for distribuído/vendido/oferecido online, o código todo precisa ser aberto sob AGPL.

## 🟢 Zoom de ênfase

- **Novo vídeo › 3 · Cortes**: "🔍 Zoom de ênfase" + "Força do zoom (%)" (padrão 10; 5–15). Desligado por padrão.
- A imagem aproxima por ~1 s nas **palavras-gatilho do jogo**, palavras fortes (as que ganham emoji), risadas e
  **picos de ação**; no máximo 1 a cada ~6 s, com pelo menos 4 s entre eles.
- Entra no mesmo render, **antes da legenda**: a imagem aproxima, a legenda fica parada e nítida; mantém os 60 fps.
- Técnica adaptada de **ClipForge** (`reframe/layouts.py`, ZOOM_EXPR, MIT) — lá o zoom é num ritmo fixo a cada 12 s.

## 🟢 Corte de silêncios (jump cut)

- **Novo vídeo › 3 · Cortes**: "✂️ Tirar silêncios longos de dentro do corte" + "Cortar pausas maiores que (s)" (padrão 0,75).
  Desligado por padrão.
- Pausa longa da sua fala vira 0,15 s, e o "hã/ahn/hum" sai também do **áudio** — mas **só onde o jogo está parado**
  (sem impacto, clarão, grito ou risada): calado no meio de uma perseguição continua no Short.
- Roda no Short já legendado (legenda continua sincronizada) e antes da música (a música não fica picotada; voz e jogo
  seguem os trechos mantidos). Se falhar, o Short fica com as pausas e o log avisa.
- Código adaptado de **ClipForge** (`backend/app/pipeline/fillers.py`, MIT, © 2026 Lunar0769) — aviso de licença
  em `studio/jumpcut.py`.

## 🟢 Overhaul 8: checagem do sistema, armazenamento e erros em linguagem simples

- **Chip "sistema" no topo** (verde ✔ / amarelo ⚠ / vermelho ✖): leva a **Programa › Checagem do sistema**, que mostra
  FFmpeg, Python do motor, yt-dlp, modelo de rosto, Whisper (se a transcrição é no PC), placa de vídeo (NVENC), as duas
  IAs, espaço em disco e se a pasta de trabalho aceita gravação — cada item vermelho tem o conserto (Instalar
  automaticamente, Ligar o Ollama, Abrir Transcrição e IA, Ver armazenamento). Rechecado a cada 3 minutos.
- **Programa › Armazenamento**: espaço livre do disco, quanto a pasta de trabalho ocupa (Shorts prontos x temporários),
  lista por execução e **Limpar temporários** (2 cliques). Só limpa execuções **concluídas**: Shorts prontos,
  miniaturas, textos, projetos aguardando revisão e execuções que dá para continuar nunca são tocados.
- **Erro em linguagem simples**: quando uma execução falha, o Início mostra um cartão com o que houve (vídeo privado,
  sem internet, disco cheio, cookies, arquivo corrompido, Ollama desligado, falta de memória…) e o que fazer; o texto
  técnico fica em "detalhe técnico". Erros inesperados das rotas também viram frase simples no aviso.
- **Hardlink não conta como espaço**: o vídeo do PC ligado na pasta (mesmo arquivo do original, sem cópia) aparece
  como "🔗 compartilhado com o original" e fica fora de "temporários" e de "dá para liberar" (antes parecia 6 GB a
  liberar quando eram 58 MB).
- Novos: `studio/sistema.py`, `studio/erros.py`; rotas `/api/sistema/checar`, `/api/armazenamento`,
  `/api/armazenamento/limpar`; `estado.erro`.
- Ideias tiradas só da documentação pública do NeonClipping (sem código).

## 🟢 Overhaul 7: teste completo + correção da legenda invisível

- Teste de ponta a ponta numa pasta isolada (vídeo de teste por hardlink): 22 candidatos, IA de visão e ranking,
  2 Shorts renderizados com legenda em português + inglês, música do PC e textos de publicação.
- **Corrigido (bug antigo)**: o campo de cor do navegador não aceita "sem destaque" e gravava `#000000`; com 1 palavra
  por vez a palavra saía preta com contorno preto (invisível). Agora destaque da mesma cor do contorno/caixa = sem
  destaque, e a tela mostra "sem destaque" como branco. Vale também para canais já salvos (o arquivo não é alterado).
- Player da revisão: "por que esse momento" mostra também o motivo do foco (pico de ação, frase completa).

## 🟢 Overhaul 6: o seu jeito de editar (sugestões, referências, clipes, aprendizado)

- **Novo vídeo › 1**: "Como é esse vídeo?" — *Gravação longa* ou *Clipes já editados* (tirar o que sobra no começo/fim
  ou juntar num compilado). Links de referência ("copiar o estilo" vai para a IA; "baixar e usar" entra na fila) e
  "Como eu quero a edição" com sugestões em um clique.
- **Novo vídeo › 2**: "Que tipo de momento você quer mais" (equilibrado / ação / falas) muda os pesos; corte termina com a
  **frase inteira** (`selecao.fraseCompleta`).
- **Novo vídeo › 4**: tira "hã", "ahn", "hum", "éé" só da legenda (`legenda.tirarVicios`).
- **Novo vídeo › 5**: "Usar uma música do meu PC…" copia o arquivo para a pasta de músicas e já deixa como fixa.
- **Meu canal**: sugestões da internet por jogo (Claude + busca; sem internet avisa), por campo ou todas; usar todas /
  retirar todas / um por um. Tom em chips (volta ao zero quando troca o jogo). **Palavras de ouro** (vão para a IA).
- **Aprendido com você** (Início e Meu canal): duração preferida, início/fim, layout e pesos, com **Aplicar** e
  **esquecer** (guarda .bak). Nada muda sozinho.
- Servidor: `/api/canal/sugestoes`, `/api/aprendizado/resumo`, `/api/aprendizado/esquecer`, `/api/musica/importar`,
  `/api/arquivos?tipo=audio`.
- Limite honesto: o app ainda **não** corta silêncios no meio de um clipe; só tira sobras do começo/fim e os vícios da legenda.

## 🟢 Overhaul 5: Tutorial e Assistente "Me guia"
- **Tutorial** de 5 telas (botão no pé da barra lateral). Abre sozinho na primeira vez que você entra num canal;
  ← → e Esc funcionam.
- **Assistente "Me guia"**: lista os 9 passos do vídeo até o Short postado, marca o que já foi feito e, em
  **Me mostra**, leva até a tela certa e **ilumina** onde clicar (o resto escurece). A barrinha mostra o progresso.

## 🟢 Overhaul 4: legenda com prévia ao vivo, zonas seguras e inglês
- **Passo 3 · Para qual plataforma?** YouTube Shorts (ideal 20–45 s, aceita até 3 min), TikTok (20–35 s, até 10 min),
  Instagram Reels (15–30 s; acima de 3 min não é recomendado). Com várias marcadas, sugere o tempo que serve para
  todas (as 3 = 20–30 s) e **Usar a sugestão** grava no perfil do jogo. Em 16:9 avisa que é para o YouTube normal.
- **Passo 4 · Legenda**: celular com **prévia ao vivo** (as palavras andam como no Short) e as **zonas seguras** em
  vermelho (onde o app cobre o vídeo). Avisa "⚠ TikTok cobre parte da legenda" ou "✓ legível em…".
- Opções novas: posição **topo / centro / rodapé** (sempre fora das zonas cobertas), **ajuste fino** da altura,
  **fundo retangular** semitransparente (cor e opacidade), **sombra**, **brilho neon**, emojis **sem / poucos /
  muitos** (com exemplos) e **idioma**: original, **inglês** (a IA traduz a sua fala) ou **os dois**.
- 8 estilos prontos em cartões: Clássico, Gameplay, Impacto, Mínimo, **Caixa, Karaokê, Neon, Sombra**.
- O Short final usa exatamente isso (`studio/legenda.py`): mesmas margens da prévia, tradução guardada em
  `tr_<vídeo>_<n>.json`. Se a tradução falhar, a legenda sai no original (o corte nunca para por isso).

## 🟢 Overhaul 3: Novo vídeo em 6 passos + rascunho
- **Novo vídeo** virou um passo a passo: 1 Vídeo · 2 Trechos · 3 Cortes · 4 Legenda · 5 Música · 6 Publicação.
  Barra de passos no topo (clica para pular), **← Voltar / Próximo →** embaixo. Cada passo **salva sozinho** ao avançar.
- Passo 6 tem o **resumo** ("Tudo pronto?") com "mudar" em cada linha, e os botões **Cortar** / **Guardar para depois**.
- **Rascunho**: o vídeo escolhido e o passo onde você parou ficam guardados. No Início aparece "Rascunho: … parou em
  4 · Legenda · salvo há 2 h" com **Continuar** e **descartar**. Some quando o vídeo vai cortar ou para a fila.
- A busca (Ctrl+F) e os botões "Configurar/Preencher" abrem o passo certo.
- Depois de clicar em Cortar, o app vai para o Início para você acompanhar.

## 🟢 Overhaul 2: barra lateral com 7 áreas
- As 5 abas de cima viraram uma **barra lateral**: Início · Novo vídeo · Revisar · Prontos · Agenda · Meu canal · Programa.
- **Início**: primeiros passos, botão "Começar um vídeo novo", o fluxo ao vivo e o log.
- **Novo vídeo**: o vídeo (link/arquivo/compilado) e tudo que decide o corte (trechos, cortes, legenda, áudio, música,
  publicação, rotina). **Meu canal**: perfil do canal e do jogo + "Aprendido com você" (pesos e sugestão pelo histórico).
  **Programa**: transcrição, IA e avançado.
- Revisar = antiga Candidatos, Prontos = antigo Histórico, Agenda = antiga Programação (mesmas funções e atalhos).
- Nenhuma função saiu: todos os campos e botões são os mesmos (mesmos IDs), só mudaram de lugar.

## 🟢 Overhaul 1: nome Clutch Studio e cores novas (v2.0.0)
- Nome do app: **Clutch Studio** em todas as telas, nos launchers (`Clutch Studio.bat`, `Instalar Clutch Studio.bat`),
  no título da janela e no cabeçalho do servidor. Saíram as menções ao app de origem e a nomes de pessoas.
- Continua igual: porta 8480 e pasta de trabalho `C:\Users\Public\GameClipStudio` (seus projetos, fila e canais
  não mudam de lugar).
- Ao abrir, o app novo reconhece uma cópia ANTIGA ainda aberta na porta 8480, pede para ela fechar e assume o lugar.
- Cores: verde "clutch" `#C8F031` nas ações (texto escuro em cima), fundo grafite, laranja para atenção.
  Fontes: Barlow Condensed (títulos) e Figtree (texto). Logo novo (o "C" com o play). Seleção de texto, barras de
  rolagem e foco do teclado no tema.
- Base: `replica/recon.md` (o que aprender com reelsaw, ClipForge, autoclipper e NeonClipping, só ideias) e
  `previa/index.html` (prévia aprovada).

## 📘 FINAL: documentação
- `README.md` reescrito para o Clutch Studio (era o do app de origem): identidade, fluxo, abas, o que cada etapa acrescentou.
- `LEIAME-PRIMEIRO.txt`: o uso no dia a dia (OBS → Cortar → Candidatos → 📂 postar, compilado, configurações).
- **Novo `CLAUDE.md`**: as regras do projeto e a arquitetura, para qualquer sessão futura do Claude seguir.
- `docs/ARQUITETURA.md`: tabela "arquivos por etapa" atualizada com o que foi feito de verdade.

## 🧠 Etapa 10: aprender com o uso
- **Novo `studio/aprendizado.py`**. Cada decisão sua na aba Candidatos (✅ A aprova, ❌ R rejeita, ✎ E ajusta
  início/fim) vira uma linha em `<pasta base>\historico_decisoes.json`, com os sinais do candidato.
  "Aprovar os N melhores", "rejeitar abaixo de X" e o modo automático ficam marcados como `lote` e **não ensinam**
  (não dizem o que você gosta).
- Configurações → Seleção → **"🧠 Ajustar pesos pelo meu histórico"**: compara os aprovados com os rejeitados em
  cada grupo (texto, áudio, rosto, imagem, jogo) e sugere novos pesos numa tabela com o motivo. Também avisa se
  você costuma mexer no início/fim ("você atrasou o INÍCIO em 2 s em média"). **Só sugere**: "Usar estes pesos"
  preenche os campos e você confere e clica em Salvar. Precisa de 10 decisões, 3 de cada lado.
- Teste simulado (7 aprovados com muita ação do jogo × 7 rejeitados): o peso "jogo" foi sugerido de 1,0 para 1,6
  e "imagem do jogo" de 0,4 para 0,3. As 7 decisões em lote ficaram de fora.

## 📂 Etapa 9: publicação multiplataforma
- **Novo `studio/publicar_textos.py`**. Cada Short pronto (e cada compilado) ganha uma pasta organizada:
  `<pasta base>\<jogo>\AAAA-MM-DD_tema\` com `youtube_shorts.mp4` (com música), `tiktok_reels.mp4` (sem música),
  `titulo.txt` (**3 opções**: direto, pergunta, meme), `descricao.txt` (gancho + contexto + pergunta para comentar)
  e `hashtags_youtube.txt` / `hashtags_tiktok.txt` / `hashtags_instagram.txt`.
- Os textos vêm da IA local (Ollama; o Claude é o plano B), seguindo o Perfil do jogo e o nicho/tom do canal.
  Sem IA, monta tudo do título/gancho do ranking. `#shorts` só no YouTube; hashtags nunca na descrição.
- Os vídeos da pasta são **hardlinks**: não ocupam espaço de novo.
- Histórico: botão **📂 postar** abre essa pasta (passe o mouse para ver os 3 títulos).
- Configurações → Publicação → "📂 Pasta organizada para postar" (ligado por padrão). O upload para o YouTube
  continua igual; TikTok e Instagram só ganham os arquivos.
- Teste com o gemma4:12b: 6 s por Short.

## 🎞️ Etapa 8: compilados
- **Aba Cortar → "🎞️ Compilado"** (o botão na aba Candidatos continua). Junta momentos de um ou de vários vídeos.
- **Temas**: 😂 Momentos engraçados, 💀 Top fails, 💥 Top momentos de ação, 📅 Melhores da semana, 🎬 Sem tema.
  O tema pré-marca os momentos (pelo tipo, ou pela data na "semana"), escreve o título ("💀 TOP 5 FAILS no GTA 6")
  e põe uma faixa com o tema nos 2,5 s iniciais. Nos "Top N" cada momento ganha o número (#5 … #1), em contagem
  regressiva: o #1 fecha.
- **Ordem** padrão nova: por nota, **o melhor no final**. Continuam as opções "o melhor no começo" e "o 2º melhor abre".
- **Transições curtas** (0,18 s): corte seco, ⚡ flash branco ou 🌑 escurecer. Elas não mudam a duração das peças,
  então as trocas continuam caindo na batida da música.
- **Formato**: 📱 Short (até 60 s, como antes) ou 🖥️ **vídeo longo 16:9** (até 15 min, 30 momentos, cada momento
  inteiro até 60 s, gameplay inteira, música só de fundo).
- "Só os que eu aprovei" filtra a lista (✅ marca os aprovados).
- As peças agora têm a legenda queimada no mesmo render (um render a menos por peça) e o áudio final usa o
  "Igualar o volume" da Etapa 7.
- Teste: "Top 3 fails" com flash e música (42 s, -13,4 LUFS, em ~1 min) e "Melhores da semana" longo
  (2 momentos, 95 s, 1920×1080).

## 💬 Etapa 7: legendas de gameplay, texto no topo e áudio
- **Estilos de legenda** (Configurações → Legenda): fonte (Arial Black, Impact, Bahnschrift, Segoe UI Black),
  palavras por vez (1 a 5, a falada destacada em outra cor e um pouco maior), TUDO EM MAIÚSCULAS e emojis
  automáticos (😂 no "kkkk", 💥 em "explodiu", 🚓 em "polícia"…).
- **Presets**: Clássico, Gameplay, Impacto, Mínimo. Escolher um preenche os campos; "⭐ Salvar este estilo como
  preset" guarda o seu.
- **Texto no topo**: frase de gancho grande e amarela nos 2 primeiros segundos (ex.: "ELE NÃO ESPERAVA ISSO 😂").
  A IA sugere; dá para trocar em ✎ Ajustar → "Texto no topo" (vazio = nenhum). Funciona com a legenda desligada.
- **Áudio do Short** (seção nova): "Igualar o volume" (loudnorm, -14 LUFS, ligado por padrão) e "Música de rádio
  no som do jogo" (EXPERIMENTAL, desligado por padrão): acha trechos com batida de música na faixa do jogo e
  abaixa/silencia só eles. Precisa das faixas separadas do OBS.
- Correção: a câmera que você arrastava no ✎ Ajustar (📷) não chegava ao render final. Agora chega.

## ⚡ Etapa 6: render rápido
- **Novo `studio/encoder.py`**: um lugar só decide como o vídeo é codificado. Configurações → Cortes →
  **Render do vídeo**: "⚡ Velocidade" (padrão: `h264_nvenc` na RTX, preset p5 + AQ, CQ 21) ou "💎 Qualidade
  máxima" (x264 slow CRF 17). Sem NVENC, ou se ele falhar no meio de um render, refaz sozinho no x264
  (o aviso aparece no log e o status embaixo da opção diz qual está em uso).
- O gargalo não era só o encoder. Também mudou:
  - os quadros vão do Python para o ffmpeg já em yuv420p (metade dos bytes; o ffmpeg convertia num núcleo só);
  - o áudio do corte **pula direto para o trecho** (antes o ffmpeg decodificava o áudio desde o começo do vídeo);
  - ler o vídeo e montar o quadro acontecem ao mesmo tempo (threads no `write_layout`/`write_crop`);
  - **a legenda é queimada no MESMO render** (antes era um 2º render inteiro, que ainda usava o padrão do
    ffmpeg, x264 CRF 23, e perdia nitidez). A legenda agora é feita antes do render (ela vem do vídeo original).
    Cortes retomados de um checkpoint antigo continuam queimando a legenda como antes (`legendaNoRender`).
- Medido (corte de 34 s, 1080p60 → 1080×1920, com legenda): **38 s → 16 s** no ⚡ Velocidade; 38 s → 22 s no 💎.
  Qualidade (SSIM contra o x264 slow CRF 18): NVENC 0,994 × x264 0,991. Arquivo ~2× maior (o YouTube recodifica).

## 🎬 Etapa 5: layouts 9:16 para gameplay
- **Novo `motor/movimento.py`**: acha ONDE está a ação (~10×/s, ~3 s para 50 s de vídeo). Desconta o giro da
  câmera do jogo; em 3ª pessoa o seu personagem fica no meio, então: câmera girando → zoom no centro; câmera parada
  e algo andando de lado → o zoom vai até lá **sem nunca tirar o centro do quadro**. Suavizado (sem tremer).
- **"só a gameplay · com zoom (tela cheia, segue a ação)"** (`centro`): agora segue a ação (antes era fixo no centro).
- **Novo "só a gameplay · inteira em cima + zoom da ação embaixo"** (`dividido`): o jogo inteiro na largura toda
  em cima e um zoom de 1,6× na ação embaixo, com um filete separando.
- **Gameplay + webcam revisado**: se a cena não tem webcam, em vez de um recorte errado usa a gameplay com zoom.
- **Automático**: sem rosto estável (confiança ≤ 30 %) → gameplay com zoom (antes: recorte central fixo).
- A prévia 📱 do Ajustar mostra o zoom andando junto com o vídeo (`/api/projeto/movimento`, cache
  `movimento_cand_<id>.json`, apagado pelo "Limpar").
- Formatos 1:1, 4:5 e 16:9 continuam valendo para todos.
- Teste no vídeo de 59 min (46:35–47:09): o carro do jogador aparece em todos os quadros nos 2 layouts.

## 🎯 Etapa 4: cortes focados na ação
- **Picos de ação viram candidatos mesmo sem fala** (batida, explosão, tiro, grito, risada, clarão): o corte
  começa ~2,5 s antes do pico e segue enquanto a ação continua. No card: "🎯 pico de ação (achado sem precisar de fala)".
- **Foco na ação**: se o trecho tem ação e o começo é tela parada ou quase sem fala, o app corta essa parte e
  deixa só o contexto antes do pico (e corta cauda parada no fim). Fala no começo é contexto: não corta.
  No card: "✂️ focado na ação: cortei N s…". Nunca fica abaixo da duração mínima do perfil do jogo.
- **Gancho**: ação forte nos primeiros 3 s também conta como gancho (não só a frase).
- Configurações → Seleção: "Focar na ação" (liga/desliga) e "Contexto antes da ação" (1–5 s, padrão 2,5).
- Teste no vídeo de 59 min (mesmos sinais, antes × depois): 22 → 22 candidatos; **9 agora vêm de picos de ação**;
  duração média 64 → 55 s; o melhor candidato local passou a ser um trecho de ação (46:22–47:09, 47 s) que antes
  só aparecia dentro de um corte de 82 s. Como o jogador fala quase o tempo todo nesse vídeo, o foco cortou o
  começo de só 1 candidato (18 s de enrolação) — o esperado: fala é contexto.

## 🔍 Layout "só a gameplay · com zoom (centro, tela cheia)"
- **Novo layout `centro`**: recorte fixo do CENTRO da gameplay em 9:16, altura inteira, preenchendo a tela
  (as laterais ficam de fora). Sem procurar rosto/webcam → render rápido. A prévia 📱 mostra exatamente isso.
- Agora há 2 opções só de gameplay: **com zoom** (tela cheia) e **inteira, sem zoom** (fundo desfocado).

## 🎮 Layout "só a gameplay · inteira, sem zoom" + prévia do Ajustar mais nítida
- **Novo layout `inteiro`** (Ajustar → Layout da cena): o quadro 16:9 TODO na largura do celular, sem zoom e sem
  procurar rosto/webcam; em cima e embaixo, a própria cena desfocada e escurecida (igual ao formato 16:9).
  Pula o `layout_cena.py` (não há nada para detectar) → renderiza mais rápido. O botão "Ajustar a câmera" some.
- A prévia do celular 📱 desenha exatamente isso (fundo desfocado + jogo inteiro).
- **Qualidade**: a prévia do Ajustar era um arquivo **480p crf 30** (leve, para abrir rápido) — por isso parecia
  borrada. Agora é **720p crf 24**, e o desenho do celular respeita telas com zoom/4K. Prévias antigas são
  refeitas sozinhas. **O vídeo final nunca usou a prévia**: sempre sai do original em 1080×1920.

## Correção: visão local voltando vazia ("motivo: length")
- Causa (medida no vídeo de 59 min): o `qwen3-vl:8b` instalado é a versão *thinking* e **raciocina mesmo com
  `think: false`** (o Ollama 0.40.19 ignora o pedido para esse modelo): 600–3.500 tokens de raciocínio. O pedido
  (4 imagens + texto) ocupava ~4.700 dos 8.192 de contexto; quando o raciocínio passava dos ~3.490 que sobravam,
  a resposta era cortada antes do JSON → vazia → plano B (Claude). 2–4 de 15 candidatos por vídeo.
- `ia.py`: pedidos com imagem reservam 8.192 tokens para a resposta (`SAIDA_RESERVADA_IMAGENS`); se ainda assim
  voltar vazio por falta de espaço depois de pensar, tenta 1 vez com o dobro antes do Claude. A mensagem de erro
  agora diz "ele pensou demais" em vez de "texto grande demais".
- Teste: c02 e c12 (que falhavam) e c09 voltaram do modelo local em 14–28 s.

## 😂 Compilado engraçado
- **Novo** `studio/compilado.py` + botão **😂 Compilado engraçado** na aba Candidatos.
- A janela lista os momentos de **todos os projetos** que ainda têm o vídeo original: "engraçado" primeiro
  (até 5 já marcados), depois fail/bug, depois os outros. Escolhas: melhor momento **no começo** (gancho) ou
  **no final** (clímax), a música (a das Configurações, sem música ou uma da lista) e o título (ou automático).
- Cada momento vira uma peça de 8–15 s: ~2,5 s antes do pico (risada, grito, impacto ou clarão) + a reação.
  Total ≤ 60 s, de 2 a 7 momentos.
- Com batida marcada: cada peça dura **compassos inteiros** (4 batidas) → toda troca de cena cai na batida, e o
  **drop** cai no pico do melhor momento. Música calma (automático) → só de fundo.
- Cada peça é renderizada como um Short normal (layout, câmera ajustada, legenda) e as peças são emendadas.
  Saída no Histórico: com música + sem música (TikTok/Reels) + youtube.txt, prontos para Publicar/Fila.
- `pipeline.py`: o render de um trecho em pé (`render_vertical`), a legenda de um trecho (`legenda_trecho`) e a
  escolha do layout (`decidir_layout`) viraram funções usadas pelo corte normal e pelo compilado (sem mudar o resultado).
- Teste (pasta isolada, 3 momentos do clipe de 19/11, eletrônica 129 BPM): 44,7 s; graves do drop entram em
  **2,32 s** (pico da explosão em 2,33 s); trocas de cena em **14,883 s** e **29,767 s** (planejado 14,884 e 29,767).
  Corte normal conferido depois da mudança (render + legenda + música + versão sem música).

## Ajustar: prévia vertical 📱 + câmera ajustada à mão 🎥
- No **Ajustar** do candidato, o vídeo agora aparece em 16:9 e, embaixo, um **celular** mostra ao vivo como fica
  o Short (câmera na faixa de cima, jogo embaixo — o mesmo cálculo do `write_layout.py`). Formatos 9:16, 4:5,
  1:1 e 16:9.
- **🎥 Ajustar a câmera**: aparece um quadro azul sobre o vídeo (já no lugar que o automático usaria).
  Arrastar = mover; rodinha do mouse ou o zoom = aproximar/afastar. **↺ voltar ao automático** desfaz.
- Salvo no candidato como `camManual` [x, y, w, h] (normalizado). Câmera ajustada = layout "gameplay + webcam";
  no render a faixa de cima usa esse quadro fixo (`recorte_fixo`) e a tela fica sempre dividida.
- "aplicar layout, formato e janela a todos" leva a câmera junto (a webcam fica no mesmo lugar no vídeo todo).
- A análise guarda a webcam achada (`camSugerida`) para a prévia do automático ficar parecida com o render.
- Salvar só câmera/textos não apaga mais a prévia (só some quando o início/fim mudam).
- Testado no clipe de 19/11: quadro arrastado na prévia → o render 9:16 saiu com a câmera nesse mesmo recorte.

## Música — parte 3: sincronia com a batida (automático | sempre | só a música)
- **Novo** `motor/batida.py` (só numpy): mede o **BPM**, a **clareza da batida** (0–1: bateria marcada ≈ 1,0;
  acordes calmos ≈ 0,4), a grade de batidas e o **drop** (maior subida de energia, refinada na onda em 5 ms).
  Testado em 3 músicas geradas: eletrônica 128 BPM com drop em 16,41 s → 129 BPM, drop 16,402 s;
  funk 100 BPM → 99,5 BPM, sem drop; piano calmo → clareza 0,40 (não marcada).
- `studio/musica.py`: `analisar_batida` (cache em `_musicas/_batidas/`), `pico_do_corte` (impacto do jogo,
  grito ou clarão mais forte do corte) e `plano_sincronia`:
  - **automático**: batida marcada (≥ 0,6) **e** momento forte no corte (≥ 0,4) → o **drop** cai nesse momento;
    senão, só música de fundo;
  - **sempre**: sempre encaixa (sem momento forte, o drop cai a 1/3 do corte);
  - **só a música**: começa do início da música.
  Sem drop claro, uma batida cai no momento (pula compassos inteiros para a batida ficar no lugar).
- `studio/pipeline.py`: o render usa esse ponto de partida; o log e o `youtube.txt` dizem o que aconteceu
  ("🥁 o drop da música (0:16) cai no clarão na tela aos 10.0 s do corte · 129 BPM").
- Teste no clipe de 19/11 (30–45 s, explosão aos 10 s): o grave do drop entra em **10,00 s** no Short final.
- Histórico: passar o mouse em "▶ abrir 🎵" mostra a música e a sincronia.

## Música — parte 2: a música entra no Short + 2 versões + youtube.txt
- `studio/musica.py` → `mixar()`: a imagem do corte é **copiada** (não renderiza de novo) e só o áudio muda:
  sua voz (faixa do microfone) + som do jogo (× "Volume do som do jogo") + música (× "Volume da música", com
  entrada/saída suaves). **Abaixa a música quando você fala** usando a faixa da voz (sidechain; medido no clipe de
  19/11: a música desce 11–21 dB enquanto você fala e volta ao normal ~0,5 s depois). Música curta repete.
  Vídeo com áudio misturado (sem faixas separadas): áudio original + música, sem abaixar na fala.
- `studio/pipeline.py` → `_musica_no_corte()`, logo depois de gravar o Short final:
  - `final_short_<id>_<N>.mp4` = versão **YouTube Shorts COM música** (é a que o app publica no YouTube);
  - `tiktok_reels_<id>_<N>.mp4` = versão **sem música** (áudio original) para TikTok/Reels;
  - `youtube_<id>_<N>.txt` = título, descrição, hashtags, nome da música e dicas (aviso de bloqueio se > 60 s).
  Se a música falhar, o Short fica sem música e o log avisa — o corte nunca é perdido.
- Histórico: botões "▶ abrir 🎵", "📱 sem música" e "📝 youtube.txt" em cada Short.
- Ainda sem sincronia com a batida (a música começa do início dela): isso é a parte 3.

## Música — parte 1: escolher a música (configuração, pasta do PC, link do YouTube)
- **Novo** `studio/musica.py`: lista as músicas de uma pasta do PC (vazio = `<pasta de trabalho>/_musicas`);
  baixa **só o áudio** de um link do YouTube com o yt-dlp que já vem no motor (m4a, até 15 min / 60 MB);
  `escolher()` sorteia uma música ou usa a fixa (será usada na parte 2).
- `studio/config.py`: seção nova `musica` — ligada/desligada (padrão **desligada**), fonte, pasta, escolha
  (sortear | sempre a mesma), volume da música (25 %), abaixar na fala, volume do jogo (100 %),
  sincronia (**automático** | sempre | só a música) e as 2 saídas (Shorts com música + youtube.txt; TikTok/Reels sem).
- `app.py`: rotas `GET /api/musicas`, `GET /api/musica/ouvir` (só arquivos da pasta de músicas),
  `POST /api/musica/baixar`, `POST /api/musica/abrir-pasta`.
- Interface: Configurações → **🎵 Música** com aviso de direitos autorais, lista com ▶ ouvir e "usar esta",
  botão "⬇️ Baixar só o áudio", explicação de cada sincronia e aviso sobre a rádio do GTA (vem na mesma faixa
  do jogo; dá para baixar o volume do jogo ou desligar a rádio no jogo).
- Ainda **não** mexe no Short: a mixagem entra na parte 2 e a batida na parte 3.

## Etapa 3d — IA de visão diz o tipo do momento + sparkline em 3 cores
- **Novo** `studio/visao_momentos.py`: tira 4 fotos de cada candidato (início, meio, pico de ação, fim) e pergunta
  à IA de visão (qwen3-vl no PC; se falhar, Claude) o **tipo** (perseguição, explosão, bug, engraçado, fail, clutch,
  outro), uma **nota 0–10** e o **motivo** ("gato no volante do carro"). A nota × o **peso do tipo no perfil do jogo**
  vira o "score da visão". Guarda em `visao_<id>.json` (não pergunta de novo o mesmo trecho).
- Nota final = peso da IA × (média da IA de texto e da visão) + resto × score local (`ranking.combinar`).
- `studio/cortes.py`: o texto para a IA agora é de **gameplay** (ação no começo, momento completo, reações, bugs,
  fails; evitar menu/mapa/loading) com o nome do jogo e as palavras-gatilho do perfil. O antigo era de podcast.
- `studio/ranking.py`: a IA de texto recebe os sinais de gameplay e "o que aparece na tela" da visão.
- `studio/ia.py`: pedidos em JSON ao Ollama desligam o "pensamento" (`think: false`) — o qwen3-vl gastava a resposta
  inteira pensando e devolvia vazio. Agora: ~9–19 s por candidato no PC.
- Interface: selo do tipo na miniatura (😂 engraçado, 🚓 perseguição…), badge "👁️ visão", motivo da visão no card,
  sparkline com **vermelho = som do jogo/impactos, âmbar = sua voz/gritos/risadas, azul = trocas de cena**;
  Configurações → Seleção: caixa "👁️ A IA de visão olha a tela…".
- Teste no clipe de 19/11 02-51-50 (30–45 s): tipo "engraçado"/"bug" (gato no volante), nota 69 (antes 30).

## Etapa 3c — Palavras-gatilho do perfil do jogo entram na nota
- `studio/lexico.py`: `achar_gatilhos` — procura as palavras do perfil sem ligar para acento/maiúscula;
  pode escrever só o começo ("explodi" pega "explodiu"); palavra curta (até 4 letras) tem que ser inteira
  ("cai" não pega "caixarei"), menos risada ("kkkk" pega "kkkkkk").
- `studio/projeto.py`: sinal novo "palavra-gatilho do jogo" (grupo texto) — mais gatilhos por minuto = nota maior;
  gatilho nos 3 primeiros segundos fortalece o gancho. O card mostra quais palavras: `gatilho: “morri”`.
- Interface: dica no campo Palavras-gatilho; o peso "texto e gancho" virou "texto, gancho e palavras-gatilho".
- Teste no clipe de 22/11 ("Onde eu morri? Morri."): Genérico/GTA 6/Dead by Daylight → motivo `gatilho: “morri”`
  e o trecho 27–42 s subiu para 78; Fall Guys (sem "morri") não dá ponto.

## Etapa 3b — Imagem da gameplay (tela em ação, clarão, tela parada)
- `motor/analyze_video.py`: 3 sinais novos da **tela inteira** (antes só olhava o rosto da webcam):
  `movTela` (quanto a imagem toda se mexe — perseguição, tiroteio, câmera girando), `luz` (brilho) e
  `clarao` (a tela ficou bem mais clara de repente — explosão, tiro, flash). Custo: ~6 s por minuto de vídeo.
- `studio/projeto.py`: 3 sinais novos no score, no grupo "imagem do jogo" (peso `cena`):
  "tela em ação", "clarão na tela" e "sem tela parada" (menu, mapa, pausa e loading fazem o trecho perder ponto).
- Interface: o peso "cortes de cena" virou "imagem do jogo (tela em ação, clarões, cortes)".
- Teste no clipe de 19/11 02-51-50: o trecho 30–45 s (a perseguição com explosão) teve o maior agito (2,5×
  a mediana) e clarões; os trechos parados (6–7 s, 19–20 s, final) ficaram com movimento ~0,3.

## Duração dos cortes pelo perfil do jogo (adianta parte da Etapa 4)
- `studio/perfis.py`: 8 atalhos de duração (`DURACAO_PRESETS`) — por plataforma: TikTok 15–35 s,
  Reels 10–30 s, Shorts 20–45 s, As 3 20–35 s; por tipo de momento: Um momento só 10–20 s,
  Gancho + desfecho 20–35 s, Mini-história 35–60 s, Compilado 45–90 s. O botão escolhido fica em
  `duracao.preset` (só para acender o botão; quem manda são os números mín/máx). `duracao_do_canal(cfg)`.
- `studio/projeto.py`: os candidatos usam a **duração do perfil do jogo** (antes: 45–75 s fixos de podcast)
  e começam a cada metade da duração mínima (cortes curtos não ficam de fora).
- `studio/cortes.py`: o texto para a IA diz "entre <mín> e <máx> segundos" do jogo (antes: "45 e 73").
- Interface: atalhos com o tempo no nome em Perfil do canal → 🎮 Jogo atual (dica ao lado do botão aceso;
  número editado à mão = personalizado). Em Seleção dos trechos os campos antigos de duração viraram um
  aviso com link "ir para lá →".
- Teste no clipe de 22/11 (perfil Genérico 15–45 s): 2 candidatos (15 s e 24 s) em vez de 1 de 37 s.

## Interface — títulos em destaque + busca (Ctrl+F)
- `web/style.css`: títulos das seções (Perfil do canal, Seleção dos trechos, Cortes…) maiores, brancos,
  com barra roxa e linha embaixo; subtítulos (Transcrição, Faixas de áudio…) em roxo claro com barrinha.
- **Busca** no topo da tela do canal (fica fixa ao rolar): procura em todas as abas, sem ligar para
  acento ou maiúscula, pinta de amarelo o que achou, troca de aba e rola até lá. Ctrl+F abre,
  Enter = próximo, Shift+Enter = anterior, Esc = limpa. Listas (`<select>`) com a opção procurada ganham contorno amarelo.
  Só mexe no visual: ao limpar, a tela volta exatamente como era (`web/app.js`, fim do arquivo).

## Etapa 3a — Faixas de áudio do OBS (voz × jogo)
- **Novo** `motor/faixas_audio.py`: descobre qual faixa é a mistura, a voz e o jogo. Regra medida nos
  clipes do usuário: a mistura acompanha a soma das outras (correlação ≥ 0,9); a voz tem mais pausas e
  mais trechos vozeados; o jogo é a mais alta das que sobram; faixa muda é ignorada.
  Nos 4 clipes de teste: voz = faixa 2, jogo = faixa 3, mistura = faixa 1.
- **Novo** `studio/faixas.py`: decide as faixas uma vez por vídeo (`faixas_<id>.json`) conforme a config
  `audio.faixas` = automático | manual (`faixaVoz`/`faixaJogo`) | misturado. Nunca para a execução: na dúvida, misturado.
- `studio/transcricao.py`: transcreve **só a faixa da voz** (sem o barulho do jogo).
- `motor/analyze_audio.py`: aceita `voz=N jogo=M`. Sinais novos: `grito` (fala bem mais alta que a sua fala
  normal; calibrado: um "PORRA!" = 2,5× → 0,64), `jogo` (energia do som do jogo) e `impacto` (estouro
  repentino no som do jogo: explosão, tiro, batida).
- `studio/projeto.py`: 3 sinais novos no score — "grito / reação forte" (grupo áudio), "explosão / impacto
  no jogo" e "jogo agitado" (grupo novo **jogo**, peso nas Configurações). Marcas novas `grito` e `impacto`
  (a sparkline colorida vem na 3d).
- `studio/video.py`: arquivo .mkv importado agora mantém TODAS as faixas de áudio (antes o ffmpeg copiava só a 1ª).
- `studio/pipeline.py` + `ranking.py`: o log diz quem REALMENTE ranqueou (o plano B pode trocar Ollama → Claude).
- Interface: Configurações → "🎙️ Faixas de áudio do OBS" e "Peso: impactos e agito do jogo".
- O Short final continua com o áudio original completo (1ª faixa = mistura no OBS).

## Correção — layout dos pesos do perfil do jogo
- `web/style.css` (`.pj-pesos`, `.pj-peso`): o número de cada peso ("1.0") invadia o item vizinho.
  A barrinha de arrastar tinha largura mínima própria (~130 px) e não encolhia; agora ela encolhe
  (`minmax(0, 1fr)` + `min-width: 0`) e cada item tem no mínimo 240 px.

## Nuvem = Claude pela assinatura (no lugar da OpenAI)
- `studio/ia.py`: o provedor "nuvem" agora chama o programa `claude` (Claude Code) em modo
  não interativo (`claude -p`), usando o login da **assinatura** — sem chave e sem cobrança por uso
  (conta no limite do plano). `ANTHROPIC_API_KEY` é tirada do ambiente da chamada para nunca cair na API paga.
  Texto: sem ferramentas. Visão: os JPEGs vão para uma pasta temporária e o Claude só pode usar a ferramenta Read.
- Modelo do Claude nas Configurações: **Sonnet** (padrão), Haiku (mais rápido) ou Opus (mais caprichado).
  Canal antigo com `gpt-4o` vira `sonnet` sozinho.
- Transcrição: **sempre local** (faster-whisper). O Claude não transcreve áudio, então o whisper-1 da OpenAI saiu.
- Plano B: se o Ollama falhar, o app tenta o Claude (antes tentava a OpenAI com chave).
- `app.py`: botão **"Testar o Claude"** (manda uma pergunta minúscula e confere login/assinatura).
- Interface: campo "Chave OpenAI" removido; opções "no Claude (sua assinatura)"; Primeiros passos e lista de
  dependências mostram "Claude (assinatura)".
- `config.py`, `ranking.py`, `cortes.py`, `proc.py`, `transcricao.py`: tudo que checava a chave da OpenAI agora
  checa se o `claude` está instalado.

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
- Nome do app: **Clutch Studio** (`studio/__init__.py`, título e textos da interface).
- Porta **8480** (`app.py`). A 8479 continua sendo só do app original.
- Pasta de trabalho **`C:\Users\Public\GameClipStudio`** (`studio/config.py`).
- Não reaproveita mais nada do `CortesAuto` (nem Python, nem cookies): `PASTA_PRODUTO_N8N = ""`.
- Padrões 100% locais para canais novos: transcrição faster-whisper na GPU
  (`device: cuda` → float16), IA de texto Ollama `gemma4:12b`, visão Ollama `qwen3-vl:8b`.
  A OpenAI continua como opção, desligada.
- Categoria padrão do YouTube: **20 = Jogos** (opção adicionada na lista).
- Launchers próprios: `Clutch Studio.bat` e `Instalar Clutch Studio.bat`;
  atalho `Clutch Studio.lnk` na área de trabalho.
- Canais copiados (`canais/*.json`, fora do git): pasta trocada de `CortesStudio` para
  `GameClipStudio\<canal>`, transcrição/IA locais, categoria 20. Cópia do antes em
  `canais/*.json.antes-gameclip.bak`.
- Texto de boas-vindas falando de gameplay.

## Etapa 0 — Leitura e backup
- `git init` + commit da cópia do app de origem (v1.4.1).
- `docs/ARQUITETURA.md` com o mapa do código.
