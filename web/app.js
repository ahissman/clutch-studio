/* Clutch Studio — front-end v1.1 (família FacelessOS): sem alert/confirm/prompt nativos
   (diálogo nativo bloqueia a página inteira — toast + confirmação de 2 cliques + modais próprios). */
"use strict";

const $ = (s) => document.querySelector(s);
let MARCA = "Clutch Studio";
const LOGO_SVG = `<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <rect x="2" y="2" width="60" height="60" rx="16" fill="#C8F031"/>
  <path d="M43 19a16 16 0 1 0 0 26" fill="none" stroke="#141A05" stroke-width="6.8" stroke-linecap="round"/>
  <path d="M29 25v14l11-7z" fill="#141A05"/></svg>`;

function mostrarTela(el) {
  el.hidden = false;
  el.classList.remove("anim-in");
  void el.offsetWidth;   // reinicia a animação
  el.classList.add("anim-in");
}
const ICONES = {
  preparar: "🗂️", video: "🔗", baixar: "⬇️", audio: "🔊", transcrever: "📝",
  analisar: "🔬", escolher: "🧠", aprovar: "⏸️", enquadrar: "🎯", renderizar: "🎞️", legendar: "💬",
  finalizar: "🔥", publicar: "📺", fechar: "✅",
};
const ESTADO_ICONE = { pendente: "", rodando: "⏳", ok: "✅", erro: "❌",
                       aviso: "⚠️", pulado: "⏭️", cancelado: "🚫", aguardando: "⏸️" };
const PUB_ROTULO = { nenhuma: "só gerar", agora: "publicar assim que cortar", fila: "publicar aos poucos" };
const PUB_CURTO = { nenhuma: "só gerar", agora: "publica ao cortar", fila: "aos poucos" };

let execAtual = null;
let retomavel = null;
let statusAnterior = null;
let canais = [];
let canalAtivo = null;
let canalAberto = null;      // canal cuja área de trabalho está na tela (null = home)
let versaoServidor = null;
let janelaInativa = false;
let sseAtual = null;
let configAtual = {};
let depsAtual = {};
let instalacaoAtual = { status: "parado", detalhe: "" };
let programadoAtual = null;   // {quando, rotulo, entrada} do canal ativo
let programadosTodos = {};
let offsetServidor = 0;       // segundos (relógio do servidor − relógio do navegador)
let atualizacoesAtual = null; // {verificadoEm, atualizaveis[], update:{}} vindo do /api/estado
let iaStatus = null;          // retrato do Ollama + provedor de cada função
let avisoUpdateOculto = "";   // "agora não": esconde o banner desta lista até mudar

/* ══════════════ janela única: a mais nova desativa as antigas ═════════════ */
const CANAL_JANELAS = "BroadcastChannel" in window ? new BroadcastChannel("clutchstudio") : null;
if (CANAL_JANELAS) {
  CANAL_JANELAS.postMessage("nova-janela");
  CANAL_JANELAS.onmessage = (ev) => { if (ev.data === "nova-janela") desativarJanela(); };
}

function desativarJanela() {
  if (janelaInativa) return;
  janelaInativa = true;
  try { if (sseAtual) sseAtual.close(); } catch (e) {}
  const overlay = document.createElement("div");
  overlay.className = "overlay-inativa";
  overlay.innerHTML = `<div class="overlay-caixa">
      ${LOGO_SVG}
      <h2>O app foi aberto em outra janela</h2>
      <p>Esta janela ficou antiga e parou de atualizar.<br>Use a janela nova — esta aqui pode fechar.</p>
      <button class="primario" onclick="location.reload()">usar ESTA janela</button>
    </div>`;
  document.body.appendChild(overlay);
}

/* ═══════════════════ toast + confirmação de 2 cliques ═════════════════════ */
function toast(msg, ms) {
  let t = $("#toast");
  if (!t) {
    t = document.createElement("div");
    t.id = "toast";
    document.body.appendChild(t);
  }
  t.textContent = msg;
  t.classList.add("visivel");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.remove("visivel"), ms || 4500);
}

function desarmarConfirmacao(botao) {
  if (!botao.dataset.confirmando) return;
  delete botao.dataset.confirmando;
  botao.textContent = botao.dataset.rotulo;
  botao.classList.remove("confirmando");
}

function cliqueConfirmado(botao) {
  if (botao.dataset.confirmando) {
    desarmarConfirmacao(botao);
    return true;
  }
  botao.dataset.rotulo = botao.textContent;
  botao.dataset.confirmando = "1";
  botao.textContent = "confirmar?";
  botao.classList.add("confirmando");
  setTimeout(() => desarmarConfirmacao(botao), 4000);
  return false;
}

/* ═══════════════════════════ navegação de telas ═══════════════════════════ */
function mostrarHome() {
  canalAberto = null;
  $("#tela-canal").hidden = true;
  mostrarTela($("#tela-home"));
  renderCanais();
  renderBanner();
  carregarInstalacao();
}

async function entrarCanal(id, aba) {
  try {
    if (id !== canalAtivo) {
      const r = await post("/api/canal/selecionar", { id });
      if (r.erro) return toast(r.erro);
    }
    await carregarEstado();
  } catch (e) {
    return toast("Sem resposta do app — a janela do servidor está aberta? (" + e.message + ")");
  }
  canalAberto = id;
  $("#tela-home").hidden = true;
  mostrarTela($("#tela-canal"));
  renderTopoCanal();
  renderAvisoFluxo();
  irParaAba(aba || "inicio");
}

$("#btn-voltar").addEventListener("click", mostrarHome);
$("#status-geral").addEventListener("click", () => irParaAba("producao"));

/* Overhaul Etapa 2: barra lateral com 7 áreas. Os nomes antigos das abas continuam valendo (apelidos). */
const ABA_APELIDO = { cortar: "producao", config: "canal" };
const ABA_NOME = { inicio: "Início", novo: "Novo vídeo", producao: "Produção", candidatos: "Revisar", historico: "Prontos",
                   programacao: "Agenda", canal: "Meu canal", programa: "Configurações" };
const ABAS_FORM = new Set(["canal", "programa"]);   // mostram o "Salvar configurações" (o Novo vídeo salva a cada passo)
let abaAtual = "inicio";
function irParaAba(nome) {
  nome = ABA_APELIDO[nome] || nome;
  if (!$("#aba-" + nome)) nome = "inicio";
  abaAtual = nome;
  document.querySelectorAll(".rail-nav [data-aba]").forEach((b) => {
    b.classList.toggle("ativa", b.dataset.aba === nome);
    if (b.dataset.aba === nome) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  document.querySelectorAll(".aba").forEach((s) => s.classList.remove("visivel"));
  $("#aba-" + nome).classList.add("visivel");
  $("#area-nome").textContent = ABA_NOME[nome] || "";
  const rod = document.querySelector(".rodape-form");
  if (rod) rod.hidden = !ABAS_FORM.has(nome);
  const rolo = document.querySelector(".principal");
  if (rolo) rolo.scrollTop = 0;
  window.scrollTo(0, 0);
  if (nome === "historico") carregarHistorico();
  if (nome === "programacao") carregarFila();
  if (nome === "candidatos") carregarProjetos();
  // setTimeout, não requestAnimationFrame: rAF não dispara em aba/janela em segundo plano
  if (nome === "producao") { renderProducao(); setTimeout(desenharLinhas, 40); setTimeout(desenharLinhas, 400); }
  document.dispatchEvent(new CustomEvent("aba", { detail: nome }));
}
document.querySelectorAll(".rail-nav [data-aba]").forEach((b) =>
  b.addEventListener("click", () => irParaAba(b.dataset.aba)));
// qualquer botão com data-ir="<área>" leva para lá (ex.: "Começar um vídeo novo" no Início)
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-ir]");
  if (b) { e.preventDefault(); irParaAba(b.dataset.ir); }
});

function irParaSecao(id, campo) {
  const alvo = $("#" + id);
  const aba = alvo && alvo.closest(".aba");
  irParaAba(aba ? aba.id.replace(/^aba-/, "") : "canal");
  document.dispatchEvent(new CustomEvent("secao", { detail: id }));
  setTimeout(() => {
    const sec = $("#" + id);
    if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
    if (campo) { const el = F().elements[campo]; if (el) setTimeout(() => el.focus(), 350); }
  }, 60);
}

