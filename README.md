# ClipOS (família FacelessOS)

Versão **app de computador** do fluxo *Cortes Automáticos YT Shorts* v1.12.0
(`produtos-automacao/videos-curtos`), **sem n8n**: um servidor local em Python puro
(só stdlib, zero `pip install` no app) com interface web que mostra o fluxo como no
n8n — etapa por etapa, com log ao vivo e a grade dos Shorts 9:16 nascendo.

O pipeline é o MESMO do template:

```
vídeo (URL colada / fila / mais recente do canal) → histórico anti-repetição
→ yt-dlp ≤1440p (cookies.txt) → áudio mp3 em blocos de 10 min
→ Whisper (nuvem OpenAI ou local grátis) → transcrição com timestamps
→ IA escolhe N trechos de 45–73 s (prompt do produto; GPT na nuvem **ou** Ollama no PC)
→ por corte:
   YuNet enquadra 9:16 (câmera suave, troca de cena, foco em quem fala)
   → render x264 slow CRF 18 → legenda karaokê .ass (Arial Black) → Short final
→ YouTube: upload privado + agendado (cota) OU fila de publicação (modo podcast)
→ limpeza dos temporários + histórico
```

## Identidade (não colide com os irmãos)

| | FacelessOS | Split Shorts Studio | **ClipOS** |
|---|---|---|---|
| porta | 8477 | 8478 | **8479** |
| pasta de trabalho | `C:\Users\Public\DarkTubeStudio` | `C:\Users\Public\SplitShortsStudio` | **`C:\Users\Public\CortesStudio`** |

A pasta `C:\Users\Public\CortesAuto` do produto n8n NÃO é usada (só lida, se
existir, para reaproveitar `cookies.txt` e o Python com OpenCV do instalador antigo).

## Como abrir

Duplo clique em **`ClipOS.bat`** — uma janela preta pisca e some (ela só dispara o
servidor, que roda invisível via `pythonw`) e a janela do app abre sozinha. Fechar a
janela do app NÃO desliga nada: servidor e agendador continuam. Para desligar, use
**"encerrar o app"** na tela inicial. Clicar o `.bat` com o app já aberto só reabre a
janela (nunca duplica). Problemas de inicialização ficam em `app.log`. Manual:

```bash
python app.py --no-browser --porta 8479
```

## Instalação em máquina nova

Há um zip por sistema em `dist/` (`-windows`, `-macos`, `-linux`), cada um só com o
launcher do seu sistema e um `LEIAME-PRIMEIRO.txt` com os 3 passos. Gere os três com
**`Gerar pacote para clientes.bat`** (ou `python ferramentas/empacotar.py todos`).

| sistema | instalador | o que ele resolve | pasta de trabalho |
|---|---|---|---|
| Windows | `Instalar ClipOS.bat` | winget: uv + Python 3.12, ffmpeg, deno | `C:\Users\Public\CortesStudio` |
| macOS | `Instalar ClipOS.command` | Homebrew: ffmpeg e uv; tira a quarentena do Gatekeeper | `~/CortesStudio` |
| Linux | `bash instalar-clipos.sh` | apt/dnf/pacman/zypper: ffmpeg e python3; atalho `.desktop` | `~/CortesStudio` |

Em todos, o passo 2 é o mesmo: dentro do app, **"Instalar dependências"** cria o
`venv-cortes` com Python **3.12** (o OpenCV 4.x só tem wheel até ele — no Mac e no Linux
quem baixa esse 3.12 é o `uv`). Duas diferenças de plataforma que a própria tela explica:

- **macOS não tem a opção de placa NVIDIA** no Whisper local: o CTranslate2 não usa Metal,
  então lá a transcrição roda em CPU.
- **macOS e Linux mantêm o app vivo no terminal** que abriu o launcher; no Windows ele roda
  invisível via `pythonw` e fechar a janela não desliga nada.

1. **`Instalar ClipOS.bat`** (Windows) — cria o atalho, instala uv + Python 3.12, ffmpeg e
   deno (winget) e abre o app. Pode rodar de novo: só completa o que falta.
2. Dentro do app, painel **Dependências → "Instalar dependências"** — cria
   `C:\Users\Public\CortesStudio\venv-cortes` com **Python 3.12** (o OpenCV 4.x só tem
   wheel até o 3.12), `opencv-python<5`, numpy e yt-dlp (~150 MB); opcionalmente o
   faster-whisper + modelo `small` (~460 MB) para transcrição grátis.
3. **cookies.txt** do YouTube em `C:\Users\Public\CortesStudio` (ou o caminho nas
   Configurações → Avançado). É a sua sessão logada: nunca compartilhe.
4. Configurações → chave **OpenAI** — obrigatória só para o que estiver "na nuvem".
   Com tudo no PC (Ollama + Whisper local) o app roda sem chave nenhuma e o passo
   aparece como opcional.

O Python nunca é chamado pelo nome `python` do PATH (stub da Microsoft Store): o
launcher e o app acham o `python.exe` só olhando o disco (uv → instalação clássica →
`python_path.txt` ao lado do `.bat`).

## Primeiro corte (aba Cortar)

1. Home → **＋ Novo canal** → entre no canal. O card **Primeiros passos** mostra o que
   falta: preparar o computador (1 clique), descrever o canal, chave OpenAI,
   cookies.txt (recomendado) e YouTube (opcional). Quando os essenciais estão feitos, ele
   vira uma linha "✅ Pronto para cortar".
2. **Link do YouTube** (cole a URL) ou **Arquivo do meu PC** (botão "Escolher arquivo…"
   abre um navegador de pastas do próprio app; mkv/mov/webm são convertidos na hora).
3. Escolha **Quantos Shorts**, **Depois de cortar** (só gerar / publicar assim que cortar /
   guardar e publicar aos poucos) e **Quando** (agora, em 15 min… ou às HH:MM — o app
   mostra a contagem regressiva e dá para cancelar). → **✂️ Cortar**.