/* ═══════════════════════════════ home (hub) ═══════════════════════════════ */
function renderCanais() {
  const el = $("#lista-canais");
  if (el.querySelector(".canal-card.novo input")) return;   // digitando: o poll não apaga o input
  el.innerHTML = "";
  $("#rotulo-canais").textContent = canais.length ? "Seus canais" : "Comece criando o seu canal";
  const rodandoId = execAtual && execAtual.status === "rodando" ? (execAtual.resumo || {}).canalId : null;
  canais.forEach((c, idx) => {
    const card = document.createElement("div");
    card.className = "canal-card" + (c.id === rodandoId ? " rodando-card" : "");
    card.style.setProperty("--i", idx);
    const tag = (c.nicho || "").split(/[\s,]+/)[0];
    const prog = programadosTodos[c.id];
    const status = c.id === rodandoId ? '<span class="badge warn">Cortando…</span>'
      : prog ? `<span class="badge warn">⏱ ${restanteCurto(prog.quando)}</span>`
      : c.rotina ? `<span class="badge ok">Rotina · ${escapa(c.hora)}</span>` : "";
    card.innerHTML = `
      <span class="tile" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M6 4 L15 15 M18 4 L9 15" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" fill="none"/><circle cx="7" cy="18" r="2.6" fill="none" stroke="currentColor" stroke-width="2.2"/><circle cx="17" cy="18" r="2.6" fill="none" stroke="currentColor" stroke-width="2.2"/></svg></span>
      <span class="nome">${escapa(c.nome)}</span>
      <span class="nicho">${escapa(c.nicho || "ainda não configurado")}</span>
      <span class="badges">
        ${tag ? `<span class="badge tag">#${escapa(tag)}</span>` : ""}
        ${status}
        ${c.youtube ? '<span class="badge info">▶ YouTube</span>' : ""}
        ${!c.pronto ? '<span class="badge warn">falta configurar</span>' : ""}
      </span>
      <span class="stats">${c.shorts || 0} Short${c.shorts === 1 ? "" : "s"} feitos</span>
      <span class="canal-acoes">
        <button type="button" class="primario btn-entrar">${c.pronto ? "Entrar" : "Entrar e configurar"} →</button>
        <button type="button" class="perigo btn-del" title="excluir este canal" aria-label="excluir o canal ${escapa(c.nome)}">🗑</button>
      </span>`;
    card.querySelector(".btn-entrar").addEventListener("click", (e) => { e.stopPropagation(); entrarCanal(c.id); });
    card.querySelector(".btn-del").addEventListener("click", (e) => { e.stopPropagation(); excluirCanal(c); });
    card.addEventListener("click", () => entrarCanal(c.id));
    el.appendChild(card);
  });
  const novo = cardNovoCanal();
  novo.style.setProperty("--i", canais.length);
  el.appendChild(novo);
}

/* pop-up de confirmação (sim/não) — devolve true/false */
function perguntar({ titulo, texto, sim = "Sim", nao = "Não", perigo = false }) {
  return new Promise((ok) => {
    const m = document.createElement("div");
    m.className = "modal";
    m.innerHTML = `<div class="modal-caixa confirmar" role="alertdialog" aria-modal="true" aria-labelledby="cf-t">
        <h3 id="cf-t">${escapa(titulo)}</h3>
        <p>${texto}</p>
        <div class="confirmar-acoes">
          <button type="button" class="secundario cf-nao">${escapa(nao)}</button>
          <button type="button" class="${perigo ? "perigo" : "primario"} cf-sim">${escapa(sim)}</button>
        </div></div>`;
    const fechar = (v) => { document.removeEventListener("keydown", tecla); m.remove(); ok(v); };
    const tecla = (e) => { if (e.key === "Escape") fechar(false); };
    document.addEventListener("keydown", tecla);
    m.addEventListener("click", (e) => { if (e.target === m) fechar(false); });
    m.querySelector(".cf-nao").addEventListener("click", () => fechar(false));
    m.querySelector(".cf-sim").addEventListener("click", () => fechar(true));
    document.body.appendChild(m);
    m.querySelector(".cf-nao").focus();   // o padrão é o "Não": Enter sem querer não apaga nada
  });
}

async function excluirCanal(c) {
  const sim = await perguntar({
    titulo: `Excluir o canal "${c.nome}"?`,
    texto: `As configurações desse canal (perfil, legendas, música, conexão com o YouTube) vão sumir do app.<br>
      Os Shorts que já foram feitos <b>continuam na pasta</b> do seu PC.`,
    sim: "Sim, excluir", nao: "Não, manter", perigo: true,
  });
  if (!sim) return;
  const r = await post("/api/canal/excluir", { id: c.id });
  if (r.erro) return toast(r.erro);
  toast(`Canal "${c.nome}" excluído.`);
  await carregarEstado().catch(() => {});
  mostrarHome();
}

function cardNovoCanal() {
  const novo = document.createElement("div");
  novo.className = "canal-card novo";
  novo.innerHTML = `<span class="mais">＋</span><span>${canais.length ? "Criar outro canal" : "Criar meu canal"}</span>
    <span class="dica">começa em branco — você preenche tudo</span>`;
  novo.addEventListener("click", () => {
    if (novo.querySelector("input")) return;
    novo.innerHTML = `<span>Nome do novo canal</span>
      <input maxlength="60" placeholder="ex.: Yogui Games">
      <span class="nova-erro" role="alert"></span>
      <span class="nova-linha">
        <button class="secundario btn-desistir" type="button">cancelar</button>
        <button class="primario btn-criar" type="button">criar canal</button>
      </span>`;
    const campo = novo.querySelector("input");
    const erro = novo.querySelector(".nova-erro");
    campo.focus();
    const criar = async () => {
      const nome = campo.value.trim();
      if (!nome) return campo.focus();
      if (canais.some((c) => (c.nome || "").trim().toLowerCase() === nome.toLowerCase())) {
        erro.textContent = `Já existe um canal "${nome}". Para usar ele, clique em Entrar no card dele.`;
        return campo.focus();
      }
      const r = await post("/api/canal/criar", { nome });
      if (r.erro) { erro.textContent = r.erro; return; }
      await carregarEstado();
      entrarCanal(r.id);
      toast("Canal criado em branco. Siga os Primeiros passos para deixá-lo pronto.");
    };
    novo.querySelector(".btn-criar").addEventListener("click", (e) => { e.stopPropagation(); criar(); });
    campo.addEventListener("keydown", (e) => { if (e.key === "Enter") criar(); if (e.key === "Escape") novo.replaceWith(cardNovoCanal()); });
    novo.querySelector(".btn-desistir").addEventListener("click", (e) => {
      e.stopPropagation();
      novo.replaceWith(cardNovoCanal());
    });
  });
  return novo;
}

function renderBanner() {
  const banner = $("#banner-execucao");
  const rodando = execAtual && execAtual.status === "rodando";
  banner.hidden = !rodando;
  if (!rodando) return;
  const r = execAtual.resumo || {};
  $("#banner-canal").textContent = `${r.fase === "postar" ? "Publicando" : "Cortando"}: ${r.canal || "…"}`;
  const etapaAtiva = Object.values(execAtual.etapas).find((e) => e.status === "rodando");
  $("#banner-etapa").textContent = etapaAtiva
    ? `${etapaAtiva.nome}${etapaAtiva.detalhe ? " — " + etapaAtiva.detalhe : ""}` : "";
}
$("#banner-abrir").addEventListener("click", () => {
  const id = execAtual && (execAtual.resumo || {}).canalId;
  entrarCanal(id || canalAtivo, "producao");
});

/* ═════════════════════════ canal: topo e execução ═════════════════════════ */
function renderTopoCanal() {
  const c = canais.find((x) => x.id === canalAberto);
  if (!c) return;
  $("#canal-nome").textContent = c.nome;
  $("#canal-sub").textContent = [
    c.cortesModo === "auto" ? "Shorts: automático pela duração" : `${c.porVideo} Shorts por vídeo`,
    PUB_ROTULO[c.publicacao] || "só gerar",
    c.rotina ? `rotina diária às ${c.hora}` : "sem rotina diária",
  ].join(" · ");
}

function renderAvisoFluxo() {
  const aviso = $("#fluxo-aviso");
  const r = (execAtual || {}).resumo || {};
  const deOutro = execAtual && execAtual.status === "rodando" &&
                  r.canalId && canalAberto && r.canalId !== canalAberto;
  aviso.hidden = !deOutro;
  if (deOutro)
    aviso.textContent = `⏳ Mostrando a execução em andamento de OUTRO canal (${r.canal}). ` +
                        `Este canal está livre — os botões voltam quando a execução terminar.`;
}

/* ─────────────────────────── primeiros passos ───────────────────────────── */
function renderPassos() {
  const card = $("#passos");
  if (!card) return;
  const pr = (configAtual || {}).pronto || {};
  const d = depsAtual || {};
  const pubModo = ((configAtual || {}).publicacao || {}).modo || "nenhuma";
  const modoLocal = ((configAtual || {}).transcricao || {}).modo === "local";
  const ferramentasOk = !!(d.ffmpeg && d.pythonMotor && d.ytdlp && d.modeloYunet) && !(modoLocal && !d.whisperLocal);
  const inst = instalacaoAtual || {};
  const precisaYoutube = pubModo !== "nenhuma";
  const passos = [
    { id: "ferramentas", ok: ferramentasOk, titulo: "Preparar o computador",
      sub: !d.ffmpeg ? "ffmpeg não encontrado — rode o 'Instalar Clutch Studio.bat' (ele instala o ffmpeg) e abra o app de novo"
        : ferramentasOk ? "ffmpeg, Python com OpenCV e yt-dlp prontos"
        : modoLocal && d.pythonMotor && !d.whisperLocal ? "a transcrição está em 'no meu PC', mas o Whisper local não está instalado"
        : "instala o Python 3.12 com OpenCV (enquadramento) e o yt-dlp (download) — ~300 MB, 1 clique",
      acao: inst.status === "instalando" ? `<span class="dica" style="margin:0">⏳ ${escapa(inst.detalhe)}</span>`
        : ferramentasOk ? "" : (d.ffmpeg ? `<button type="button" class="primario" onclick="instalarDeps()">⬇️ Instalar automaticamente</button>` : "") },
    { id: "perfil", ok: pr.perfil, titulo: "Descrever o canal",
      sub: pr.perfil ? "nicho preenchido — a IA já sabe o que procurar" : "nicho, público e tom: é assim que a IA escolhe os trechos e escreve os títulos",
      acao: pr.perfil ? "" : `<button type="button" class="secundario" onclick="irParaSecao('sec-perfil','canal.nicho')">Preencher</button>` },
    { id: "chave", ok: pr.chave || pr.precisaNuvem === false, opcional: pr.precisaNuvem === false,
      titulo: pr.precisaNuvem === false ? "Claude pela assinatura (opcional)" : "Claude pela assinatura",
      sub: pr.chave ? "programa 'claude' encontrado — usa o limite da sua assinatura, sem chave"
        : pr.precisaNuvem === false ? "está tudo rodando no seu PC — o Claude só serviria de plano B"
        : "alguma função está 'no Claude', mas o programa 'claude' (Claude Code) não foi encontrado neste PC",
      acao: `<button type="button" class="secundario" onclick="irParaSecao('sec-ia','ia.modelo')">Configurar</button>` },
    { id: "cookies", ok: d.cookies, opcional: true, titulo: "cookies.txt do YouTube (recomendado)",
      sub: d.cookies ? "encontrado — downloads com sua sessão logada" : "sem ele, alguns vídeos falham no download com 'login required'",
      acao: d.cookies ? "" : `<button type="button" class="secundario" onclick="alternarCookiesAjuda()">Como fazer</button>
             <button type="button" class="mini" onclick="carregarEstado().then(()=>toast(depsAtual.cookies ? 'cookies.txt encontrado ✅' : 'ainda não achei o cookies.txt na pasta de trabalho'))">já coloquei</button>` },
    { id: "youtube", ok: pr.youtube, opcional: !precisaYoutube, titulo: precisaYoutube ? "Conectar o YouTube" : "Conectar o YouTube (opcional)",
      sub: pr.youtube ? "conectado — publica privado e agendado" : precisaYoutube ? "a publicação está ligada: sem conexão os Shorts ficam na fila" : "só se quiser que o app publique por você",
      acao: pr.youtube ? "" : `<button type="button" class="secundario" onclick="irParaSecao('sec-publicacao','youtube.clientId')">Conectar</button>` },
  ];
  const essenciais = passos.filter((p) => !p.opcional);
  const pronto = essenciais.every((p) => p.ok);
  card.classList.toggle("pronto", pronto);
  $("#passos-toggle").hidden = !pronto;
  const badges = pronto ? ` <span class="badge ${d.cookies ? "ok" : ""}">cookies ${d.cookies ? "✔" : "•"}</span> <span class="badge ${pr.youtube ? "ok" : ""}">YouTube ${pr.youtube ? "✔" : "•"}</span>` : "";
  $("#passos-titulo").innerHTML = pronto ? "✅ Pronto para cortar" + badges : `🚀 Primeiros passos <span class="sublabel">— ${essenciais.filter((p) => p.ok).length}/${essenciais.length} feitos</span>`;
  const lista = $("#passos-lista");
  lista.innerHTML = "";
  passos.forEach((p, i) => {
    const el = document.createElement("div");
    el.className = "passo" + (p.ok ? " ok" : "") + (p.opcional ? " opcional" : "");
    el.style.setProperty("--i", i);
    el.innerHTML = `<span class="passo-num">${p.ok ? "✓" : i + 1}</span>
      <div class="passo-corpo"><strong>${escapa(p.titulo)}</strong><span class="passo-sub">${escapa(p.sub)}</span></div>
      <div class="passo-acao">${p.acao}</div>`;
    lista.appendChild(el);
  });
  $("#cookies-pasta").textContent = ((configAtual || {}).avancado || {}).pastaBase || "C:\\Users\\Public\\GameClipStudio";
  renderInstalacaoDeps();
}
$("#passos-toggle").addEventListener("click", () => {
  const card = $("#passos");
  card.classList.toggle("aberto");
  $("#passos-toggle").textContent = card.classList.contains("aberto") ? "ocultar detalhes" : "ver detalhes";
});
window.alternarCookiesAjuda = () => { const a = $("#cookies-ajuda"); a.hidden = !a.hidden; };

let pollDeps = null;
function renderInstalacaoDeps() {
  const bloco = $("#deps-instalar");
  const inst = instalacaoAtual || { status: "parado", detalhe: "" };
  const d = depsAtual || {};
  const modoLocal = ((configAtual || {}).transcricao || {}).modo === "local";
  const faltaWhisper = d.pythonMotor && modoLocal && !d.whisperLocal;
  // Clutch Studio: o padrão é "forçar placa NVIDIA" — sem o CUDA do Whisper a transcrição falharia,
  // então o botão aparece também quando só falta a parte da GPU
  const device = ((configAtual || {}).transcricao || {}).device || "auto";
  const faltaGpu = d.pythonMotor && modoLocal && d.whisperLocal && !d.whisperGpu && device !== "cpu";
  const precisa = !d.pythonMotor || faltaWhisper || faltaGpu || inst.status === "erro" || inst.status === "instalando";
  bloco.hidden = !precisa || !d.ffmpeg;
  const btn = $("#btn-deps-instalar");
  const st = $("#deps-instalar-status");
  const chk = $("#deps-whisper");
  if (faltaWhisper) { chk.checked = true; chk.disabled = true; } else chk.disabled = false;
  const chkGpu = $("#deps-whisper-gpu");
  chkGpu.parentElement.hidden = !chk.checked;
  if (d.whisperGpu) { chkGpu.checked = true; chkGpu.disabled = true; }
  else if (faltaGpu) { chk.checked = true; chkGpu.parentElement.hidden = false; chkGpu.checked = true; }
  chk.onchange = () => { chkGpu.parentElement.hidden = !chk.checked; };
  if (inst.status === "instalando") {
    btn.disabled = true;
    btn.textContent = "⏳ instalando…";
    st.textContent = inst.detalhe;
    if (!pollDeps) pollDeps = setInterval(async () => {
      const e = await getJson("/api/estado").catch(() => null);
      if (!e) return;
      instalacaoAtual = e.instalacaoDeps || instalacaoAtual;
      depsAtual = e.deps || depsAtual;
      renderPassos();
      renderDeps();
      if ((e.instalacaoDeps || {}).status !== "instalando") {
        clearInterval(pollDeps); pollDeps = null;
        await carregarEstado().catch(() => {});
        toast((e.instalacaoDeps || {}).detalhe || "instalação terminou");
      }
    }, 3000);
  } else {
    btn.disabled = false;
    btn.textContent = faltaWhisper ? "⬇️ Instalar o Whisper local"
      : faltaGpu ? "⬇️ Instalar o suporte à placa NVIDIA (~700 MB)" : "⬇️ Instalar automaticamente";
    st.textContent = inst.status === "erro" ? "⚠ " + inst.detalhe : "";
  }
}
window.instalarDeps = async () => {
  const modoLocal = ((configAtual || {}).transcricao || {}).modo === "local";
  const comWhisper = $("#deps-whisper").checked || modoLocal;
  const r = await post("/api/deps/instalar", { whisper: comWhisper,
                                               gpu: comWhisper && $("#deps-whisper-gpu").checked });
  if (r.erro) return toast(r.erro);
  toast("Instalação iniciada — acompanhe em Primeiros passos.");
  const e = await getJson("/api/estado").catch(() => null);
  if (e) { instalacaoAtual = e.instalacaoDeps || instalacaoAtual; renderPassos(); }
};
$("#btn-deps-instalar").addEventListener("click", () => instalarDeps());

$("#btn-ollama").addEventListener("click", async (ev) => {
  const b = ev.currentTarget;
  b.disabled = true;
  const antes = b.textContent;
  b.textContent = "⏳ ligando…";
  const r = await post("/api/ia/ollama", {});
  b.disabled = false;
  b.textContent = antes;
  if (r.erro) return toast(r.erro);
  iaStatus = r;
  renderModelosLocais();
  renderOllama();
  toast(r.ok ? "Ollama respondendo ✅" : "não consegui subir o Ollama — abra o app do Ollama e tente de novo");
});

/* ─────────────────────────── atualizações ───────────────────────────────── */
function renderAvisoAtualizacao() {
  const el = $("#aviso-atualizacao");
  if (!el) return;
  const a = atualizacoesAtual || {};
  const itens = a.atualizaveis || [];
  const chave = itens.map((i) => i.nome + i.ultima).join("|");
  el.hidden = !itens.length || chave === avisoUpdateOculto;
  if (el.hidden) return;
  const crit = itens.filter((i) => i.critico);
  const principal = crit[0] || itens[0];
  $("#atualizacao-titulo").textContent = itens.length === 1
    ? `Saiu uma versão nova do ${principal.nome}`
    : `Saíram ${itens.length} atualizações das ferramentas`;
  $("#atualizacao-sub").textContent = `${principal.instalada} → ${principal.ultima} · ${principal.porque}`;
  el.dataset.chave = chave;
}
$("#btn-atualizacao-depois").addEventListener("click", () => {
  avisoUpdateOculto = $("#aviso-atualizacao").dataset.chave || "";
  renderAvisoAtualizacao();
});
$("#btn-atualizacao-ir").addEventListener("click", () => {
  irParaSecao("sec-avancado");
  carregarAtualizacoes();
});

let atualizacoesLista = null;
let pollUpdate = null;
function renderAtualizacoes() {
  const el = $("#atualizacoes-lista");
  if (!el) return;
  const d = atualizacoesLista || {};
  const itens = d.itens || [];
  if (!itens.length) {
    el.innerHTML = `<p class="dica">${escapa(d.erro || "o motor (Python do Clutch Studio) ainda não está instalado.")}</p>`;
  } else {
    el.innerHTML = itens.map((i) => `
      <div class="atualiza-item${i.atualizavel ? " nova" : ""}">
        <div class="atualiza-corpo">
          <strong>${escapa(i.rotulo)}</strong>
          <span class="dica">${escapa(i.atualizavel ? i.porque : "está na versão mais nova")}</span>
        </div>
        <span class="atualiza-versao">${escapa(i.instalada)}${i.atualizavel ? " → <b>" + escapa(i.ultima) + "</b>" : ""}</span>
        ${i.atualizavel ? `<button type="button" class="secundario" onclick="aplicarAtualizacao('${escapa(i.nome)}')">Atualizar</button>` : ""}
        ${i.anterior ? `<button type="button" class="mini" onclick="reverterAtualizacao('${escapa(i.nome)}')">voltar para ${escapa(i.anterior)}</button>` : ""}
      </div>`).join("");
  }
  const up = d.update || (atualizacoesAtual || {}).update || {};
  const st = $("#atualizacoes-status");
  if (up.status === "rodando") st.textContent = `⏳ ${up.pacote}: ${up.detalhe}`;
  else if (up.status === "erro") st.textContent = "⚠ " + up.detalhe;
  else if (up.status === "concluido") st.textContent = up.detalhe;
  else st.textContent = d.verificadoEm ? "última conferida: " + formataData(d.verificadoEm) : "";
}

async function carregarAtualizacoes(forcar) {
  atualizacoesLista = await getJson("/api/atualizacoes" + (forcar ? "?forcar=1" : "")).catch(() => null);
  renderAtualizacoes();
}
$("#btn-atualizacoes-checar").addEventListener("click", async (ev) => {
  const b = ev.currentTarget;
  b.disabled = true;
  await carregarAtualizacoes(true);
  b.disabled = false;
  const n = ((atualizacoesLista || {}).itens || []).filter((i) => i.atualizavel).length;
  toast(n ? `${n} atualização(ões) disponível(is)` : "tudo na versão mais nova ✅");
});

function acompanharUpdate() {
  if (pollUpdate) return;
  pollUpdate = setInterval(async () => {
    await carregarAtualizacoes();
    const up = (atualizacoesLista || {}).update || {};
    if (up.status !== "rodando") {
      clearInterval(pollUpdate); pollUpdate = null;
      toast(up.detalhe || "atualização terminou");
      avisoUpdateOculto = "";
      await carregarEstado().catch(() => {});
    }
  }, 2500);
}

window.aplicarAtualizacao = async (nome) => {
  const r = await post("/api/atualizacoes/aplicar", { pacote: nome });
  if (r.erro) return toast(r.erro);
  toast(`Atualizando o ${nome}… (dá para voltar para a anterior se quebrar)`);
  acompanharUpdate();
};
window.reverterAtualizacao = async (nome) => {
  const r = await post("/api/atualizacoes/reverter", { pacote: nome });
  if (r.erro) return toast(r.erro);
  toast(`Voltando o ${nome} para a ${r.versao}…`);
  acompanharUpdate();
};

/* ────────────────────────────── entrada ─────────────────────────────────── */
let fonteAtual = "link";
document.querySelectorAll("#fonte-segmento button[data-fonte]").forEach((b) => b.addEventListener("click", () => {
  fonteAtual = b.dataset.fonte;
  document.querySelectorAll("#fonte-segmento button[data-fonte]").forEach((x) => x.classList.toggle("ativo", x === b));
  $("#fonte-link").hidden = fonteAtual !== "link";
  $("#fonte-arquivo").hidden = fonteAtual !== "arquivo";
  if (fonteAtual === "link") $("#entrada-url").focus();
}));

function renderEntradaOpcoes() {
  const cfg = configAtual || {};
  const c = cfg.cortes || {};
  const p = cfg.publicacao || {};
  const q = $("#opt-qtd");
  const sel = cfg.selecao || {};
  const qtdTxt = c.modo === "auto" ? `automático (${c.por10min || 2} a cada 10 min)` : `${c.porVideo || 5} por vídeo`;
  const padraoQtd = sel.modo === "aprovar" ? "padrão do canal: eu reviso os candidatos" : `padrão do canal: ${qtdTxt}, automático`;
  const atualQ = q.value;
  q.innerHTML = `<option value="padrao">${escapa(padraoQtd)}</option>` +
    `<option value="aprovar">escolher eu mesmo (revisar candidatos)</option>` +
    [1, 2, 3, 4, 5, 6, 8, 10].map((n) => `<option value="${n}">${n} Short${n === 1 ? "" : "s"} — automático</option>`).join("") +
    `<option value="auto">automático pela duração</option>`;
  if ([...q.options].some((o) => o.value === atualQ)) q.value = atualQ;
  const pb = $("#opt-pub");
  const atualP = pb.value;
  pb.innerHTML = `<option value="padrao">padrão do canal: ${escapa(PUB_ROTULO[p.modo] || "só gerar")}</option>
    <option value="nenhuma">só gerar (eu publico na mão)</option>
    <option value="agora">publicar assim que cortar</option>
    <option value="fila">guardar e publicar aos poucos</option>`;
  if ([...pb.options].some((o) => o.value === atualP)) pb.value = atualP;
}
$("#opt-quando").addEventListener("change", () => {
  const hora = $("#opt-quando").value === "hora";
  $("#opt-hora").hidden = !hora;
  if (hora && !$("#opt-hora").value) {
    const d = new Date(Date.now() + 3600000);
    $("#opt-hora").value = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }
});

/* ── Etapa 5: um vídeo × vários vídeos ── */
let qtdVideos = "um";
let multiArquivos = [];          // caminhos escolhidos no modo "vários"
let multiDestino = "cada";       // cada | compilado | longo
const MULTI_DICA = {
  cada: "Os vídeos vão para a fila e o app corta um atrás do outro. Acompanhe na Produção.",
  compilado: "Primeiro o app acha os momentos de cada vídeo. Quando todos terminarem, aparece na Produção o botão 🎞️ Montar o compilado.",
  longo: "Primeiro o app acha os momentos de cada vídeo. Quando todos terminarem, aparece na Produção o botão 🖥️ Montar o resumo longo (16:9).",
};
function renderMulti() {
  document.querySelectorAll("#qtd-videos [data-qtd-v]").forEach((b) => b.classList.toggle("ativo", b.dataset.qtdV === qtdVideos));
  $("#arquivo-um").hidden = qtdVideos !== "um";
  $("#arquivo-varios").hidden = qtdVideos !== "varios";
  $("#multi-lista").innerHTML = multiArquivos.map((c, i) => `<div class="multi-item"><span class="multi-num">${i + 1}</span>
      <span class="multi-nome" title="${escapa(c)}">🎬 ${escapa(c.split(/[\\/]/).pop())}</span>
      <button type="button" class="link perigo-link" data-multi-tirar="${i}" title="tirar da lista">✕</button></div>`).join("")
    || `<p class="dica" style="margin:0 0 8px">Nenhum vídeo ainda — clique em ＋ adicionar vídeo (pode escolher vários, um por vez).</p>`;
  document.querySelectorAll("#multi-destino [data-destino]").forEach((b) => b.classList.toggle("ativo", b.dataset.destino === multiDestino));
  $("#multi-dica").textContent = MULTI_DICA[multiDestino];
}
$("#qtd-videos").addEventListener("click", (e) => {
  const b = e.target.closest("[data-qtd-v]");
  if (!b) return;
  qtdVideos = b.dataset.qtdV; renderMulti();
});
$("#multi-destino").addEventListener("click", (e) => {
  const b = e.target.closest("[data-destino]");
  if (!b) return;
  multiDestino = b.dataset.destino; renderMulti();
});
$("#multi-lista").addEventListener("click", (e) => {
  const b = e.target.closest("[data-multi-tirar]");
  if (!b) return;
  multiArquivos.splice(Number(b.dataset.multiTirar), 1); renderMulti();
});
$("#btn-multi-add").addEventListener("click", () => { abrirNavegador(navTipo === "video" ? navPasta : "", "video"); navMulti = true; });
renderMulti();

async function cortarVarios() {
  if (multiArquivos.length < 2) return toast("Escolha pelo menos 2 vídeos (ou use 🎬 Um vídeo).");
  if (configSuja && !(await salvarConfig())) return;
  const ids = [];
  for (const arq of multiArquivos) {
    const r = await post("/api/fila/adicionar", { arquivo: arq }).catch(() => ({ erro: "sem resposta" }));
    if (r.erro) return toast(`Não consegui pôr na fila: ${arq.split(/[\\/]/).pop()} — ${r.erro}`);
    ids.push(r.item.id);
  }
  const r = await post("/api/rodar", { lote: ids, ...opcoesCorte() });
  if (r.erro) return toast(r.erro);
  if (multiDestino !== "cada") localStorage.setItem("loteDestino", JSON.stringify({ destino: multiDestino, n: ids.length, ts: Date.now() }));
  else localStorage.removeItem("loteDestino");
  multiArquivos = []; renderMulti();
  toast(`${ids.length} vídeos na fila — o app corta um atrás do outro.`);
  irParaAba("producao");
}

function entradaAtual() {
  if (fonteAtual === "arquivo") {
    const v = $("#entrada-arquivo").value.trim();
    return v ? { arquivo: v } : null;
  }
  const v = $("#entrada-url").value.trim();
  return v ? { url: v } : null;
}
function opcoesCorte() {
  const o = {};
  if ($("#opt-qtd").value !== "padrao") o.qtd = $("#opt-qtd").value;
  if ($("#opt-pub").value !== "padrao") o.publicacao = $("#opt-pub").value;
  const quando = $("#opt-quando").value;
  if (quando === "hora") o.horario = $("#opt-hora").value;
  else if (quando !== "0") o.atraso = parseInt(quando, 10);
  return o;
}

$("#btn-cortar-agora").addEventListener("click", async () => {
  if (window.quemEditor) {                  // Etapa 9: "Eu edito no editor"
    if (fonteAtual === "link") {           // Etapa 0b: link → o app baixa sozinho e abre o editor
      const url = $("#entrada-url").value.trim();
      if (!url) return toast("Cole o link do vídeo no passo 1.");
      if (configSuja) await salvarConfig();
      return abrirBaixar(url);
    }
    const arq = fonteAtual === "arquivo" ? (qtdVideos === "varios" ? multiArquivos[0] : $("#entrada-arquivo").value.trim()) : "";
    if (!arq) return toast("Para editar à mão, escolha um arquivo do PC ou cole um link no passo 1.");
    if (configSuja) await salvarConfig();
    return window.abrirEditor({ arquivo: arq });
  }
  if (fonteAtual === "arquivo" && qtdVideos === "varios") return cortarVarios();
  const ent = entradaAtual();
  if (!ent) return toast(fonteAtual === "arquivo" ? "Escolha um arquivo de vídeo primeiro." : "Cole o link do vídeo do YouTube primeiro.");
  if (configSuja && !(await salvarConfig())) return;
  const r = await post("/api/rodar", { ...ent, ...opcoesCorte() });
  if (r.erro) return toast(r.erro);
  await enfileirarReferencias();
  $("#entrada-url").value = "";
  $("#entrada-arquivo").value = "";
  if (r.programado) {
    programadoAtual = r.programado;
    renderProgramado();
    toast(`Programado: começa ${restanteTexto(r.programado.quando)}.`);
  } else {
    toast("Começando a cortar… acompanhe aqui na Produção.");
  }
  irParaAba("producao");
});
$("#entrada-url").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); $("#btn-cortar-agora").click(); }   // está dentro do <form>
});
$("#btn-enfileirar").addEventListener("click", async () => {
  const ent = entradaAtual();
  if (!ent) return toast(fonteAtual === "arquivo" ? "Escolha um arquivo de vídeo primeiro." : "Cole o link do vídeo do YouTube primeiro.");
  if (configSuja && !(await salvarConfig())) return;
  const r = await post("/api/fila/adicionar", ent);
  if (r.erro) return toast(r.erro);
  await enfileirarReferencias();
  $("#entrada-url").value = "";
  $("#entrada-arquivo").value = "";
  toast(`Guardado na fila (posição ${r.posicao || "?"}). Veja na Agenda.`);
  carregarEstado().catch(() => {});
});

/* ─────────────────── programado: contagem regressiva ────────────────────── */
function agoraServidor() { return Date.now() / 1000 + offsetServidor; }
function restanteSeg(quando) { return Math.max(0, Math.round(Number(quando) - agoraServidor())); }
function restanteTexto(quando) {
  const s = restanteSeg(quando);
  const alvo = new Date(Number(quando) * 1000);
  const hhmm = `${String(alvo.getHours()).padStart(2, "0")}:${String(alvo.getMinutes()).padStart(2, "0")}`;
  if (s <= 0) return "agora";
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
  const txt = h ? `${h}h${String(m).padStart(2, "0")}` : `${m}:${String(ss).padStart(2, "0")}`;
  return `em ${txt} (às ${hhmm})`;
}
function restanteCurto(quando) {
  const s = restanteSeg(quando);
  if (s <= 0) return "agora";
  const h = Math.floor(s / 3600), m = Math.ceil((s % 3600) / 60);
  return h ? `em ${h}h${String(m % 60).padStart(2, "0")}` : `em ${m} min`;
}
function renderProgramado() {
  const b = $("#programado-banner");
  const p = programadoAtual;
  b.hidden = !p;
  if (!p) return;
  $("#programado-titulo").textContent = `⏱ Começa ${restanteTexto(p.quando)}`;
  const ent = p.entrada || {};
  const extras = [ent.qtd ? `${ent.qtd === "auto" ? "automático" : ent.qtd + " Shorts"}` : null,
                  ent.publicacao ? PUB_ROTULO[ent.publicacao] : null].filter(Boolean).join(" · ");
  $("#programado-sub").textContent = `${p.rotulo || "vídeo"}${extras ? " · " + extras : ""} — o app precisa estar aberto`;
}
setInterval(() => {
  if (programadoAtual) {
    renderProgramado();
    if (restanteSeg(programadoAtual.quando) <= 0) setTimeout(() => carregarEstado().catch(() => {}), 6000);
  }
  if (canalAberto === null && Object.keys(programadosTodos).length) renderCanais();
}, 1000);
$("#btn-programado-cancelar").addEventListener("click", async (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  const r = await post("/api/programado/cancelar", {});
  if (r.erro) return toast(r.erro);
  programadoAtual = null;
  renderProgramado();
  toast("Programação cancelada.");
  carregarEstado().catch(() => {});
});

/* ─────────────────────────────── fluxo ──────────────────────────────────── */
function renderFluxo(exec) {
  const el = $("#fluxo");
  const ids = Object.keys(exec.etapas);
  el.innerHTML = "";
  ids.forEach((id) => {
    const e = exec.etapas[id];
    const no = document.createElement("div");
    no.className = "no " + e.status;
    no.dataset.status = e.status;
    no.innerHTML = `<span class="estado-icone">${ESTADO_ICONE[e.status] || ""}</span>
      <span class="no-icone" aria-hidden="true">${ICONES[id] || ""}</span>
      <span class="nome">${e.nome}</span>
      <span class="detalhe" title="${escapa(e.detalhe || "")}">${escapa(e.detalhe || "")}</span>`;
    el.appendChild(no);
  });
  desenharLinhas();
}

function desenharLinhas() {
  const svg = $("#fluxo-linhas");
  const canvas = svg && svg.parentElement;
  if (!canvas || canvas.offsetWidth === 0) return;
  const nos = [...$("#fluxo").querySelectorAll(".no")];
  const base = canvas.getBoundingClientRect();
  svg.setAttribute("width", canvas.clientWidth);
  svg.setAttribute("height", canvas.clientHeight);
  svg.setAttribute("viewBox", `0 0 ${canvas.clientWidth} ${canvas.clientHeight}`);
  const cores = { ok: "#10B981", rodando: "#D6F75A", off: "#2B3038" };
  let defs = "";
  for (const [k, cor] of Object.entries(cores))
    defs += `<marker id="seta-${k}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0.5 L7.5 4 L0 7.5 Z" fill="${cor}"/></marker>`;
  let paths = "";
  for (let i = 0; i < nos.length - 1; i++) {
    const a = nos[i].getBoundingClientRect(), b = nos[i + 1].getBoundingClientRect();
    const st = nos[i].dataset.status;
    const k = st === "ok" ? "ok" : (st === "rodando" ? "rodando" : "off");
    const x1 = a.right - base.left, y1 = a.top + a.height / 2 - base.top;
    const x2 = b.left - base.left, y2 = b.top + b.height / 2 - base.top;
    let d;
    if (Math.abs(y1 - y2) < 6) d = `M${x1 + 2} ${y1} L${x2 - 2} ${y2}`;
    else { const c = 70; d = `M${x1 + 2} ${y1} C${x1 + c} ${y1}, ${x2 - c} ${y2}, ${x2 - 2} ${y2}`; }
    const dash = k === "off" ? ' stroke-dasharray="5 6"' : "";
    paths += `<path d="${d}" fill="none" stroke="${cores[k]}" stroke-width="2" stroke-linecap="round"${dash} marker-end="url(#seta-${k})" class="linha ${k}"/>`;
  }
  svg.innerHTML = `<defs>${defs}</defs>${paths}`;
}
let _timerLinhas = null;
window.addEventListener("resize", () => { clearTimeout(_timerLinhas); _timerLinhas = setTimeout(desenharLinhas, 120); });

function renderResumo(exec) {
  const r = exec.resumo || {};
  const alvo = $("#video-hoje");
  if (!r.videoTitle && !r.fase && exec.status === "parado") return;
  const linhas = [];
  if (r.fase === "postar") linhas.push(`<span>📤 Dia de publicar: só sobe Shorts da fila, não corta nada</span>`);
  if (r.publicacao) linhas.push(`<span>📺 Depois de cortar: ${escapa(PUB_ROTULO[r.publicacao] || r.publicacao)}</span>`);
  if (r.videoId && r.tipo !== "arquivo" && r.tipo !== "compilado") linhas.push(`<span>🔗 <a href="https://youtu.be/${escapa(r.videoId)}" target="_blank">youtu.be/${escapa(r.videoId)}</a></span>`);
  if (r.duracao) linhas.push(`<span>⏱️ ${formataDuracao(r.duracao)} de vídeo</span>`);
  if (r.totalCortes) linhas.push(`<span>✂️ ${r.prontos || 0}/${r.totalCortes} Shorts prontos${r.publicados ? ` · ${r.publicados} publicado(s)` : ""}</span>`);
  if (r.cotaAviso) linhas.push(`<span style="color:var(--warn)">⚠️ ${escapa(r.cotaAviso)}</span>`);
  const pastaNome = exec.pasta ? exec.pasta.split(/[\\/]/).pop() : null;
  const botoes = pastaNome ? `<div class="linha-botoes">
      <button class="secundario" onclick="abrirPasta('${escapa(pastaNome)}')">📂 Abrir pasta</button>
    </div>` : "";
  alvo.innerHTML = `<p class="titulo">${escapa(r.videoTitle || (r.fase === "postar" ? "Publicando os Shorts da fila" : "…definindo o vídeo"))}</p>
    <div class="linhas">${linhas.join("")}</div>${botoes}`;
  renderCortesAoVivo(exec);
}

function renderCortesAoVivo(exec) {
  const el = $("#cortes-ao-vivo");
  const cortes = exec.cortes || [];
  const pastaNome = exec.pasta ? exec.pasta.split(/[\\/]/).pop() : null;
  el.innerHTML = "";
  el.hidden = !cortes.length;
  cortes.forEach((c, idx) => el.appendChild(shortCard(c, pastaNome, idx, true)));
}

function shortCard(c, pastaNome, idx, compacto) {
  const card = document.createElement("div");
  card.className = "short-card";
  card.style.setProperty("--i", idx);
  const st = c.status || "pendente";
  const thumb = (c.thumb && pastaNome)
    ? `<img src="/api/arquivo?exec=${encodeURIComponent(pastaNome)}&nome=${encodeURIComponent(c.thumb)}&t=${c.t || 0}" alt="" loading="lazy" onerror="this.remove()">`
    : `<span class="vazio">🎬</span>`;
  const dur = c.duracao ? `<span class="dur">${formataDuracao(c.duracao)}</span>` : "";
  const estado = ESTADO_ICONE[st] ? `<span class="estado">${ESTADO_ICONE[st]}</span>` : "";
  let acoes = "";
  if (!compacto) {
    const p = escapa(pastaNome);
    const pub = c.videoId ? `<a class="badge on" target="_blank" href="https://youtu.be/${escapa(c.videoId)}">▶ no YouTube</a>`
      : c.naFila ? `<span class="badge">🕒 na fila</span>`
      : c.final ? `<button class="secundario" onclick="publicarCorte(this,'${p}',${c.index},'agora')">📤 Publicar</button>
                   <button class="secundario" onclick="publicarCorte(this,'${p}',${c.index},'fila')">🕒 Fila</button>` : "";
    acoes = `<div class="short-acoes">
      <button class="secundario" onclick="copiarMetaCorte('${p}', ${c.index})">📋 copiar</button>
      ${c.final ? `<button class="secundario" onclick="abrirArquivo('${p}', '${escapa(c.final)}')" title="${c.musica ? "versão YouTube Shorts com música: " + escapa(c.musica) + (c.sincronia ? " — " + escapa(c.sincronia) : "") : ""}">▶ abrir${c.musica ? " 🎵" : ""}</button>` : ""}
      ${c.semMusica ? `<button class="secundario" onclick="abrirArquivo('${p}', '${escapa(c.semMusica)}')" title="versão TikTok/Reels, sem música">📱 sem música</button>` : ""}
      ${c.youtubeTxt ? `<button class="secundario" onclick="abrirArquivo('${p}', '${escapa(c.youtubeTxt)}')" title="título, descrição, hashtags e dicas do YouTube">📝 youtube.txt</button>` : ""}
      ${c.publicar ? `<button class="secundario" onclick="abrirPublicar('${p}', ${c.index})" title="vídeos + 3 títulos + descrição + hashtags do YouTube, TikTok e Instagram${c.titulos ? ": " + escapa(c.titulos.join(" | ")) : ""}">📂 postar</button>` : ""}
      ${c.final ? `<button class="secundario" onclick="extraCorte(this,'${p}',${c.index},'srt')" title="arquivo de legenda separado (o YouTube aceita)">💬 .srt</button>
                   <button class="secundario" onclick="extraCorte(this,'${p}',${c.index},'gif')" title="3 s do momento mais forte, para Discord/X">🎞️ GIF</button>
                   <button class="secundario" onclick="extraCorte(this,'${p}',${c.index},'edicao')" title="pasta com jogo, facecam, voz e som do jogo em faixas separadas + timeline.xml">✂️ Premiere/DaVinci</button>` : ""}
      ${pub}
      <button class="secundario perigo-suave" onclick="excluirCorte(this, '${p}', ${c.index})" title="vai para a lixeira (dá para desfazer)">🗑</button>
    </div>`;
  }
  card.innerHTML = `
    <div class="short-thumb ${st}">${thumb}<span class="num">#${c.index}</span>${estado}${dur}</div>
    <div class="short-corpo">
      <div class="short-titulo" title="${escapa(c.titulo || "")}">${escapa(c.titulo || "…")}</div>
      <div class="short-meta">${escapa(c.detalhe || (c.publishAt ? "publica " + formataData(c.publishAt) : ""))}${c.layout ? `${c.detalhe || c.publishAt ? " · " : ""}🧩 ${escapa(({ foco: "foco", duplo: "2 pessoas", jogo: "gameplay", tela: "tela", inteiro: "gameplay inteira", centro: "gameplay zoom", dividido: "gameplay dividida" })[c.layout] || c.layout)}${c.formato && c.formato !== "9:16" ? " " + escapa(c.formato) : ""}` : ""}</div>
      ${acoes}
    </div>`;
  return card;
}

async function copiarTexto(texto, rotulo) {
  try {
    await navigator.clipboard.writeText(texto);
    toast(`${rotulo} copiado ✅ — é só colar no YouTube Studio`);
  } catch (e) {
    toast("não consegui copiar (" + e.message + ") — use o publicacao.txt na pasta da execução");
  }
}

function renderLog(exec) {
  const el = $("#log");
  const noFim = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  el.innerHTML = exec.log.map((l) => `<span class="${l.nivel}">[${l.t}] ${escapa(l.msg)}</span>`).join("\n");
  if (noFim) el.scrollTop = el.scrollHeight;
}

function renderTopo(exec) {
  const status = $("#status-geral");
  const texto = { parado: "parado", rodando: "rodando…", concluido: "concluído ✅", aguardando: "aguardando aprovação ⏸",
                  erro: "erro ❌", cancelado: "cancelado" }[exec.status] || exec.status;
  status.textContent = programadoAtual && exec.status !== "rodando" ? `⏱ programado ${restanteCurto(programadoAtual.quando)}` : texto;
  status.className = "chip " + (programadoAtual && exec.status !== "rodando" ? "warn" : (exec.status === "aguardando" ? "warn" : exec.status));
  const rodando = exec.status === "rodando";
  const aguardando = !rodando && !!(retomavel && retomavel.aguardandoAprovacao);
  const temRetomavel = !rodando && !!retomavel && !aguardando;
  $("#btn-revisar").hidden = !aguardando;
  $("#btn-retomar").hidden = !temRetomavel;
  $("#btn-zero").hidden = !temRetomavel && !aguardando;
  $("#btn-cancelar").hidden = !rodando;
  $("#btn-cortar-agora").disabled = rodando;
  $("#btn-cortar-agora").textContent = rodando ? "⏳ cortando…" : "✂️ Cortar";
  if (temRetomavel) {
    $("#btn-retomar").title = `${retomavel.titulo || retomavel.pasta} — pronto: ` +
      (retomavel.feito.length ? retomavel.feito.join(", ") : "nada ainda");
  }
  renderAguardando(exec);
}

function renderAguardando(exec) {
  const b = $("#aguardando-banner");
  const r = retomavel && retomavel.aguardandoAprovacao ? retomavel : null;
  const mostrar = !!r && exec.status !== "rodando";
  b.hidden = !mostrar;
  if (!mostrar) return;
  $("#aguardando-titulo").textContent = `⏸ ${r.candidatos || 0} candidatos prontos para revisão`;
  $("#aguardando-sub").textContent = `${r.titulo || r.pasta}${r.aprovados ? ` · ${r.aprovados} já aprovado(s)` : ""} — aprove os melhores e clique em Renderizar`;
}
$("#btn-aguardando-revisar").addEventListener("click", () => abrirCandidatos(retomavel && retomavel.pasta));
$("#btn-revisar").addEventListener("click", () => abrirCandidatos(retomavel && retomavel.pasta));

/* Produção: aviso "nada rodando" + bolinha no menu enquanto corta */
function renderLoteDestino() {
  let d = null;
  try { d = JSON.parse(localStorage.getItem("loteDestino") || "null"); } catch (_) {}
  let el = $("#lote-destino");
  if (!d) { if (el) el.remove(); return; }
  if (!el) {
    el = document.createElement("div");
    el.id = "lote-destino"; el.className = "banner-lote";
    $("#aba-producao").insertBefore(el, $("#aba-producao").firstElementChild.nextSibling);
  }
  const longo = d.destino === "longo";
  el.innerHTML = `<span>${longo ? "🖥️" : "🎞️"} Você pediu um <b>${longo ? "resumo longo 16:9" : "compilado (Short)"}</b> com ${d.n} vídeos.
      Quando todos terminarem de cortar, clique aqui:</span>
    <button type="button" id="btn-montar-lote">${longo ? "🖥️ Montar o resumo longo" : "🎞️ Montar o compilado"}</button>
    <button type="button" class="link" id="btn-lote-esquecer" title="não quero mais">✕</button>`;
  $("#btn-montar-lote").onclick = () => {
    $("#cmp-formato").value = longo ? "longo" : "short";
    $("#btn-compilado").click();
    setTimeout(() => { $("#cmp-formato").value = longo ? "longo" : "short"; $("#cmp-formato").dispatchEvent(new Event("change")); }, 400);
  };
  $("#btn-lote-esquecer").onclick = () => { localStorage.removeItem("loteDestino"); renderLoteDestino(); };
}
function renderProducao() {
  renderLoteDestino();
  const ex = execAtual;
  const rodando = !!(ex && ex.status === "rodando");
  const temAlgo = !!(ex && ex.status && ex.status !== "parado");
  const badge = $("#prod-badge");
  if (badge) badge.hidden = !rodando;
  const vazio = $("#prod-vazio");
  if (vazio) vazio.hidden = temAlgo;
  document.querySelectorAll("#aba-producao .fluxo-canvas, #aba-producao .paineis").forEach((el) => { el.hidden = !temAlgo; });
}
function aplicarExecucao(exec) {
  execAtual = exec;
  renderErroSimples(exec);
  renderFluxo(exec);
  renderResumo(exec);
  renderLog(exec);
  renderTopo(exec);
  renderProducao();
  if (canalAberto === null) renderBanner();
  else renderAvisoFluxo();
  if (statusAnterior === "rodando" && exec.status !== "rodando") {
    setTimeout(() => carregarEstado().catch(() => {}), 600);
    if ($("#aba-programacao").classList.contains("visivel")) setTimeout(carregarFila, 800);
    if ($("#aba-historico").classList.contains("visivel")) setTimeout(carregarHistorico, 800);
    if ($("#aba-candidatos").classList.contains("visivel")) setTimeout(() => carregarProjetos(candPastaAtual), 800);
    if (exec.status === "aguardando" && canalAberto !== null)
      toast(`${(exec.resumo || {}).candidatos || ""} candidatos prontos — revise em Revisar.`);
  }
  statusAnterior = exec.status;
}

/* ═══════════════════════════════ SSE ══════════════════════════════════════ */
function conectarSSE() {
  if (janelaInativa) return;
  const es = new EventSource("/api/eventos");
  sseAtual = es;
  es.onmessage = (ev) => aplicarExecucao(JSON.parse(ev.data));
  es.onerror = () => { es.close(); setTimeout(conectarSSE, 2000); };
}

/* ══════════════════════════════ config ════════════════════════════════════ */
const F = () => $("#form-config");

function lerCaminho(obj, caminho) {
  return caminho.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}
function gravarCaminho(obj, caminho, valor) {
  const partes = caminho.split(".");
  let o = obj;
  partes.slice(0, -1).forEach((k) => { o[k] = o[k] || {}; o = o[k]; });
  o[partes[partes.length - 1]] = valor;
}

/* Clutch Studio Etapa 6: diz se o render vai pela placa de vídeo (NVENC) ou pelo processador */
async function mostrarRender() {
  const el = $("#render-status"), sel = document.querySelector('[name="cortes.render"]');
  if (!el || !sel) return;
  const r = await getJson("/api/render/status").catch(() => null);
  if (!r) { el.textContent = ""; return; }
  if (sel.value === "qualidade") el.textContent = "usando x264 no processador (o mais lento)";
  else if (r.nvenc) el.textContent = "✔ usando a placa de vídeo (NVENC) — " + "~2× mais rápido para codificar";
  else el.textContent = "⚠ placa de vídeo indisponível (" + (r.motivo || "sem NVENC") + ") — usando x264 rápido no processador";
}
document.addEventListener("change", (e) => { if (e.target && e.target.name === "cortes.render") mostrarRender(); });

function preencherConfig(cfg) {
  configAtual = cfg || {};
  setTimeout(mostrarRender, 0);
  for (const el of F().elements) {
    if (!el.name) continue;
    let v = lerCaminho(cfg, el.name);
    if (el.type === "checkbox") el.checked = !!v;
    else if (el.type === "password") { el.placeholder = v || el.placeholder; el.value = ""; }
    else if (el.name === "edicao.referencias") el.value = JSON.stringify(Array.isArray(v) ? v : []);
    else if (el.name === "legenda.corDestaque" && !v) el.value = "#FFFFFF";   // "sem destaque" (o campo de cor não aceita vazio)
    else el.value = v ?? "";
  }
  carregarMusicas().catch(() => {});   // Clutch Studio: lista de músicas segue a pasta salva
  const yt = cfg.youtube || {};
  $("#yt-status").textContent = yt.conectado ? "conectado ✅" : "não conectado";
  $("#yt-status").className = "chip " + (yt.conectado ? "ok" : "");
  $("#btn-yt-desconectar").hidden = !yt.conectado;
  atualizarCondicionais();
  renderEntradaOpcoes();
  renderModelosLocais();
  renderWhisperGpu();
  renderSelJogo();   // Clutch Studio (Etapa 2)
  carregarPresetsLegenda(cfg).catch(() => {});   // Etapa 7
  if (window.depoisDePreencher) window.depoisDePreencher();   // Overhaul 6
}

/* ───────────────── Clutch Studio Etapa 7: presets de estilo da legenda ───────── */
let presetsLegenda = null;
async function carregarPresetsLegenda(cfg) {
  presetsLegenda = await getJson("/api/legenda/presets");
  const lg = (cfg || configAtual || {}).legenda || {};
  const fonte = $("#legenda-fonte");
  fonte.innerHTML = presetsLegenda.fontes.map((f) => `<option value="${escapa(f)}">${escapa(f)}</option>`).join("");
  fonte.value = lg.fonte || "Arial Black";
  const sel = $("#legenda-preset");
  const op = Object.entries(presetsLegenda.presets).map(([k, p]) => `<option value="${escapa(k)}">${escapa(p.rotulo)}</option>`);
  Object.keys(presetsLegenda.meus || {}).forEach((k) => op.push(`<option value="meu:${escapa(k)}">⭐ ${escapa(k)}</option>`));
  op.push(`<option value="personalizado">personalizado (do meu jeito)</option>`);
  sel.innerHTML = op.join("");
  sel.value = lg.preset || "classico";
  if (!sel.value) sel.value = "personalizado";
}
function aplicarPresetLegenda(chave) {
  if (!presetsLegenda) return;
  const p = chave.startsWith("meu:") ? (presetsLegenda.meus || {})[chave.slice(4)] : presetsLegenda.presets[chave];
  if (!p) return;
  const f = F();
  presetsLegenda.campos.forEach((k) => {
    const el = f.elements["legenda." + k];
    if (!el || p[k] === undefined) return;
    if (el.type === "checkbox") el.checked = !!p[k];
    else el.value = (k === "corDestaque" && !p[k]) ? "#FFFFFF" : p[k];
  });
  $("#legenda-preset-dica").textContent = "campos preenchidos — clique em Salvar para valer";
}
$("#legenda-preset").addEventListener("change", (e) => aplicarPresetLegenda(e.target.value));
$("#btn-legenda-salvar-preset").addEventListener("click", async () => {
  const nome = (prompt("Nome do seu preset de legenda:") || "").trim().slice(0, 40);
  if (!nome) return;
  const cfg = coletarConfig().legenda || {};
  const meu = {};
  (presetsLegenda ? presetsLegenda.campos : []).forEach((k) => { if (cfg[k] !== undefined) meu[k] = cfg[k]; });
  const r = await post("/api/config", { legenda: { meusPresets: { [nome]: meu }, preset: "meu:" + nome } });
  if (r.erro) return toast(r.erro);
  if (r.config) preencherConfig(r.config);
  toast(`Preset "${nome}" salvo ⭐`);
});

/* ───────────────── IA local (Ollama): status e modelos instalados ───────── */
function opcoesModelo(sel, instalados, atual, sugeridos) {
  if (!sel) return;
  const lista = [];
  (instalados || []).forEach((m) => lista.push([m, m + " (instalado)"]));
  (sugeridos || []).forEach((m) => { if (!lista.some(([v]) => v === m)) lista.push([m, m + " (baixa na 1ª vez)"]); });
  if (atual && !lista.some(([v]) => v === atual)) lista.unshift([atual, atual + (instalados && instalados.length ? " (não instalado)" : "")]);
  sel.innerHTML = lista.map(([v, r]) => `<option value="${escapa(v)}">${escapa(r)}</option>`).join("");
  if (atual) sel.value = atual;
}

function renderModelosLocais() {
  const cfgIa = (configAtual || {}).ia || {};
  const modelos = ((iaStatus || {}).ollama || {}).modelos || [];
  const visao = modelos.filter((m) => /vl|llava|vision|moondream|gemma3|minicpm/i.test(m));
  const texto = modelos.filter((m) => !visao.includes(m) && !/embed|bge|nomic/i.test(m));
  opcoesModelo($("#ia-texto-modelo"), texto, cfgIa.modeloLocal || "gemma4:12b", ["gemma4:12b", "qwen3:8b", "llama3.1:8b"]);
  opcoesModelo($("#ia-visao-modelo"), visao, cfgIa.visaoModeloLocal || "qwen3-vl:8b", ["qwen3-vl:8b", "llava:13b", "moondream"]);
}

function renderOllama() {
  const chip = $("#ollama-status");
  const det = $("#ollama-detalhe");
  if (!chip || !det) return;
  const o = (iaStatus || {}).ollama || {};
  const vivo = !!o.vivo;
  chip.textContent = vivo ? "ligado ✅" : (o.instalado ? "parado" : "não encontrado");
  chip.className = "chip " + (vivo ? "ok" : "warn");
  const f = (iaStatus || {}).funcoes || {};
  const linhas = [];
  if (vivo) linhas.push(`${(o.modelos || []).length} modelo(s) instalado(s): ${(o.modelos || []).join(", ") || "nenhum"}`);
  else if (o.instalado) linhas.push("o Ollama está instalado mas não está respondendo — clique em 'Verificar / ligar'.");
  else linhas.push("instale o Ollama em ollama.com para rodar a IA no seu PC (enquanto isso, tudo cai para o Claude, se ele estiver instalado).");
  ["texto", "visao"].forEach((k) => {
    const d = f[k];
    if (d && d.provedor === "local" && !d.ok) linhas.push(`⚠ ${k === "texto" ? "trechos" : "cena"}: ${d.motivo}`);
  });
  det.textContent = linhas.join(" · ");
}

async function carregarIaStatus() {
  iaStatus = await getJson("/api/ia/status").catch(() => null);
  renderModelosLocais();
  renderOllama();
}

function renderWhisperGpu() {
  const p = $("#whisper-gpu-dica");
  if (!p) return;
  const d = depsAtual || {};
  const dev = ((configAtual || {}).transcricao || {}).device || "auto";
  if (!d.whisperLocal) p.textContent = "o Whisper local ainda não está instalado — use o botão em Primeiros passos.";
  else if (d.whisperGpu) p.textContent = "placa NVIDIA pronta para o Whisper (cuBLAS + cuDNN instalados)" + (dev === "cpu" ? " — mas está forçado em CPU." : ".");
  else p.textContent = "sem os pacotes da NVIDIA: vai rodar em CPU. Marque 'usar a placa NVIDIA' em Primeiros passos para instalar (~700 MB).";
}

/* ═══════════ Perfil do JOGO (<pasta de trabalho>/perfis/<id>.json — fora do app) ═══════════
   O canal guarda só "canal.jogo"; o perfil (gatilhos, pesos, duração, conteúdo) é
   salvo pelo botão próprio. Trocar o jogo no seletor já grava no canal. */
let perfisMeta = null;      // {itens, pasta, niveis, duracaoPresets}
let perfilJogo = null;      // perfil carregado no editor
let pjSujo = false;         // editor com mudanças ainda não salvas
const NIVEL_TXT = ["✗", "✓", "⭐"];

async function carregarPerfis() {
  perfisMeta = await getJson("/api/perfis").catch(() => null);
  renderSelJogo();
}

function renderSelJogo() {
  const sel = $("#sel-jogo");
  if (!sel || !perfisMeta) return;
  const atual = ((configAtual || {}).canal || {}).jogo || "generico";
  const opcoes = perfisMeta.itens.map((p) => `<option value="${escapa(p.id)}">${escapa(p.nome)}</option>`).join("");
  sel.innerHTML = opcoes;
  sel.value = perfisMeta.itens.some((p) => p.id === atual) ? atual : "generico";
  const nv = $("#novo-perfil");
  if (nv) { nv.innerHTML = opcoes; nv.value = sel.value; }
  // não joga fora o que você está editando quando o estado do app atualiza sozinho
  if (!perfilJogo || perfilJogo.id !== sel.value || !pjSujo) carregarPerfilJogo(sel.value);
  else preencherPerfilJogo();
}

async function carregarPerfilJogo(id) {
  const r = await getJson("/api/perfil?id=" + encodeURIComponent(id)).catch(() => null);
  if (!r || r.erro) return toast((r && r.erro) || "não consegui ler o perfil do jogo");
  perfilJogo = r;
  pjSujo = false;
  preencherPerfilJogo();
}

function resumoPerfil(p) {
  const quero = (p.tipos || []).filter((t) => t.nivel === 2).map((t) => t.rotulo);
  return `${(p.info && p.info.genero) ? escapa(p.info.genero) + " · " : ""}cortes de ${p.duracao.min}–${p.duracao.max} s` +
    (quero.length ? ` · prioridade: <b>${escapa(quero.join(", "))}</b>` : "");
}

function renderTiposJogo() {
  const p = perfilJogo;
  $("#pj-tipos").innerHTML = (p.tipos || []).map((t, i) =>
    `<button type="button" class="pj-tipo n${t.nivel}" data-tipo-i="${i}" title="${escapa(t.desc || t.rotulo)}" aria-label="${escapa(t.rotulo)}: ${["não quero", "quero", "quero muito"][t.nivel]}">
      <span class="pj-nv">${NIVEL_TXT[t.nivel]}</span> ${escapa(t.emoji || "")} ${escapa(t.rotulo)}
      <span class="pj-x" data-tipo-tirar="${i}" title="tirar este tipo" aria-label="tirar ${escapa(t.rotulo)}">×</span></button>`).join("") +
    ((p.tipos || []).length < 8 ? `<button type="button" class="pj-tipo pj-mais" id="pj-tipo-mais">＋ outro tipo</button>` : "");
}

function preencherPerfilJogo() {
  const p = perfilJogo;
  if (!p || !perfisMeta) return;
  $("#pj-gatilhos").value = (p.gatilhos || []).join(", ");
  $("#pj-dmin").value = p.duracao.min;
  $("#pj-dmax").value = p.duracao.max;
  presetClicado = "";
  renderPresetsDuracao();
  renderTiposJogo();
  sincDuracao();
  $("#pj-info").innerHTML = (p.info && p.info.resumo ? escapa(p.info.resumo) + " — " : "") + resumoPerfil(p);
  if ($("#novo-perfil-info")) $("#novo-perfil-info").innerHTML = resumoPerfil(p);
  $("#btn-pj-restaurar").hidden = !p.preset;
  $("#btn-pj-excluir").hidden = !!p.preset;
  $("#pj-arquivo").textContent = `guardado em ${perfisMeta.pasta}\\${p.id}.json — fora da pasta do app, então as atualizações não apagam` +
    (p.preset ? " · perfil que vem com o app" : "");
  $("#pj-status").textContent = pjSujo ? "⚠ alterações não salvas — clique em Salvar perfil (ou em Salvar configurações)" : "";
}

function coletarPerfilJogo() {
  return {
    nome: perfilJogo ? perfilJogo.nome : "",
    conteudo: perfilJogo ? perfilJogo.conteudo : "melhores",
    info: perfilJogo ? perfilJogo.info : undefined,
    tipos: perfilJogo ? perfilJogo.tipos : [],
    gatilhos: $("#pj-gatilhos").value,
    duracao: { min: parseInt($("#pj-dmin").value || "0", 10), max: parseInt($("#pj-dmax").value || "0", 10),
               preset: presetDuracaoAtivo() },
  };
}

$("#pj-tipos").addEventListener("click", (e) => {
  if (!perfilJogo) return;
  const tirar = e.target.closest("[data-tipo-tirar]");
  if (tirar) {
    e.stopPropagation();
    if (perfilJogo.tipos.length <= 1) return toast("O perfil precisa de pelo menos 1 tipo de momento.");
    perfilJogo.tipos.splice(Number(tirar.dataset.tipoTirar), 1);
    marcarPjSujo(); renderTiposJogo(); return;
  }
  if (e.target.closest("#pj-tipo-mais")) {
    const b = $("#pj-tipo-mais");
    b.outerHTML = `<span class="pj-tipo-novo"><input id="pj-tipo-nome" maxlength="30" placeholder="ex.: gerador no último segundo">
      <button type="button" class="primario mini-btn" id="pj-tipo-ok">adicionar</button></span>`;
    const campo = $("#pj-tipo-nome");
    campo.focus();
    const add = () => {
      const rotulo = campo.value.trim();
      if (!rotulo) return campo.focus();
      perfilJogo.tipos.push({ id: rotulo, rotulo, emoji: "🎮", desc: rotulo, nivel: 1 });
      marcarPjSujo(); renderTiposJogo();
    };
    $("#pj-tipo-ok").addEventListener("click", add);
    campo.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); add(); } if (ev.key === "Escape") renderTiposJogo(); });
    return;
  }
  const b = e.target.closest("[data-tipo-i]");
  if (!b) return;
  const t = perfilJogo.tipos[Number(b.dataset.tipoI)];
  t.nivel = (t.nivel + 1) % 3;
  marcarPjSujo(); renderTiposJogo();
  const novo = $(`#pj-tipos [data-tipo-i="${b.dataset.tipoI}"]`);
  if (novo) { novo.classList.add("pulou"); novo.focus(); }
});

/* plataforma: o clique preenche mín/máx; "Personalizado" mostra os números */
function presetDuracaoAtivo() {
  if (presetClicado === "personalizado") return "";
  const lista = (perfisMeta || {}).duracaoPresets || [];
  const mn = parseInt($("#pj-dmin").value || "0", 10), mx = parseInt($("#pj-dmax").value || "0", 10);
  const salvo = ((perfilJogo || {}).duracao || {}).preset;
  const bate = lista.filter((p) => p.min === mn && p.max === mx);
  const escolhido = bate.find((p) => p.id === presetClicado) || bate.find((p) => p.id === salvo) || bate[0];
  return escolhido ? escolhido.id : "";
}
let presetClicado = "";

function renderPresetsDuracao() {
  const caixa = $("#pj-dur-presets");
  const lista = (perfisMeta || {}).duracaoPresets || [];
  if (!caixa || !lista.length) return;
  const ativo = presetDuracaoAtivo();
  const pers = !ativo;
  const atual = lista.find((p) => p.id === ativo);
  caixa.innerHTML = `<div class="pj-dur-linha">` + lista.map((p) =>
      `<button type="button" class="pj-dur-chip${p.id === ativo ? " ativo" : ""}" data-preset="${p.id}" title="${escapa(p.dica)}">` +
      `${escapa(p.rotulo)}<span class="seg">· ${p.min}–${p.max} s</span></button>`).join("") +
    `<button type="button" class="pj-dur-chip${pers ? " ativo" : ""}" data-preset="personalizado">✏️ Personalizado` +
    (pers ? `<span class="seg">· ${escapa($("#pj-dmin").value)}–${escapa($("#pj-dmax").value)} s</span>` : "") + `</button></div>` +
    `<p class="pj-dur-dica">${atual ? "💡 " + escapa(atual.dica) : "✏️ você escolhe o mínimo e o máximo de segundos de cada corte"}</p>`;
  $("#pj-dur-pers").hidden = !pers;
}
$("#pj-dur-presets").addEventListener("click", (e) => {
  const b = e.target.closest("[data-preset]");
  if (!b) return;
  presetClicado = b.dataset.preset;
  const p = ((perfisMeta || {}).duracaoPresets || []).find((x) => x.id === b.dataset.preset);
  if (p) { $("#pj-dmin").value = p.min; $("#pj-dmax").value = p.max; }
  renderPresetsDuracao();
  if (!p) $("#pj-dmin").focus();
  marcarPjSujo();
});

function marcarPjSujo() {
  pjSujo = true;
  $("#pj-status").textContent = "⚠ alterações não salvas — clique em Salvar perfil (ou em Salvar configurações)";
}
$("#perfil-jogo").addEventListener("input", (e) => {
  if (["sel-jogo", "pj-novo-nome", "pj-tipo-nome"].includes(e.target.id)) return;
  if (e.target.id === "pj-dmin" || e.target.id === "pj-dmax") { presetClicado = "personalizado"; renderPresetsDuracao(); }
  marcarPjSujo();
});

async function trocarPerfilCanal(id) {
  if (pjSujo && perfilJogo && perfilJogo.id !== id) await salvarPerfilJogo(true);
  pjSujo = false;
  $("#sel-jogo").value = id;
  if ($("#novo-perfil")) $("#novo-perfil").value = id;
  await carregarPerfilJogo(id);
  // o perfil escolhido já fica gravado no canal (sem precisar do "Salvar configurações")
  const r = await post("/api/config", { canal: { jogo: id, tom: "" } });   // Overhaul 6: Tom volta ao zero
  if (r.erro) return toast(r.erro);
  configAtual.canal = Object.assign({}, configAtual.canal, { jogo: id });
  $("#pj-status").textContent = `✅ este canal agora usa o perfil "${perfilJogo ? perfilJogo.nome : id}"`;
  document.dispatchEvent(new CustomEvent("perfil-trocado", { detail: id }));
}
$("#sel-jogo").addEventListener("change", (e) => trocarPerfilCanal(e.target.value));
if ($("#novo-perfil")) $("#novo-perfil").addEventListener("change", (e) => {
  trocarPerfilCanal(e.target.value).then(() => toast(`Este vídeo vai usar o perfil "${perfilJogo ? perfilJogo.nome : ""}".`));
});

async function salvarPerfilJogo(quieto) {
  if (!perfilJogo) return true;
  const r = await post("/api/perfil/salvar", { id: perfilJogo.id, perfil: coletarPerfilJogo() });
  if (r.erro) { toast(r.erro); return false; }
  perfilJogo = r.perfil;
  pjSujo = false;
  preencherPerfilJogo();
  if (!quieto) $("#pj-status").textContent = "perfil salvo ✅";
  return true;
}
$("#btn-pj-salvar").addEventListener("click", () => salvarPerfilJogo(false));

$("#btn-pj-restaurar").addEventListener("click", async () => {
  if (!perfilJogo) return;
  const sim = await perguntar({ titulo: `Voltar "${perfilJogo.nome}" ao padrão?`,
    texto: "As palavras-gatilho, os tipos de momento e a duração voltam a ser os que vêm com o app.", sim: "Sim, voltar", nao: "Não" });
  if (!sim) return;
  const r = await post("/api/perfil/restaurar", { id: perfilJogo.id });
  if (r.erro) return toast(r.erro);
  perfilJogo = r.perfil;
  pjSujo = false;
  preencherPerfilJogo();
  $("#pj-status").textContent = "voltou ao padrão do app ✅";
});

/* novo perfil: digita o jogo → busca na internet → "é esse?" → cria */
let pjRascunho = null;
function abrirNovoPerfil() {
  $("#pj-novo-caixa").hidden = false;
  $("#pj-achado").hidden = true;
  $("#pj-novo-nome").value = "";
  $("#pj-novo-nome").focus();
}
$("#btn-pj-novo").addEventListener("click", abrirNovoPerfil);
$("#btn-pj-cancelar-novo").addEventListener("click", () => { $("#pj-novo-caixa").hidden = true; });
async function buscarJogo() {
  const nome = $("#pj-novo-nome").value.trim();
  if (!nome) return $("#pj-novo-nome").focus();
  const b = $("#btn-pj-buscar"), achado = $("#pj-achado");
  b.disabled = true; b.classList.add("carregando");
  achado.hidden = false;
  achado.innerHTML = `<span class="spin" aria-hidden="true"></span> Procurando "${escapa(nome)}" na internet… (pode levar até 1 minuto)`;
  const r = await post("/api/perfil/buscar", { nome }).catch(() => ({ erro: "o app não respondeu" }));
  b.disabled = false; b.classList.remove("carregando");
  if (r.erro) {
    achado.innerHTML = `⚠ ${escapa(r.erro)}<div class="linha-botoes"><button type="button" class="secundario" id="pj-sem-internet">Criar sem a internet (eu preencho)</button></div>`;
    $("#pj-sem-internet").addEventListener("click", () => criarPerfil(nome, null));
    return;
  }
  pjRascunho = r.perfil;
  const p = r.perfil, info = p.info || {};
  achado.innerHTML = `<div class="pj-achado-cab">${r.encontrado ? "Achei:" : "Não tenho certeza — o mais provável é:"}
      <b>${escapa(p.nome)}</b>${info.ano ? ` (${escapa(info.ano)})` : ""}${info.genero ? ` · ${escapa(info.genero)}` : ""}</div>
    ${info.resumo ? `<p>${escapa(info.resumo)}</p>` : ""}
    <div class="pj-achado-tipos">${(p.tipos || []).map((t) => `<span class="pj-tipo n${t.nivel}">${NIVEL_TXT[t.nivel]} ${escapa(t.emoji || "")} ${escapa(t.rotulo)}</span>`).join("")}</div>
    <p class="dica">${(p.gatilhos || []).length} palavras-gatilho · cortes de ${p.duracao.min}–${p.duracao.max} s${r.internet ? "" : " · ⚠ sem internet: veio só do que a IA já sabe, confira"}</p>
    <div class="linha-botoes"><button type="button" class="primario" id="pj-confirmar">✓ É esse, criar o perfil</button>
      <button type="button" class="secundario" id="pj-outra">Não, buscar de novo</button></div>`;
  $("#pj-confirmar").addEventListener("click", () => criarPerfil(p.nome, pjRascunho));
  $("#pj-outra").addEventListener("click", () => { achado.hidden = true; $("#pj-novo-nome").select(); });
}
$("#btn-pj-buscar").addEventListener("click", buscarJogo);
$("#pj-novo-nome").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); buscarJogo(); } });
async function criarPerfil(nome, dados) {
  const r = await post("/api/perfil/criar", { nome, base: "generico", dados });
  if (r.erro) return toast(r.erro);
  $("#pj-novo-caixa").hidden = true;
  await carregarPerfis();
  await trocarPerfilCanal(r.perfil.id);
  toast(`Perfil "${r.perfil.nome}" criado e escolhido para este canal ✅`);
}