4. Os Shorts ficam em `C:\Users\Public\CortesStudio\<canal>\<data>_<id>\`
   (`final_short_<id>_<N>.mp4`, `thumb_N.jpg`, `publicacao.txt` com título/descrição/
   tags de cada Short, `execucao.log`). O Histórico tem, por Short, **Publicar agora**
   e **Guardar na fila**.

"Quantos Shorts" pode ser um número fixo por vídeo ou **automático pela duração**
(X a cada 10 min, máx. 40 — a regra do antigo MODO_PODCAST, agora para qualquer vídeo).

## Candidatos e score de viralidade (v1.2)

Com **"escolher eu mesmo (revisar candidatos)"** (padrão dos canais novos), o app não renderiza
nada de cara: analisa o vídeo no seu PC (energia e entonação da voz, risadas, ritmo, pausas,
palavras-gatilho, gancho dos 3 primeiros segundos, rostos em close, sorriso, conversa, gestos,
cortes de câmera), monta **15–30 candidatos por hora** de 45–75 s alinhados a frases, dá um
**score 0–100** a cada um com os motivos, e o GPT ranqueia e escreve título/gancho/descrição.
A execução para em **"aguardando aprovação"** (o slot fica livre) e a aba **Candidatos** mostra
os cards 9:16 com score, sparkline de energia (risadas em âmbar, cortes de cena em azul),
✓ aprovar / ✕ rejeitar / ✎ ajustar (início/fim com snap em frases, textos). Clique no card para
**assistir**: o player de revisão mostra o trecho (prévia gerada automaticamente) com os botões
de decisão e atalhos de teclado (A aprova, R rejeita, E ajusta, ← → navegam).
**"Renderizar aprovados"** só renderiza o que você aprovou; aprovar mais depois funciona.
Configurações → Seleção dos trechos: modo (revisar / automático), candidatos por hora, duração,
usar IA, peso da IA, pesos por grupo. A rotina diária e o "Quando" sempre usam o automático.
Sem chave OpenAI o score é 100 % local (grátis). Raciocínio completo em
`docs/FASE7-selecao-e-score.md`; roadmap das próximas fases em `docs/FASE7-roadmap-real-oficial.md`.

## Layouts da cena e formatos (v1.3)

Além do foco no rosto, o app entende a cena de cada trecho e sugere um **layout**: **2 pessoas
empilhadas** (entrevista/podcast), **gameplay + webcam**, **tela + apresentador** (aula, tutorial).
A sugestão aparece no card e no player (🧩 com a confiança); troque em ✎ Ajustar ou aplique a
todos. Formatos: 9:16, 4:5, 1:1 e 16:9 (só aparar). Configurações → Cortes define o formato
padrão e liga/desliga o layout inteligente.

**A divisão da tela vale só enquanto faz sentido (v1.4.1).** Todo layout dividido depende de um
segundo elemento em cena: a janela do conteúdo (react/tela), a webcam no canto (gameplay) ou a
segunda pessoa (duplo). Quando ele some no meio do corte — a webcam vira tela cheia, o react corta
para o apresentador, um dos dois sai de quadro — aquele trecho vira **foco em tela cheia** e volta
para a divisão quando o elemento reaparece, com ~1 s de histerese para não piscar. Detalhes e
calibração em `docs/FASE7-layouts-prisma.md`.

## Programação (fila, cota e rotina)

A aba **Programação** mostra em um lugar só: a **cota de hoje**, o que está
**programado** (contagem regressiva), a **rotina diária**, os **vídeos para cortar**
("Guardar para depois" na aba Cortar) e os **Shorts para publicar** com o dia previsto
de cada um. Botões: **Cortar o próximo** e **Publicar o lote de hoje**.

Fila vazia + **ID do canal** preenchido (Perfil → "Acompanhar o canal automaticamente")
= a rotina pega o vídeo mais recente do canal que ainda não foi cortado (filtro de
duração como no produto). URL colada nunca é barrada pelo histórico.

## Publicação e cota

Cada upload gasta **1.600 das 10.000 unidades diárias** da API do YouTube — cabem
**~6 Shorts por dia** por projeto Google. Configurações → Publicação:

- **só gerar** — os Shorts ficam na pasta com título/descrição/tags prontos (publica na mão).
- **publicar assim que cortar** — sobe na hora (privado, agendado para amanhã às
  `horaPrimeiroPost` + `intervalo` × N — 6h de 3 em 3 h por padrão) até a cota do dia; o
  excedente vai para a fila e sai nos dias seguintes.
- **guardar e publicar aos poucos** — tudo vai para a fila; a rotina publica até **N por
  dia** (padrão 5) e só corta um vídeo novo quando a fila esvazia (1 episódio de podcast
  vira vários dias de posts).

Sem YouTube conectado, os dois últimos viram "guardar na fila" com aviso — nada se perde.
Upload **sem retry** (regra do produto: retry duplica Short). Se falhar no meio, o
checkpoint guarda quais subiram; retomar envia só o que faltou.

## Rotina diária

Configurações → Rotina diária → ligar + horário (padrão 19:00, o cron do template). Com o
app aberto, todo dia no horário ela publica os Shorts pendentes até a cota e corta o próximo
vídeo (da fila ou o mais recente do canal). O texto da tela explica exatamente o que ela
vai fazer conforme o modo de publicação. Dois canais no mesmo minuto rodam em fila.

### Conectar o YouTube
1. console.cloud.google.com → projeto → ativar **YouTube Data API v3**.
2. Credentials → OAuth client ID → tipo **Desktop app**; OAuth consent screen →
   Test users → seu e-mail.
3. Cole Client ID + Secret, **salve**, **Conectar YouTube**, autorize tudo. Canal como
   **Conta de Marca**: escolha a conta do CANAL, não o Gmail (senão
   `403 accountDelegationForbidden`).

## Retomada (checkpoint por corte)

`checkpoint.json` na pasta da execução registra download, áudio, transcrição, plano
da IA e, por corte, enquadramento/render/legenda/final/upload. Cancelou ou deu erro?
O botão vira **"▶ Continuar de onde parou"**: corte já renderizado não é refeito,
upload já feito não se repete, nenhuma chamada paga se repete. "↻ do zero" descarta a
inacabada (os Shorts prontos ficam na pasta).

## Nuvem ou no seu PC — função por função (v1.4)

Configurações → **Transcrição e IA**: cada função escolhe onde roda.

| função | nuvem (paga, rápida) | no seu PC (grátis) |
|---|---|---|
| escolher e ranquear os trechos | `gpt-4o` / `gpt-4o-mini` | Ollama (`gemma4:12b`, `qwen3`, `llama3.1`…) |
| ler a cena (sugerir o layout) | `gpt-4o` com imagens | Ollama de visão (`qwen3-vl:8b`, `llava`…) |
| transcrição | `whisper-1` | faster-whisper (`small` por padrão) |

O que estiver no PC **só cai para a nuvem** se o computador não responder na hora — e o
log avisa. Sem chave e sem PC disponível, o erro é explícito (nunca "dá certo por engano").

- **Ollama**: o painel mostra se está ligado e quais modelos você tem; o botão
  **"Verificar / ligar o Ollama"** sobe o serviço (solto do app: não morre se o ClipOS fechar).
  Modelo não instalado aparece como "baixa na 1ª vez".
- **Whisper local**: opção no botão de dependências. Com a caixa **"usar a placa NVIDIA"**
  ele instala cuBLAS + cuDNN dentro do venv (~700 MB) e roda em `float16` na GPU — medido
  numa RTX 5070: **18× o tempo real na GPU** contra 8× na CPU (int8). Sem os pacotes da
  NVIDIA ele cai para CPU sozinho.
- O ranking guarda no cache o **provedor e o modelo** usados: trocar nuvem↔local
  re-ranqueia de verdade em vez de devolver o cache antigo.

Raciocínio e medições em `docs/FASE7-ia-nuvem-ou-local.md`.

## Atualizações das ferramentas (v1.4)

Ao abrir, o app confere **uma vez por dia** se saiu versão nova do `yt-dlp`,
`faster-whisper` e `opencv-python` (consulta o PyPI; a versão instalada é lida do disco,
nunca de `stdout`). Saiu? Um aviso âmbar aparece na aba Cortar e a lista completa fica em
Configurações → Avançado → **Atualizações das ferramentas**, com **Atualizar** por pacote.

O motivo é o `yt-dlp`: ele quebra sozinho quando o YouTube muda alguma coisa, e quem fica
com a versão velha simplesmente para de baixar. Como atualização também pode quebrar, o app
guarda a versão anterior de cada pacote e mostra **"voltar para X"** — um clique desfaz.
Desligue em Configurações → Avançado → "Verificar atualizações ao abrir o app".

## Gerar os zips de venda

Duplo clique em **`Gerar pacote para clientes.bat`** → `dist\ClipOS-vX.Y.Z-windows.zip`,
`-macos.zip` e `-linux.zip`. O trabalho é do `ferramentas/empacotar.py` (stdlib), com
allowlist explícita e **três travas** que abortam o pacote inteiro: arquivo proibido,
segredo em texto e launcher gravado em CRLF (um `.command` com CRLF dá
`bad interpreter: /bin/bash^M` no Mac e o cliente trava logo no duplo clique).

O `Compress-Archive` do PowerShell não grava o bit de execução do Unix — é por isso que o
empacotador é Python: ele escreve `0755` nos `.sh`/`.command` e `0644` no resto.

**NUNCA zipe a pasta na mão**: `canais\` e `hub.json` carregam sua chave OpenAI e
tokens do YouTube.

## Decisões herdadas do produto (não "corrigir")

- x264 `slow` CRF 18 e análise 4×/s: 1–3 min por corte, qualidade > velocidade.
- Download limitado a 1440p; áudio em blocos de 10 min; `totalBlocos` pela duração.
- Risada conta como fala; rosto muito pequeno mantém o centro (limitações aceitas).
- Busca automática olha só o vídeo mais recente; rodar 2× no dia = 2 lotes.
- `gpt-4o` por padrão; conta OpenAI nova (Tier 1) estoura TPM em episódio longo →
  trocar para `gpt-4o-mini` nas Configurações (o erro engana: "too many requests").

## Avisos

- `canais/<id>.json` guarda a chave **em texto puro nesta pasta**. Não versione.
- Config da v1.0 (modoPodcast/quantidadeCortes/uploadsPorDia/agendador) migra sozinha
  na primeira carga (backup `.v1.bak`); o raciocínio está em
  `docs/FASE6-remodelagem-usabilidade.md`.
- Este app é ferramenta do Kenzo — o produto vendido continua sendo o template n8n.
- Mac/Linux: instaladores e launchers prontos (`Instalar ClipOS.command`, `instalar-clipos.sh`),
  com detecção do `site-packages` nos dois layouts de venv e pré-carregamento das libs CUDA no
  Linux. **Escritos e revisados, mas não executados num Mac nem num Linux de verdade** — só o
  Windows tem validação em máquina real.