$("#btn-pj-excluir").addEventListener("click", async () => {
  if (!perfilJogo || perfilJogo.preset) return;
  const nome = perfilJogo.nome;
  const sim = await perguntar({ titulo: `Excluir o perfil "${nome}"?`,
    texto: "As palavras e os tipos de momento desse jogo somem da lista (fica uma cópia de segurança na pasta dos perfis).",
    sim: "Sim, excluir", nao: "Não, manter", perigo: true });
  if (!sim) return;
  const r = await post("/api/perfil/excluir", { id: perfilJogo.id });
  if (r.erro) return toast(r.erro);
  await post("/api/config", { canal: { jogo: "generico" } });
  configAtual.canal = Object.assign({}, configAtual.canal, { jogo: "generico" });
  perfilJogo = null;
  await carregarPerfis();
  toast(`Perfil "${nome}" excluído — o canal voltou para o perfil Genérico.`);
});

function atualizarCondicionais() {
  const f = F();
  const v = (n) => f.elements[n] ? (f.elements[n].type === "checkbox" ? f.elements[n].checked : f.elements[n].value) : "";
  // 🤖 Usar IA desligado: a "IA olha a tela" também fica desligada (não dá para usar sem IA)
  const visao = f.elements["selecao.visaoMomentos"], usar = f.elements["selecao.usarIa"];
  if (visao && usar) { visao.disabled = !usar.checked; const l = $("#linha-visao"); if (l) l.classList.toggle("desligada", !usar.checked); }
  const cond = {
    channelId: !!String(v("canal.channelId") || "").trim(),
    "cortes-fixo": v("cortes.modo") !== "auto",
    "cortes-auto": v("cortes.modo") === "auto",
    legenda: !!v("legenda.ativa"),
    topo: !!v("textoTopo.ativo"),
    publicacao: v("publicacao.modo") !== "nenhuma",
    "transcricao-local": v("transcricao.modo") === "local",
    "ia-texto-local": v("ia.texto") === "local",
    "ia-visao-local": v("ia.visao") === "local",
    "ia-local": v("ia.texto") === "local" || v("ia.visao") === "local",
    "faixas-manual": v("audio.faixas") === "manual",
    musica: !!v("musica.ativa"),
    "leg-fundo": !!v("legenda.fundo"),
    silencios: !!v("cortes.tirarSilencios"),
    zoom: !!v("cortes.zoomEnfase"),
    marca: !!v("marca.ativa"),
    censura: !!(v("cortes.censura.bip") || v("cortes.censura.mascarar") || v("cortes.censura.desfocar")),
    "musica-pasta": v("musica.fonte") === "pasta",
    "musica-youtube": v("musica.fonte") === "youtube",
  };
  const dicaSinc = {
    auto: "O app mede a música: se ela tem batida marcada (eletrônica, funk, trap), o drop cai no maior impacto do clipe; se é calma (lo-fi, piano), fica só de fundo. Você não precisa escolher.",
    sempre: "Sempre tenta encaixar o drop da música no maior impacto do clipe (explosão, batida, grito), mesmo em música calma.",
    so_musica: "A música entra do começo, só de fundo, sem tentar casar com a ação.",
  };
  if ($("#musica-sincronia-dica")) $("#musica-sincronia-dica").textContent = dicaSinc[v("musica.sincronia")] || dicaSinc.auto;
  if (window.renderMusicas) renderMusicas();
  f.querySelectorAll("[data-cond]").forEach((el) => { el.hidden = !cond[el.dataset.cond]; });
  const modo = v("publicacao.modo");
  const n = parseInt(v("publicacao.porDia") || "5", 10) || 5;
  const dicas = {
    nenhuma: "Os Shorts ficam na pasta com título, descrição e tags prontos (publicacao.txt e botão Copiar). Em Prontos dá para publicar depois, um a um.",
    agora: `Cada vídeo cortado sobe na hora (privado, agendado para amanhã). Cabem ${n} por dia = ${(n * 1600).toLocaleString("pt-BR")} das 10.000 unidades da API; o que passar disso vai para a fila e sai nos dias seguintes.`,
    fila: `Todos os Shorts vão para a fila; a rotina diária publica até ${n} por dia, em ordem, e só corta um vídeo novo quando a fila esvazia (ideal para podcast: 1 episódio vira vários dias de posts).`,
  };
  $("#publicacao-dica").textContent = dicas[modo] || dicas.nenhuma;
  const rotinaOn = !!v("rotina.ativa");
  const hora = v("rotina.hora") || "19:00";
  const temCanal = cond.channelId;
  let r = rotinaOn ? `Todo dia às ${hora} (com o app aberto): ` : "Desligada. Se ligar, todo dia no horário: ";
  if (modo === "fila") r += "publica até " + n + " Shorts da fila; quando a fila estiver vazia, corta o próximo vídeo" + (temCanal ? " (da fila ou o mais recente do canal)." : " da fila.");
  else if (modo === "agora") r += "publica o que ficou pendente da cota e corta o próximo vídeo" + (temCanal ? " (da fila ou o mais recente do canal)." : " da fila.");
  else r += "corta o próximo vídeo" + (temCanal ? " (da fila ou o mais recente do canal)" : " da fila") + " e deixa os Shorts na pasta.";
  if (!temCanal) r += " Sem ID do canal, a rotina depende de vídeos na fila.";
  $("#rotina-dica").textContent = r;
}
F().addEventListener("input", atualizarCondicionais);
F().addEventListener("change", atualizarCondicionais);

function coletarConfig() {
  const saida = {};
  for (const el of F().elements) {
    if (!el.name) continue;
    let v = el.type === "checkbox" ? el.checked : el.value;
    if (el.type === "number") v = (el.step && el.step !== "1") ? (parseFloat(v || "0") || 0) : (parseInt(v || "0", 10) || 0);
    gravarCaminho(saida, el.name, v);
  }
  return saida;
}

/* salva a config do canal. Devolve true se deu certo (o passo a passo do Novo vídeo usa sem toast). */
let configSuja = false;
F().addEventListener("input", () => { configSuja = true; });
F().addEventListener("change", () => { configSuja = true; });
async function salvarConfig() {
  if (pjSujo && !(await salvarPerfilJogo(true))) return false;
  const r = await post("/api/config", coletarConfig());
  if (r.erro) { toast(r.erro); return false; }
  configSuja = false;
  if (r.config) preencherConfig(r.config);
  $("#salvo-aviso").textContent = "salvo ✅";
  setTimeout(() => ($("#salvo-aviso").textContent = ""), 2500);
  await carregarEstado().catch(() => {});
  renderTopoCanal();
  return true;
}
F().addEventListener("submit", async (e) => {
  e.preventDefault();
  await salvarConfig();
});

$("#btn-testar").addEventListener("click", async () => {
  $("#teste-resultado").textContent = "testando…";
  const r = await post("/api/testar-chaves", {});
  $("#teste-resultado").textContent = r.erro || Object.entries(r.resultados || {})
    .map(([k, v]) => `${k}: ${v}`).join(" · ") || "nada para testar";
});

$("#btn-yt-conectar").addEventListener("click", async () => {
  const r = await post("/api/youtube/conectar", {});
  if (r.erro) toast(r.erro);
  else toast("Abri a autorização do Google no seu navegador — autorize TODAS as permissões e volte aqui.");
});
$("#btn-yt-desconectar").addEventListener("click", async () => {
  await post("/api/youtube/desconectar", {});
  carregarEstado().catch(() => {});
});

$("#btn-excluir-canal").addEventListener("click", () => {
  const c = canais.find((x) => x.id === canalAberto);
  if (c) excluirCanal(c);
});

/* ═══════════════════════════════ ações ════════════════════════════════════ */
$("#btn-retomar").addEventListener("click", async () => {
  const r = await post("/api/rodar", { retomar: retomavel && retomavel.pasta });
  if (r.erro) toast(r.erro);
});
$("#btn-zero").addEventListener("click", async (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  const r = await post("/api/rodar", { zero: true });
  if (r.erro) toast(r.erro);
  else toast("Execução inacabada descartada (os Shorts prontos ficaram na pasta).");
  carregarEstado().catch(() => {});
});
$("#btn-cancelar").addEventListener("click", async (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  await post("/api/cancelar", {});
});
$("#btn-sair").addEventListener("click", async (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  await post("/api/sair", {}).catch(() => {});
  document.body.innerHTML = "<div style='display:grid;place-items:center;height:100vh;color:#8494a7'>App encerrado. Pode fechar esta janela.</div>";
});

$("#btn-fixar").addEventListener("click", async () => {
  const r = await post("/api/atalho", {}).catch(() => ({ erro: "o app não respondeu" }));
  if (r.erro) return toast(r.erro);
  toast("📌 Atalho com o logo criado na Área de trabalho e no Menu Iniciar. Para fixar: clique com o botão direito no atalho \"Clutch Studio\" → Mostrar mais opções → Fixar na barra de tarefas.", 12000);
});

/* Uma janela só: quando uma janela nova do app abre (ex.: clicou no ícone fixado),
   as antigas desta mesma porta se fecham sozinhas. */
try {
  const canalJanela = new BroadcastChannel("clutch-janela");
  canalJanela.onmessage = (e) => { if (e.data === "nova-janela") window.close(); };
  canalJanela.postMessage("nova-janela");
} catch (_) { /* navegador sem BroadcastChannel: segue normal */ }

/* ═════════════ Etapa 0b: baixar link para o editor ═════════════ */
let bxJob = null, bxTimer = null;
function abrirBaixar(url) {
  $("#bx-link").textContent = "🔗 " + url;
  $("#modal-baixar").dataset.url = url;
  $("#bx-opcoes").hidden = false; $("#bx-progresso").hidden = true;
  $("#modal-baixar").hidden = false;
  $("#bx-comecar").focus();
}
function fmtEta(s) {
  if (s == null) return "";
  return s >= 60 ? `faltam ~${Math.round(s / 60)} min` : `faltam ~${Math.max(1, Math.round(s))} s`;
}
document.querySelectorAll('input[name="bx-quanto"]').forEach((r) => r.addEventListener("change", () => {
  $("#bx-pedaco").hidden = !document.querySelector('input[name="bx-quanto"][value="pedaco"]').checked;
}));
$("#bx-comecar").addEventListener("click", async () => {
  const pedaco = document.querySelector('input[name="bx-quanto"][value="pedaco"]').checked;
  const corpo = { url: $("#modal-baixar").dataset.url, inicio: pedaco ? $("#bx-ini").value : "", fim: pedaco ? $("#bx-fim").value : "" };
  const r = await post("/api/baixar/iniciar", corpo).catch(() => ({ erro: "o app não respondeu" }));
  if (r.erro) return toast(r.erro);
  bxJob = r.id;
  $("#bx-opcoes").hidden = true; $("#bx-progresso").hidden = false;
  $("#bx-barra-cheia").style.width = "0%"; $("#bx-fase").textContent = "lendo o link…"; $("#bx-numeros").textContent = "";
  clearInterval(bxTimer);
  bxTimer = setInterval(acompanharBaixar, 800);
});
async function acompanharBaixar() {
  if (!bxJob) return;
  let st;
  try { st = await (await fetch("/api/baixar/estado?id=" + bxJob)).json(); } catch (_) { return; }
  if (st.erro && !st.status) return;
  $("#bx-fase").textContent = (st.titulo ? "“" + st.titulo.slice(0, 60) + "” — " : "") + st.fase;
  $("#bx-barra-cheia").style.width = (st.pct || 0) + "%";
  $("#bx-numeros").textContent = st.totalMB ? `${Math.round(st.pct)}% · ${st.baixadoMB} de ${st.totalMB} MB ${fmtEta(st.eta) ? "· " + fmtEta(st.eta) : ""}` : "";
  if (st.status === "rodando") return;
  clearInterval(bxTimer); bxJob = null;
  if (st.status === "pronto") {
    $("#modal-baixar").hidden = true;
    toast(st.fase === "já estava baixado" ? "Esse vídeo já estava baixado — abrindo no editor." : "Download pronto — abrindo no editor.");
    return window.abrirEditor({ arquivo: st.arquivo });
  }
  $("#bx-opcoes").hidden = false; $("#bx-progresso").hidden = true;
  if (st.status === "erro") toast("⚠️ " + st.erro, 9000);
  else toast("Download cancelado.");
}
$("#bx-cancelar").addEventListener("click", () => { if (bxJob) post("/api/baixar/cancelar", { id: bxJob }); });
$("#bx-fechar").addEventListener("click", () => {
  if (bxJob) post("/api/baixar/cancelar", { id: bxJob });
  $("#modal-baixar").hidden = true;
});

window.abrirPasta = (pasta) => post("/api/abrir-pasta", { pasta });
window.abrirArquivo = (pasta, nome) => post("/api/abrir-arquivo", { pasta, nome }).then((r) => { if (r.erro) toast(r.erro); });

/* ═════════════════════════ navegador de arquivos ══════════════════════════ */
let navPasta = "";
let navTipo = "video";
let navDestino = null;     // campo do formulário que recebe o arquivo escolhido (vinheta de intro/outro)
let navMulti = false;      // Etapa 5: "vários vídeos" — cada clique adiciona e a janela continua aberta
async function abrirNavegador(pasta, tipo) {
  if (tipo) { navTipo = tipo; navDestino = null; navMulti = false; }
  const modal = $("#modal-arquivos");
  modal.hidden = false;
  const r = await getJson("/api/arquivos?pasta=" + encodeURIComponent(pasta || "") + "&tipo=" + navTipo).catch(() => null);
  if (!r || r.erro) { toast((r && r.erro) || "não consegui listar a pasta"); return; }
  navPasta = r.pasta;
  $("#nav-pasta").textContent = r.pasta;
  $("#nav-subir").disabled = !r.pai;
  $("#nav-subir").onclick = () => r.pai && abrirNavegador(r.pai);
  const at = $("#nav-atalhos");
  at.innerHTML = "";
  (r.atalhos || []).forEach((a) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = a.nome;
    b.onclick = () => abrirNavegador(a.caminho);
    at.appendChild(b);
  });
  const lista = $("#nav-lista");
  lista.innerHTML = "";
  (r.pastas || []).forEach((p) => {
    const el = document.createElement("div");
    el.className = "nav-item";
    el.innerHTML = `<span class="icone">📁</span><span class="nome">${escapa(p.nome)}</span>`;
    el.onclick = () => abrirNavegador(p.caminho);
    lista.appendChild(el);
  });
  (r.arquivos || []).forEach((a) => {
    const el = document.createElement("div");
    el.className = "nav-item";
    if (navMulti && multiArquivos.includes(a.caminho)) el.classList.add("escolhido");
    el.innerHTML = `<span class="icone">${{ audio: "🎵", imagem: "🖼️" }[navTipo] || "🎬"}</span><span class="nome">${escapa(a.nome)}</span><span class="tam">${a.tamanhoMB} MB</span>`;
    el.onclick = () => {
      if (navMulti) {
        if (multiArquivos.includes(a.caminho)) return toast("Esse vídeo já está na lista.");
        multiArquivos.push(a.caminho); renderMulti();
        el.classList.add("escolhido");
        return toast(`Adicionado (${multiArquivos.length}): ${a.nome} — escolha outro ou feche a janela.`);
      }
      if (navDestino) { modal.hidden = true; F().elements[navDestino].value = a.caminho; marcarSujo(); toast(`Vinheta escolhida: ${a.nome}`); navDestino = null; return; }
      if (navTipo === "audio") { modal.hidden = true; importarMusica(a.caminho); return; }
      if (navTipo === "imagem") { modal.hidden = true; F().elements["marca.logo"].value = a.caminho; marcarSujo(); desenharLegenda(); toast("Logo escolhido — ele entra no lugar do texto."); return; }
      $("#entrada-arquivo").value = a.caminho;
      guardarRascunho();
      modal.hidden = true;
      toast(`Arquivo escolhido: ${a.nome}`);
    };
    lista.appendChild(el);
  });
  if (!(r.pastas || []).length && !(r.arquivos || []).length)
    lista.innerHTML = `<div class="nav-vazio">Nenhum ${{ audio: "arquivo de música", imagem: "arquivo PNG" }[navTipo] || "vídeo"} nesta pasta.</div>`;
}
let navPastaMusica = "";
$("#btn-marca-logo").addEventListener("click", () => abrirNavegador("", "imagem"));
$("#btn-marca-tirar-logo").addEventListener("click", () => { F().elements["marca.logo"].value = ""; marcarSujo(); desenharLegenda(); });
["intro", "outro"].forEach((k) => {
  $(`#btn-vinheta-${k}`).addEventListener("click", () => { abrirNavegador("", "video"); navDestino = `vinheta.${k}`; });
  $(`#btn-vinheta-${k}-tirar`).addEventListener("click", () => { F().elements[`vinheta.${k}`].value = ""; marcarSujo(); });
});
$("#btn-escolher-arquivo").addEventListener("click", () => abrirNavegador(navTipo === "video" ? navPasta : "", "video"));
$("#modal-fechar").addEventListener("click", () => { $("#modal-arquivos").hidden = true; });
$("#modal-arquivos").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.hidden = true; });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#modal-arquivos").hidden = true; });

/* ═════════════════════════════ programação ════════════════════════════════ */
async function carregarFila() {
  const r = await getJson("/api/fila").catch(() => ({ videos: [], posts: [], cota: {}, rotina: {} }));
  if (r.agora) offsetServidor = r.agora - Date.now() / 1000;
  const videos = r.videos || [], posts = r.posts || [], cota = r.cota || {}, rot = r.rotina || {};
  const aguardando = posts.filter((p) => (p.status || "aguardando") === "aguardando");

  // cards do topo
  const porDia = cota.porDia || 5, usados = cota.usadosHoje || 0;
  $("#prog-cota-num").textContent = `${usados} / ${porDia}`;
  $("#prog-cota-sub").textContent = `uploads hoje · ${(porDia * 1600).toLocaleString("pt-BR")} das 10.000 unidades da API`;
  $("#prog-cota").className = "prog-card" + (usados >= porDia ? " warn" : "");
  const p = r.programado;
  programadoAtual = p || null;
  $("#prog-programado-num").textContent = p ? restanteCurto(p.quando) : "nada";
  $("#prog-programado-sub").innerHTML = p ? `${escapa(p.rotulo || "")} · <button type="button" class="link" onclick="$('#btn-programado-cancelar').click()">cancelar</button>` : "use \"Quando\" no passo Publicação do Novo vídeo para agendar um início";
  $("#prog-programado").className = "prog-card" + (p ? " warn" : "");
  $("#prog-rotina-num").textContent = rot.ativa ? `todo dia às ${rot.hora}` : "desligada";
  $("#prog-rotina").className = "prog-card" + (rot.ativa ? " on" : "");
  const modo = cota.modo || "nenhuma";
  const oque = modo === "fila" ? `publica até ${porDia}/dia e corta vídeo novo só com a fila vazia`
    : modo === "agora" ? "publica pendentes e corta o próximo vídeo" : "corta o próximo vídeo (Shorts ficam na pasta)";
  $("#prog-rotina-sub").innerHTML = `${escapa(oque)} · <button type="button" class="link" onclick="rodarRotinaAgora()">rodar agora</button> · <button type="button" class="link" onclick="irParaSecao('sec-rotina','rotina.ativa')">ajustar</button>`;

  // 1. vídeos para cortar
  const lv = $("#fila-videos"), rv = $("#fila-videos-resumo");
  rv.hidden = !videos.length;
  rv.textContent = `${videos.length} vídeo${videos.length === 1 ? "" : "s"}`;
  lv.innerHTML = videos.length ? "" : `<div class="fila-vazia">Nada esperando. No Novo vídeo, use "Guardar para depois".</div>`;
  videos.forEach((v, i) => {
    const el = document.createElement("div");
    el.className = "fila-item";
    el.style.setProperty("--i", i);
    el.innerHTML = `<span class="ordem">${i + 1}</span>
      <div class="corpo">
        <span class="titulo">${escapa(v.titulo || v.url || v.arquivo || "")}</span>
        <span class="sub">${escapa(v.tipo === "arquivo" ? v.arquivo : v.url)} · guardado ${formataData(v.adicionadoEm)}</span>
      </div>
      <div class="acoes">
        <button class="secundario" onclick="cortarDaFila('${escapa(v.id)}')">✂️ cortar</button>
        <button class="secundario perigo-suave" onclick="removerDaFila(this, '${escapa(v.id)}')">🗑</button>
      </div>`;
    lv.appendChild(el);
  });
  $("#btn-cortar-proximo").disabled = !videos.length && !rot.channelId;
  $("#fila-videos-dica").textContent = videos.length ? "" : (rot.channelId ? "fila vazia: corta o vídeo mais recente do canal que ainda não foi cortado" : "fila vazia e sem ID do canal — guarde um vídeo primeiro");

  // 2. shorts para publicar
  const lp = $("#fila-posts"), rp = $("#fila-posts-resumo");
  rp.hidden = !posts.length;
  rp.textContent = `${aguardando.length} aguardando`;
  const av = $("#cota-aviso");
  if (aguardando.length) {
    const dias = Math.ceil(aguardando.length / porDia);
    av.hidden = false;
    av.textContent = `${aguardando.length} Short(s) na fila levam ~${dias} dia(s) para sair (até ${porDia} por dia).` +
      (!cota.conectado ? " Conecte o YouTube em Novo vídeo → Publicação para eles saírem." : "") +
      (modo === "nenhuma" ? " A publicação do canal está em 'só gerar': a rotina não publica sozinha — use o botão abaixo." : "");
  } else av.hidden = true;
  lp.innerHTML = posts.length ? "" : `<div class="fila-vazia">Nenhum Short esperando publicação.</div>`;
  posts.forEach((pst, i) => {
    const el = document.createElement("div");
    el.className = "fila-item " + (pst.status || "aguardando");
    el.style.setProperty("--i", i);
    const st = pst.status === "publicado" ? `✅ publicado${pst.videoId ? " · youtu.be/" + escapa(pst.videoId) : ""}`
      : pst.status === "erro" ? "❌ " + escapa(pst.erro || "falhou") : (pst.agendadoDia ? "📅 previsto para " + formataDia(pst.agendadoDia) : "aguardando");
    el.innerHTML = `<span class="ordem">${i + 1}</span>
      <div class="corpo">
        <span class="titulo">${escapa(pst.title || "")}</span>
        <span class="sub">${escapa(pst.videoOrigem || pst.exec || "")} · Short #${pst.clipIndex} · ${st}</span>
      </div>
      <div class="acoes">
        <button class="secundario" onclick="copiarMetaCorte('${escapa(pst.exec)}', ${pst.clipIndex})">📋</button>
        <button class="secundario perigo-suave" onclick="removerPost(this, '${escapa(pst.id)}')">🗑</button>
      </div>`;
    lp.appendChild(el);
  });
  $("#btn-publicar-lote").disabled = !aguardando.length;
  $("#fila-posts-dica").textContent = aguardando.length ? `sobe até ${Math.max(0, porDia - usados)} agora (cota restante de hoje)` : "";
}
window.cortarDaFila = async (id) => {
  const r = await post("/api/rodar", { filaId: id });
  if (r.erro) return toast(r.erro);
  irParaAba("cortar");
};
window.rodarRotinaAgora = async () => {
  const r = await post("/api/rodar", { origem: "rotina" });
  if (r.erro) return toast(r.erro);
  toast("Rotina iniciada — acompanhe na Produção.");
  irParaAba("cortar");
};
$("#btn-cortar-proximo").addEventListener("click", async () => {
  const r = await getJson("/api/fila").catch(() => ({ videos: [] }));
  const primeiro = (r.videos || [])[0];
  const res = await post("/api/rodar", primeiro ? { filaId: primeiro.id } : { forcarCorte: true });
  if (res.erro) return toast(res.erro);
  irParaAba("cortar");
});
$("#btn-publicar-lote").addEventListener("click", async () => {
  const r = await post("/api/fila/publicar", {});
  if (r.erro) return toast(r.erro);
  toast("Publicando o lote de hoje — acompanhe na Produção.");
  irParaAba("cortar");
});
window.removerDaFila = async (botao, id) => {
  if (!cliqueConfirmado(botao)) return;
  const r = await post("/api/fila/remover", { id });
  if (r.erro) toast(r.erro);
  carregarFila();
  carregarEstado().catch(() => {});
};
window.removerPost = async (botao, id) => {
  if (!cliqueConfirmado(botao)) return;
  const r = await post("/api/fila/posts/remover", { id });
  if (r.erro) toast(r.erro);
  carregarFila();
  carregarEstado().catch(() => {});
};

/* ═════════════════════════════ histórico ══════════════════════════════════ */
function formataPasta(nome) {
  const m = /^(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})/.exec(nome);
  return m ? `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}` : nome;
}
function formataDia(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
  if (!m) return iso || "";
  const hoje = new Date(); const d = new Date(+m[1], +m[2] - 1, +m[3]);
  const diff = Math.round((d - new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate())) / 86400000);
  return diff === 0 ? "hoje" : diff === 1 ? "amanhã" : `${m[3]}/${m[2]}`;
}

async function carregarHistorico() {
  const r = await getJson("/api/historico").catch(() => ({ itens: [] }));
  carregarLixeira().catch(() => {});
  const itens = r.itens || [];
  const lista = $("#hist-lista");
  const resumo = $("#hist-resumo");
  const totalShorts = itens.reduce((s, i) => s + (i.cortes || []).filter((c) => c.final).length, 0);
  const totalMB = itens.reduce((s, i) => s + (i.tamanhoMB || 0), 0);
  resumo.hidden = !itens.length;
  resumo.textContent = `${itens.length} vídeo${itens.length === 1 ? "" : "s"} · ${totalShorts} Shorts · ${totalMB >= 1024 ? (totalMB / 1024).toFixed(1) + " GB" : totalMB + " MB"}`;
  lista.innerHTML = "";
  if (!itens.length) {
    lista.innerHTML = `<div class="hist-vazio">${LOGO_SVG}<p>Nenhum Short gerado ainda neste canal.</p></div>`;
    return;
  }
  itens.forEach((it, idx) => {
    const el = document.createElement("article");
    el.className = "hist-item";
    el.dataset.pasta = it.pasta;              // Ctrl+K rola até aqui
    el.style.setProperty("--i", idx);
    const pasta = escapa(it.pasta);
    const prontos = (it.cortes || []).filter((c) => c.final).length;
    el.innerHTML = `
      <div class="hist-topo">
        <div class="hist-corpo">
          <h4 class="hist-nome">${escapa(it.titulo || "(sem título)")}</h4>
          <div class="hist-meta">
            <span>🗓️ ${formataPasta(it.pasta)}</span>
            ${it.videoId && !["arquivo", "compilado"].includes(it.tipo) ? `<span>🔗 <a class="badge" target="_blank" href="https://youtu.be/${escapa(it.videoId)}">youtu.be/${escapa(it.videoId)}</a></span>` : ""}
            ${it.tamanhoMB ? `<span>💾 ${it.tamanhoMB} MB</span>` : ""}
          </div>
          <div class="badges">
            ${it.concluido ? `<span class="badge ok">${prontos} Short${prontos === 1 ? "" : "s"}</span>` : `<span class="badge warn">inacabada · ${prontos}/${(it.cortes || []).length || "?"} prontos</span>`}
            ${it.publicados ? `<span class="badge info">${it.publicados} no YouTube</span>` : ""}
            ${it.estoque ? `<span class="badge">${it.estoque} na fila de publicação</span>` : ""}
          </div>
        </div>
        <div class="hist-acoes">
          <button class="secundario" onclick="copiarMetaExecucao('${pasta}')">📋 Copiar metadados</button>
          <button class="secundario" onclick="abrirPasta('${pasta}')">📂 Abrir pasta</button>
          ${it.liberavel ? `<button class="secundario" onclick="liberarEspaco('${pasta}')">🧹 Liberar espaço</button>` : ""}
          <button class="secundario perigo-suave" onclick="excluirExecucao(this, '${pasta}')">🗑 Excluir</button>
        </div>
      </div>
      <div class="shorts-grade"></div>`;
    const grade = el.querySelector(".shorts-grade");
    (it.cortes || []).forEach((c, i) => grade.appendChild(shortCard(c, it.pasta, i, false)));
    lista.appendChild(el);
  });
}

/* ─────────────── relatar problema ─────────────── */
$("#btn-diagnostico").addEventListener("click", async (e) => {
  const b = e.currentTarget;
  b.disabled = true;
  const r = await post("/api/diagnostico", {});
  b.disabled = false;
  if (r.erro) return toast(r.erro);
  toast("Diagnóstico pronto (abri para você) — confira antes de mandar para alguém.");
});

/* ─────────────── Ctrl+K: ir direto para um vídeo ─────────────── */
(() => {
  const modal = document.createElement("div");
  modal.id = "modal-ctrlk";
  modal.className = "modal";
  modal.hidden = true;
  modal.innerHTML = `<div class="modal-caixa ctrlk-caixa" role="dialog" aria-label="Ir para um vídeo">
      <input id="ctrlk-busca" placeholder="buscar vídeo ou Short pelo nome…  (Enter abre · Esc fecha)" autocomplete="off">
      <div id="ctrlk-lista" class="ctrlk-lista"></div></div>`;
  document.body.appendChild(modal);
  let itens = [], sel = 0;
  const render = () => {
    const q = $("#ctrlk-busca").value.trim().toLowerCase();
    const achados = itens.filter((it) => !q || it.busca.includes(q)).slice(0, 12);
    sel = Math.min(sel, Math.max(0, achados.length - 1));
    $("#ctrlk-lista").innerHTML = achados.length ? achados.map((it, k) =>
      `<button type="button" class="ctrlk-item${k === sel ? " sel" : ""}" data-k="${k}"><b>${escapa(it.titulo)}</b><span class="dica">${escapa(it.sub)}</span></button>`).join("")
      : `<div class="dica">nada com esse nome</div>`;
    return achados;
  };
  const ir = (it) => {
    if (!it) return;
    modal.hidden = true;
    if (it.revisar) { candPastaAtual = it.pasta; irParaAba("candidatos"); return; }
    irParaAba("historico");
    setTimeout(() => {
      const alvo = document.querySelector(`.hist-item[data-pasta="${CSS.escape(it.pasta)}"]`);
      if (alvo) { alvo.scrollIntoView({ behavior: "smooth", block: "start" }); alvo.classList.add("destaque"); setTimeout(() => alvo.classList.remove("destaque"), 1800); }
    }, 400);
  };
  const abrir = async () => {
    const r = await getJson("/api/historico").catch(() => ({ itens: [] }));
    itens = (r.itens || []).map((it) => {
      const prontos = (it.cortes || []).filter((c) => c.final).length;
      const aguardando = it.projeto && it.projeto.status === "aguardando_aprovacao";
      return { pasta: it.pasta, titulo: it.titulo || it.pasta, revisar: aguardando,
               sub: `${formataPasta(it.pasta)} · ${prontos} Short(s)${aguardando ? " · ⏸ aguardando você no Revisar" : ""}`,
               busca: [it.titulo, it.pasta, ...(it.cortes || []).map((c) => c.titulo)].join(" ").toLowerCase() };
    });
    sel = 0;
    modal.hidden = false;
    $("#ctrlk-busca").value = "";
    render();
    $("#ctrlk-busca").focus();
  };
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); modal.hidden ? abrir() : (modal.hidden = true); return; }
    if (modal.hidden) return;
    if (e.key === "Escape") { modal.hidden = true; return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(0, sel + (e.key === "ArrowDown" ? 1 : -1)); render(); }
    if (e.key === "Enter") { e.preventDefault(); ir(render()[sel]); }
  });
  modal.addEventListener("input", () => { sel = 0; render(); });
  modal.addEventListener("click", (e) => {
    if (e.target === modal) { modal.hidden = true; return; }
    const b = e.target.closest(".ctrlk-item");
    if (b) ir(render()[+b.dataset.k]);
  });
})();

/* ─────────────── lixeira com desfazer ─────────────── */
async function carregarLixeira() {
  const r = await getJson("/api/lixeira").catch(() => ({ itens: [] }));
  const itens = r.itens || [];
  const btn = $("#btn-lixeira");
  btn.hidden = !itens.length;
  btn.textContent = `🗑 Lixeira (${itens.length})`;
  if (!itens.length) $("#lixeira-caixa").hidden = true;
  $("#lixeira-dica").textContent = `o que você exclui fica aqui por ${r.dias || 30} dias — depois sai sozinho`;
  $("#lixeira-lista").innerHTML = itens.map((it) => `
    <div class="lixeira-item">
      <span>${it.tipo === "execucao" ? "🎬 vídeo inteiro" : "📱 Short #" + it.index}: <b>${escapa(it.titulo || it.pasta)}</b>
        <span class="dica">· ${formataData(it.quando)}${it.tamanhoMB ? " · " + it.tamanhoMB + " MB" : ""}</span></span>
      <span class="linha-botoes">
        <button type="button" class="secundario" onclick="lixeiraAcao(this,'restaurar','${escapa(it.id)}')">↩ Desfazer</button>
        <button type="button" class="link perigo-suave" onclick="lixeiraAcao(this,'apagar','${escapa(it.id)}')" title="apaga de vez — não dá para desfazer">apagar de vez</button>
      </span>
    </div>`).join("");
}
window.lixeiraAcao = async (botao, acao, id) => {
  if (acao === "apagar" && !cliqueConfirmado(botao)) return;
  const r = await post("/api/lixeira/" + acao, { id });
  if (r.erro) return toast(r.erro);
  toast(acao === "restaurar" ? `↩ "${r.titulo}" voltou para Prontos` : `"${r.titulo}" apagado de vez`);
  carregarHistorico();
};
$("#btn-lixeira").addEventListener("click", () => { $("#lixeira-caixa").hidden = !$("#lixeira-caixa").hidden; });

window.extraCorte = async (botao, pasta, index, tipo) => {
  const antes = botao.textContent;
  botao.disabled = true; botao.textContent = "⏳ gerando…";
  const r = await post("/api/extras", { pasta, index, tipo });
  botao.disabled = false; botao.textContent = antes;
  if (r.erro) return toast(r.erro);
  toast(tipo === "edicao" ? `Pasta de edição pronta (${(r.arquivos || []).join(", ")}) — importe o timeline.xml${r.aviso ? ". " + r.aviso : ""}`
    : `${r.nome} pronto ✅ (abri para você)`);
};
window.excluirExecucao = async (botao, pasta) => {
  if (!cliqueConfirmado(botao)) return;
  const r = await post("/api/execucao/excluir", { pasta });
  if (r.erro) toast(r.erro);
  carregarHistorico();
  carregarEstado().catch(() => {});
};
window.excluirCorte = async (botao, pasta, index) => {
  if (!cliqueConfirmado(botao)) return;
  const r = await post("/api/execucao/excluir-corte", { pasta, index });
  if (r.erro) toast(r.erro);
  else toast(`Short #${index} apagado.`);
  carregarHistorico();
};
window.publicarCorte = async (botao, pasta, index, modo) => {
  if (modo === "agora" && !cliqueConfirmado(botao)) return;
  const r = await post("/api/execucao/publicar-corte", { pasta, index, modo });
  if (r.erro) return toast(r.erro);
  toast(modo === "agora" ? `Publicando o Short #${index} — acompanhe na Produção.` : `Short #${index} guardado na fila de publicação.`);
  carregarHistorico();
  if (r.iniciado) irParaAba("cortar");
};
window.copiarMetaExecucao = async (pasta) => {
  const r = await getJson("/api/execucao/meta?pasta=" + encodeURIComponent(pasta)).catch(() => null);
  if (!r || r.erro) return toast((r && r.erro) || "metadados não encontrados");
  copiarTexto(r.texto || "", "metadados de todos os Shorts");
};
window.copiarMetaCorte = async (pasta, index) => {
  const r = await getJson("/api/execucao/meta?pasta=" + encodeURIComponent(pasta) + "&corte=" + index).catch(() => null);
  if (!r || r.erro) return toast((r && r.erro) || "metadados não encontrados");
  copiarTexto(r.texto || "", `Short #${index} (título + descrição + tags)`);
};
window.liberarEspaco = async (pasta) => {
  const r = await post("/api/execucao/liberar", { pasta });
  if (r.erro) toast(r.erro);
  else toast(`Brutos apagados (${r.apagados || 0} arquivo(s)) — os Shorts finais ficaram.`);
  carregarHistorico();
};

/* ═════════════════════ detalhes técnicos (dependências) ═══════════════════ */
function renderDeps() {
  const deps = depsAtual || {};
  const nomes = {
    ffmpeg: ["ffmpeg + ffprobe", "obrigatório"],
    ytdlp: ["yt-dlp", "download do YouTube"],
    deno: ["deno", "ajuda o yt-dlp (opcional)"],
    pythonMotor: ["Python 3.12 + OpenCV", "enquadramento e render"],
    modeloYunet: ["modelo YuNet (.onnx)", "rosto"],
    whisperLocal: ["faster-whisper", "transcrição no PC (opcional)"],
    whisperGpu: ["CUDA do Whisper", "placa NVIDIA (opcional)"],
    ollama: ["Ollama", "IA no PC (opcional)"],
    cookies: ["cookies.txt", "YouTube logado"],
    claude: ["Claude (assinatura)", "IA na nuvem"],
    youtube: ["YouTube conectado", "publicação"],
  };
  const el = $("#deps");
  el.innerHTML = "";
  Object.entries(nomes).forEach(([k, [nome, sub]]) => {
    const ok = deps[k];
    const semNuvem = ((configAtual || {}).pronto || {}).precisaNuvem === false;
    const obrig = ["ffmpeg", "pythonMotor", "modeloYunet", "claude", "ytdlp"].includes(k)
                  && !(k === "claude" && semNuvem);
    const d = document.createElement("span");
    d.className = "dep " + (ok ? "sim" : (obrig ? "falta" : "nao"));
    d.textContent = `${ok ? "✔" : obrig ? "✖" : "•"} ${nome} (${sub})`;
    if (k === "pythonMotor" && deps.pythonMotorCaminho) d.title = deps.pythonMotorCaminho;
    el.appendChild(d);
  });
}

/* ═══════════════ Overhaul 8: checagem do sistema · armazenamento · erro simples ═══════════════ */
let sistemaAtual = null;

function formataBytes(b) {
  b = Number(b) || 0;
  if (b >= 1e9) return (b / 1e9).toFixed(1).replace(".", ",") + " GB";
  if (b >= 1e6) return Math.round(b / 1e6) + " MB";
  return Math.round(b / 1e3) + " KB";
}

function renderErroSimples(exec) {
  const card = $("#erro-simples");
  if (!card) return;
  const e = exec && exec.status === "erro" ? exec.erro : null;
  card.hidden = !e;
  if (!e) return;
  $("#erro-simples-titulo").textContent = "⚠ " + e.titulo;
  $("#erro-simples-fazer").textContent = e.fazer;
  $("#erro-simples-tecnico").textContent = e.tecnico || "";
}

async function carregarSistema() {
  const r = await getJson("/api/sistema/checar").catch(() => null);
  if (!r) return;
  sistemaAtual = r;
  renderSistema();
}

function renderSistema() {
  const r = sistemaAtual;
  if (!r) return;
  const chip = $("#sistema-chip");
  const { erro, aviso } = r.resumo || {};
  chip.className = "chip sistema-chip " + (erro ? "erro" : aviso ? "warn" : "ok");
  chip.textContent = erro ? `✖ sistema: ${erro} problema${erro > 1 ? "s" : ""}`
                   : aviso ? `⚠ sistema: ${aviso} aviso${aviso > 1 ? "s" : ""}` : "✔ sistema ok";
  const ul = $("#sistema-lista");
  ul.innerHTML = "";
  (r.itens || []).forEach((i) => {
    const li = document.createElement("li");
    li.className = "sistema-item " + i.estado;
    const icone = i.estado === "ok" ? "✔" : i.estado === "aviso" ? "⚠" : "✖";
    let conserto = "";
    if (i.conserto && i.conserto.acao)
      conserto = `<button type="button" class="mini" data-consertar="${escapa(i.conserto.acao)}">${escapa(i.conserto.rotulo)}</button>`;
    else if (i.conserto && i.conserto.texto)
      conserto = `<span class="sistema-fazer">${escapa(i.conserto.texto)}</span>`;
    li.innerHTML = `<span class="sistema-ico" aria-hidden="true">${icone}</span>
      <span class="sistema-txt"><b>${escapa(i.nome)}</b><small>${escapa(i.detalhe)}</small></span>${conserto}`;
    ul.appendChild(li);
  });
  $("#sistema-quando").textContent = "checado às " + new Date((r.em || 0) * 1000).toLocaleTimeString("pt-BR", { timeStyle: "short" });
}

async function consertar(acao, botao) {
  if (acao === "instalar-deps") { irParaAba("inicio"); return instalarDeps(); }
  if (acao === "armazenamento") return irParaSecao("sec-armazenamento");
  if (acao === "ia") return irParaSecao("sec-ia", "ia.texto");
  if (acao === "ligar-ollama") {
    if (botao) { botao.disabled = true; botao.textContent = "ligando…"; }
    const r = await post("/api/ia/ollama", {});
    toast(r.ok ? "Ollama ligado ✔" : "O Ollama não respondeu — abra o app do Ollama pelo menu Iniciar.");
    carregarIaStatus();
    return carregarSistema();
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-consertar]");
  if (b) { e.preventDefault(); consertar(b.dataset.consertar, b); }
});
$("#sistema-chip").addEventListener("click", () => { irParaSecao("sec-sistema"); carregarSistema(); });
$("#btn-sistema-checar").addEventListener("click", async (e) => {
  e.target.disabled = true;
  await carregarSistema();
  e.target.disabled = false;
});

async function carregarArmazenamento(forcar) {
  const st = $("#armaz-status");
  st.textContent = "medindo…";
  const r = await getJson("/api/armazenamento" + (forcar ? "?forcar=1" : "")).catch(() => null);
  st.textContent = "";
  if (!r) { st.textContent = "não consegui medir a pasta"; return; }
  const d = r.disco || {};
  const pct = d.totalGB ? Math.round(100 * (1 - d.livreGB / d.totalGB)) : 0;
  $("#armaz-resumo").innerHTML = `
    <div class="armaz-disco"><div class="armaz-barra"><i style="width:${pct}%"></i></div>
      <span>${d.livreGB != null ? `<b>${String(d.livreGB).replace(".", ",")} GB livres</b> de ${Math.round(d.totalGB)} GB no disco` : "disco não medido"}</span></div>
    <div class="armaz-numeros">
      <span><b>${formataBytes(r.total)}</b><small>pasta de trabalho</small></span>
      <span><b>${formataBytes(r.prontos)}</b><small>Shorts prontos</small></span>
      <span><b>${formataBytes(r.temporarios)}</b><small>temporários</small></span>
      <span class="${r.liberavel ? "destaque" : ""}"><b>${formataBytes(r.liberavel)}</b><small>dá para liberar agora</small></span>
    </div>
    ${r.compartilhados > 1e6 ? `<p class="dica" style="margin:8px 0 0">🔗 ${formataBytes(r.compartilhados)} são o próprio vídeo
      original ligado na pasta (hardlink, sem cópia): não ocupam espaço extra e não entram na conta.</p>` : ""}`;
  const btn = $("#btn-armaz-limpar");
  btn.disabled = !r.liberavel;
  btn.dataset.bytes = r.liberavel || 0;
  btn.textContent = "🧹 Limpar temporários";
  const presos = (r.execucoes || []).filter((x) => x.temporarios && !x.podeLimpar);
  if (presos.length)
    st.textContent = `${formataBytes(presos.reduce((s, x) => s + x.temporarios, 0))} ficam guardados em ` +
      `${presos.length} execução(ões) que ainda não terminaram — veja "por execução".`;
  const lista = $("#armaz-lista");
  lista.innerHTML = (r.execucoes || []).map((x) => `
    <div class="armaz-linha">
      <span class="armaz-nome" title="${escapa(x.pasta)}">${escapa(x.titulo)}</span>
      <span>${formataBytes(x.bytes)}</span>
      <span class="apagado">${formataBytes(x.temporarios)} temp.${x.compartilhados > 1e6 ? " · 🔗 " + formataBytes(x.compartilhados) : ""}</span>
      ${x.podeLimpar ? `<button type="button" class="mini" data-limpar-pasta="${escapa(x.pasta)}">limpar</button>`
                     : `<span class="apagado">${escapa(x.motivo || (x.temporarios ? "" : "nada a limpar"))}</span>`}
    </div>`).join("") +
    (r.outros || []).filter((o) => o.bytes > 1e6).map((o) => `
    <div class="armaz-linha outro"><span class="armaz-nome">📁 ${escapa(o.pasta)}</span><span>${formataBytes(o.bytes)}</span>
      <span class="apagado">não é tocado</span><span></span></div>`).join("");
}

async function limparTemporarios(pasta) {
  const r = await post("/api/armazenamento/limpar", pasta ? { pasta } : {});
  if (r.erro) return toast(r.erro);
  toast(r.arquivos ? `Liberei ${formataBytes(r.liberadoBytes)} (${r.arquivos} arquivo(s)) — os Shorts prontos ficaram.`
                   : "Não havia temporários para apagar.");
  carregarArmazenamento(true);
  carregarSistema();
}
$("#btn-armaz-limpar").addEventListener("click", (e) => {
  const b = e.currentTarget;
  if (b.dataset.confirmar !== "1") {   // 2 cliques: o primeiro só pergunta
    b.dataset.confirmar = "1";
    b.textContent = `Confirmar: apagar ${formataBytes(b.dataset.bytes)} de temporários?`;
    clearTimeout(b._t);
    b._t = setTimeout(() => { b.dataset.confirmar = ""; b.textContent = "🧹 Limpar temporários"; }, 5000);
    return;
  }
  b.dataset.confirmar = "";
  clearTimeout(b._t);
  b.disabled = true;
  limparTemporarios();
});
$("#btn-armaz-atualizar").addEventListener("click", () => carregarArmazenamento(true));
setInterval(() => { if (!janelaInativa) carregarSistema(); }, 180000);   // disco e Ollama mudam sozinhos
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-limpar-pasta]");
  if (b) { e.preventDefault(); b.disabled = true; limparTemporarios(b.dataset.limparPasta); }
});
document.addEventListener("aba", (e) => {
  if (e.detail === "programa") { carregarSistema(); carregarArmazenamento(); }
});

/* ═════════════════ instalação guiada (tela inicial, PC novo) ═════════════════
   Mostra o que falta instalar, um botão por item (o app instala sozinho) e o comando para copiar.
   Quando os 3 obrigatórios ficam prontos: "✅ Tudo instalado — pode começar" (fechado, dá para abrir). */
let instDados = null, instAberta = null, instTimer = null, instEraPronto = null;

async function carregarInstalacao() {
  try { instDados = await getJson("/api/instalacao/estado"); } catch (e) { return; }
  if (instEraPronto === false && instDados.pronto) toast("✅ Tudo instalado — já pode cortar seus vídeos!", 7000);
  instEraPronto = instDados.pronto;
  renderInstalacao();
  clearTimeout(instTimer);
  if (instDados.job && instDados.job.status === "instalando") instTimer = setTimeout(carregarInstalacao, 2000);
}

function instBotao(acao, rotulo) {
  const rodando = instDados.job && instDados.job.status === "instalando";
  return `<button class="mini primario" data-inst="${escapa(acao)}" ${rodando ? "disabled" : ""}>${escapa(rotulo || "⬇️ Instalar")}</button>`;
}
function instComandos(lista) {
  return (lista || []).map((c) => `<div class="inst-cmd"><code>${escapa(c)}</code>
    <button class="mini" data-copiar-cmd="${escapa(c)}" title="copiar para colar no PowerShell">📋 copiar</button></div>`).join("");
}

function renderInstalacao() {
  const el = $("#instalacao");
  const d = instDados;
  if (!el || !d) return;
  el.hidden = false;
  if (instAberta === null) instAberta = !d.pronto;
  const job = d.job || {};
  const rodando = job.status === "instalando";
  const falta = d.total - d.feitos;
  const topo = d.pronto
    ? `<div class="inst-topo ok"><strong>✅ Tudo instalado — pode começar</strong>
         <button class="link" data-inst-abrir>${instAberta ? "fechar" : "ver detalhes"}</button></div>`
    : `<div class="inst-topo"><strong>🧰 Instalação — falta ${falta} de ${d.total}</strong>
         <span class="apagado">Faça uma vez só. Depois esta caixa fica verde.</span></div>`;
  let corpo = "";
  if (instAberta || !d.pronto) {
    const linhas = d.passos.map((p, i) => {
      const marca = p.obrigatorio ? (p.ok ? "✅" : "⬜") : "➕";
      let extra = "";
      if (p.id === "ia") {
        extra = `<div class="inst-opcoes">${p.opcoes.map((o) => `
          <div class="inst-opcao ${o.ok ? "ok" : ""}">
            <div><strong>${escapa(o.nome)}</strong> ${o.ok ? '<span class="badge ok">pronta</span>' : ""}
              <div class="apagado">${escapa(o.explica)}</div>
              ${!o.ok && o.detalhe ? `<div class="inst-falta">${escapa(o.detalhe)}</div>` : ""}
              ${o.ajuda && !o.ok ? `<div class="apagado">${escapa(o.ajuda)}</div>` : ""}
              ${!o.ok ? instComandos(o.comandos) : ""}</div>
            ${o.acao ? instBotao(o.acao, o.acao === "ollama-ligar" ? "▶️ Ligar" : o.acao === "ollama-modelos" ? "⬇️ Baixar modelos" : "⬇️ Instalar") : ""}
          </div>`).join("")}</div>`;
      } else if (p.id === "youtube") {
        extra = `<div class="inst-opcoes">${p.itens.map((o) => `
          <div class="inst-opcao ${o.ok ? "ok" : ""}">
            <div><strong>${o.ok ? "✅" : "⬜"} ${escapa(o.nome)}</strong>
              ${o.ajuda && !o.ok ? `<div class="apagado">${escapa(o.ajuda)}</div>` : ""}
              ${!o.ok ? instComandos(o.comandos) : ""}</div>
            ${o.acao ? instBotao(o.acao) : ""}
          </div>`).join("")}</div>`;
      } else if (!p.ok || p.acao) {
        extra = instComandos(p.comandos);
      }
      const botao = p.acao && p.id !== "ia" ? instBotao(p.acao, p.rotuloAcao || (p.ok ? null : "⬇️ Instalar")) : "";
      return `<div class="inst-passo ${p.ok ? "ok" : ""} ${p.obrigatorio ? "" : "opcional"}">
        <div class="inst-num">${p.obrigatorio ? i + 1 : marca}</div>
        <div class="inst-txt">
          <div class="inst-tit">${p.obrigatorio ? marca + " " : ""}${escapa(p.titulo)}
            ${p.tamanho && !p.ok ? `<span class="apagado">· ${escapa(p.tamanho)}</span>` : ""}</div>
          <div class="apagado">${escapa(p.explica)}</div>
          ${p.detalhe && p.id !== "ia" ? `<div class="${p.ok ? "inst-okt" : "inst-falta"}">${escapa(p.detalhe)}</div>` : ""}
          ${extra}
        </div>
        ${botao}
      </div>`;
    }).join("");
    const status = job.status && job.status !== "parado" ? `
      <div class="inst-status ${escapa(job.status)}">
        ${rodando ? '<span class="pulso"></span>' : job.status === "erro" ? "⚠️" : "✅"}
        <span>${escapa(job.detalhe || "")}</span>
        ${rodando && job.pct != null ? `<div class="inst-barra"><i style="width:${Number(job.pct)}%"></i></div>` : ""}
      </div>` : "";
    const tudo = !d.pronto ? `<div class="inst-acoes">
        ${instBotao("tudo", "⬇️ Instalar tudo que falta")}
        <button class="mini" data-inst-conferir>🔄 Conferir de novo</button>
        ${!d.winget ? '<span class="inst-falta">O instalador do Windows (winget) não foi achado: use os comandos 📋 no PowerShell.</span>' : ""}
      </div>` : `<div class="inst-acoes"><button class="mini" data-inst-conferir>🔄 Conferir de novo</button></div>`;
    corpo = status + `<div class="inst-lista">${linhas}</div>` + tudo;
  }
  el.className = "inst" + (d.pronto ? " pronta" : "");
  el.innerHTML = topo + corpo;
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-inst]");
  if (b) {
    b.disabled = true;
    const r = await post("/api/instalacao/instalar", { id: b.dataset.inst });
    if (r.erro) toast("⚠️ " + r.erro, 7000);
    carregarInstalacao();
    return;
  }
  if (e.target.closest("[data-inst-abrir]")) { instAberta = !instAberta; renderInstalacao(); return; }
  if (e.target.closest("[data-inst-conferir]")) { toast("conferindo…", 1500); carregarInstalacao(); return; }
  const c = e.target.closest("[data-copiar-cmd]");
  if (c) {
    try { await navigator.clipboard.writeText(c.dataset.copiarCmd); toast("comando copiado ✅ — cole no PowerShell e aperte Enter"); }
    catch (err) { toast("não consegui copiar — selecione o texto e use Ctrl+C"); }
  }
});

/* ═══════════════════════════════ base ═════════════════════════════════════ */
async function getJson(url) {
  const r = await fetch(url);
  return r.json();
}
async function post(url, corpo) {
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                                 body: JSON.stringify(corpo) });
    return await r.json();
  } catch (e) {
    return { erro: "sem resposta do app (" + e.message + ")" };
  }
}
function escapa(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function formataData(iso) {
  if (!iso) return "";
  try { return new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }); }
  catch { return iso; }
}
function formataDuracao(seg) {
  seg = Math.round(Number(seg) || 0);
  const m = Math.floor(seg / 60), s = seg % 60;
  return m >= 60 ? `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}

function aplicarEstado(r) {
  if (r.agora) offsetServidor = r.agora - Date.now() / 1000;
  retomavel = r.retomavel || null;
  const badge = $("#cand-badge");
  badge.hidden = !r.projetosPendentes;
  badge.textContent = r.projetosPendentes || "";
  canais = r.canais || [];
  canalAtivo = r.canalAtivo || null;
  depsAtual = r.deps || {};
  instalacaoAtual = r.instalacaoDeps || { status: "parado", detalhe: "" };
  programadoAtual = r.programado || null;
  programadosTodos = r.programados || {};
}

async function carregarEstado() {
  const r = await getJson("/api/estado");
  if (versaoServidor === null) versaoServidor = r.versao;
  else if (r.versao !== versaoServidor && !janelaInativa) return location.reload();
  if (r.nome && r.nome !== MARCA) {
    MARCA = r.nome;
    document.title = MARCA;
    $("#wordmark").textContent = MARCA;
    $("#marca-h1").textContent = MARCA;
  }
  $("#versao").textContent = `${MARCA} v${r.versao}`;
  aplicarEstado(r);
  atualizacoesAtual = r.atualizacoes || atualizacoesAtual;
  preencherConfig(r.config);
  renderDeps();
  renderPassos();
  renderProgramado();
  renderAvisoAtualizacao();
  aplicarExecucao(r.execucao);
  if (canalAberto === null) { renderCanais(); renderBanner(); }
  else { renderTopoCanal(); renderAvisoFluxo(); }
}

carregarEstado()
  .then(() => { carregarIaStatus(); carregarAtualizacoes(); carregarPerfis(); carregarSistema(); carregarInstalacao(); })
  .catch((e) => toast("Não consegui falar com o app: " + e.message));
conectarSSE();
setInterval(async () => {  // deps, retomável, programados e lista de canais não vêm no SSE
  if (janelaInativa) return;
  const r = await getJson("/api/estado").catch(() => null);
  if (r) {
    if (versaoServidor !== null && r.versao !== versaoServidor) return location.reload();
    aplicarEstado(r);
    atualizacoesAtual = r.atualizacoes || atualizacoesAtual;
    renderDeps();
    renderPassos();
    renderProgramado();
    renderAvisoAtualizacao();
    if (execAtual) renderTopo(execAtual);
    if (canalAberto === null) renderCanais();
    else renderTopoCanal();
  }
}, 30000);

/* ═════════════════════════ candidatos (fase A) ════════════════════════════ */
let candPastaAtual = null;
let candDados = null;
let candFiltro = "todos";
let candOrdem = "score";

function abrirCandidatos(pasta) {
  if (pasta) candPastaAtual = pasta;
  irParaAba("candidatos");
}

async function carregarProjetos(preferida) {
  const r = await getJson("/api/projetos").catch(() => ({ itens: [] }));
  const itens = r.itens || [];
  const sel = $("#cand-projeto");
  sel.innerHTML = itens.map((p) => `<option value="${escapa(p.pasta)}">${escapa(p.titulo || p.pasta)} · ${p.candidatos} cand.${p.status === "aguardando_aprovacao" ? " · ⏸ aguardando" : p.status === "concluido" ? " · ✅" : ""}</option>`).join("");
  sel.hidden = !itens.length;
  $("#cand-vazio").hidden = !!itens.length;
  $("#cand-conteudo").hidden = !itens.length;
  if (!itens.length) { candDados = null; return; }
  const alvo = preferida || candPastaAtual;
  const existe = itens.some((p) => p.pasta === alvo);
  candPastaAtual = existe ? alvo : (itens.find((p) => p.status === "aguardando_aprovacao") || itens[0]).pasta;
  sel.value = candPastaAtual;
  await carregarProjeto(candPastaAtual);
}
$("#cand-projeto").addEventListener("change", () => { candPastaAtual = $("#cand-projeto").value; carregarProjeto(candPastaAtual); });

async function carregarProjeto(pasta) {
  const r = await getJson("/api/projeto?pasta=" + encodeURIComponent(pasta)).catch(() => null);
  if (!r || r.erro) { toast((r && r.erro) || "não consegui carregar os candidatos"); return; }
  candDados = r;
  const res = r.resumo || {};
  $("#cand-titulo").textContent = r.videoTitle || r.videoId || pasta;
  const st = (r.projeto || {}).status;
  $("#cand-chips").innerHTML = [
    `<span class="badge">${res.total} candidatos</span>`,
    `<span class="badge ok">${res.aprovado} aprovado${res.aprovado === 1 ? "" : "s"}</span>`,
    res.pronto ? `<span class="badge info">${res.pronto} pronto${res.pronto === 1 ? "" : "s"}</span>` : "",
    res.rejeitado ? `<span class="badge">${res.rejeitado} rejeitado${res.rejeitado === 1 ? "" : "s"}</span>` : "",
    r.ranqueado ? `<span class="badge tag">🧠 ranqueado pela IA</span>` : `<span class="badge warn">só score local</span>`,
    r.duracao ? `<span class="badge">${formataDuracao(r.duracao)} de vídeo</span>` : "",
    st === "aguardando_aprovacao" ? `<span class="badge warn">⏸ aguardando aprovação</span>` : st === "renderizando" ? `<span class="badge warn">🎞️ renderizando</span>` : st === "concluido" ? `<span class="badge ok">✅ concluído</span>` : "",
    !r.videoDisponivel ? `<span class="badge" title="as prévias já geradas continuam disponíveis; novas não podem ser criadas">vídeo original já limpo</span>` : "",
  ].join("");
  const pub = $("#cand-pub");
  const pubAtual = r.publicacao || ((configAtual.publicacao || {}).modo) || "nenhuma";
  pub.innerHTML = ["nenhuma", "agora", "fila"].map((m) => `<option value="${m}"${m === pubAtual ? " selected" : ""}>${escapa(PUB_ROTULO[m])}</option>`).join("");
  renderCandidatos();
  renderLinhaTempo();
}

/* ─────────────── linha do tempo: candidatos em blocos + arrastar para criar um corte seu ─────────────── */
function tempoTxt(seg) {
  seg = Math.max(0, Math.round(Number(seg) || 0));
  const h = Math.floor(seg / 3600), m = Math.floor((seg % 3600) / 60), s = seg % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
function ltDuracao() {
  const cs = (candDados && candDados.candidatos) || [];
  return Number((candDados && candDados.duracao) || 0) || Math.max(60, ...cs.map((c) => c.end || 0));
}
function renderLinhaTempo() {
  const barra = $("#lt-barra");
  if (!barra || !candDados) return;
  const dur = ltDuracao();
  barra.querySelectorAll(".lt-bloco").forEach((b) => b.remove());
  (candDados.candidatos || []).forEach((c) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "lt-bloco " + (c.status || "sugerido") + (c.origem === "manual" ? " manual" : "");
    b.style.left = (100 * c.start / dur) + "%";
    b.style.width = Math.max(0.4, 100 * (c.end - c.start) / dur) + "%";
    b.dataset.id = c.id;
    b.title = `${c.id} · ${tempoTxt(c.start)}–${tempoTxt(c.end)} · nota ${c.score}${c.origem === "manual" ? " · escolhido por você" : ""}\n${c.title || ""}`;
    barra.appendChild(b);
  });
  const marcas = [];
  const passo = dur > 3 * 3600 ? 1800 : dur > 3600 ? 600 : dur > 900 ? 300 : 60;
  for (let t = 0; t <= dur; t += passo) marcas.push(`<span style="left:${100 * t / dur}%">${tempoTxt(t)}</span>`);
  $("#lt-regua").innerHTML = marcas.join("");
}
(() => {
  const barra = $("#lt-barra");
  if (!barra) return;
  let ini = null;
  const tempoDe = (e) => {
    const r = barra.getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * ltDuracao();
  };
  const mostrar = (a, b) => {
    const dur = ltDuracao(), sel = $("#lt-sel");
    sel.hidden = false;
    sel.style.left = (100 * Math.min(a, b) / dur) + "%";
    sel.style.width = (100 * Math.abs(b - a) / dur) + "%";
    const d = Math.abs(b - a);
    $("#lt-dica").textContent = `${Math.round(d)} s` + (d < 5 ? " — curto demais (mínimo 5 s)" : d > 180 ? " — longo demais (máximo 180 s)" : "");
  };
  barra.addEventListener("pointerdown", (e) => {
    const bloco = e.target.closest(".lt-bloco");
    if (bloco) { abrirPlayer(bloco.dataset.id); return; }
    ini = tempoDe(e);
    barra.setPointerCapture(e.pointerId);
    mostrar(ini, ini);
  });
  barra.addEventListener("pointermove", (e) => { if (ini != null) mostrar(ini, tempoDe(e)); });
  barra.addEventListener("pointerup", (e) => {
    if (ini == null) return;
    let a = ini, b = tempoDe(e);
    ini = null;
    if (Math.abs(b - a) < 1) {             // só um clique: marca 30 s a partir dali
      b = Math.min(ltDuracao(), a + 30);
      mostrar(a, b);
    }
    $("#lt-texto").value = `${tempoTxt(Math.min(a, b))} até ${tempoTxt(Math.max(a, b))}`;
  });
  $("#btn-lt-criar").addEventListener("click", async () => {
    const texto = $("#lt-texto").value.trim();
    if (!texto) return toast("Arraste na linha do tempo ou digite o trecho (ex.: 1:35:00 até 1:36:00).");
    const r = await post("/api/projeto/novo-corte", { pasta: candPastaAtual, texto });
    if (r.erro) return toast(r.erro);
    const c = r.candidato;
    toast(`Corte ${c.id} criado (${tempoTxt(c.start)}–${tempoTxt(c.end)}) e já aprovado ✓`);
    $("#lt-texto").value = ""; $("#lt-sel").hidden = true; $("#lt-dica").textContent = "";
    await carregarProjeto(candPastaAtual);
  });
  $("#lt-texto").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("#btn-lt-criar").click(); } });
})();

function scoreClasse(s) { return s >= 75 ? "alto" : s >= 50 ? "medio" : ""; }

// Clutch Studio (3d): sparkline em 3 cores — vermelho = som do jogo e impactos, âmbar = sua voz (gritos/risadas),
// azul = trocas de cena. Execução antiga sem serieJogo continua mostrando só a voz.
const TIPO_EMOJI = { perseguicao: "🚓", explosao: "💥", bug: "🐛", engracado: "😂", fail: "💀", clutch: "🏆", outro: "🎮" };
function sparkline(c) {
  const serie = c.serie || [], jogo = c.serieJogo || [];
  if (!serie.length && !jogo.length) return "";
  const w = 200, h = 26, m = c.marcas || {};
  const bw = w / (serie.length || 1);
  const barras = serie.map((v, i) => `<rect class="barra" x="${(i * bw).toFixed(1)}" y="${(h - v * h).toFixed(1)}" width="${(bw - 0.6).toFixed(1)}" height="${(v * h).toFixed(1)}"/>`).join("");
  const passo = w / Math.max(1, jogo.length - 1);
  const linhaJogo = jogo.length ? `<polyline class="jogo" points="${jogo.map((v, i) => `${(i * passo).toFixed(1)},${(h - 1 - v * (h - 2)).toFixed(1)}`).join(" ")}"/>` : "";
  const ponto = (lista, cls, y) => (lista || []).map((p) => `<circle class="${cls}" cx="${(p * w).toFixed(1)}" cy="${y}" r="2.2"/>`).join("");
  const cortes = (m.corte || []).map((p) => `<line class="corte" x1="${(p * w).toFixed(1)}" y1="0" x2="${(p * w).toFixed(1)}" y2="${h}"/>`).join("");
  const dica = "vermelho = som do jogo e impactos · âmbar = sua voz, gritos e risadas · azul = trocas de cena";
  return `<svg class="sparkline" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${dica}"><title>${dica}</title>${cortes}${barras}${linhaJogo}${ponto(m.impacto, "impacto", 3)}${ponto(m.grito, "grito", 8)}${ponto(m.riso, "riso", 8)}</svg>`;
}

// nota em 4 partes (gancho, engajamento, valor, compartilhar) — barrinhas de 0 a 100
const NOTA4_ROTULO = { gancho: "gancho", engajamento: "engajamento", valor: "valor", compartilhar: "compartilhar" };
const NOTA4_DICA = {
  gancho: "os primeiros 3 s prendem? (frase forte, ação ou grito logo no começo)",
  engajamento: "energia da voz, gritos, risadas e jogo agitado durante o corte",
  valor: "a história entrega algo? (palavras do jogo, impacto, trecho completo, nota da IA)",
  compartilhar: "dá vontade de mandar para alguém? (risada, grito, explosão, tipo engraçado/fail/bug)",
};
function nota4Html(c) {
  const n = c.nota4 || {};
  const linhas = Object.keys(NOTA4_ROTULO).filter((k) => n[k] != null).map((k) =>
    `<div class="n4" title="${escapa(NOTA4_DICA[k])}"><span>${NOTA4_ROTULO[k]}</span><i><b class="${scoreClasse(n[k])}" style="width:${n[k]}%"></b></i><em>${n[k]}</em></div>`).join("");
  if (!linhas) return "";
  const falta = c.selo && !c.selo.pronto && c.selo.falta && c.selo.falta.length ? `<div class="n4-falta">para o selo: ${escapa(c.selo.falta.join(" · "))}</div>` : "";
  return `<div class="nota4">${linhas}${falta}</div>`;
}

function renderCandidatos() {
  const grade = $("#cand-grade");
  grade.innerHTML = "";
  if (!candDados) return;
  let lista = [...(candDados.candidatos || [])];
  if (candFiltro === "sugerido") lista = lista.filter((c) => c.status === "sugerido");
  else if (candFiltro === "aprovado") lista = lista.filter((c) => ["aprovado", "renderizando"].includes(c.status));
  else if (candFiltro === "rejeitado") lista = lista.filter((c) => c.status === "rejeitado");
  else if (candFiltro === "pronto") lista = lista.filter((c) => ["pronto", "erro"].includes(c.status));
  lista.sort((a, b) => candOrdem === "tempo" ? a.start - b.start : (b.score - a.score || a.start - b.start));
  const pasta = candDados.pasta;
  const aprovados = (candDados.candidatos || []).filter((c) => c.status === "aprovado").length;
  $("#btn-cand-renderizar").textContent = `🎬 Renderizar aprovados (${aprovados})`;
  $("#btn-cand-renderizar").disabled = !aprovados || !!candDados.rodandoAqui;
  $("#cand-render-dica").textContent = candDados.rodandoAqui ? "renderizando agora — acompanhe na Produção"
    : aprovados ? `~${aprovados}–${aprovados * 3} min de render (1–3 min por Short)` : "aprove pelo menos um candidato";
  if (!lista.length) { grade.innerHTML = `<div class="fila-vazia">Nenhum candidato neste filtro.</div>`; return; }
  lista.forEach((c, i) => {
    const el = document.createElement("div");
    el.className = "cand-card " + (c.status || "sugerido");
    el.style.setProperty("--i", i);
    const st = c.status || "sugerido";
    const estadoTxt = { aprovado: "✓ aprovado", rejeitado: "✕ rejeitado", renderizando: "🎞️ renderizando", pronto: "✅ pronto", erro: "❌ erro" }[st] || "";
    const thumb = `/api/arquivo?exec=${encodeURIComponent(pasta)}&nome=${encodeURIComponent("thumb_cand_" + c.id + ".jpg")}`;
    const motivos = (c.motivos || []).map((m) => `<span class="badge">${escapa(m)}</span>`).join("");
    const podeDecidir = !["renderizando", "pronto"].includes(st);
    const proxAprov = st === "aprovado" ? "sugerido" : "aprovado";
    const proxRej = st === "rejeitado" ? "sugerido" : "rejeitado";
    const acoes = podeDecidir
      ? `<button type="button" class="secundario largo" data-acao="assistir" data-id="${c.id}">▶ Assistir e decidir</button>
         <button type="button" class="secundario aprovar${st === "aprovado" ? " on" : ""}" data-acao="decidir" data-id="${c.id}" data-status="${proxAprov}">${st === "aprovado" ? "✓ aprovado" : "✓ aprovar"}</button>
         <button type="button" class="secundario rejeitar${st === "rejeitado" ? " on" : ""}" data-acao="decidir" data-id="${c.id}" data-status="${proxRej}">${st === "rejeitado" ? "✕ rejeitado" : "✕ rejeitar"}</button>
         <button type="button" class="secundario largo" data-acao="ajustar" data-id="${c.id}">✎ Ajustar início/fim e textos</button>
         <button type="button" class="secundario largo" data-acao="editor" data-id="${c.id}">✏️ Editar no editor</button>`
      : `<button type="button" class="secundario largo" data-acao="historico">ver em Prontos →</button>
         <button type="button" class="secundario largo" data-acao="editor" data-id="${c.id}">✏️ Editar no editor</button>`;
    el.innerHTML = `
      <div class="cand-thumb${c.previa ? "" : " sem-previa"}" data-acao="assistir" data-id="${c.id}" title="assistir (${c.previa ? "prévia pronta" : "gera a prévia na hora"})" tabindex="0">
        <img src="${thumb}" alt="" loading="lazy" onerror="this.remove()"><span class="vazio">🎬</span>
        <span class="play"><span>▶</span></span>
        <span class="score ${scoreClasse(c.score)}">${c.score}</span>
        ${c.selo && c.selo.pronto ? `<span class="selo-pronto" title="nota boa, nenhuma parte fraca, nada para conferir e até 60 s">✅ Pronto pra postar</span>` : ""}
        ${c.tipo ? `<span class="tipo-momento" title="${escapa(c.motivoVisao || "")}">${TIPO_EMOJI[c.tipo] || "🎮"} ${escapa(c.tipoRotulo || c.tipo)}</span>` : ""}
        ${estadoTxt ? `<span class="estado-cand">${estadoTxt}</span>` : ""}
        <span class="faixa">${formataDuracao(c.start)}–${formataDuracao(c.end)} · ${Math.round(c.end - c.start)}s</span>
      </div>
      <div class="cand-corpo">
        <div class="cand-nome" title="${escapa(c.title || "")}">${escapa(c.title || "(sem título)")}</div>
        <div class="cand-porque">${escapa(c.motivoIa || c.motivoVisao || c.hook || "")}</div>
        ${c.motivoVisao && c.motivoIa ? `<div class="cand-porque visao">👁️ ${escapa(c.motivoVisao)}</div>` : ""}
        ${c.foco && c.foco.motivo ? `<div class="cand-porque foco" title="antes: ${formataDuracao(c.foco.antes[0])}–${formataDuracao(c.foco.antes[1])}">${escapa(c.foco.motivo)}</div>` : ""}
        ${c.origem === "acao" ? `<div class="cand-porque foco">🎯 pico de ação (achado sem precisar de fala)</div>` : ""}
        ${sparkline(c)}
        ${nota4Html(c)}
        ${(c.conferir || []).length ? `<div class="cand-conferir" title="${escapa(c.conferir.join("\n"))}">⚠️ Conferir antes de postar: ${escapa(c.conferir.join(" · "))}</div>` : ""}
        <div class="cand-motivos">${motivos}${c.scoreIa != null ? `<span class="badge tag">IA ${c.scoreIa}</span>` : ""}${c.scoreVisao != null ? `<span class="badge tag" title="nota da visão ${c.notaVisao}/10 × peso do tipo ${c.pesoTipo}">👁️ visão ${c.scoreVisao}</span>` : ""}<span class="badge">local ${c.scoreLocal}</span></div>
        <div class="cand-acoes">${acoes}</div>
      </div>`;
    grade.appendChild(el);
  });
}
$("#cand-grade").addEventListener("click", (e) => {
  const b = e.target.closest("[data-acao]");
  if (!b) return;
  if (b.dataset.acao === "decidir") decidirCand(b.dataset.id, b.dataset.status);
  else if (b.dataset.acao === "ajustar") abrirAjuste(b.dataset.id);
  else if (b.dataset.acao === "assistir") abrirPlayer(b.dataset.id);
  else if (b.dataset.acao === "historico") irParaAba("historico");
  else if (b.dataset.acao === "editor") window.abrirEditor({ exec: (candDados && candDados.pasta) || candPastaAtual, id: b.dataset.id });
});
$("#cand-grade").addEventListener("keydown", (e) => {
  const t = e.target.closest(".cand-thumb[data-acao=assistir]");
  if (t && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); abrirPlayer(t.dataset.id); }
});

document.querySelectorAll("#cand-filtro button").forEach((b) => b.addEventListener("click", () => {
  candFiltro = b.dataset.f;
  document.querySelectorAll("#cand-filtro button").forEach((x) => x.classList.toggle("ativo", x === b));
  renderCandidatos();
}));
$("#cand-ordem").addEventListener("change", () => { candOrdem = $("#cand-ordem").value; renderCandidatos(); });

async function decidirCand(id, status) {
  const r = await post("/api/projeto/decidir", { pasta: candPastaAtual, ids: [id], status });
  if (r.erro) return toast(r.erro);
  await carregarProjeto(candPastaAtual);
}
$("#btn-cand-top").addEventListener("click", async () => {
  const n = parseInt($("#cand-topn").value, 10) || 5;
  const r = await post("/api/projeto/aprovar-top", { pasta: candPastaAtual, n });
  if (r.erro) return toast(r.erro);
  toast(`${r.alterados} candidato(s) aprovado(s) — os ${n} melhores por score.`);
  await carregarProjeto(candPastaAtual);
});
$("#btn-cand-reranquear").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "🧠 ranqueando…";
  const r = await post("/api/projeto/reranquear", { pasta: candPastaAtual });
  btn.disabled = false;
  btn.textContent = "🧠 Ranquear com IA";
  if (r.erro) return toast(r.erro);
  toast(`${r.avaliados} candidatos avaliados pela IA${r.cache ? " (resposta em cache)" : ""}.`);
  await carregarProjeto(candPastaAtual);
});
$("#btn-cand-renderizar").addEventListener("click", async () => {
  const r = await post("/api/projeto/renderizar", { pasta: candPastaAtual, publicacao: $("#cand-pub").value });
  if (r.erro) return toast(r.erro);
  toast(`Renderizando ${r.cortes} Short(s) — acompanhe na Produção.`);
  irParaAba("cortar");
});

/* ─────────────── modal ajustar início/fim + textos ─────────────── */
let ajusteId = null;
function candAtual() { return (candDados && (candDados.candidatos || []).find((c) => c.id === ajusteId)) || null; }

function abrirAjuste(id) {
  ajusteId = id;
  const c = candAtual();
  if (!c) return;
  $("#ajustar-titulo").textContent = `✎ ${c.id} · score ${c.score}`;
  $("#ajustar-inicio").value = c.start;
  $("#ajustar-fim").value = c.end;
  $("#ajustar-title").value = c.title || "";
  $("#ajustar-hook").value = c.hook || "";
  $("#ajustar-topo").value = c.textoTopo || "";
  $("#ajustar-topo").dataset.antes = c.textoTopo || "";
  $("#ajustar-description").value = c.description || "";
  $("#ajustar-texto").textContent = c.texto || "";
  $("#ajustar-status").textContent = "";
  const v = $("#ajustar-video");
  v.removeAttribute("src"); v.load();
  v.hidden = true;
  $("#ajustar-previa-vazia").hidden = false;
  $("#ajustar-previa-dica").textContent = candDados.videoDisponivel ? "" : "vídeo original já foi limpo — sem prévia";
  $("#btn-ajustar-previa").disabled = !candDados.videoDisponivel;
  atualizarDuracaoAjuste();
  $("#modal-ajustar").hidden = false;
}
function atualizarDuracaoAjuste() {
  const ini = parseFloat($("#ajustar-inicio").value) || 0, fim = parseFloat($("#ajustar-fim").value) || 0;
  const d = fim - ini;
  const jan = (candDados && candDados.janela) || { min: 45, max: 75 };
  $("#ajustar-duracao").textContent = `duração: ${Math.round(d)} s` + (d < jan.min || d > jan.max ? ` (fora da faixa ${jan.min}–${jan.max} s do produto — permitido até 180 s)` : "");
}
$("#ajustar-inicio").addEventListener("input", atualizarDuracaoAjuste);
$("#ajustar-fim").addEventListener("input", atualizarDuracaoAjuste);
function pularFrase(campoId, direcao, usaFim) {
  const frases = (candDados && candDados.frases) || [];
  const el = $(campoId);
  const atual = parseFloat(el.value) || 0;
  const valores = frases.map((f) => usaFim ? f[1] : f[0]);
  let alvo = null;
  if (direcao > 0) alvo = valores.find((v) => v > atual + 0.05);
  else { const antes = valores.filter((v) => v < atual - 0.05); alvo = antes.length ? antes[antes.length - 1] : null; }
  if (alvo != null) { el.value = alvo; atualizarDuracaoAjuste(); }
}
$("#btn-frase-ini-ant").addEventListener("click", () => pularFrase("#ajustar-inicio", -1, false));
$("#btn-frase-ini-prox").addEventListener("click", () => pularFrase("#ajustar-inicio", 1, false));
$("#btn-frase-fim-ant").addEventListener("click", () => pularFrase("#ajustar-fim", -1, true));
$("#btn-frase-fim-prox").addEventListener("click", () => pularFrase("#ajustar-fim", 1, true));
$("#btn-ajustar-previa").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "⏳ gerando prévia…";
  const r = await post("/api/projeto/previa", { pasta: candPastaAtual, id: ajusteId });
  btn.disabled = false;
  btn.textContent = "▶ Gerar prévia (720p, ~5 s)";
  if (r.erro) return toast(r.erro);
  const v = $("#ajustar-video");
  v.src = `/api/arquivo?exec=${encodeURIComponent(candPastaAtual)}&nome=${encodeURIComponent(r.nome)}&t=${Date.now() % 1e6}`;
  v.hidden = false;
  $("#ajustar-previa-vazia").hidden = true;
  v.play().catch(() => {});
});
$("#btn-ajustar-salvar").addEventListener("click", async () => {
  $("#ajustar-status").textContent = "salvando…";
  const antes = candAtual();
  const mudouTrecho = !antes || Math.abs(parseFloat($("#ajustar-inicio").value) - antes.start) > 0.01
    || Math.abs(parseFloat($("#ajustar-fim").value) - antes.end) > 0.01;
  const r = await post("/api/projeto/ajustar", {
    pasta: candPastaAtual, id: ajusteId, start: $("#ajustar-inicio").value, end: $("#ajustar-fim").value,
    title: $("#ajustar-title").value, hook: $("#ajustar-hook").value, description: $("#ajustar-description").value,
    ...($("#ajustar-topo").value !== $("#ajustar-topo").dataset.antes ? { textoTopo: $("#ajustar-topo").value } : {}),
  });
  if (r.erro) { $("#ajustar-status").textContent = "⚠ " + r.erro; return; }
  $("#ajustar-status").textContent = `salvo ✅ — score recalculado: ${r.candidato.score}`;
  if (mudouTrecho) {
    toast("Ajuste salvo. Gere a prévia de novo para ver o novo trecho.");
    const v = $("#ajustar-video"); v.hidden = true; v.removeAttribute("src"); v.load();
    $("#ajustar-previa-vazia").hidden = false;
  } else toast("Ajuste salvo.");
  await carregarProjeto(candPastaAtual);
});
function fecharAjuste() { $("#modal-ajustar").hidden = true; try { $("#ajustar-video").pause(); } catch (e) {} }
$("#ajustar-fechar").addEventListener("click", fecharAjuste);
$("#modal-ajustar").addEventListener("click", (e) => { if (e.target === e.currentTarget) fecharAjuste(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") fecharAjuste(); });

/* ═════════════════ player de revisão: assistir → aprovar/rejeitar ═════════════════ */
let playerId = null;
let playerLista = [];     // ids na ordem da grade (filtro + ordenação atuais)
let playerGerando = false;

function candPorId(id) { return (candDados && (candDados.candidatos || []).find((c) => c.id === id)) || null; }

function listaGrade() {
  if (!candDados) return [];
  let lista = [...(candDados.candidatos || [])];
  if (candFiltro === "sugerido") lista = lista.filter((c) => c.status === "sugerido");
  else if (candFiltro === "aprovado") lista = lista.filter((c) => ["aprovado", "renderizando"].includes(c.status));
  else if (candFiltro === "rejeitado") lista = lista.filter((c) => c.status === "rejeitado");
  else if (candFiltro === "pronto") lista = lista.filter((c) => ["pronto", "erro"].includes(c.status));
  lista.sort((a, b) => candOrdem === "tempo" ? a.start - b.start : (b.score - a.score || a.start - b.start));
  return lista.map((c) => c.id);
}

async function abrirPlayer(id) {
  const c = candPorId(id);
  if (!c) return;
  playerId = id;
  playerLista = listaGrade();
  if (!playerLista.includes(id)) playerLista = (candDados.candidatos || []).map((x) => x.id);
  $("#modal-player").hidden = false;
  renderPlayer();
  await carregarPreviaPlayer(c);
}

function renderPlayer() {
  const c = candPorId(playerId);
  if (!c) return;
  const st = c.status || "sugerido";
  $("#player-score").textContent = c.score;
  $("#player-score").className = "score " + scoreClasse(c.score);
  $("#player-titulo").textContent = c.title || "(sem título)";
  $("#player-sub").textContent = `${c.id} · ${formataDuracao(c.start)}–${formataDuracao(c.end)} · ${Math.round(c.end - c.start)} s` +
    (c.scoreIa != null ? ` · IA ${c.scoreIa} / local ${c.scoreLocal}` : ` · local ${c.scoreLocal}`) +
    ({ aprovado: " · ✓ aprovado", rejeitado: " · ✕ rejeitado", renderizando: " · 🎞️ renderizando", pronto: " · ✅ pronto" }[st] || "");
  $("#player-motivos").innerHTML = (c.motivos || []).map((m) => `<span class="badge">${escapa(m)}</span>`).join("");
  $("#player-porque").textContent = [c.motivoIa || c.hook, c.foco && c.foco.motivo,
    c.selo && c.selo.pronto ? "✅ Pronto pra postar" : "",
    (c.conferir || []).length ? "⚠️ Conferir: " + c.conferir.join(" · ") : ""].filter(Boolean).join(" · ");   // Overhaul 6
  const podeDecidir = !["renderizando", "pronto"].includes(st);
  $("#player-aprovar").disabled = !podeDecidir;
  $("#player-rejeitar").disabled = !podeDecidir;
  $("#player-ajustar").disabled = !podeDecidir;
  $("#player-aprovar").classList.toggle("on", st === "aprovado");
  $("#player-rejeitar").classList.toggle("on", st === "rejeitado");
  $("#player-aprovar").textContent = st === "aprovado" ? "✓ Aprovado (desfazer)" : "✓ Aprovar";
  $("#player-rejeitar").textContent = st === "rejeitado" ? "✕ Rejeitado (desfazer)" : "✕ Rejeitar";
  const pos = playerLista.indexOf(playerId);
  $("#player-pos").textContent = `${pos + 1} de ${playerLista.length}`;
  $("#player-ant").disabled = pos <= 0;
  $("#player-prox").disabled = pos < 0 || pos >= playerLista.length - 1;
}

async function carregarPreviaPlayer(c) {
  const v = $("#player-video");
  const vazio = $("#player-vazio");
  v.pause();
  let nome = c.previa;
  if (!nome) {
    if (!candDados.videoDisponivel) {
      v.removeAttribute("src"); v.load();
      vazio.hidden = false;
      $("#player-vazio-texto").textContent = "sem prévia: o vídeo original já foi limpo desta execução";
      return;
    }
    vazio.hidden = false;
    $("#player-vazio-texto").textContent = "gerando a prévia (~5 s)…";
    playerGerando = true;
    const r = await post("/api/projeto/previa", { pasta: candPastaAtual, id: c.id });
    playerGerando = false;
    if (r.erro) { $("#player-vazio-texto").textContent = "⚠ " + r.erro; return; }
    nome = r.nome;
    c.previa = nome;
    if (playerId !== c.id) return;   // usuário já pulou para outro
  }
  vazio.hidden = true;
  v.src = `/api/arquivo?exec=${encodeURIComponent(candPastaAtual)}&nome=${encodeURIComponent(nome)}&t=${encodeURIComponent(c.start + "-" + c.end)}`;
  v.play().catch(() => {});
}

function fecharPlayer() {
  $("#modal-player").hidden = true;
  const v = $("#player-video");
  try { v.pause(); } catch (e) {}
  playerId = null;
}

function playerNavegar(delta) {
  const pos = playerLista.indexOf(playerId);
  const novo = playerLista[pos + delta];
  if (novo) abrirPlayer(novo);
}

async function playerDecidir(status) {
  const c = candPorId(playerId);
  if (!c || ["renderizando", "pronto"].includes(c.status)) return;
  const alvo = c.status === status ? "sugerido" : status;
  const r = await post("/api/projeto/decidir", { pasta: candPastaAtual, ids: [c.id], status: alvo });
  if (r.erro) return toast(r.erro);
  const idAtual = playerId;
  await carregarProjeto(candPastaAtual);
  // segue para o próximo ainda "a decidir" na ordem da grade; senão fica no atual
  const ordem = playerLista.length ? playerLista : listaGrade();
  const pos = ordem.indexOf(idAtual);
  const proximo = ordem.slice(pos + 1).map(candPorId).find((x) => x && x.status === "sugerido");
  if (alvo !== "sugerido" && proximo) abrirPlayer(proximo.id);
  else { playerId = idAtual; renderPlayer(); }
}

$("#player-fechar").addEventListener("click", fecharPlayer);
$("#modal-player").addEventListener("click", (e) => { if (e.target === e.currentTarget) fecharPlayer(); });
$("#player-ant").addEventListener("click", () => playerNavegar(-1));
$("#player-prox").addEventListener("click", () => playerNavegar(1));
$("#player-aprovar").addEventListener("click", () => playerDecidir("aprovado"));
$("#player-rejeitar").addEventListener("click", () => playerDecidir("rejeitado"));
$("#player-ajustar").addEventListener("click", () => { const id = playerId; fecharPlayer(); abrirAjuste(id); });
document.addEventListener("keydown", (e) => {
  if ($("#modal-player").hidden) return;
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
  const k = e.key.toLowerCase();
  if (k === "escape") { e.preventDefault(); fecharPlayer(); }
  else if (k === "arrowright") { e.preventDefault(); playerNavegar(1); }
  else if (k === "arrowleft") { e.preventDefault(); playerNavegar(-1); }
  else if (k === "a") { e.preventDefault(); playerDecidir("aprovado"); }
  else if (k === "r") { e.preventDefault(); playerDecidir("rejeitado"); }
  else if (k === "e") { e.preventDefault(); const id = playerId; fecharPlayer(); abrirAjuste(id); }
  else if (k === " ") { e.preventDefault(); const v = $("#player-video"); if (v.paused) v.play().catch(() => {}); else v.pause(); }
});

/* ═════════════════════════ layouts "Prisma" (fase E) ══════════════════════ */
const LAYOUT_ROTULO = { auto: "automático", react: "react", inteiro: "gameplay inteira", centro: "gameplay com zoom", dividido: "gameplay + zoom da ação", foco: "foco no rosto", duplo: "2 pessoas · empilhado", jogo: "gameplay + webcam", tela: "tela + apresentador" };
const FORMATO_ROTULO = { "9:16": "9:16", "1:1": "1:1", "4:5": "4:5", "16:9": "16:9" };

function layoutEfetivo(c) {
  /* layout que será renderizado: escolha manual > sugestão (se layoutAuto) > foco */
  const auto = !candDados || candDados.layoutAuto !== false;
  if (c.layout && c.layout !== "auto") return { layout: c.layout, manual: true };
  const pad = candDados && candDados.layoutPadrao;
  if (pad && pad !== "auto" && !((pad === "tela" || pad === "react") && !c.caixaConteudo)) return { layout: pad, manual: false };
  return { layout: auto ? (c.layoutSugerido || "foco") : "foco", manual: false };
}
function layoutBadgeTexto(c) {
  const e = layoutEfetivo(c);
  const conf = (!e.manual && c.layoutConfianca) ? ` ${Math.round(c.layoutConfianca * 100)}%` : "";
  const fmt = c.formato || (candDados && candDados.formatoCanal) || "9:16";
  return `🧩 ${LAYOUT_ROTULO[e.layout] || e.layout}${conf}${fmt !== "9:16" ? " · " + fmt : ""}`;
}

/* badge no thumb do card e no player (chamado nos renders existentes) */
const _renderCandidatosBase = renderCandidatos;
renderCandidatos = function () {
  _renderCandidatosBase();
  if (!candDados) return;
  document.querySelectorAll("#cand-grade .cand-card").forEach((card) => {
    const id = (card.querySelector("[data-id]") || {}).dataset ? card.querySelector("[data-id]").dataset.id : null;
    const c = id && candPorId(id);
    if (!c) return;
    const thumb = card.querySelector(".cand-thumb");
    if (thumb && !thumb.querySelector(".layout-tag")) {
      const tag = document.createElement("span");
      tag.className = "layout-tag";
      tag.textContent = layoutBadgeTexto(c);
      tag.title = c.layoutMotivo || "";
      thumb.appendChild(tag);
    }
  });
};
const _renderPlayerBase = renderPlayer;
renderPlayer = function () {
  _renderPlayerBase();
  const c = candPorId(playerId);
  if (!c) return;
  const m = $("#player-motivos");
  const e = layoutEfetivo(c);
  m.insertAdjacentHTML("afterbegin", `<span class="badge layout${e.manual ? " escolhido" : ""}" title="${escapa(c.layoutMotivo || "")}">${escapa(layoutBadgeTexto(c))}</span>`);
};

/* modal Ajustar: seletor de layout/formato */
const _abrirAjusteBase = abrirAjuste;
abrirAjuste = function (id) {
  _abrirAjusteBase(id);
  const c = candPorId(id);
  if (!c) return;
  $("#ajustar-layout").value = c.layout && c.layout !== "auto" ? c.layout : "auto";
  $("#ajustar-formato").value = c.formato || "";
  const sug = c.layoutSugerido ? `(sugestão: ${LAYOUT_ROTULO[c.layoutSugerido]}${c.layoutConfianca ? " " + Math.round(c.layoutConfianca * 100) + "%" : ""})` : "";
  $("#ajustar-layout-sug").textContent = sug;
  $("#ajustar-layout-sug").title = c.layoutMotivo || "";
};
$("#btn-ajustar-salvar").addEventListener("click", async () => {
  /* salva layout/formato junto (o handler original manda início/fim/textos; este completa) */
  if (!ajusteId) return;
  await post("/api/projeto/ajustar", { pasta: candPastaAtual, id: ajusteId,
                                       layout: $("#ajustar-layout").value, formato: $("#ajustar-formato").value });
  await carregarProjeto(candPastaAtual);
});
$("#btn-layout-todos").addEventListener("click", async (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  const r = await post("/api/projeto/layout-todos", { pasta: candPastaAtual,
                                                     layout: $("#ajustar-layout").value, formato: $("#ajustar-formato").value });
  if (r.erro) return toast(r.erro);
  toast(`Layout "${LAYOUT_ROTULO[$("#ajustar-layout").value]}" e formato aplicados a ${r.alterados} candidato(s).`);
  await carregarProjeto(candPastaAtual);
});

/* ═════════ v1.3.2 — marcar a janela do conteúdo (react) + limpar projetos ═════════ */
LAYOUT_ROTULO.react = "react · conteúdo em cima";
let caixaAtual = null;        // [x,y,w,h] do candidato aberto no Ajustar
let marcando = false;

function areaVideo() {
  /* retângulo do VÍDEO dentro do elemento (o vídeo é object-fit: contain) */
  const v = $("#ajustar-video");
  const cx = $("#ajustar-previa-caixa").getBoundingClientRect();
  const vw = v.videoWidth || 16, vh = v.videoHeight || 9;
  const esc = Math.min(cx.width / vw, cx.height / vh);
  const w = vw * esc, h = vh * esc;
  return { left: (cx.width - w) / 2, top: (cx.height - h) / 2, w, h, box: cx };
}

function desenharCaixaFixa() {
  let el = $("#caixa-fixa");
  if (!el) {
    el = document.createElement("div");
    el.id = "caixa-fixa";
    el.className = "caixa-fixa";
    $("#ajustar-previa-caixa").appendChild(el);
  }
  const v = $("#ajustar-video");
  if (!caixaAtual || v.hidden || !v.videoWidth) { el.hidden = true; return; }
  const a = areaVideo();
  el.hidden = false;
  el.style.left = (a.left + caixaAtual[0] * a.w) + "px";
  el.style.top = (a.top + caixaAtual[1] * a.h) + "px";
  el.style.width = (caixaAtual[2] * a.w) + "px";
  el.style.height = (caixaAtual[3] * a.h) + "px";
}

function statusCaixa() {
  const st = $("#caixa-status");
  $("#btn-limpar-caixa").hidden = !caixaAtual;
  if (!caixaAtual) { st.textContent = "sem janela marcada — o app decide sozinho"; }
  else {
    const [x, y, w, h] = caixaAtual;
    st.textContent = `janela: ${Math.round(x * 100)}%,${Math.round(y * 100)}% · ${Math.round(w * 100)}×${Math.round(h * 100)}%`;
  }
  desenharCaixaFixa();
}

$("#btn-marcar-caixa").addEventListener("click", async () => {
  const v = $("#ajustar-video");
  if (v.hidden || !v.videoWidth) {
    toast("Gere a prévia primeiro — a marcação é feita sobre ela.");
    return;
  }
  marcando = true;
  v.pause();
  $("#marcador").hidden = false;
  $("#marcador-retangulo").hidden = true;
  $("#caixa-status").textContent = "arraste sobre o conteúdo…";
});

(function ligarMarcador() {
  const m = $("#marcador"), r = $("#marcador-retangulo");
  let ini = null;
  const ponto = (ev) => {
    const a = areaVideo();
    const bx = m.getBoundingClientRect();
    const x = (ev.clientX - bx.left - a.left) / a.w;
    const y = (ev.clientY - bx.top - a.top) / a.h;
    return [Math.max(0, Math.min(1, x)), Math.max(0, Math.min(1, y))];
  };
  m.addEventListener("pointerdown", (ev) => {
    if (!marcando) return;
    ev.preventDefault();
    m.setPointerCapture(ev.pointerId);
    ini = ponto(ev);
    r.hidden = false;
  });
  m.addEventListener("pointermove", (ev) => {
    if (!ini) return;
    const [x, y] = ponto(ev);
    const a = areaVideo();
    const x0 = Math.min(ini[0], x), y0 = Math.min(ini[1], y);
    const w = Math.abs(x - ini[0]), h = Math.abs(y - ini[1]);
    r.style.left = (a.left + x0 * a.w) + "px";
    r.style.top = (a.top + y0 * a.h) + "px";
    r.style.width = (w * a.w) + "px";
    r.style.height = (h * a.h) + "px";
  });
  m.addEventListener("pointerup", async (ev) => {
    if (!ini) return;
    const [x, y] = ponto(ev);
    const nova = [Math.min(ini[0], x), Math.min(ini[1], y), Math.abs(x - ini[0]), Math.abs(y - ini[1])];
    ini = null;
    marcando = false;
    m.hidden = true;
    r.hidden = true;
    if (nova[2] < 0.08 || nova[3] < 0.08) {
      toast("A janela marcada ficou pequena demais — tente de novo.");
      statusCaixa();
      return;
    }
    caixaAtual = nova.map((v) => Math.round(v * 1000) / 1000);
    $("#ajustar-layout").value = "react";
    statusCaixa();
    toast("Janela marcada. Salve o ajuste para valer no render.");
  });
})();

$("#btn-limpar-caixa").addEventListener("click", () => {
  caixaAtual = null;
  if ($("#ajustar-layout").value === "react") $("#ajustar-layout").value = "auto";
  statusCaixa();
  toast("Marcação removida — salve para confirmar.");
});
window.addEventListener("resize", () => { if (!$("#modal-ajustar").hidden) desenharCaixaFixa(); });
$("#ajustar-video").addEventListener("loadedmetadata", desenharCaixaFixa);

/* abre o Ajustar já com a caixa do candidato */
const _abrirAjusteCaixa = abrirAjuste;
abrirAjuste = function (id) {
  _abrirAjusteCaixa(id);
  const c = candPorId(id);
  caixaAtual = (c && c.caixaConteudo) ? c.caixaConteudo.slice() : null;
  marcando = false;
  $("#marcador").hidden = true;
  // prévia já gerada: carrega direto (dá para marcar a janela mesmo com o vídeo
  // original já limpo da pasta)
  if (c && c.previa) {
    const v = $("#ajustar-video");
    v.src = `/api/arquivo?exec=${encodeURIComponent(candPastaAtual)}&nome=${encodeURIComponent(c.previa)}&t=${encodeURIComponent(c.start + "-" + c.end)}`;
    v.hidden = false;
    $("#ajustar-previa-vazia").hidden = true;
  }
  statusCaixa();
};

/* salvar: manda a caixa junto (o handler base já salva início/fim/textos e layout) */
$("#btn-ajustar-salvar").addEventListener("click", async () => {
  if (!ajusteId) return;
  const r = await post("/api/projeto/ajustar", { pasta: candPastaAtual, id: ajusteId, caixa: caixaAtual, cam: camAtual });
  if (r.erro) { $("#ajustar-status").textContent = "⚠ " + r.erro; return; }
  await carregarProjeto(candPastaAtual);
});

/* "aplicar a todos" leva a caixa junto */
const _btnTodos = $("#btn-layout-todos");
_btnTodos.replaceWith(_btnTodos.cloneNode(true));
$("#btn-layout-todos").addEventListener("click", async (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  const r = await post("/api/projeto/layout-todos", {
    pasta: candPastaAtual, layout: $("#ajustar-layout").value,
    formato: $("#ajustar-formato").value, caixa: caixaAtual, cam: camAtual,
  });
  if (r.erro) return toast(r.erro);
  toast(`Aplicado a ${r.alterados} candidato(s): ${LAYOUT_ROTULO[$("#ajustar-layout").value]}${caixaAtual ? " + janela marcada" : ""}${camAtual ? " + câmera ajustada" : ""}.`);
  await carregarProjeto(candPastaAtual);
});

/* ─────────────── limpar projetos da aba Candidatos ─────────────── */
$("#btn-cand-limpar").addEventListener("click", async (e) => {
  if (!candPastaAtual) return;
  if (!cliqueConfirmado(e.currentTarget)) return;
  const r = await post("/api/projeto/limpar", { pasta: candPastaAtual });
  if (r.erro) return toast(r.erro);
  toast(`Projeto limpo (${r.arquivos} arquivo(s) de prévia/candidatos apagados). Os Shorts prontos ficaram em Prontos.`);
  candPastaAtual = null;
  await carregarProjetos();
  await carregarEstado().catch(() => {});
});
$("#btn-cand-limpar-todos").addEventListener("click", async (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  const r = await post("/api/projeto/limpar", { concluidos: true });
  if (r.erro) return toast(r.erro);
  toast(`${r.projetos} projeto(s) limpos, ${r.arquivos} arquivo(s) apagados. Os que aguardam aprovação ficaram.`);
  candPastaAtual = null;
  await carregarProjetos();
  await carregarEstado().catch(() => {});
});

/* ═══════════════════════ busca nas telas (Ctrl+F) ═══════════════════════
   Procura o texto em TODAS as abas do canal (títulos, rótulos, dicas e opções das listas),
   sem diferenciar acento nem maiúscula. Pinta de amarelo o que achou, troca de aba e rola até lá.
   Só mexe no visual: envolve o texto achado em <mark> e tira tudo ao limpar. */
const busca = { hits: [], atual: -1, timer: null };

function _semAcento(s) { return s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase(); }

function limparBusca() {
  document.querySelectorAll("mark.busca-hit").forEach((m) => {
    const pai = m.parentNode;
    pai.replaceChild(document.createTextNode(m.textContent), m);
    pai.normalize();
  });
  // rótulos em flex/grid: o texto foi envolvido num <span> para o <mark> não virar um "bloco" separado
  document.querySelectorAll("span.busca-envolve").forEach((sp) => {
    const pai = sp.parentNode;
    pai.replaceChild(document.createTextNode(sp.textContent), sp);
    pai.normalize();
  });
  document.querySelectorAll(".busca-campo").forEach((e) => e.classList.remove("busca-campo", "atual"));
  busca.hits = [];
  busca.atual = -1;
}

function _marcarNo(no, termo) {
  // mapa posição-sem-acento → posição original (ç → c, ã → a…)
  const orig = no.nodeValue;
  let norm = "";
  const mapa = [];
  for (let i = 0; i < orig.length; i++) {
    const n = _semAcento(orig[i]);
    for (let k = 0; k < n.length; k++) { norm += n[k]; mapa.push(i); }
  }
  if (/flex|grid/.test(getComputedStyle(no.parentElement).display)) {
    const sp = document.createElement("span");
    sp.className = "busca-envolve";
    no.parentNode.replaceChild(sp, no);
    sp.appendChild(no);
  }
  const achados = [];
  let p = norm.indexOf(termo);
  while (p >= 0) { achados.push([mapa[p], mapa[p + termo.length - 1] + 1]); p = norm.indexOf(termo, p + termo.length); }
  for (let j = achados.length - 1; j >= 0; j--) {   // do fim para o começo: as posições não mudam
    const r = document.createRange();
    r.setStart(no, achados[j][0]);
    r.setEnd(no, achados[j][1]);
    const m = document.createElement("mark");
    m.className = "busca-hit";
    r.surroundContents(m);
  }
}

function executarBusca(texto) {
  limparBusca();
  const termo = _semAcento(String(texto || "").trim());
  if (termo.length >= 2) {
    const raiz = $("#tela-canal .conteudo") || $("main.conteudo");
    const proibido = "script,style,mark,option,select,textarea,input,[hidden],.busca";
    const walker = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        const pai = n.parentElement;
        if (!pai || pai.closest(proibido)) return NodeFilter.FILTER_REJECT;
        return _semAcento(n.nodeValue).includes(termo) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
      },
    });
    const nos = [];
    while (walker.nextNode()) nos.push(walker.currentNode);
    nos.forEach((n) => _marcarNo(n, termo));
    // opções de listas (<select>): não dá para pintar o texto da opção — destaca a lista inteira
    raiz.querySelectorAll("select").forEach((s) => {
      if (s.closest("[hidden]")) return;
      if ([...s.options].some((o) => _semAcento(o.textContent).includes(termo))) s.classList.add("busca-campo");
    });
    busca.hits = [...raiz.querySelectorAll("mark.busca-hit, select.busca-campo")];
  }
  if (busca.hits.length) irParaAchado(0);
  else atualizarBuscaUi();
}

function irParaAchado(i) {
  const n = busca.hits.length;
  if (!n) return;
  busca.atual = ((i % n) + n) % n;
  busca.hits.forEach((h, k) => h.classList.toggle("atual", k === busca.atual));
  const alvo = busca.hits[busca.atual];
  const aba = alvo.closest(".aba");
  if (aba && !aba.classList.contains("visivel")) irParaAba(aba.id.replace(/^aba-/, ""));
  mostrarPassoDe(alvo);
  const det = alvo.closest("details");
  if (det) det.open = true;
  setTimeout(() => alvo.scrollIntoView({ behavior: "smooth", block: "center" }), 60);
  atualizarBuscaUi();
}

function atualizarBuscaUi() {
  const tem = $("#busca-termo").value.trim().length >= 2;
  const n = busca.hits.length;
  $("#busca-cont").textContent = !tem ? "" : n ? `${busca.atual + 1} de ${n}` : "nada encontrado";
  $("#busca-ant").hidden = $("#busca-prox").hidden = n < 2;
  $("#busca-limpar").hidden = !$("#busca-termo").value;
}

$("#busca-termo").addEventListener("input", (e) => {
  clearTimeout(busca.timer);
  busca.timer = setTimeout(() => executarBusca(e.target.value), 250);
});
$("#busca-termo").addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    clearTimeout(busca.timer);
    // texto mudou desde a última busca (ou a tela foi redesenhada)? busca de novo
    if (!busca.hits.length || !busca.hits[0].isConnected) executarBusca(e.target.value);
    else irParaAchado(busca.atual + (e.shiftKey ? -1 : 1));
  } else if (e.key === "Escape") {
    e.preventDefault();
    e.target.value = "";
    limparBusca();
    atualizarBuscaUi();
    e.target.blur();
  }
});
$("#busca-prox").addEventListener("click", () => irParaAchado(busca.atual + 1));
$("#busca-ant").addEventListener("click", () => irParaAchado(busca.atual - 1));
$("#busca-limpar").addEventListener("click", () => {
  $("#busca-termo").value = "";
  limparBusca();
  atualizarBuscaUi();
  $("#busca-termo").focus();
});
// Ctrl+F dentro de um canal abre a busca do app (na tela inicial fica o Ctrl+F do navegador)
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "f" && !$("#tela-canal").hidden) {
    e.preventDefault();
    const c = $("#busca-termo");
    c.focus();
    c.select();
  }
});

/* ═══════════ Clutch Studio — Música (parte 1): lista, ouvir, baixar do YouTube ═══════════ */
let musicasDados = null;
function _mmssMusica(s) { s = Math.round(s || 0); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }
async function carregarMusicas() {
  const r = await getJson("/api/musicas").catch(() => null);
  if (!r || r.erro) return;
  musicasDados = r;
  renderMusicas();
}
window.renderMusicas = function () {
  const el = $("#musica-lista");
  if (!el || !musicasDados) return;
  const f = F();
  const fixa = f.elements["musica.escolha"] && f.elements["musica.escolha"].value === "fixa";
  const atual = f.elements["musica.arquivo"] ? f.elements["musica.arquivo"].value : "";
  $("#musica-pasta-atual").textContent = "— " + musicasDados.pasta + (musicasDados.existe ? "" : " (pasta não existe)");
  if (!musicasDados.musicas.length) {
    el.innerHTML = `<div class="nav-vazio">Nenhuma música ainda. ${f.elements["musica.fonte"] && f.elements["musica.fonte"].value === "youtube"
      ? "Cole um link acima e clique em Baixar." : "Coloque arquivos .mp3/.m4a na pasta (📂 abrir a pasta) e clique em ↻ atualizar."}</div>`;
    return;
  }
  el.innerHTML = musicasDados.musicas.map((m) => {
    const escolhida = fixa && m.nome === atual;
    return `<div class="musica-item${escolhida ? " escolhida" : ""}">
      <button type="button" class="secundario" data-ouvir="${escapa(m.nome)}" title="ouvir">▶</button>
      <span class="nome" title="${escapa(m.nome)}">${escapa(m.nome)}</span>
      <span class="sublabel">${_mmssMusica(m.duracao)}</span>
      ${fixa ? `<button type="button" class="link" data-usar="${escapa(m.nome)}">${escolhida ? "✓ esta" : "usar esta"}</button>` : ""}
    </div>`;
  }).join("");
};
$("#musica-lista").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const player = $("#musica-player");
  if (b.dataset.ouvir) {
    const src = "/api/musica/ouvir?nome=" + encodeURIComponent(b.dataset.ouvir);
    if (!player.paused && player.dataset.nome === b.dataset.ouvir) { player.pause(); b.textContent = "▶"; return; }
    document.querySelectorAll("#musica-lista [data-ouvir]").forEach((x) => (x.textContent = "▶"));
    player.src = src; player.dataset.nome = b.dataset.ouvir; player.play().catch(() => toast("não consegui tocar essa música"));
    b.textContent = "⏸";
  } else if (b.dataset.usar) {
    F().elements["musica.arquivo"].value = b.dataset.usar;
    renderMusicas();
    toast("Música escolhida — clique em Salvar para guardar.");
  }
});
$("#btn-musica-atualizar").addEventListener("click", () => carregarMusicas());
$("#btn-musica-pasta").addEventListener("click", () => post("/api/musica/abrir-pasta", {}));
$("#btn-musica-baixar").addEventListener("click", async (e) => {
  const link = $("#musica-link").value.trim();
  if (!link) return toast("Cole o link do YouTube primeiro.");
  const b = e.currentTarget;
  b.disabled = true; b.textContent = "⏳ baixando…";
  const r = await post("/api/musica/baixar", { link }).catch(() => ({ erro: "o app não respondeu" }));
  b.disabled = false; b.textContent = "⬇️ Baixar só o áudio";
  if (r.erro) return toast(r.erro);
  $("#musica-link").value = "";
  musicasDados = r.lista;
  renderMusicas();
  toast(`Baixada: ${r.musica.nome} (${_mmssMusica(r.musica.duracao)})`);
});


/* ═════════ Clutch Studio — prévia vertical (📱) + câmera ajustada à mão no Ajustar ═════════
   A prévia desenha, a partir do vídeo 16:9, o MESMO recorte que o write_layout.py faz:
   câmera na faixa de cima (44 % da altura) + jogo embaixo. Com o quadro manual o
   resultado é exato; no automático é aproximado (lá o app segue o rosto quadro a quadro). */
const FORMATOS_PX = { "9:16": [1080, 1920], "1:1": [1080, 1080], "4:5": [1080, 1350], "16:9": [1920, 1080] };
const FAIXA_CAM = 0.44;
let camAtual = null;          // [x,y,w,h] normalizado no vídeo original (null = automático)
let camEditando = false;
let celularLoop = null;

const _limitar = (v, a, b) => Math.max(a, Math.min(b, v));
function formatoAjuste() { return $("#ajustar-formato").value || (candDados && candDados.formatoCanal) || "9:16"; }
function layoutAjuste() {
  const v = $("#ajustar-layout").value;
  if (v && v !== "auto") return v;
  if (camAtual) return "jogo";
  const c = candAtual();
  return c ? layoutEfetivo(c).layout : "foco";
}
function aspectoCam() { const [W, H] = FORMATOS_PX[formatoAjuste()] || FORMATOS_PX["9:16"]; return W / Math.round(H * FAIXA_CAM); }
function videoPronto() { const v = $("#ajustar-video"); return !v.hidden && v.videoWidth > 0 && v.readyState >= 2; }

/* recortes em pixels do vídeo: [sx, sy, sw, sh] */
function cropFixo(rect, vw, vh, A) {
  let pw = _limitar(rect[2] * vw, 8, vw), ph = pw / A;
  if (ph > vh) { ph = vh; pw = ph * A; }
  const cx = (rect[0] + rect[2] / 2) * vw, cy = (rect[1] + rect[3] / 2) * vh;
  return [_limitar(cx - pw / 2, 0, vw - pw), _limitar(cy - ph / 2, 0, vh - ph), pw, ph];
}
function camAuto() {
  /* webcam achada pela análise (camSugerida) ou, sem ela, o canto de cima à esquerda */
  const c = candAtual();
  return (c && c.camSugerida) || [0, 0, 0.3, 0.3];
}
function cropCamAuto(vw, vh, A) {
  /* mesmo cálculo do recorte_cam (rosto ≈ 52 % da altura da faixa), a partir do rosto estimado */
  const cam = camAuto();
  const cx = (cam[0] + cam[2] / 2) * vw, cy = (cam[1] + cam[3] / 2) * vh;
  const face = Math.max(8, (cam[3] / 2.4) * vh);
  let ch = _limitar(face / 0.52, 0.2 * vh, vh), cw = ch * A;
  if (cw > vw) { cw = vw; ch = cw / A; }
  const x1 = (cam[0] + cam[2]) * vw, y1 = (cam[1] + cam[3]) * vh, x0c = cam[0] * vw, y0c = cam[1] * vh;
  const x0 = cx < vw / 2 ? _limitar(cx - cw / 2, 0, Math.max(0, x1 - cw)) : _limitar(cx - cw / 2, Math.min(vw - cw, x0c), vw - cw);
  const y0 = cy < vh / 2 ? _limitar(cy - 0.42 * ch, 0, Math.max(0, y1 - ch)) : _limitar(cy - 0.42 * ch, Math.min(vh - ch, y0c), vh - ch);
  return [x0, y0, cw, ch];
}
function cropJogo(cam, vw, vh, A) {
  /* recorte_jogo: altura inteira, empurrado para fora da webcam quando couber */
  let ch = vh, cw = Math.min(vw, ch * A);
  if (cw < ch * A) ch = cw / A;
  let x0 = (vw - cw) / 2;
  if (cam && cam[2] < 0.6) {
    const ccx = cam[0] + cam[2] / 2, cx0 = cam[0] * vw, cx1 = (cam[0] + cam[2]) * vw;
    if (ccx < 0.5 && vw - cx1 >= cw) x0 = Math.max(x0, cx1);
    else if (ccx >= 0.5 && cx0 >= cw) x0 = Math.min(x0, cx0 - cw);
  }
  return [_limitar(x0, 0, vw - cw), _limitar((vh - ch) / 2, 0, vh - ch), cw, ch];
}

function desenharCelular() {
  const cv = $("#celular-canvas"), ctx = cv.getContext("2d");
  const [W, H] = FORMATOS_PX[formatoAjuste()] || FORMATOS_PX["9:16"];
  const cw = 180, chh = Math.round(cw * H / W);
  const dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));   // nítido em tela com zoom/4K
  if (cv.width !== Math.round(cw * dpr) || cv.height !== Math.round(chh * dpr)) {
    cv.width = Math.round(cw * dpr); cv.height = Math.round(chh * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.imageSmoothingQuality = "high";
  const v = $("#ajustar-video");
  ctx.fillStyle = "#000"; ctx.fillRect(0, 0, cw, chh);
  if (!videoPronto()) {
    ctx.fillStyle = "#94A3B8"; ctx.font = "12px sans-serif"; ctx.textAlign = "center";
    ctx.fillText("gere a prévia", cw / 2, chh / 2 - 6); ctx.fillText("para ver aqui", cw / 2, chh / 2 + 10);
    return;
  }
  const vw = v.videoWidth, vh = v.videoHeight, lay = layoutAjuste(), fmt = formatoAjuste();
  if (fmt === "16:9" || lay === "inteiro") {
    /* o quadro TODO (sem zoom) sobre o fundo desfocado — igual ao write_layout */
    const ef = Math.max(cw / vw, chh / vh);
    ctx.save(); ctx.filter = "blur(6px) brightness(0.45)";
    ctx.drawImage(v, (cw - vw * ef) / 2, (chh - vh * ef) / 2, vw * ef, vh * ef);
    ctx.restore();
    const e = Math.min(cw / vw, chh / vh);
    ctx.drawImage(v, (cw - vw * e) / 2, (chh - vh * e) / 2, vw * e, vh * e);
    return;
  }
  if (lay === "centro") {
    /* gameplay com zoom seguindo a ação — igual ao recorte(mov_x, 0.5) do write_layout */
    const [sx, sy, sw, sh] = cropZoom(movX(v), 0.5, vw, vh, cw / chh, 1);
    ctx.drawImage(v, sx, sy, sw, sh, 0, 0, cw, chh);
    return;
  }
  if (lay === "dividido") {
    /* gameplay INTEIRA em cima + zoom da ação embaixo (filete de 4 px no 1080) */
    let ht = Math.round(cw * vh / vw);
    ht = Math.max(chh * 0.25, Math.min(chh * 0.6, ht));
    const fil = Math.max(1, Math.round(4 * cw / W));
    ctx.drawImage(v, 0, 0, vw, vh, 0, 0, cw, ht);
    const hb = chh - ht - fil;
    const [sx, sy, sw, sh] = cropZoom(movX(v), 0.55, vw, vh, cw / hb, ZOOM_DIVIDIDO);
    ctx.drawImage(v, sx, sy, sw, sh, 0, ht + fil, cw, hb);
    return;
  }
  if (lay === "jogo") {
    const ht = Math.round(chh * FAIXA_CAM), A = aspectoCam();
    const cima = camAtual ? cropFixo(camAtual, vw, vh, A) : cropCamAuto(vw, vh, A);
    ctx.drawImage(v, ...cima, 0, 0, cw, ht);
    ctx.drawImage(v, ...cropJogo(camAtual || camAuto(), vw, vh, cw / (chh - ht)), 0, ht, cw, chh - ht);
    ctx.fillStyle = "rgba(255,255,255,.25)"; ctx.fillRect(0, ht - 1, cw, 2);
    return;
  }
  /* foco e os outros layouts: recorte central (aproximado — no render segue o rosto) */
  const A = cw / chh;
  let sh = vh, sw = sh * A;
  if (sw > vw) { sw = vw; sh = sw / A; }
  ctx.drawImage(v, (vw - sw) / 2, (vh - sh) / 2, sw, sh, 0, 0, cw, chh);
}

function textosCamera() {
  const lay = layoutAjuste();
  const dica = $("#celular-dica");
  if (!videoPronto()) dica.textContent = "A prévia aparece quando o vídeo do candidato estiver carregado.";
  else if (lay === "centro") dica.textContent = movInfo() || "Exato: a gameplay em tela cheia; o zoom anda até a ação sem perder o seu personagem do meio.";
  else if (lay === "dividido") dica.textContent = movInfo() || "Exato: a gameplay inteira em cima e o zoom da ação embaixo.";
  else if (lay === "inteiro") dica.textContent = "Exato: a gameplay inteira, sem zoom, com fundo desfocado em cima e embaixo.";
  else if (lay === "jogo" && camAtual) dica.textContent = "Exato: câmera no quadro que você ajustou + jogo embaixo.";
  else if (lay === "jogo") dica.textContent = "Aproximado: no automático o app segue o seu rosto. Câmera torta? Clique em Ajustar a câmera.";
  else dica.textContent = "Aproximado (layout " + (LAYOUT_ROTULO[lay] || lay) + "). Para câmera em cima + jogo embaixo, clique em Ajustar a câmera.";
  $("#btn-cam-ajustar").textContent = camEditando ? "✓ Pronto" : (camAtual ? "🎥 Mexer na câmera" : "🎥 Ajustar a câmera");
  const soJogo = lay === "inteiro" || lay === "centro" || lay === "dividido";
  if (lay === "centro" || lay === "dividido") pedirMovimento();
  $("#btn-cam-ajustar").hidden = soJogo && !camEditando;   // só a gameplay: sem câmera
  $("#btn-cam-auto").hidden = !camAtual || soJogo;
  $("#cam-zoom-rotulo").hidden = !camEditando;
  const st = $("#cam-status");
  if (camEditando) st.textContent = "Arraste o quadro azul até a sua câmera. Rodinha do mouse ou o zoom = aproximar/afastar.";
  else if (camAtual && soJogo) st.textContent = "o quadro da câmera fica guardado, mas não aparece neste layout.";
  else if (camAtual && lay !== "jogo") st.textContent = "⚠ o quadro só vale no layout gameplay + webcam.";
  else if (camAtual) st.textContent = "câmera ajustada à mão — clique em 💾 Salvar ajuste para valer no vídeo.";
  else st.textContent = "";
}

function desenharQuadroCam() {
  const el = $("#cam-quadro");
  if (!camAtual || !videoPronto()) { el.hidden = true; return; }
  const a = areaVideo();
  el.hidden = false;
  el.classList.toggle("editando", camEditando);
  el.style.left = (a.left + camAtual[0] * a.w) + "px";
  el.style.top = (a.top + camAtual[1] * a.h) + "px";
  el.style.width = (camAtual[2] * a.w) + "px";
  el.style.height = (camAtual[3] * a.h) + "px";
}

function camLarguraMax(vw, vh) { return Math.min(1, aspectoCam() * vh / vw); }
function camComLargura(w, cx, cy) {
  /* novo quadro com a largura w (normalizada), centro (cx, cy), no aspecto da faixa de cima */
  const v = $("#ajustar-video"), vw = v.videoWidth, vh = v.videoHeight;
  w = _limitar(w, 0.06, camLarguraMax(vw, vh));
  const h = Math.min(1, w * vw / (aspectoCam() * vh));
  const x = _limitar(cx - w / 2, 0, 1 - w), y = _limitar(cy - h / 2, 0, 1 - h);
  return [x, y, w, h].map((n) => Math.round(n * 10000) / 10000);
}
function sincronizarZoom() {
  if (!camAtual || !videoPronto()) return;
  const v = $("#ajustar-video"), max = camLarguraMax(v.videoWidth, v.videoHeight);
  $("#cam-zoom").value = Math.round(100 * (max - camAtual[2]) / Math.max(0.0001, max - 0.06));
}

$("#btn-cam-ajustar").addEventListener("click", () => {
  if (!videoPronto()) { toast("Gere a prévia primeiro — o ajuste é feito em cima dela."); return; }
  if (camEditando) { camEditando = false; textosCamera(); desenharQuadroCam(); return; }
  const v = $("#ajustar-video"), vw = v.videoWidth, vh = v.videoHeight;
  if (!camAtual) {
    /* começa de onde o automático está (para você só corrigir) */
    const [x0, y0, cw, ch] = cropCamAuto(vw, vh, aspectoCam());
    camAtual = camComLargura(cw / vw, (x0 + cw / 2) / vw, (y0 + ch / 2) / vh);
  }
  camEditando = true;
  v.pause();
  $("#ajustar-layout").value = "jogo";
  sincronizarZoom();
  textosCamera(); desenharQuadroCam();
});
$("#btn-cam-auto").addEventListener("click", () => {
  camAtual = null; camEditando = false;
  if ($("#ajustar-layout").value === "jogo") $("#ajustar-layout").value = "auto";
  textosCamera(); desenharQuadroCam();
  toast("Câmera de volta ao automático — salve para confirmar.");
});
$("#cam-zoom").addEventListener("input", (e) => {
  if (!camAtual) return;
  const v = $("#ajustar-video"), max = camLarguraMax(v.videoWidth, v.videoHeight);
  const w = max - (Number(e.target.value) / 100) * (max - 0.06);
  camAtual = camComLargura(w, camAtual[0] + camAtual[2] / 2, camAtual[1] + camAtual[3] / 2);
  desenharQuadroCam();
});
(function ligarQuadroCam() {
  const el = $("#cam-quadro");
  let arrasto = null;
  el.addEventListener("pointerdown", (ev) => {
    if (!camEditando) return;
    ev.preventDefault();
    el.setPointerCapture(ev.pointerId);
    arrasto = { x: ev.clientX, y: ev.clientY, cam: camAtual.slice() };
  });
  el.addEventListener("pointermove", (ev) => {
    if (!arrasto) return;
    const a = areaVideo();
    const dx = (ev.clientX - arrasto.x) / a.w, dy = (ev.clientY - arrasto.y) / a.h;
    const [x, y, w, h] = arrasto.cam;
    camAtual = [_limitar(x + dx, 0, 1 - w), _limitar(y + dy, 0, 1 - h), w, h].map((n) => Math.round(n * 10000) / 10000);
    desenharQuadroCam();
  });
  const soltar = () => { arrasto = null; };
  el.addEventListener("pointerup", soltar);
  el.addEventListener("pointercancel", soltar);
  el.addEventListener("wheel", (ev) => {
    if (!camEditando || !camAtual) return;
    ev.preventDefault();
    const f = ev.deltaY < 0 ? 0.92 : 1.08;   // rodinha para cima = aproxima (quadro menor)
    camAtual = camComLargura(camAtual[2] * f, camAtual[0] + camAtual[2] / 2, camAtual[1] + camAtual[3] / 2);
    sincronizarZoom(); desenharQuadroCam();
  }, { passive: false });
})();

/* ── Etapa 5: zoom que segue a ação (trajetória do motor/movimento.py na prévia) ── */
const ZOOM_DIVIDIDO = 1.6;
const movCache = {};          // id do candidato → {estado: "carregando"|"ok"|"erro", hop, cx, src}
function movX(v) {
  const m = movCache[ajusteId];
  if (!m || m.estado !== "ok" || m.src !== v.currentSrc || !m.cx.length) return 0.5;
  return m.cx[Math.max(0, Math.min(m.cx.length - 1, Math.floor(v.currentTime / m.hop)))];
}
function movInfo() {
  const m = movCache[ajusteId];
  if (m && m.estado === "carregando") return "⏳ procurando onde está a ação… (o zoom aparece no centro enquanto isso)";
  if (m && m.estado === "erro") return "Não achei a ação nesta prévia — o zoom fica fixo no centro.";
  return "";
}
function cropZoom(cx, cy, vw, vh, A, zoom) {
  /* = recorte() do write_layout: o maior retângulo de aspecto A que cabe, ÷ zoom, centrado em (cx, cy) */
  let ch = Math.min(vh, vw / A) / zoom, cwd = ch * A;
  const x0 = Math.max(0, Math.min(vw - cwd, cx * vw - cwd / 2));
  const y0 = Math.max(0, Math.min(vh - ch, cy * vh - ch / 2));
  return [x0, y0, cwd, ch];
}
async function pedirMovimento() {
  const v = $("#ajustar-video"), id = ajusteId;
  if (!videoPronto() || !id) return;
  const m = movCache[id];
  if (m && m.src === v.currentSrc && m.estado !== "erro") return;
  movCache[id] = { estado: "carregando", src: v.currentSrc, hop: 0.1, cx: [] };
  textosCamera();
  const r = await post("/api/projeto/movimento", { pasta: candPastaAtual, id });
  movCache[id] = r.erro ? { estado: "erro", src: v.currentSrc, hop: 0.1, cx: [] }
                        : { estado: "ok", src: v.currentSrc, hop: r.hop || 0.1, cx: r.cx || [] };
  if (ajusteId === id) textosCamera();
}

function rodarCelular() {
  if ($("#modal-ajustar").hidden) { celularLoop = null; return; }
  desenharCelular();
  celularLoop = requestAnimationFrame(rodarCelular);
}
["loadeddata", "seeked", "pause"].forEach((ev) => $("#ajustar-video").addEventListener(ev, () => { textosCamera(); desenharQuadroCam(); }));
$("#ajustar-layout").addEventListener("change", textosCamera);
$("#ajustar-formato").addEventListener("change", () => {
  if (camAtual && videoPronto()) camAtual = camComLargura(camAtual[2], camAtual[0] + camAtual[2] / 2, camAtual[1] + camAtual[3] / 2);
  textosCamera(); desenharQuadroCam();
});
window.addEventListener("resize", () => { if (!$("#modal-ajustar").hidden) desenharQuadroCam(); });

const _abrirAjusteCam = abrirAjuste;
abrirAjuste = function (id) {
  _abrirAjusteCam(id);
  const c = candPorId(id);
  camAtual = (c && c.camManual) ? c.camManual.slice() : null;
  camEditando = false;
  textosCamera(); desenharQuadroCam();
  if (!celularLoop) celularLoop = requestAnimationFrame(rodarCelular);
};


/* ═════════ Clutch Studio — 🎞️ compilado (Etapa 8: tema, formato, transição) ═════════ */
let cmpDados = null;
function cmpLongo() { return $("#cmp-formato").value === "longo"; }
function cmpMax() { return cmpLongo() ? ((cmpDados && cmpDados.maxLongo) || 30) : ((cmpDados && cmpDados.maxShort) || 7); }
function cmpMarcados() { return [...document.querySelectorAll("#cmp-lista input[type=checkbox]:checked")]; }
function cmpResumo() {
  const marc = cmpMarcados();
  const n = marc.length;
  const el = $("#cmp-resumo");
  const btn = $("#btn-cmp-montar");
  const max = cmpMax();
  if (n < 2) { el.textContent = "marque pelo menos 2 momentos"; btn.disabled = true; return; }
  if (n > max) { el.textContent = cmpLongo() ? `no máximo ${max} momentos no vídeo longo` : `no máximo ${max} momentos (cada um tem pelo menos 8 s; total até 60 s)`; btn.disabled = true; return; }
  if (cmpLongo()) {
    const tot = marc.map((c) => cmpDados.itens[Number(c.dataset.k)]).reduce((s, it) => s + Math.min(60, (it.end || 0) - (it.start || 0)), 0);
    el.textContent = `${n} momentos inteiros · ~${formataDuracao(Math.min(900, tot))} no total (16:9)`;
  } else {
    const cada = Math.min(15, 60 / n);
    el.textContent = `${n} momentos · ~${cada.toFixed(0)} s cada · ~${Math.round(cada * n)} s no total (ajustado na batida da música)`;
  }
  btn.disabled = false;
}
function cmpExplica() {
  const t = ((cmpDados && cmpDados.temas) || {})[$("#cmp-tema").value] || {};
  const partes = [];
  if (t.faixa) partes.push(`faixa "${t.faixa.replace("{n}", "N")}" nos 2,5 s iniciais`);
  if (t.ranking) partes.push("cada momento ganha o número (#N … #1) e a ordem é contagem regressiva — o #1 fecha");
  if (t.dias) partes.push(`pré-marca os momentos dos últimos ${t.dias} dias`);
  partes.push(cmpLongo() ? "cada momento entra inteiro (até 60 s), gameplay inteira 16:9, música só de fundo"
                         : "cada momento vira uma peça de 8–15 s (uns 2,5 s antes do pico + a reação); as trocas caem na batida");
  $("#cmp-explica").textContent = partes.join(" · ");
  $("#cmp-ordem").disabled = !!t.ranking;
  if (t.ranking) $("#cmp-ordem").value = "crescente";
}
function cmpSugerido(it, tema, marcados) {
  const t = ((cmpDados && cmpDados.temas) || {})[tema] || {};
  if (!it.videoDisponivel) return false;
  if ($("#cmp-so-aprovados").checked && !it.aprovado) return false;
  if (marcados >= Math.min(cmpMax(), cmpLongo() ? 10 : 5)) return false;
  if (t.dias) {
    const lim = new Date(Date.now() - t.dias * 864e5).toISOString().slice(0, 10);
    if ((it.data || "") < lim) return false;
    return true;
  }
  if ((t.tipos || []).length) return t.tipos.includes(it.tipo);
  return it.aprovado || it.grupo === "engracado";
}
function cmpMarcarTema() {
  const tema = $("#cmp-tema").value;
  const itens = (cmpDados && cmpDados.itens) || [];
  // os de nota maior primeiro
  const ordem = itens.map((it, k) => [it, k]).sort((a, b) => (b[0].score || 0) - (a[0].score || 0));
  const marcar = new Set();
  ordem.forEach(([it, k]) => { if (cmpSugerido(it, tema, marcar.size)) marcar.add(k); });
  document.querySelectorAll("#cmp-lista input[type=checkbox]").forEach((c) => { c.checked = marcar.has(Number(c.dataset.k)); });
  cmpResumo();
}
function renderCompilado() {
  const lista = $("#cmp-lista");
  const itens = (cmpDados && cmpDados.itens) || [];
  if (!itens.length) {
    lista.innerHTML = `<p class="dica" style="padding:10px">Nenhum momento ainda. Corte alguns clipes (Novo vídeo) — os momentos
      “engraçado” que a IA achar aparecem aqui já marcados.</p>`;
    cmpResumo();
    return;
  }
  const grupos = { engracado: "😂 Engraçados", talvez: "🤦 Fail / bug (às vezes engraçados)", outro: "Outros momentos" };
  let html = "", ultimo = null, marcados = 0;
  itens.forEach((it, k) => {
    if ($("#cmp-so-aprovados").checked && !it.aprovado) return;
    if (it.grupo !== ultimo) { html += `<div class="cmp-grupo">${grupos[it.grupo]}</div>`; ultimo = it.grupo; }
    const marcar = false;
    const thumb = it.thumb ? `<img src="/api/arquivo?exec=${encodeURIComponent(it.pasta)}&nome=${encodeURIComponent(it.thumb)}" alt="">`
                           : `<span class="sem-thumb"></span>`;
    const emoji = (typeof TIPO_EMOJI !== "undefined" && TIPO_EMOJI[it.tipo]) || "🎬";
    html += `<label class="cmp-item${it.videoDisponivel ? "" : " off"}" title="${escapa(it.projeto)}">
      <input type="checkbox" data-k="${k}" ${marcar ? "checked" : ""} ${it.videoDisponivel ? "" : "disabled"}>
      ${thumb}
      <span><div class="t">${emoji} ${escapa(it.title || it.id)}</div>
        <div class="s">${escapa(it.projeto)} · ${formataDuracao(it.start)}–${formataDuracao(it.end)}${it.videoDisponivel ? "" : " · vídeo original já foi limpo"}</div></span>
      <span class="nota">${it.aprovado ? "✅ " : ""}nota ${Math.round(it.score || 0)}</span></label>`;
  });
  lista.innerHTML = html || `<p class="dica" style="padding:10px">Nenhum momento aprovado ainda — desmarque "só os que eu aprovei".</p>`;
  lista.querySelectorAll("input[type=checkbox]").forEach((c) => c.addEventListener("change", cmpResumo));
  cmpMarcarTema();
}
$("#cmp-tema").addEventListener("change", () => { cmpExplica(); cmpMarcarTema(); });
$("#cmp-formato").addEventListener("change", () => { cmpExplica(); cmpMarcarTema(); });
$("#cmp-so-aprovados").addEventListener("change", renderCompilado);
$("#cmp-marcar-tema").addEventListener("click", cmpMarcarTema);
$("#cmp-desmarcar").addEventListener("click", () => {
  document.querySelectorAll("#cmp-lista input[type=checkbox]").forEach((c) => { c.checked = false; });
  cmpResumo();
});
$("#btn-compilado-cortar").addEventListener("click", () => $("#btn-compilado").click());
$("#btn-compilado").addEventListener("click", async () => {
  $("#modal-compilado").hidden = false;
  $("#cmp-lista").innerHTML = `<p class="dica" style="padding:10px">procurando momentos em todos os projetos…</p>`;
  cmpDados = await getJson("/api/compilado/momentos").catch(() => null);
  if (!cmpDados || cmpDados.erro) { $("#cmp-lista").innerHTML = `<p class="dica">⚠ ${escapa((cmpDados && cmpDados.erro) || "sem resposta do app")}</p>`; return; }
  const sel = $("#cmp-musica");
  sel.innerHTML = `<option value="canal">🎵 a do Novo vídeo → Música${cmpDados.musicaAtiva ? "" : " (desligada lá → sem música)"}</option>
    <option value="nenhuma">🔇 sem música (só o som do jogo)</option>` +
    (cmpDados.musicas || []).map((m) => `<option value="${escapa(m)}">🎶 ${escapa(m)}</option>`).join("");
  sel.value = cmpDados.musicaAtiva ? "canal" : ((cmpDados.musicas || []).length ? cmpDados.musicas[0] : "nenhuma");
  const tema = $("#cmp-tema");
  const antes = tema.value || "engracado";
  tema.innerHTML = Object.entries(cmpDados.temas || {}).map(([k, t]) => `<option value="${escapa(k)}">${escapa(t.rotulo)}</option>`).join("");
  tema.value = antes;
  if (!tema.value) tema.value = "engracado";
  cmpExplica();
  renderCompilado();
});
function fecharCompilado() { $("#modal-compilado").hidden = true; }
$("#cmp-fechar").addEventListener("click", fecharCompilado);
$("#modal-compilado").addEventListener("click", (e) => { if (e.target === e.currentTarget) fecharCompilado(); });
$("#btn-cmp-montar").addEventListener("click", async () => {
  const itens = cmpMarcados().map((c) => cmpDados.itens[Number(c.dataset.k)]).map((it) => ({ pasta: it.pasta, id: it.id }));
  const btn = $("#btn-cmp-montar");
  btn.disabled = true;
  const r = await post("/api/compilado/montar", { itens, ordem: $("#cmp-ordem").value,
                                                  musica: $("#cmp-musica").value, titulo: $("#cmp-titulo").value,
                                                  tema: $("#cmp-tema").value, formato: $("#cmp-formato").value,
                                                  transicao: $("#cmp-transicao").value });
  btn.disabled = false;
  if (r.erro) { $("#cmp-resumo").textContent = "⚠ " + r.erro; return; }
  fecharCompilado();
  toast("Montando o compilado 🎬 — acompanhe na Produção. Quando terminar, ele aparece em Prontos.");
  irParaAba("cortar");
});

/* Clutch Studio Etapa 9: abre a pasta organizada do Short (<base>/<jogo>/AAAA-MM-DD_tema/) */
async function abrirPublicar(pasta, index) {
  const r = await post("/api/abrir-publicar", { pasta, index });
  if (r.erro) toast(r.erro);
}

/* Clutch Studio Etapa 10: sugestão de pesos pelo histórico de decisões (só preenche; quem salva é você) */
$("#btn-aprender").addEventListener("click", async () => {
  const caixa = $("#aprender-caixa");
  caixa.hidden = false;
  caixa.textContent = "lendo o seu histórico de decisões…";
  const r = await getJson("/api/aprendizado/sugestao").catch(() => null);
  if (!r || r.erro) { caixa.textContent = "⚠ " + ((r && r.erro) || "sem resposta do app"); return; }
  const dicas = (r.dicas || []).map((d) => `<li>✂️ ${escapa(d)}</li>`).join("");
  if (!r.ok) {
    caixa.innerHTML = `<b>🧠 ${r.aprovados} aprovado(s) · ${r.rejeitados} rejeitado(s) · ${r.ajustes} ajuste(s)</b><br>${escapa(r.motivo || "")}`
      + (dicas ? `<ul>${dicas}</ul>` : "");
    return;
  }
  const linhas = r.grupos.map((g) => {
    const seta = g.sugerido > g.atual ? "⬆️" : g.sugerido < g.atual ? "⬇️" : "＝";
    return `<tr><td>${escapa(g.rotulo)}</td><td>${g.atual.toFixed(1)}</td><td><b>${seta} ${g.sugerido.toFixed(1)}</b></td><td class="dica">${escapa(g.explicacao)}</td></tr>`;
  }).join("");
  caixa.innerHTML = `<b>🧠 Baseado em ${r.aprovados} aprovados e ${r.rejeitados} rejeitados seus</b>
    <table class="tabela-aprender"><tr><th>grupo</th><th>agora</th><th>sugerido</th><th>por quê</th></tr>${linhas}</table>
    ${dicas ? `<ul>${dicas}</ul>` : ""}
    <div class="linha-botoes"><button type="button" class="primario" id="btn-aprender-usar">Usar estes pesos</button>
    <span class="dica">preenche os campos acima — clique em <b>Salvar configurações</b> para valer (vale para os próximos vídeos)</span></div>`;
  $("#btn-aprender-usar").addEventListener("click", () => {
    Object.entries(r.sugerido).forEach(([g, v]) => { const el = F().elements["selecao.pesos." + g]; if (el) el.value = v; });
    toast("Pesos preenchidos — confira e clique em Salvar configurações.");
  });
});

/* ═══════════════ Overhaul Etapa 3: Novo vídeo em 6 passos + rascunho ═══════════════ */
const PASSOS_NOVO = ["Vídeo", "Trechos", "Cortes", "Legenda", "Música", "Publicação"];
let passoNovo = 1;
let passoMaxVisto = 1;

function renderPassosNovo() {
  $("#novo-passos").innerHTML = PASSOS_NOVO.map((nome, i) => {
    const n = i + 1;
    const cls = n === passoNovo ? "atual" : n < passoNovo || n <= passoMaxVisto ? "feito" : "";
    return `<button type="button" class="passo ${cls}" data-passo-ir="${n}"${n === passoNovo ? ' aria-current="step"' : ""}>
      <span class="n">${n < passoNovo ? "✓" : n}</span>${nome}</button>`;
  }).join("");
  document.querySelectorAll("#aba-novo .passo-p").forEach((el) =>
    el.classList.toggle("escondido", Number(el.dataset.p) !== passoNovo));
  $("#novo-voltar").disabled = passoNovo === 1;
  $("#novo-proximo").hidden = passoNovo === PASSOS_NOVO.length;
  if (passoNovo === PASSOS_NOVO.length) renderResumoNovo();
  if (passoNovo === 3 && window.renderPlats) renderPlats();
  if (passoNovo === 4 && window.desenharLegenda) { renderPresetCards(); desenharLegenda(); }
}

async function irPassoNovo(n, salvar = true) {
  n = Math.max(1, Math.min(PASSOS_NOVO.length, n));
  if (salvar && configSuja) {
    $("#novo-salvo").textContent = "salvando…";
    const ok = await salvarConfig();
    $("#novo-salvo").textContent = ok ? "salvo ✅" : "";
    setTimeout(() => ($("#novo-salvo").textContent = ""), 2500);
  }
  passoNovo = n;
  passoMaxVisto = Math.max(passoMaxVisto, n);
  renderPassosNovo();
  guardarRascunho();
  window.scrollTo({ top: 0, behavior: "smooth" });
}
$("#novo-passos").addEventListener("click", (e) => {
  const b = e.target.closest("[data-passo-ir]");
  if (b) irPassoNovo(Number(b.dataset.passoIr));
});
$("#novo-voltar").addEventListener("click", () => irPassoNovo(passoNovo - 1));
$("#novo-proximo").addEventListener("click", () => {
  if (passoNovo === 1 && !entradaAtual()) {
    return toast(fonteAtual === "arquivo" ? "Escolha um arquivo de vídeo primeiro." : "Cole o link do vídeo primeiro (ou use Compilado).");
  }
  irPassoNovo(passoNovo + 1);
});

/* mostra o passo onde está um elemento (busca, "Configurar", "Preencher"…) */
function mostrarPassoDe(el) {
  const p = el && el.closest && el.closest("#aba-novo .passo-p");
  if (p && Number(p.dataset.p) !== passoNovo) { passoNovo = Number(p.dataset.p); passoMaxVisto = Math.max(passoMaxVisto, passoNovo); renderPassosNovo(); }
}
document.addEventListener("secao", (e) => mostrarPassoDe($("#" + e.detail)));

/* resumo do último passo: o que vai acontecer quando clicar em Cortar */
function renderResumoNovo() {
  const c = coletarConfig();
  const ent = entradaAtual();
  const multi = fonteAtual === "arquivo" && qtdVideos === "varios";
  const DEST = { cada: "cortar cada um", compilado: "virar um compilado (Short)", longo: "virar um resumo longo 16:9" };
  const nomeVideo = multi ? (multiArquivos.length ? `${multiArquivos.length} vídeos → ${DEST[multiDestino]}` : "<i>nenhum vídeo na lista — volte ao passo 1</i>")
    : !ent ? "<i>nenhum vídeo escolhido — volte ao passo 1</i>"
    : escapa(ent.arquivo ? ent.arquivo.split(/[\\/]/).pop() : ent.url);
  const se = c.selecao || {}, lg = c.legenda || {}, mu = c.musica || {};
  const quem = window.quemEditor ? "✏️ você no editor" : se.modo === "automatico" ? "🤖 o app faz tudo" : "👀 você revisa antes";
  const TM = { equilibrado: "equilibrado", acao: "mais ação", falas: "mais falas e reações" };
  const tm = TM[$("#tipo-momento").value] || "ajuste personalizado";
  const ctx = parseFloat(se.contextoAcao) || 2.5;
  const lay = (LAYOUT_PREVIA[se.layoutPadrao || "auto"] || LAYOUT_PREVIA.auto).nome.replace("✨ ", "");
  const plats = platsAtuais().map((x) => PLATS[x].nome).join(" + ");
  const IDI = { auto: "idioma automático", pt: "português", en: "inglês", es: "espanhol" };
  const leg = lg.ativa ? `ligada · ${escapa(lg.preset || "personalizada")} · ${IDI[(c.canal || {}).idioma] || "português"}` : "desligada";
  const mus = mu.ativa ? `com música${mu.abaixarNaFala ? " · abaixa quando você fala" : ""}` : "sem música";
  const qtdSel = $("#opt-qtd").value;
  const cards = [
    ["🎬", "Vídeo", nomeVideo, 1],
    ["🎮", "Jogo", escapa(nomeJogoAtual() || "genérico"), 1],
    ["✋", "Quem edita", escapa(quem), 1],
    ["🎯", "Trechos", escapa(`${tm} · ${String(ctx).replace(".", ",")} s antes do pico`), 2],
    ["✂️", "Cortes", escapa(`${$("#pj-dmin").value || "?"}–${$("#pj-dmax").value || "?"} s · ${lay} · ${plats}`), 3],
    ["💬", "Legenda", leg, 4],
    ["🎵", "Música", escapa(mus), 5],
    ["📺", "Publicação", escapa(PUB_ROTULO[(c.publicacao || {}).modo] || "só gerar"), 6],
  ];
  $("#novo-resumo").innerHTML = cards.map(([ic, k, v, n]) =>
    `<div class="resumo-card"><span class="rc-ic">${ic}</span><div><b>${k}</b><span>${v}</span></div>${n < 6 ? `<button type="button" class="link" data-passo-ir2="${n}">mudar</button>` : ""}</div>`).join("");
  const nVid = multi ? Math.max(1, multiArquivos.length) : 1;
  const porVideo = /^\d+$/.test(qtdSel) ? Number(qtdSel) : ((c.cortes || {}).porVideo || 5);
  const min = nVid * porVideo * 1, max = nVid * porVideo * 3;
  $("#resumo-tempo").innerHTML = `⏱️ Tempo estimado: <b>${min}–${max} min</b> depois de baixar e ouvir o vídeo (cada Short leva de 1 a 3 min).` +
    (se.modo !== "automatico" ? " O app para no meio e avisa quando os momentos estiverem prontos para você revisar." : "");
  $("#btn-cortar-agora").textContent = window.quemEditor ? "✏️ Abrir no editor" : multi ? `✂️ Cortar os ${multiArquivos.length || ""} vídeos`.replace("  ", " ") : "✂️ Cortar";
  $("#btn-enfileirar").hidden = multi;
}
$("#novo-resumo").addEventListener("click", (e) => {
  const b = e.target.closest("[data-passo-ir2]");
  if (b) irPassoNovo(Number(b.dataset.passoIr2));
});

/* ── rascunho: guardado no navegador por canal; some quando o vídeo vai cortar ou para a fila ── */
const chaveRascunho = () => "clutch.rascunho." + (canalAberto || "");
function guardarRascunho() {
  if (!canalAberto) return;
  const ent = entradaAtual();
  if (!ent && passoNovo === 1) { localStorage.removeItem(chaveRascunho()); return; }
  localStorage.setItem(chaveRascunho(), JSON.stringify({
    passo: passoNovo, fonte: fonteAtual, url: $("#entrada-url").value, arquivo: $("#entrada-arquivo").value, ts: Date.now(),
  }));
}
function lerRascunho() {
  try { return JSON.parse(localStorage.getItem(chaveRascunho()) || "null"); } catch (_) { return null; }
}
function apagarRascunho() { if (canalAberto) localStorage.removeItem(chaveRascunho()); renderRascunho(); }
function tempoAtras(ms) {
  const m = Math.round((Date.now() - ms) / 60000);
  if (m < 1) return "agora há pouco";
  if (m < 60) return `há ${m} min`;
  const h = Math.round(m / 60);
  return h < 24 ? `há ${h} h` : `há ${Math.round(h / 24)} dia(s)`;
}
function renderRascunho() {
  const r = lerRascunho();
  const card = $("#rascunho-card");
  card.hidden = !r;
  if (!r) return;
  const nome = r.fonte === "arquivo" ? (r.arquivo || "").split(/[\/]/).pop() : r.url;
  $("#rascunho-titulo").textContent = "Rascunho: " + (nome || "vídeo sem nome");
  $("#rascunho-sub").innerHTML = `parou em <b>${r.passo} · ${PASSOS_NOVO[r.passo - 1] || ""}</b> · salvo ${tempoAtras(r.ts)}`;
}
function restaurarRascunho() {
  const r = lerRascunho();
  if (!r) return;
  const b = document.querySelector(`#fonte-segmento [data-fonte="${r.fonte}"]`);
  if (b) b.click();
  $("#entrada-url").value = r.url || "";
  $("#entrada-arquivo").value = r.arquivo || "";
  passoMaxVisto = Math.max(passoMaxVisto, r.passo);
  irParaAba("novo");
  irPassoNovo(r.passo, false);
}
$("#rascunho-continuar").addEventListener("click", restaurarRascunho);
$("#rascunho-descartar").addEventListener("click", (e) => {
  if (!cliqueConfirmado(e.currentTarget)) return;
  apagarRascunho();
  $("#entrada-url").value = "";
  $("#entrada-arquivo").value = "";
  passoNovo = 1; passoMaxVisto = 1; renderPassosNovo();
});
["#entrada-url", "#entrada-arquivo"].forEach((s) => $(s).addEventListener("input", guardarRascunho));
document.addEventListener("aba", (e) => {
  if (e.detail === "inicio") renderRascunho();
  if (e.detail === "novo") renderPassosNovo();
});
// cortou ou guardou na fila: o rascunho acabou
["#btn-cortar-agora", "#btn-enfileirar"].forEach((s) => $(s).addEventListener("click", () => {
  setTimeout(() => { if (!$("#entrada-url").value && !$("#entrada-arquivo").value) { apagarRascunho(); passoNovo = 1; passoMaxVisto = 1; renderPassosNovo(); } }, 1500);
}));
renderPassosNovo();

/* ═══════════════ Overhaul Etapa 4: plataformas + legenda com prévia ao vivo ═══════════════ */
// tempos conferidos em dez/2026 (Hootsuite, Sprout Social, guias de 2026): ideal ≠ limite
const PLATS = {
  shorts: { nome: "YouTube Shorts", min: 20, max: 45, limite: "aceita até 3 min" },
  tiktok: { nome: "TikTok", min: 20, max: 35, limite: "aceita até 10 min" },
  reels: { nome: "Instagram Reels", min: 15, max: 30, limite: "acima de 3 min não é recomendado" },
};
// zonas seguras (mesmos números do studio/legenda.py): t topo, b rodapé, r botões da direita
const ZONAS = { shorts: { t: 13, b: 24, r: 14 }, tiktok: { t: 9, b: 27, r: 13 }, reels: { t: 11, b: 22, r: 12 } };
const platsAtuais = () => ($("#cortes-plataformas").value || "shorts,tiktok,reels").split(",").filter((x) => PLATS[x]);

function renderPlats() {
  sincDuracao();
  const sel = platsAtuais();
  const largo = (F().elements["canal.formato"] || {}).value === "16:9";
  $("#plats").innerHTML = Object.entries(PLATS).map(([id, p]) =>
    `<button type="button" class="plat-op${sel.includes(id) && !largo ? " on" : ""}" data-plat="${id}"${largo ? " disabled" : ""}>
      <span class="ck">✓</span><span><b>${p.nome}</b><span>ideal ${p.min}–${p.max} s · ${p.limite}</span></span></button>`).join("");
  const sug = $("#plat-sug");
  if (largo) {
    sug.innerHTML = `<p class="dica">16:9 é para o <b>YouTube normal</b> (vídeo deitado). Shorts, TikTok e Reels são em pé (9:16).</p>`;
    return;
  }
  const min = Math.max(...sel.map((x) => PLATS[x].min)), max = Math.min(...sel.map((x) => PLATS[x].max));
  const dmin = $("#pj-dmin").value, dmax = $("#pj-dmax").value;
  const igual = String(min) === String(dmin) && String(max) === String(dmax);
  sug.innerHTML = `<span>Sugestão para ${sel.length > 1 ? "postar o mesmo corte nas " + sel.length : PLATS[sel[0]].nome}: <b>${min} a ${max} s</b>
    · agora o perfil do jogo usa ${escapa(dmin || "?")}–${escapa(dmax || "?")} s</span>
    ${igual ? '<span class="pos-ok">✓ usando a sugestão</span>' : `<button type="button" class="secundario" id="plat-usar">Usar a sugestão</button>`}`;
  const b = $("#plat-usar");
  if (b) b.addEventListener("click", () => {
    $("#pj-dmin").value = min; $("#pj-dmax").value = max;
    presetClicado = ""; salvarPerfilJogo(true);
    toast(`Duração dos cortes: ${min} a ${max} s (salva no perfil do jogo).`);
    setTimeout(renderPlats, 600);
  });
}
$("#plats").addEventListener("click", (e) => {
  const b = e.target.closest("[data-plat]");
  if (!b) return;
  let sel = platsAtuais();
  sel = sel.includes(b.dataset.plat) ? sel.filter((x) => x !== b.dataset.plat) : sel.concat(b.dataset.plat);
  if (!sel.length) return toast("Deixe pelo menos uma plataforma marcada.");
  $("#cortes-plataformas").value = sel.join(",");
  configSuja = true;
  renderPlats(); desenharLegenda();
});

/* cartões visuais dos estilos prontos (o <select> continua sendo quem guarda o valor) */
function renderPresetCards() {
  if (!presetsLegenda) return;
  const atual = $("#legenda-preset").value;
  $("#leg-presets").innerHTML = Object.entries(presetsLegenda.presets).map(([k, p]) => {
    const st = `font-family:'${p.fonte}';color:${p.cor};text-transform:${p.maiusculas ? "uppercase" : "none"};` +
      (p.fundo ? `background:rgba(0,0,0,${(p.fundoOpacidade || 60) / 100});padding:1px 6px;border-radius:4px;` : "") +
      (p.contorno ? `-webkit-text-stroke:${Math.min(3, p.contorno / 3)}px ${p.corContorno};paint-order:stroke fill;` : "") +
      (p.sombra ? `text-shadow:3px 3px 0 rgba(0,0,0,.8);` : "") + (p.brilho ? `text-shadow:0 0 8px ${p.cor};` : "");
    const nome = (p.rotulo || k).split(" (")[0];
    return `<button type="button" class="leg-preset${k === atual ? " on" : ""}" data-leg-preset="${escapa(k)}" title="${escapa(p.rotulo)}">
      <span style="${st}">Que <em style="color:${p.corDestaque || p.cor};font-style:normal">clutch</em></span><small>${escapa(nome)}</small></button>`;
  }).join("");
}
$("#leg-presets").addEventListener("click", (e) => {
  const b = e.target.closest("[data-leg-preset]");
  if (!b) return;
  $("#legenda-preset").value = b.dataset.legPreset;
  aplicarPresetLegenda(b.dataset.legPreset);
  configSuja = true;
  renderPresetCards(); desenharLegenda();
});

/* a prévia: mesmo cálculo de posição do studio/legenda.py (zona segura + ajuste fino) */
const FRASE_PADRAO = [["CARAMBA", "😱"], ["EXPLODIU", "💥"], ["TUDO", ""], ["VAMOS", "🚀"], ["NÃO", "🚫"], ["ACREDITO", ""]];
let FRASE_PREVIA = FRASE_PADRAO;
/* Etapa 7: texto da prévia escrito pelo usuário (só a prévia — não muda os vídeos) */
function lerTextoPrevia() {
  const t = ($("#leg-texto-previa").value || "").trim();
  localStorage.setItem("legTextoPrevia", t);
  FRASE_PREVIA = t ? t.split(/\s+/).slice(0, 24).map((w) => [w.toUpperCase(), ""]) : FRASE_PADRAO;
  previaPalavra = 0;
}
$("#leg-texto-previa").value = localStorage.getItem("legTextoPrevia") || "";
$("#leg-texto-previa").addEventListener("input", (e) => { e.stopPropagation(); lerTextoPrevia(); desenharLegenda(); });
$("#leg-ver-zonas").addEventListener("change", (e) => { e.stopPropagation(); desenharLegenda(); });

/* Etapa 7: foto de fundo = uma cena do vídeo do próprio usuário */
let quadroPos = 0.35, quadroChave = "";
function idYoutube(u) { const m = /(?:v=|youtu\.be\/|shorts\/|live\/)([\w-]{11})/.exec(u || ""); return m ? m[1] : ""; }
function atualizarQuadro(forcar) {
  const img = $("#leg-fundo");
  if (!img) return;
  let src = "", fonte = "";
  const arq = fonteAtual === "arquivo" ? ($("#entrada-arquivo").value || multiArquivos[0] || "") : "";
  const yt = fonteAtual === "link" ? idYoutube($("#entrada-url").value) : "";
  if (yt && quadroPos === 0.35) { src = `https://i.ytimg.com/vi/${yt}/hqdefault.jpg`; fonte = "capa do vídeo do link (passo 1)"; }
  else if (arq) { src = `/api/legenda/quadro?arquivo=${encodeURIComponent(arq)}&pos=${quadroPos}`; fonte = "cena do seu vídeo: " + arq.split(/[\/]/).pop(); }
  else { src = `/api/legenda/quadro?pos=${quadroPos}`; fonte = "cena do último vídeo que o app cortou"; }
  if (!forcar && src === quadroChave) return;
  quadroChave = src;
  $("#leg-fonte-quadro").textContent = "⏳ pegando uma cena do seu vídeo…";
  img.onload = () => { img.hidden = false; $("#leg-fonte-quadro").textContent = "🖼️ fundo: " + fonte; };
  img.onerror = () => { img.hidden = true; $("#leg-fonte-quadro").textContent = "🖼️ sem vídeo ainda — escolha um no passo 1 para ver a sua gameplay aqui"; };
  img.src = src;
}
$("#leg-outro-quadro").addEventListener("click", () => {
  const ps = [0.15, 0.35, 0.55, 0.75, 0.9];
  quadroPos = ps[(ps.indexOf(quadroPos) + 1) % ps.length];
  if (fonteAtual === "link" && idYoutube($("#entrada-url").value) && quadroPos !== 0.35)
    toast("Com link do YouTube só dá para mostrar a capa — escolha um arquivo do PC para ver outras cenas.");
  atualizarQuadro(true);
});
let previaPalavra = 0;
lerTextoPrevia();   // Etapa 7: texto salvo da última vez
function desenharLegenda() {
  const tela = $("#leg-tela");
  if (!tela) return;
  const c = coletarConfig(), lg = c.legenda || {};
  const sel = platsAtuais();
  const z = { t: Math.max(...sel.map((x) => ZONAS[x].t)), b: Math.max(...sel.map((x) => ZONAS[x].b)), r: Math.max(...sel.map((x) => ZONAS[x].r)) };
  tela.querySelectorAll(".seguro").forEach((x) => x.remove());
  const nomeC = ((c.canal || {}).nome || "seucanal").replace(/\s+/g, "").toLowerCase();
  $("#sh-nome").textContent = "@" + nomeC;
  $("#sh-desc").textContent = "o título do corte aparece aqui " + (((c.canal || {}).hashtags || "#shorts").split(/[\s,]+/).filter(Boolean).slice(0, 2).join(" "));
  tela.classList.toggle("fundo-inteiro", (c.selecao || {}).layoutPadrao === "inteiro");
  if ($("#leg-ver-zonas").checked) [["top:0;left:0;right:0;height:" + z.t + "%", "topo coberto pelo app"],
   ["bottom:0;left:0;right:0;height:" + z.b + "%", "nome, descrição e música"],
   [`right:0;bottom:${z.b}%;width:${z.r}%;height:38%`, "botões"]].forEach(([css, txt]) => {
    const d = document.createElement("div"); d.className = "seguro"; d.style.cssText = css;
    d.innerHTML = `<span>${txt}</span>`; tela.appendChild(d);
  });
  if (abaAtual === "novo" && passoNovo === 4) atualizarQuadro(false);
  const cap = $("#leg-cap");
  cap.hidden = !lg.ativa;
  const H = tela.clientHeight || 533, esc = H / 1920;
  const n = Math.max(1, Math.min(5, Number(lg.palavrasPorVez) || 1));
  const ini = Math.floor(previaPalavra / n) * n;
  const grupo = FRASE_PREVIA.slice(ini, ini + n);
  const nivel = lg.emojisNivel || "sem";
  cap.innerHTML = grupo.map(([w, em], k) => {
    const falada = ini + k === previaPalavra;
    const t = lg.maiusculas ? w : w.charAt(0) + w.slice(1).toLowerCase();
    const emo = nivel === "muitos" || (nivel === "poucos" && ["😱", "💥"].includes(em)) ? em : "";
    const cor = falada && lg.corDestaque && lg.corDestaque !== "#FFFFFF" && n > 1 ? lg.corDestaque : lg.cor;
    return `<span class="w${falada && n > 1 ? " dz" : ""}" style="color:${cor}">${escapa(t)}${emo ? " " + emo : ""}</span>`;
  }).join(" ");
  const tam = (Number(lg.tamanho) || 96) * esc;
  const cont = Math.max(0, Number(lg.contorno) || 0) * esc;
  Object.assign(cap.style, {
    fontFamily: `'${lg.fonte || "Arial Black"}', 'Arial Black', sans-serif`, fontSize: tam + "px", fontWeight: 900,
    left: z.r + "%", right: z.r + "%", top: "", bottom: "", transform: "",
    background: lg.fundo ? hexRgba(lg.fundoCor || "#000000", (Number(lg.fundoOpacidade) || 60) / 100) : "transparent",
    padding: lg.fundo ? ".1em .3em" : "0", borderRadius: lg.fundo ? "6px" : "0",
    webkitTextStroke: !lg.fundo && cont ? `${Math.min(4, cont)}px ${lg.corContorno || "#000"}` : "0",
    paintOrder: "stroke fill",
    textShadow: [lg.brilho ? `0 0 ${tam / 4}px ${lg.cor}` : "", Number(lg.sombra) ? `${lg.sombra * esc * 2}px ${lg.sombra * esc * 2}px 0 rgba(0,0,0,.75)` : ""].filter(Boolean).join(",") || "none",
  });
  const aj = Number(lg.ajuste) || 0;
  $("#leg-ajuste-txt").textContent = aj ? (aj > 0 ? `+${aj}% (sobe)` : `${aj}% (desce)`) : "0 (padrão)";
  const pos = lg.posicao || "baixo";
  if (pos === "topo") cap.style.top = (z.t + 2 - aj) + "%";
  else if (pos === "centro") { cap.style.top = (50 - aj) + "%"; cap.style.transform = "translateY(-50%)"; }
  else cap.style.bottom = (z.b + 1 + aj) + "%";
  desenharMarca(c, z, pos);
  const topoTxt = $("#leg-topo-txt");
  topoTxt.hidden = !(c.textoTopo || {}).ativo;
  topoTxt.style.color = (c.textoTopo || {}).cor || "#FFE600";
  topoTxt.style.top = (pos === "topo" ? z.t + 2 - aj + 13 : Math.max(12, z.t + 1)) + "%";
  if (lg.idioma && lg.idioma !== "original") {
    const ing = '<span class="leg-en">wow it all blew up, let\'s go</span>';
    if (lg.idioma === "en") cap.innerHTML = '<span class="w" style="color:' + lg.cor + '">' + (lg.maiusculas ? "WOW IT ALL BLEW UP" : "Wow it all blew up") + "</span>";
    else cap.innerHTML += "<br>" + ing;
  }
  // aviso: a legenda bate em alguma zona coberta?
  requestAnimationFrame(() => {
    const r = cap.getBoundingClientRect(), t = tela.getBoundingClientRect();
    const topo = (r.top - t.top) / t.height * 100, base = (r.bottom - t.top) / t.height * 100;
    if (pos === "topo") topoTxt.style.top = (base + 1.5) + "%";   // o gancho desce para baixo da legenda
    const cobre = sel.filter((x) => topo < ZONAS[x].t || base > 100 - ZONAS[x].b).map((x) => PLATS[x].nome);
    $("#leg-nota").innerHTML = !lg.ativa ? "legenda desligada" : cobre.length
      ? `⚠ <b>${cobre.join(", ")}</b> cobre parte da legenda — use o ajuste fino`
      : `<span class="pos-ok">✓ legível em ${sel.map((x) => PLATS[x].nome).join(", ")}</span>`;
  });
  $("#leg-zonas").textContent = $("#leg-ver-zonas").checked ? "zonas em vermelho: " + sel.map((x) => PLATS[x].nome).join(" + ") : "";
}
function hexRgba(hex, a) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
  const n = m ? parseInt(m[1], 16) : 0;
  return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
}
F().addEventListener("input", (e) => { if (/^(legenda|textoTopo)\./.test(e.target.name || "")) { if (e.target.name !== "legenda.preset") $("#legenda-preset").value = "personalizado"; desenharLegenda(); renderPresetCards(); } });
F().addEventListener("change", (e) => {
  if (/^(legenda|textoTopo)\./.test(e.target.name || "")) { desenharLegenda(); renderPresetCards(); }
  if (e.target.name === "canal.formato") renderPlats();
});
setInterval(() => { if (abaAtual === "novo" && passoNovo === 4) { previaPalavra = (previaPalavra + 1) % FRASE_PREVIA.length; desenharLegenda(); } }, 650);
document.addEventListener("aba", (e) => { if (e.detail === "novo") { renderPlats(); renderPresetCards(); desenharLegenda(); } });

/* ═══════════════ Assistente-guia: ajuda de CADA aba, com tour que ilumina item por item ═══════════════ */
// cada passo: [seletor do que iluminar, título, explicação, passo do Novo vídeo (opcional)]
const GUIAS = {
  inicio: { intro: "O Início serve para deixar o app pronto. Faça os primeiros passos uma vez só.", passos: [
    ["#passos", "Primeiros passos", "Siga a lista de cima para baixo. Item com ✓ verde já está feito. Quando tudo ficar verde, o app está pronto para cortar."],
    [".inicio-novo", "Começar um vídeo", "Com os passos prontos, clique aqui para escolher a gravação do OBS ou colar um link do YouTube."],
    ["#rascunho-card", "Rascunho", "Se você parou no meio de um vídeo novo, ele fica guardado aqui. Clique em Continuar para voltar de onde parou."],
    [".rail-nav", "O menu", "Início = preparar · Novo vídeo = configurar o corte · Produção = acompanhar · Revisar = aprovar os momentos · Prontos = seus Shorts."],
  ] },
  novo: { intro: "Aqui você monta um corte novo em 6 passos. Pode parar no meio: vira rascunho.", passos: [
    ["#novo-passos", "Os 6 passos", "Vídeo → Trechos → Cortes → Legenda → Música → Publicação. Clique num passo para pular direto para ele."],
    ['#aba-novo .passo-p[data-p="1"]', "1 · Qual vídeo", "Escolha o arquivo do PC (gravação do OBS) ou cole o link do YouTube.", 1],
    ["#sec-perfil-video", "Perfil de jogo", "Qual jogo é esse vídeo. O app usa as palavras e os tipos de momento desse perfil.", 1],
    ["#qtd-videos", "Um ou vários", "No “Arquivo do meu PC” dá para escolher vários vídeos: o app corta um atrás do outro, ou junta tudo num compilado / resumo longo.", 1],
    ["#quem-edita", "Quem edita", "🤖 o app faz tudo sozinho, 👀 ele sugere e você aprova cada momento (recomendado), ou ✏️ você edita à mão no editor.", 1],
    ["#sec-inspiracao", "Vídeos de inspiração", "Cole um Short que você gosta: o app assiste sozinho (duração, ritmo, pausas, fala, cenas) e sugere ajustes.", 1],
    ["#sec-como-edicao", "Como eu quero a edição", "Escreva do seu jeito. O botão 💡 traz ideias da internet para esse jogo.", 1],
    ["#sec-selecao", "2 · Trechos", "Diz como o app escolhe os melhores momentos. Se não souber, deixe como está.", 2],
    ["#contexto-cards", "Antes do momento forte", "Quanto o corte mostra antes do pico: direto na ação, equilibrado ou com contexto.", 2],
    ["#sec-cortes", "3 · Cortes", "Onde vai postar (Shorts, TikTok, Reels) e quanto tempo cada corte tem.", 3],
    ["#layout-grade", "Layout", "Como o vídeo deitado vira em pé. Cada desenho mostra onde fica o jogo e onde fica você. Na dúvida: Automático.", 3],
    ["#sec-legenda", "4 · Legenda", "Escolha um estilo. A prévia do celular à direita mostra como fica.", 4],
    [".idioma-fala", "Idioma da fala", "Em que língua você fala. No Automático o app descobre sozinho.", 4],
    ["#leg-tela", "Prévia no celular", "Um celular do Shorts com uma cena do SEU vídeo no fundo. Escreva embaixo o texto que quer testar e use 🎲 para trocar a cena.", 4],
    ["#sec-musica", "5 · Música", "Música de fundo opcional. Ela abaixa sozinha quando você fala.", 5],
    ["#sec-pronto", "6 · Cortar", "Confira o resumo e clique em Cortar. O app leva você para a Produção.", 6],
  ] },
  producao: { intro: "Aqui você acompanha o corte acontecendo. Pode trocar de aba: ele continua.", passos: [
    ["#prod-vazio", "Nada rodando", "Quando você clicar em Cortar no Novo vídeo, o app traz você para cá."],
    ["#fluxo", "As etapas", "Cada bolinha é uma etapa (baixar, ouvir, achar momentos, cortar…). Acende quando começa e fica verde quando termina."],
    ["#video-hoje", "Execução atual", "Qual vídeo está sendo cortado e quantos Shorts já saíram."],
    ["#log", "Log ao vivo", "É o diário técnico do app. Só precisa olhar se der erro — e aí copie e me mande."],
    ["#status-geral", "Status", "Mostra se está parado, cortando ou esperando você revisar. Clique nele de qualquer aba para voltar aqui."],
  ] },
  candidatos: { intro: "Aqui você decide o que vira Short. Nada vai ao ar sem a sua aprovação.", passos: [
    ["#cand-projeto", "Qual vídeo", "Se você cortou mais de um vídeo, escolha aqui qual quer revisar."],
    ["#cand-filtro", "Filtro", "Mostre só os que faltam decidir, os aprovados ou os rejeitados."],
    ["#cand-grade", "Os momentos", "Clique num card para assistir. Teclas: A aprova · R rejeita · E ajusta · ← → passam para o próximo."],
    ["#cand-topn", "Aprovar de uma vez", "Aprova os melhores de uma vez, pela nota."],
  ] },
  historico: { intro: "Seus Shorts prontos para postar.", passos: [
    ["#hist-lista", "Seus Shorts", "Cada card é um Short pronto. Abra a pasta, assista, publique ou baixe a legenda (.srt)."],
    ["#btn-lixeira", "Lixeira", "O que você exclui vem para cá por 30 dias. Dá para desfazer."],
  ] },
  programacao: { intro: "A Agenda organiza o que cortar e o que publicar em cada dia.", passos: [
    ["#prog-cota", "Cota do dia", "Quantos Shorts ainda podem ser publicados hoje."],
    ["#fila-videos", "Vídeos para cortar", "Vídeos esperando a vez. O app corta um por vez."],
    ["#fila-posts", "Shorts para publicar", "Shorts prontos esperando o horário de subir para o YouTube."],
  ] },
  canal: { intro: "Quem é o seu canal: a IA usa isso para escolher os momentos e escrever os títulos.", passos: [
    ["#sec-perfil", "Perfil do canal", "Nicho, público e tom. Quanto mais claro, melhores os títulos."],
    ["#perfil-jogo .pj-topo", "Perfil de jogo", "Cada jogo tem o seu perfil. Para um jogo novo, clique em ＋ Novo perfil e escreva só o nome: o app busca o resto na internet."],
    ["#pj-tipos", "Tipos de momento", "Toque num tipo para mudar: ✗ não quero → ✓ quero → ⭐ quero muito. O app prioriza os ⭐."],
    ["#pj-gatilhos", "Palavras-gatilho", "Palavras que você fala jogando. Quando aparecem na sua fala, aquele trecho ganha ponto."],
    ["#pj-dur-presets", "Plataforma", "Escolha onde vai postar e o app usa a duração certa. Em ✏️ Personalizado você escolhe os segundos."],
    ['[data-campo-sug="nicho"]', "✨ Sugerir", "Clique em ✨ sugerir: o app procura na internet e as ideias aparecem logo embaixo. Clique numa ideia para pôr na caixa; clique de novo para tirar."],
    [".apr-como", "O que o app aprendeu", "Você revisa (A/R/E) → o app percebe padrões → você clica em Aplicar se concordar. Nada muda sozinho."],
    ["#apr-status", "Quanto já aprendeu", "Quantos cortes você já decidiu. Com 5 ou mais, as primeiras dicas aparecem aqui embaixo."],
    [".rodape-form .primario", "Salvar", "Mexeu em algo? Clique em Salvar configurações."],
    ["#btn-excluir-canal", "Excluir canal", "Apaga só as configurações deste canal (pede confirmação). Os Shorts continuam na pasta."],
  ] },
  programa: { intro: "Configurações técnicas do app. Na maioria dos casos, não precisa mexer.", passos: [
    ["#sec-sistema", "Checagem do sistema", "Mostra se as ferramentas (ffmpeg, IA, transcrição) estão funcionando. Tudo verde = tudo certo."],
    ["#sec-armazenamento", "Armazenamento", "Quanto espaço os vídeos estão ocupando e o botão para limpar os antigos."],
    ["#sec-ia", "Transcrição e IA", "Qual IA escreve os títulos e qual programa transforma a sua fala em texto."],
    ["#sec-avancado", "Avançado", "Pasta de trabalho, atualizações e outras opções técnicas. Mexa só se souber o que faz."],
    ["#btn-diagnostico", "Relatar problema", "Gera um arquivo .txt com o que aconteceu (sem senhas) para você me mandar."],
  ] },
};
function visivel(el) { return !!(el && el.offsetParent !== null && el.getBoundingClientRect().height > 0); }
function guiaDaAba() { return GUIAS[abaAtual] || GUIAS.inicio; }

function montarAssist() {
  const g = guiaDaAba();
  const vis = passosVisiveis();
  $("#coach-txt").textContent = `Ajuda desta aba: ${ABA_NOME[abaAtual] || "Início"}.`;
  $("#coach-barra").style.width = "100%";
  $("#gaveta-titulo").textContent = "Ajuda · " + (ABA_NOME[abaAtual] || "Início");
  $("#lista-assist").innerHTML = `<li class="guia-intro"><p>${escapa(g.intro)}</p>
      ${vis.length ? `<button type="button" class="primario mini-btn" data-tour="0">▶ Fazer o tour (${vis.length} passos)</button>`
        : '<span class="dica">Esta tela ainda está vazia — o tour aparece quando tiver algo nela.</span>'}</li>` +
    vis.map(({ p, i }, n) => `<li><span class="n">${n + 1}</span><div><b>${escapa(p[1])}</b><span>${escapa(p[2])}</span><br>
      <button type="button" class="link" data-tour="${i}">me mostra</button></div></li>`).join("");
}
$("#abrir-assistente").addEventListener("click", () => { $("#gaveta").hidden = false; montarAssist(); });
$("#fechar-gaveta").addEventListener("click", () => { $("#gaveta").hidden = true; fecharTour(); });
$("#lista-assist").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tour]");
  if (b) iniciarTour(Number(b.dataset.tour));
});

/* tour: escurece a tela, ilumina um item e mostra um balão com Voltar / Próximo */
let tourI = -1, realcado = null, holo = null, balao = null;
function posHolo() {
  if (!realcado || !holo) return;
  const r = realcado.getBoundingClientRect();
  Object.assign(holo.style, { left: (r.left - 6) + "px", top: (r.top - 6) + "px", width: (r.width + 12) + "px", height: (r.height + 12) + "px" });
  if (balao) {
    const bw = balao.offsetWidth, bh = balao.offsetHeight, vw = innerWidth, vh = innerHeight;
    let top = r.bottom + 14;
    if (top + bh > vh - 10) top = Math.max(10, r.top - bh - 14);           // sem espaço embaixo: vai para cima
    if (top < 10 || (r.height > vh * 0.6)) top = Math.min(vh - bh - 10, Math.max(10, r.top + 14));   // item enorme: balão por dentro
    const left = Math.min(vw - bw - 10, Math.max(10, r.left + r.width / 2 - bw / 2));
    Object.assign(balao.style, { left: left + "px", top: top + "px" });
  }
}
function realce(el) {
  tirarRealce();
  if (!el) return;
  realcado = el;
  holo = document.createElement("div");
  holo.className = "holofote";
  document.body.appendChild(holo);
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  posHolo();
  setTimeout(posHolo, 450);
}
function tirarRealce() { if (holo) holo.remove(); holo = null; realcado = null; }
function fecharTour() { tourI = -1; tirarRealce(); if (balao) balao.remove(); balao = null; }
function passosVisiveis() {
  // o item some quando a parte da tela está escondida (ex.: rascunho que não existe) — o tour pula ele
  return guiaDaAba().passos.map((p, i) => ({ p, i })).filter(({ p }) => p[3] || visivel($(p[0])));
}
function iniciarTour(i) { $("#gaveta").hidden = true; mostrarPassoTour(i, 1); }
function mostrarPassoTour(i, dir) {
  const todos = guiaDaAba().passos;
  while (i >= 0 && i < todos.length) {
    const p = todos[i];
    if (p[3] && abaAtual === "novo" && typeof irPassoNovo === "function") irPassoNovo(p[3], false);
    if (visivel($(p[0]))) break;
    i += dir;
  }
  if (i < 0 || i >= todos.length) return fecharTour();
  tourI = i;
  const p = todos[i];
  const vis = passosVisiveis().map((x) => x.i);
  const pos = vis.indexOf(i) + 1 || 1;
  if (!balao) { balao = document.createElement("div"); balao.className = "guia-balao"; balao.setAttribute("role", "dialog"); document.body.appendChild(balao); }
  const ultimo = vis[vis.length - 1] === i;
  balao.innerHTML = `<span class="guia-n">${pos} de ${vis.length}</span>
    <b>${escapa(p[1])}</b><p>${escapa(p[2])}</p>
    <div class="guia-acoes"><button type="button" class="link" data-g="fechar">fechar</button>
      ${pos > 1 ? '<button type="button" class="secundario" data-g="volta">← Voltar</button>' : ""}
      <button type="button" class="primario" data-g="${ultimo ? "fechar" : "vai"}">${ultimo ? "Entendi ✓" : "Próximo →"}</button></div>`;
  balao.classList.remove("entra"); void balao.offsetWidth; balao.classList.add("entra");
  realce($(p[0]));
  balao.querySelector('[data-g="vai"], [data-g="fechar"].primario')?.focus({ preventScroll: true });
}
document.addEventListener("click", (e) => {
  const b = e.target.closest(".guia-balao [data-g]");
  if (!b) return;
  if (b.dataset.g === "vai") mostrarPassoTour(tourI + 1, 1);
  else if (b.dataset.g === "volta") mostrarPassoTour(tourI - 1, -1);
  else fecharTour();
});
window.addEventListener("scroll", posHolo, { passive: true, capture: true });
window.addEventListener("resize", posHolo);
document.addEventListener("keydown", (e) => {
  if (tourI < 0) return;
  if (e.key === "ArrowRight") { e.preventDefault(); mostrarPassoTour(tourI + 1, 1); }
  if (e.key === "ArrowLeft") { e.preventDefault(); mostrarPassoTour(tourI - 1, -1); }
}, true);
document.addEventListener("aba", (e) => {
  fecharTour();
  if (!$("#gaveta").hidden) montarAssist(); else setTimeout(montarAssist, 50);
  // primeira visita a cada aba: o botão "Me guia" pisca para lembrar que existe ajuda
  const chave = "clutch.guiaVisto." + e.detail;
  const btn = $("#abrir-assistente");
  btn.classList.toggle("chamando", !localStorage.getItem(chave));
  localStorage.setItem(chave, "1");
});

const TUT = [
  ["🎮", "Bem-vindo ao Clutch Studio", "Você grava jogando. O app acha os melhores lances, corta em pé (9:16), põe legenda e música, e deixa tudo pronto para postar."],
  ["🧭", "Novo vídeo, em 6 passos", "Vídeo → Trechos → Cortes → Legenda → Música → Publicação. Pode parar no meio: vira rascunho e continua depois, no Início."],
  ["✅", "Você decide o que vai ao ar", "Em Revisar: A aprova, R rejeita, E ajusta, as setas ← → passam. Só sai o que você aprovou."],
  ["🧠", "Ele aprende com você", "Cada decisão vira dica em Meu canal → \"Aprendido com você\". Nada muda sozinho: você confere e aplica."],
  ["📺", "Produção: acompanhe o corte", "Depois de clicar em Cortar, a aba Produção mostra cada etapa acendendo. Pode trocar de aba: o corte continua."],
  ["✨", "Travou? Chame o Assistente", "Em qualquer aba, o botão \"Me guia\" explica aquela tela e faz um tour iluminando cada parte. Este tutorial fica no botão Tutorial."],
];
let tutI = 0;
function tut() {
  const t = TUT[tutI];
  $("#tut-etq").textContent = `${tutI + 1} de ${TUT.length}`;
  $("#tut-icone").textContent = t[0];
  $("#tut-t").textContent = t[1];
  $("#tut-p").textContent = t[2];
  $("#tut-b").innerHTML = TUT.map((_, i) => `<i class="${i === tutI ? "on" : ""}"></i>`).join("");
  $("#tut-prox").textContent = tutI === TUT.length - 1 ? "Começar" : "Próximo";
}
function abrirTutorial() { tutI = 0; tut(); $("#tutorial").hidden = false; $("#tut-prox").focus(); }
function fecharTut() { $("#tutorial").hidden = true; localStorage.setItem("clutch.tutorialVisto", "1"); }
$("#abrir-tutorial").addEventListener("click", abrirTutorial);
$("#tut-prox").addEventListener("click", () => { if (tutI < TUT.length - 1) { tutI++; tut(); } else fecharTut(); });
$("#tut-pular").addEventListener("click", fecharTut);
$("#tutorial").addEventListener("click", (e) => { if (e.target.id === "tutorial") fecharTut(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { if (!$("#tutorial").hidden) fecharTut(); $("#gaveta").hidden = true; fecharTour(); }
  if (!$("#tutorial").hidden && e.key === "ArrowRight") $("#tut-prox").click();
});
// primeira vez que abre um canal: mostra o tutorial sozinho
document.addEventListener("aba", () => {
  if (!localStorage.getItem("clutch.tutorialVisto") && !$("#tela-canal").hidden) { localStorage.setItem("clutch.tutorialVisto", "1"); setTimeout(abrirTutorial, 400); }
});


/* ═══════════════ Overhaul Etapa 6: o que o usuário pediu na prévia ═══════════════ */
function marcarSujo() { configSuja = true; F().dispatchEvent(new Event("change")); }
const campoF = (n) => F().elements[n];

/* ── passo 1: tipo do vídeo (gravação longa × clipes já editados) ── */
function renderEdicao() {
  const tipo = campoF("edicao.tipo").value || "longo";
  document.querySelectorAll("#edicao-tipo [data-tipo]").forEach((b) => b.classList.toggle("ativo", b.dataset.tipo === tipo));
  $("#edicao-clipes").hidden = tipo !== "clipes";
  campoF("edicao.clipes").value = "limpar";
  $("#edicao-clipes-dica").textContent = "Cada clipe vira um Short: o app tira o começo e o fim parados e coloca a legenda. Ele não procura momentos nem corta no meio.";
  const quem = window.quemEditor ? "editor" : (campoF("selecao.modo").value || "aprovar");
  document.querySelectorAll("#quem-edita [data-quem]").forEach((b) => b.classList.toggle("ativo", b.dataset.quem === quem));
  const bc = $("#btn-cortar-agora");
  if (bc && !bc.disabled) bc.textContent = window.quemEditor ? "✏️ Abrir no editor" : (fonteAtual === "arquivo" && qtdVideos === "varios" ? bc.textContent : "✂️ Cortar");
}
$("#quem-edita").addEventListener("click", (e) => {
  const b = e.target.closest("[data-quem]");
  if (!b || b.disabled) return;
  if (b.dataset.quem === "editor") {        // Etapa 9: não muda a config do canal — só este vídeo vai para o editor
    window.quemEditor = true; renderEdicao();
    return toast("Ao clicar em ✏️ Abrir no editor (último passo), o vídeo abre no editor. Se for um link, o app baixa sozinho antes.");
  }
  window.quemEditor = false;
  campoF("selecao.modo").value = b.dataset.quem;
  renderEdicao(); marcarSujo();
});
campoF("selecao.modo").addEventListener("change", renderEdicao);
$("#edicao-tipo").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tipo]");
  if (!b) return;
  campoF("edicao.tipo").value = b.dataset.tipo;
  renderEdicao(); marcarSujo();
});

/* ── passo 1: vídeos de referência ── */
function lerRefs() { try { return JSON.parse(campoF("edicao.referencias").value || "[]") || []; } catch (_) { return []; } }
function gravarRefs(lista) { campoF("edicao.referencias").value = JSON.stringify(lista); marcarSujo(); }
const refAssistindo = {};  // link → fase enquanto o app "assiste" (Etapa G: sozinho, em segundo plano)
const refTimers = {};
const linkValido = (u) => /^https?:\/\/(www\.|m\.)?(youtube\.com|youtu\.be)\//i.test(u || "");
function htmlMedido(r, i) {
  if (refAssistindo[r.url]) return `<div class="ref-medido carregando">👀 <b>assistindo…</b> ${escapa(refAssistindo[r.url])}
    <small>(sozinho, em segundo plano — pode continuar mexendo)</small></div>`;
  if (r.erroMedir) return `<div class="ref-medido erro">⚠ ${escapa(r.erroMedir)}</div>`;
  if (!r.medido) return "";
  const sug = (r.sugestoes || []).map((x, j) => `<div class="ref-sug">
      <span><b>${escapa(x.rotulo)}</b> <small>— ${escapa(x.explica || "")}</small></span>
      ${x.aplicar ? `<button type="button" class="mini-sug" data-aplicar-ref="${i}:${j}">${x.aplicado ? "✓ aplicado" : "Aplicar"}</button>` : ""}
    </div>`).join("");
  return `<div class="ref-medido">👀 <b>O app assistiu:</b> ${escapa(r.medido)}${r.titulo ? ` <small>(“${escapa(r.titulo)}”)</small>` : ""}
    ${r.primeiraFrase ? `<div class="ref-frase">🗣️ começa com: “${escapa(r.primeiraFrase)}”</div>` : ""}
    ${r.estilo ? `<div class="ref-frase">👁️ ${escapa(r.estilo)}</div>` : ""}
    ${r.grade ? `<img class="ref-grade" alt="cenas do vídeo" loading="lazy" src="/api/inspiracao/cenas?nome=${encodeURIComponent(r.grade)}">` : ""}
    ${sug ? `<div class="ref-sugs"><small class="ref-sug-tit">Sugestões — nada muda sem você clicar em Aplicar:</small>${sug}</div>` : ""}</div>`;
}
function renderRefs() {
  const refs = lerRefs();
  $("#refs-lista").innerHTML = refs.map((r, i) => `<div class="ref-linha" data-i="${i}">
      <div class="ref-campos">
        <input type="url" class="ref-url" value="${escapa(r.url || "")}" placeholder="https://youtube.com/shorts/…">
        <select class="ref-uso">
          <option value="estilo"${r.uso !== "usar" ? " selected" : ""}>aprender o estilo</option>
          <option value="usar"${r.uso === "usar" ? " selected" : ""}>cortar este vídeo também</option>
        </select>
        <button type="button" class="secundario ref-medir"${refAssistindo[r.url] ? " disabled" : ""} title="assistir de novo (ignora o que já foi visto)">👀 Assistir de novo</button>
        <button type="button" class="link perigo-link ref-tirar" title="tirar este link">✕</button>
      </div>
      ${htmlMedido(r, i)}
    </div>`).join("") || `<p class="dica" style="margin:0">Nenhum link ainda.</p>`;
  refs.forEach((r) => { if (linkValido(r.url) && !r.medido && !r.erroMedir && !refAssistindo[r.url]) assistirRef(r.url, false); });
}
/** começa (ou retoma) o "assistir" de um link e acompanha até terminar */
async function assistirRef(url, novo) {
  if (!linkValido(url) || refAssistindo[url]) return;
  refAssistindo[url] = "começando…";
  renderRefs();
  const x = await post("/api/inspiracao/assistir", { url, novo }).catch(() => ({ erro: "sem resposta do app" }));
  acompanharRef(url, x);
}
async function acompanharRef(url, x) {
  if (x && x.status === "assistindo") {
    refAssistindo[url] = x.fase || "assistindo…";
    const el = [...document.querySelectorAll("#refs-lista .ref-linha")].find((l) => l.querySelector(".ref-url").value.trim() === url);
    const box = el && el.querySelector(".ref-medido.carregando");
    if (box) box.innerHTML = `👀 <b>assistindo…</b> ${escapa(refAssistindo[url])} <small>(sozinho, em segundo plano — pode continuar mexendo)</small>`;
    else renderRefs();
    clearTimeout(refTimers[url]);
    refTimers[url] = setTimeout(async () => {
      const e = await getJson("/api/inspiracao/estado?url=" + encodeURIComponent(url)).catch(() => ({ status: "assistindo", fase: "sem resposta do app…" }));
      acompanharRef(url, e);
    }, 2000);
    return;
  }
  delete refAssistindo[url];
  const l = lerRefs();
  l.forEach((r) => {
    if (r.url !== url) return;
    if (!x || x.erro || x.status === "erro") { r.erroMedir = (x && (x.erro || "não consegui assistir")) || "sem resposta do app"; delete r.medido; return; }
    if (x.status !== "pronto") return;
    delete r.erroMedir;
    Object.assign(r, { medido: x.resumo, titulo: x.titulo || "", sugestoes: x.sugestoes || [], grade: x.grade || "",
                       primeiraFrase: x.primeiraFrase || "", estilo: (x.visto || {}).estilo || "" });
  });
  gravarRefs(l); renderRefs();
  if (x && x.status === "pronto") toast("👀 O app assistiu o vídeo de inspiração — veja as sugestões e aplique o que quiser.");
}
async function aplicarSugRef(i, j) {
  const l = lerRefs(), x = ((l[i] || {}).sugestoes || [])[j];
  if (!x || !x.aplicar) return;
  const ap = x.aplicar;
  if (ap.duracao) {
    if (!$("#pj-dmin")) return toast("Abra o perfil do jogo para mudar a duração.");
    $("#pj-dmin").value = ap.duracao[0]; $("#pj-dmax").value = ap.duracao[1];
    if (typeof presetClicado !== "undefined") presetClicado = "personalizado";
    if (typeof salvarPerfilJogo === "function") await salvarPerfilJogo(true);
    toast(`Duração dos cortes: ${ap.duracao[0]} a ${ap.duracao[1]} s (perfil do jogo).`);
  }
  if (ap.tirarSilencios) {
    const c = campoF("cortes.tirarSilencios");
    if (c) { c.checked = true; marcarSujo(); toast("Tirar silêncios ligado (passo Cortes)."); }
  }
  if (ap.legenda) {
    const c = campoF("legenda.ativa");
    if (c) { c.checked = true; c.dispatchEvent(new Event("change", { bubbles: true })); marcarSujo(); toast("Legenda ligada (passo Legenda)."); }
  }
  if (ap.textoTopo) {
    const c = campoF("textoTopo.ativo");
    if (c) { c.checked = true; c.dispatchEvent(new Event("change", { bubbles: true })); marcarSujo(); toast("Texto no topo ligado."); }
  }
  if (ap.descricao) {
    const ta = campoF("edicao.descricao");
    if (!ta.value.toLowerCase().includes(ap.descricao.toLowerCase()))
      ta.value = (ta.value.trim() ? ta.value.trim().replace(/[.,;]?$/, ", ") : "") + ap.descricao;
    marcarSujo(); toast("Acrescentado em “Como eu quero a edição”.");
  }
  x.aplicado = true; gravarRefs(l); renderRefs();
}
$("#refs-add").addEventListener("click", () => { const l = lerRefs(); l.push({ url: "", uso: "estilo" }); gravarRefs(l); renderRefs(); });
$("#refs-lista").addEventListener("input", (e) => {
  const linha = e.target.closest(".ref-linha");
  if (!linha) return;
  e.stopPropagation();
  const l = lerRefs(), i = Number(linha.dataset.i);
  const url = linha.querySelector(".ref-url").value.trim();
  const antes = l[i] || {};
  l[i] = url === antes.url ? { ...antes, uso: linha.querySelector(".ref-uso").value }
                           : { url, uso: linha.querySelector(".ref-uso").value };   // link novo: medida antiga não vale
  gravarRefs(l);
  if (url !== antes.url) {          // colou um link: o app começa a assistir sozinho (Etapa G)
    clearTimeout(refTimers["_digitando"]);
    refTimers["_digitando"] = setTimeout(() => { if (linkValido(url)) assistirRef(url, false); }, 1200);
  }
});
$("#refs-lista").addEventListener("change", (e) => { if (e.target.classList.contains("ref-uso")) e.target.dispatchEvent(new Event("input", { bubbles: true })); });
$("#refs-lista").addEventListener("click", (e) => {
  const m = e.target.closest(".ref-medir");
  if (m) { const r = lerRefs()[Number(m.closest(".ref-linha").dataset.i)] || {}; return linkValido(r.url) ? assistirRef(r.url, true) : toast("Cole um link do YouTube primeiro."); }
  const ap = e.target.closest("[data-aplicar-ref]");
  if (ap) { const [i, j] = ap.dataset.aplicarRef.split(":").map(Number); return aplicarSugRef(i, j); }
  const b = e.target.closest(".ref-tirar");
  if (!b) return;
  const l = lerRefs(); l.splice(Number(b.closest(".ref-linha").dataset.i), 1); gravarRefs(l); renderRefs();
});
async function enfileirarReferencias() {
  const refs = lerRefs();
  const usar = refs.filter((r) => r.uso === "usar" && /^https?:\/\//i.test(r.url || ""));
  if (!usar.length) return;
  let ok = 0;
  for (const r of usar) {
    const x = await post("/api/fila/adicionar", { url: r.url }).catch(() => ({ erro: "sem resposta" }));
    if (!x.erro) ok++;
  }
  gravarRefs(refs.filter((r) => !usar.includes(r)));   // já estão na fila: saem da lista
  renderRefs();
  await salvarConfig();
  toast(`${ok} vídeo(s) de inspiração foram para a fila (Agenda).`);
}

/* ── passo 1: sugestões para "como eu quero a edição" ── */
const SUG_EDICAO = ["começar direto na ação", "cortes rápidos, sem enrolar", "manter as minhas risadas e reações",
  "terminar no clímax", "mais engraçado do que épico", "títulos curtos e chamativos", "nada de tela de menu ou mapa"];
$("#edicao-sug").innerHTML = SUG_EDICAO.map((t) => `<button type="button" class="chip-sug" data-t="${escapa(t)}">＋ ${escapa(t)}</button>`).join("");
$("#edicao-sug").addEventListener("click", (e) => {
  const b = e.target.closest("[data-t]");
  if (!b) return;
  const ta = campoF("edicao.descricao");
  if (ta.value.toLowerCase().includes(b.dataset.t.toLowerCase())) return toast("Isso já está no texto.");
  ta.value = (ta.value.trim() ? ta.value.trim().replace(/[.,;]?$/, ", ") : "") + b.dataset.t;
  marcarSujo();
});

$("#btn-edicao-ideias").addEventListener("click", async () => {
  const bt = $("#btn-edicao-ideias"), info = $("#edicao-ideias-info");
  if (bt.classList.contains("carregando")) return;
  bt.classList.add("carregando"); bt.querySelector(".ms-txt").textContent = "procurando…";
  info.hidden = false; info.textContent = "⏳ a IA está pesquisando ideias de edição para esse jogo (uns 20–60 s)…";
  const inspiracoes = lerRefs().map((r) => r.medido).filter(Boolean);
  const r = await post("/api/edicao/ideias", { jogo: nomeJogoAtual(), inspiracoes }).catch(() => ({ erro: "sem resposta do app" }));
  bt.classList.remove("carregando"); bt.querySelector(".ms-txt").textContent = "mais ideias da internet";
  if (r.erro || !(r.ideias || []).length) { info.textContent = "⚠ " + (r.erro || "a IA não trouxe ideias — tente de novo"); return; }
  const box = $("#edicao-sug");
  box.querySelectorAll(".chip-sug.da-net").forEach((x) => x.remove());
  box.insertAdjacentHTML("afterbegin", r.ideias.map((t) => `<button type="button" class="chip-sug da-net" data-t="${escapa(t)}">💡 ${escapa(t)}</button>`).join(""));
  info.textContent = `💡 ${r.ideias.length} ideias da internet${nomeJogoAtual() ? " para " + nomeJogoAtual() : ""} — as com 💡 vieram agora.`;
});

/* ── passo 2: tipo de momento → pesos ── */
const PESOS_TIPO = {
  equilibrado: { texto: 1, audio: 1, rosto: 1, cena: 1, jogo: 1 },
  acao: { texto: 0.6, audio: 0.8, rosto: 0.6, cena: 1.6, jogo: 1.8 },
  falas: { texto: 1.6, audio: 1.5, rosto: 1.2, cena: 0.7, jogo: 0.6 },
};
function tipoMomentoAtual() {
  for (const [k, ps] of Object.entries(PESOS_TIPO))
    if (Object.entries(ps).every(([g, v]) => Math.abs((parseFloat(campoF("selecao.pesos." + g).value) || 0) - v) < 0.01)) return k;
  return "";
}
$("#tipo-momento").addEventListener("change", (e) => {
  const ps = PESOS_TIPO[e.target.value];
  if (!ps) return;
  Object.entries(ps).forEach(([g, v]) => { campoF("selecao.pesos." + g).value = v; });
  marcarSujo();
  $("#tipo-momento-dica").textContent = "✅ trocado (salva sozinho quando você clicar em Próximo)";
  renderTrechosCortes();
});

/* ═══ Etapa 6: Trechos e Cortes com cartões e prévias ═══ */
$("#tipo-momento-cards").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tm]");
  if (!b) return;
  $("#tipo-momento").value = b.dataset.tm;
  $("#tipo-momento").dispatchEvent(new Event("change"));
});
const CONTEXTOS = [1.5, 2.5, 4];
$("#contexto-cards").addEventListener("click", (e) => {
  const b = e.target.closest("[data-ctx]");
  if (!b) return;
  campoF("selecao.contextoAcao").value = b.dataset.ctx;
  marcarSujo(); renderTrechosCortes();
});

// mini-prévias desenhadas: g = jogo, r = rosto, t = tela/conteúdo, z = zoom, f = fundo desfocado
const LAYOUT_PREVIA = {
  auto: { nome: "✨ Automático", txt: "o app olha cada cena e escolhe sozinho (recomendado)", html: `<div class="lp-auto">?</div>` },
  centro: { nome: "Gameplay com zoom", txt: "a tela do jogo cheia, o zoom segue a ação", html: `<div class="lp g" style="inset:0"></div><div class="lp-mira"></div>` },
  inteiro: { nome: "Gameplay inteira", txt: "o jogo inteiro no meio, sem cortar nada, fundo desfocado", html: `<div class="lp f" style="inset:0"></div><div class="lp g" style="left:0;right:0;top:38%;height:24%"></div>` },
  dividido: { nome: "Jogo + zoom da ação", txt: "em cima o jogo inteiro, embaixo o zoom da ação", html: `<div class="lp g" style="left:0;right:0;top:0;height:34%"></div><div class="lp z" style="left:0;right:0;top:36%;bottom:0"></div>` },
  jogo: { nome: "Gameplay + webcam", txt: "o jogo em cima e a sua câmera embaixo", html: `<div class="lp g" style="left:0;right:0;top:0;height:62%"></div><div class="lp r" style="left:0;right:0;top:64%;bottom:0">🙂</div>` },
  foco: { nome: "Foco no rosto", txt: "só você, a câmera segue o seu rosto", html: `<div class="lp r grande" style="inset:0">🙂</div>` },
  duplo: { nome: "2 pessoas", txt: "duas pessoas, uma em cima da outra", html: `<div class="lp r" style="left:0;right:0;top:0;height:49%">🙂</div><div class="lp r" style="left:0;right:0;top:51%;bottom:0">😄</div>` },
  tela: { nome: "Tela + apresentador", txt: "a tela (slide, site) em cima e você embaixo", html: `<div class="lp t" style="left:0;right:0;top:0;height:58%"></div><div class="lp r" style="left:0;right:0;top:60%;bottom:0">🙂</div>` },
  react: { nome: "React", txt: "o vídeo que você assiste em cima e a sua reação embaixo", html: `<div class="lp t" style="left:0;right:0;top:0;height:50%">▶</div><div class="lp r" style="left:0;right:0;top:52%;bottom:0">😮</div>` },
};
$("#layout-grade").innerHTML = Object.entries(LAYOUT_PREVIA).map(([k, l]) =>
  `<button type="button" class="layout-op" data-layout="${k}" title="${escapa(l.txt)}">
     <span class="lp-celular">${l.html}</span><b>${escapa(l.nome)}</b></button>`).join("");
$("#layout-grade").addEventListener("click", (e) => {
  const b = e.target.closest("[data-layout]");
  if (!b) return;
  campoF("selecao.layoutPadrao").value = b.dataset.layout;
  marcarSujo(); renderTrechosCortes();
});

/* duração: mesmo valor do perfil do jogo (fica salvo no perfil, porque cada jogo tem o seu ritmo) */
function sincDuracao() {
  if (!$("#dur-min") || !$("#pj-dmin")) return;
  if (document.activeElement !== $("#dur-min")) $("#dur-min").value = $("#pj-dmin").value;
  if (document.activeElement !== $("#dur-max")) $("#dur-max").value = $("#pj-dmax").value;
  $("#dur-info").textContent = nomeJogoAtual() ? `· salvo no perfil de ${nomeJogoAtual()}` : "";
}
let durTimer = null;
["#dur-min", "#dur-max"].forEach((sel) => $(sel).addEventListener("input", (e) => {
  e.stopPropagation();
  clearTimeout(durTimer);
  durTimer = setTimeout(async () => {
    let a = parseInt($("#dur-min").value || "0", 10), b = parseInt($("#dur-max").value || "0", 10);
    if (!a || !b) return;
    if (b < a + 5) b = a + 5;
    $("#pj-dmin").value = a; $("#pj-dmax").value = b;
    if (typeof presetClicado !== "undefined") presetClicado = "";
    await salvarPerfilJogo(true);
    sincDuracao(); renderPlats();
  }, 700);
}));

function renderTrechosCortes() {
  const tm = $("#tipo-momento").value;
  document.querySelectorAll("#tipo-momento-cards [data-tm]").forEach((b) => b.classList.toggle("ativo", b.dataset.tm === tm));
  if (!tm) $("#tipo-momento-dica").textContent = "Hoje está num ajuste personalizado (feito no “O que o app aprendeu”). Clique num cartão para trocar.";
  const ctx = parseFloat(campoF("selecao.contextoAcao").value) || 2.5;
  const perto = CONTEXTOS.reduce((m, x) => Math.abs(x - ctx) < Math.abs(m - ctx) ? x : m, CONTEXTOS[0]);
  document.querySelectorAll("#contexto-cards [data-ctx]").forEach((b) => b.classList.toggle("ativo", Number(b.dataset.ctx) === perto));
  const lay = campoF("selecao.layoutPadrao").value || "auto";
  document.querySelectorAll("#layout-grade [data-layout]").forEach((b) => b.classList.toggle("ativo", b.dataset.layout === lay));
  const l = LAYOUT_PREVIA[lay] || LAYOUT_PREVIA.auto;
  $("#layout-dica").innerHTML = `<b>${escapa(l.nome)}:</b> ${escapa(l.txt)}.` +
    (lay === "auto" ? "" : " Vale para todos os cortes; na revisão (✎ Ajustar) dá para trocar um corte só.") +
    ((lay === "tela" || lay === "react") ? " Se o app não achar a tela/vídeo na imagem, ele volta para o automático." : "");
  sincDuracao();
}

/* ── passo 5: música do PC ── */
$("#btn-musica-arquivo").addEventListener("click", () => abrirNavegador(navPastaMusica, "audio"));
async function importarMusica(caminho) {
  navPastaMusica = caminho.replace(/[\\/][^\\/]*$/, "");
  toast("copiando a música…");
  const r = await post("/api/musica/importar", { caminho }).catch(() => ({ erro: "o app não respondeu" }));
  if (r.erro) return toast(r.erro);
  campoF("musica.escolha").value = "fixa";
  campoF("musica.arquivo").value = r.nome;
  musicasDados = r.lista;
  renderMusicas();
  marcarSujo();
  toast(`Música “${r.nome}” pronta e escolhida para todos os Shorts.`);
}

/* ── Meu canal: Tom em chips ── */
const TONS = ["zoeira", "reações exageradas", "épico", "engraçado", "competitivo", "relaxado", "caótico", "sarcástico", "informativo", "didático"];
const SEP = { hashtags: /\s+/, padrao: /\s*[,;]\s*/ };
function listaDoCampo(nome, hashtags) {
  return String(campoF(nome).value || "").split(hashtags ? SEP.hashtags : SEP.padrao).map((x) => x.trim()).filter(Boolean);
}
function gravarLista(nome, lista, hashtags) { campoF(nome).value = lista.join(hashtags ? " " : ", "); marcarSujo(); }
const temItem = (lista, x) => lista.some((y) => y.toLowerCase() === x.toLowerCase());
function alternarItem(nome, item, hashtags) {
  let l = listaDoCampo(nome, hashtags);
  l = temItem(l, item) ? l.filter((y) => y.toLowerCase() !== item.toLowerCase()) : l.concat(item);
  gravarLista(nome, l, hashtags);
}
function renderTom() { renderPainelSug("tom"); }

/* ── Meu canal: "✨ sugerir" — as ideias aparecem embaixo de cada campo ── */
// frase: o campo guarda UMA frase (clicar troca); lista: o campo guarda vários itens (clicar põe/tira)
const SUG_CAMPOS = {
  nicho: { campo: "canal.nicho", rotulo: "Nicho", frase: true },
  publico: { campo: "canal.publico", rotulo: "Público", frase: true },
  tom: { campo: "canal.tom", rotulo: "Tom", rapidos: TONS },
  linguagem: { campo: "canal.linguagem", rotulo: "Linguagem" },
  temas: { campo: "canal.temas", rotulo: "Temas recorrentes" },
  hashtags: { campo: "canal.hashtags", rotulo: "Hashtags", hashtags: true },
  palavras: { campo: "canal.palavrasOuro", rotulo: "Palavras de ouro" },
};
let sugCanal = {};        // {campo: [..]} do jogo atual
let sugJogo = "";
const sugMin = {};        // painéis minimizados
const sugInfo = {};       // {campo: "texto de status"}
function nomeJogoAtual() {
  if (typeof perfilJogo !== "undefined" && perfilJogo && perfilJogo.nome) return perfilJogo.nome;
  const sel = $("#sel-jogo");
  return sel && sel.selectedOptions[0] ? sel.selectedOptions[0].textContent.trim() : "";
}
// vírgula e ponto e vírgula separam os itens no campo: dentro de um item viram espaço (senão o item "quebra")
const limparItem = (x, d) => d.frase ? String(x).trim() : String(x).replace(/[,;]+/g, " ").replace(/\s+/g, " ").trim();
function itensSug(k) {
  const d = SUG_CAMPOS[k];
  const l = (sugCanal[k] || []).map((x) => limparItem(x, d));
  (d.rapidos || []).forEach((x) => { if (!temItem(l, x)) l.push(x); });
  return l;
}
function estaNoCampo(k, x) {
  const d = SUG_CAMPOS[k];
  if (d.frase) return String(campoF(d.campo).value || "").trim().toLowerCase() === x.toLowerCase();
  return temItem(listaDoCampo(d.campo, d.hashtags), x);
}
function renderPainelSug(k) {
  const painel = document.querySelector(`[data-painel="${k}"]`);
  if (!painel) return;
  const d = SUG_CAMPOS[k];
  const l = itensSug(k);
  if (!l.length && !sugInfo[k]) { painel.hidden = true; return; }
  painel.hidden = false;
  const min = !!sugMin[k];
  const usados = l.filter((x) => estaNoCampo(k, x)).length;
  painel.classList.toggle("minimizado", min);
  painel.innerHTML = `<div class="sug-cab">
      <button type="button" class="sug-min" data-sug-min="${k}" aria-expanded="${!min}">${min ? "▸" : "▾"} Sugestões${sugJogo ? " · " + escapa(sugJogo) : ""}
        <span class="sug-cont">${usados ? `${usados} na caixa` : ""}</span></button>
      <span class="respiro"></span>
      ${min || d.frase || !l.length ? "" : `<button type="button" class="link" data-sug-todas="${k}">usar todas</button>
        <button type="button" class="link" data-sug-tirar="${k}">retirar todas</button>`}
      ${sugCanal[k] ? `<button type="button" class="link" data-sug-novo="${k}" title="pesquisar de novo na internet">↻</button>` : ""}
    </div>
    ${min ? "" : `${sugInfo[k] ? `<p class="sug-info">${sugInfo[k]}</p>` : ""}
      ${d.frase && l.length ? '<p class="sug-info">Clique em uma para usar (troca o que está escrito).</p>' : ""}
      <div class="chips-sug">${l.map((x) => {
        const on = estaNoCampo(k, x);
        return `<button type="button" class="chip-sug${on ? " on" : ""}" aria-pressed="${on}" data-sug-campo="${k}" data-sug="${escapa(x)}">${on ? "✓ " : ""}${escapa(x)}</button>`;
      }).join("")}</div>`}`;
}
function renderSugCanal() { Object.keys(SUG_CAMPOS).forEach(renderPainelSug); }

async function buscarSugestoes(k, novo, botao) {
  const jogo = nomeJogoAtual();
  if (!jogo) return toast("Escolha o perfil de jogo primeiro (no topo desta tela).");
  if (sugJogo !== jogo) { sugCanal = {}; sugJogo = jogo; }
  if (botao) { botao.disabled = true; botao.classList.add("carregando"); botao.querySelector(".ms-txt").textContent = "procurando…"; }
  sugMin[k] = false;
  sugInfo[k] = `<span class="spin" aria-hidden="true"></span> procurando na internet o que funciona em Shorts de <b>${escapa(jogo)}</b>… (até 1–2 min)`;
  renderPainelSug(k);
  const r = await post("/api/canal/sugestoes", { jogo, campos: [k], novo: !!novo }).catch(() => ({ erro: "o app não respondeu" }));
  if (botao) { botao.disabled = false; botao.classList.remove("carregando"); botao.querySelector(".ms-txt").textContent = "sugerir"; }
  if (r.erro) { sugInfo[k] = "⚠ " + escapa(r.erro); renderPainelSug(k); return; }
  sugCanal[k] = (r.sugestoes || {})[k] || [];
  sugInfo[k] = !sugCanal[k].length ? "⚠ a IA não devolveu sugestões — clique em ↻ para tentar de novo"
    : r.internet === false ? "⚠ <b>sem internet</b>: vieram só do que a IA já sabe — confira antes de usar" : "";
  renderPainelSug(k);
  if (botao) { botao.classList.add("feito"); setTimeout(() => botao.classList.remove("feito"), 900); }
}
document.querySelectorAll("[data-sugerir]").forEach((b) => b.addEventListener("click", (e) => {
  e.preventDefault();
  b.classList.remove("clicou"); void b.offsetWidth; b.classList.add("clicou");   // animação de confirmação do clique
  buscarSugestoes(b.dataset.sugerir, false, b);
}));
document.addEventListener("click", (e) => {
  const b = e.target.closest(".sug-painel button");
  if (!b) return;
  e.preventDefault();
  if (b.dataset.sugMin) { sugMin[b.dataset.sugMin] = !sugMin[b.dataset.sugMin]; renderPainelSug(b.dataset.sugMin); return; }
  if (b.dataset.sugNovo) { const k = b.dataset.sugNovo; buscarSugestoes(k, true, document.querySelector(`[data-sugerir="${k}"]`)); return; }
  const k = b.dataset.sugCampo || b.dataset.sugTodas || b.dataset.sugTirar;
  const d = SUG_CAMPOS[k];
  if (!d) return;
  if (b.dataset.sug) {
    if (d.frase) { const el = campoF(d.campo); el.value = estaNoCampo(k, b.dataset.sug) ? "" : b.dataset.sug; marcarSujo(); }
    else alternarItem(d.campo, b.dataset.sug, d.hashtags);
  } else {
    let l = listaDoCampo(d.campo, d.hashtags);
    const sug = itensSug(k);
    if (b.dataset.sugTodas) sug.forEach((x) => { if (!temItem(l, x)) l.push(x); });
    else l = l.filter((y) => !temItem(sug, y));
    gravarLista(d.campo, l, d.hashtags);
  }
  renderPainelSug(k);
  // mostra onde a sugestão foi parar: a caixa do campo pisca
  const el = campoF(d.campo);
  el.classList.remove("recebeu"); void el.offsetWidth; el.classList.add("recebeu");
});
// escreveu ou apagou à mão: os destaques acompanham
Object.entries(SUG_CAMPOS).forEach(([k, d]) => campoF(d.campo).addEventListener("input", () => renderPainelSug(k)));
// trocou o jogo: o Tom volta ao zero e as sugestões do jogo anterior somem
/* Etapa 8: "Rádio do GTA" só aparece quando o jogo do perfil é GTA */
function ehGta() { return /gta|grand theft/i.test(((typeof perfilJogo !== "undefined" && perfilJogo) ? (perfilJogo.id || "") + " " + (perfilJogo.nome || "") : "") || nomeJogoAtual()); }
function renderRadio() {
  const gta = ehGta();
  ["#musica-radio-dica", "#radio-bloco", "#radio-dica"].forEach((x) => { if ($(x)) $(x).hidden = !gta; });
  const r = campoF("audio.radio");
  if (!gta && r && r.value && r.value !== "normal") { r.value = "normal"; marcarSujo(); }
}
document.addEventListener("perfil-trocado", () => setTimeout(renderRadio, 300));
document.addEventListener("perfil-trocado", () => {
  campoF("canal.tom").value = "";
  sugCanal = {}; sugJogo = "";
  Object.keys(sugInfo).forEach((k) => delete sugInfo[k]);
  renderSugCanal();
});

/* ── Aprendido com você (Início + Meu canal) ── */
async function renderAprendido() {
  const r = await getJson("/api/aprendizado/resumo").catch(() => null);
  const itens = (r && r.itens) || [];
  const st = $("#apr-status");
  if (st && r) {
    const dec = r.decididos || 0, minimo = r.minimo || 5;
    const pct = Math.min(100, Math.round((dec / minimo) * 100));
    st.innerHTML = `<div><b>Você já decidiu ${dec} corte${dec === 1 ? "" : "s"}</b>
      <span class="dica">· ${r.aprovados || 0} aprovados · ${r.rejeitados || 0} rejeitados · ${r.ajustes || 0} ajustes</span></div>
      ${dec < minimo ? `<div class="apr-barra" role="progressbar" aria-valuemin="0" aria-valuemax="${minimo}" aria-valuenow="${dec}"><i style="width:${Math.max(4, pct)}%"></i></div>` : ""}`;
  }
  document.querySelectorAll("[data-aprendido]").forEach((el) => {
    el.innerHTML = itens.length ? itens.map((it, i) => `<div class="aprendido-item">
        <div class="apr-percebi"><span class="apr-rot">O app percebeu</span><div>${it.texto}</div><span class="dica">${escapa(it.detalhe || "")}</span></div>
        <div class="apr-muda"><span class="apr-rot">Se você aplicar</span><div>${escapa(it.muda || "")}</div></div>
        ${it.aplicar ? `<button type="button" class="primario mini-btn" data-aplicar="${i}">Aplicar</button>` : '<span class="dica">só aviso</span>'}
      </div>`).join("") : `<p class="apr-vazio">${escapa((r && r.motivo) || "Nada aprendido ainda.")}</p>`;
  });
  window._aprendidoItens = itens;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-aplicar]");
  if (b) {
    const it = (window._aprendidoItens || [])[Number(b.dataset.aplicar)];
    if (!it || !it.aplicar) return;
    const a = it.aplicar;
    if (a.tipo) {
      const t = ((perfilJogo || {}).tipos || []).find((x) => x.id === a.tipo);
      if (t) { t.nivel = a.nivel; renderTiposJogo(); await salvarPerfilJogo(true); toast(`“${t.rotulo}” agora é ${["✗ não quero", "✓ quero", "⭐ quero muito"][a.nivel]} ✅`); }
    } else if (a.duracao) {
      $("#pj-dmin").value = a.duracao[0]; $("#pj-dmax").value = a.duracao[1];
      salvarPerfilJogo(true);
      toast(`Duração dos cortes deste jogo: ${a.duracao[0]}–${a.duracao[1]} s ✅`);
    } else {
      if (a.contextoAcao != null) campoF("selecao.contextoAcao").value = a.contextoAcao;
      if (a.pesos) Object.entries(a.pesos).forEach(([g, v]) => { const el = campoF("selecao.pesos." + g); if (el) el.value = v; });
      if (await salvarConfig()) toast("Aplicado e salvo ✅ (vale para os próximos vídeos)");
    }
    b.disabled = true; b.textContent = "✓ aplicado";
    return;
  }
  const esq = e.target.closest("[data-esquecer]");
  if (esq) {
    if (!cliqueConfirmado(esq)) return;
    const r = await post("/api/aprendizado/esquecer", {});
    if (r.erro) return toast(r.erro);
    toast("Pronto: o app esqueceu o histórico (guardei uma cópia .bak).");
    renderAprendido();
  }
});
document.addEventListener("aba", (e) => { if (e.detail === "inicio" || e.detail === "canal") renderAprendido().catch(() => {}); });

/* depois que a config do canal é carregada */
window.depoisDePreencher = function () {
  setTimeout(renderTrechosCortes, 0);
  setTimeout(renderRadio, 400);
  renderEdicao(); renderRefs(); renderTom(); renderSugCanal();
  $("#tipo-momento").value = tipoMomentoAtual();
  renderAprendido().catch(() => {});
};


/* ═══════════════ Marca d'água (prévia no celular do passo 4; mesmas regras do studio/marca.py) ═══════════════ */
function desenharMarca(c, z, posLeg) {
  const el = $("#leg-marca");
  if (!el) return;
  const m = c.marca || {};
  el.hidden = !m.ativa;
  if (!m.ativa) return;
  const nome = String((c.canal || {}).nome || "").replace(/\s+/g, "").toLowerCase();
  const texto = String(m.texto || "").trim() || (nome ? "@" + nome : "@seucanal");
  let p = ["te", "td", "be", "bd"].includes(m.posicao) ? m.posicao : "te";
  const ladoLeg = (c.legenda || {}).ativa ? { topo: "t", baixo: "b" }[posLeg] : null;
  const trocou = ladoLeg && p[0] === ladoLeg;
  if (trocou) p = (p[0] === "t" ? "b" : "t") + p[1];
  const H = $("#leg-tela").clientHeight || 533, esc = H / 1920;
  const tam = Number(m.tamanho) || 16, op = (Number(m.opacidade) || 70) / 100;
  Object.assign(el.style, { top: "", bottom: "", left: "", right: "", opacity: op });
  const lado = 5.5, topo = Math.max(14, z.t + 1), baixo = Math.max(22, z.b + 1);
  el.style[p[0] === "t" ? "top" : "bottom"] = (p[0] === "t" ? topo : baixo) + "%";
  el.style[p[1] === "e" ? "left" : "right"] = (p[1] === "d" && p[0] === "b" ? Math.max(lado, z.r + 3) : lado) + "%";
  if (m.logo) {
    el.innerHTML = `<span class="leg-marca-logo" style="width:${tam * 3}px">LOGO</span>`;
    el.style.fontSize = "10px";
  } else {
    el.textContent = texto;
    el.style.fontSize = Math.max(7, tam * 2.6 * esc) + "px";
  }
  $("#marca-dica").textContent = (trocou ? "A marca foi para o " + (p[0] === "t" ? "topo" : "rodapé") + " porque a legenda está do outro lado escolhido. " : "")
    + (m.logo ? "Usando o logo: " + m.logo.split(/[\\/]/).pop() : "Usando o texto: " + texto);
}
