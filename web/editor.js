/* Clutch Studio — editor manual fácil (para quem nunca editou). Sem framework; usa $, post, getJson, toast e escapa
   do app.js e o núcleo de edição window.Edicao (web/edicao.js — portado do FilmCraft, MIT OR Apache-2.0).
   Referências de facilidade: CapCut / Clipchamp / Descript (barra que muda com o que está escolhido, modo Simples e
   Avançado, guia de 3 passos, receitas prontas, palavras simples, filtros com miniatura do SEU vídeo, prévia
   animada das transições, dicas no primeiro uso, desfazer sempre à vista, salva sozinho).
   O que se edita é um EDL (lista de edição) com os tempos do vídeo ORIGINAL; a prévia toca um proxy leve (540p)
   e o servidor (studio/editor.py) renderiza o final com o ffmpeg em qualidade cheia (decodifica e grava na GPU). */
(() => {
  "use strict";
  const E = window.Edicao;
  const ED = { eid: "", s: null, edl: null, hist: [], fut: [], sel: 0, selTipo: "clipe", selK: -1, playing: false,
               outT: 0, ci: 0, pps: 60, pulando: false, timerSalvar: null, timerEstado: null, aba: "clipe", velL: 1,
               modo: localStorage.getItem("edModo") || "simples", ferramenta: "normal", ima: true,
               falaSel: null, busca: "", buscaI: -1, ws: [], wsAtual: -1, exportou: false };
  const VEL_SIMPLES = [0.5, 1, 1.5, 2];
  const VEL_AVANCADO = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4];
  const INTERP_NOME = { linear: "reto", segurar: "pular (parado)", bezier: "suave", auto: "automático",
                        continuo: "suave contínuo", entrar: "suave na chegada", sair: "suave na saída" };
  const n2 = (x) => Math.round(x * 100) / 100;
  const fmt = (t) => { t = Math.max(0, t); const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s < 10 ? "0" : ""}${s.toFixed(1)}`; };
  const avancado = () => ED.modo === "avancado";
  const fps = () => (ED.s && ED.s.fps) || 30;
  const lim = () => ({ inicio: ED.s.offset, fim: ED.s.fimProxy, minDur: 0.1 });

  /* ───────── tempo: vídeo final × vídeo original ───────── */
  const durC = (c) => E.durC(c);
  const total = () => E.total(ED.edl.clipes);
  const inicioC = (i) => E.inicioC(ED.edl.clipes, i);
  function outParaSrc(t) {
    const cs = ED.edl.clipes;
    let acc = 0;
    for (let i = 0; i < cs.length; i++) {
      const d = durC(cs[i]);
      if (t < acc + d || i === cs.length - 1) return { i, src: Math.min(cs[i].fim, cs[i].ini + Math.max(0, t - acc) * cs[i].vel), local: Math.max(0, t - acc) };
      acc += d;
    }
    return { i: 0, src: cs[0].ini, local: 0 };
  }
  function normalizar(edl) {     // EDLs antigos não têm animação/cor/transição/vinheta
    edl.clipes.forEach((c) => {
      c.zooms = c.zooms || [];
      c.anim = c.anim && Array.isArray(c.anim.zoom) ? c.anim : { zoom: [] };
      c.cor = Object.assign({ look: "", forca: 100, contraste: 0, sat: 100, vib: 0 }, c.cor || {});
      c.trans = Object.assign({ tipo: "", d: 0.5 }, c.trans || {});
    });
    edl.textos = edl.textos || []; edl.sfx = edl.sfx || [];
    edl.legenda = edl.legenda || { ativa: false, palavras: {} };
    edl.legenda.palavras = edl.legenda.palavras || {};
    edl.musica = edl.musica || { nome: "", vol: 25 };
    edl.vinheta = edl.vinheta || 0;
    return edl;
  }
  const corNeutra = (c) => !c || (!c.look && !Number(c.contraste) && Number(c.sat ?? 100) === 100 && !Number(c.vib));
  /** palavras na hora do vídeo final (regra do meio da palavra, FilmCraft), com as correções do usuário */
  function palavrasSeq(comApagadas) {
    const ed = ED.edl.legenda.palavras || {};
    return E.palavrasDaSequencia(ED.edl.clipes, ED.s.palavras || [])
      .map((w) => ({ ...w, text: String(ed[w.index] ?? w.text).trim() }))
      .filter((w) => comApagadas || w.text);
  }

  /* ───────── desfazer / salvar ───────── */
  function guardar() { ED.hist.push(JSON.stringify(ED.edl)); if (ED.hist.length > 150) ED.hist.shift(); ED.fut = []; }
  function mudar(fn, semHist) {
    if (!semHist) guardar();
    fn();
    ED.sel = Math.max(0, Math.min(ED.sel, ED.edl.clipes.length - 1));
    renderTudo();
    agendarSalvar();
  }
  function desfazer() {
    if (!ED.hist.length) return toast("Nada para desfazer.");
    ED.fut.push(JSON.stringify(ED.edl)); ED.edl = normalizar(JSON.parse(ED.hist.pop())); limitarSel(); renderTudo(); agendarSalvar();
    toast("↶ Desfeito.");
  }
  function refazer() {
    if (!ED.fut.length) return toast("Nada para refazer.");
    ED.hist.push(JSON.stringify(ED.edl)); ED.edl = normalizar(JSON.parse(ED.fut.pop())); limitarSel(); renderTudo(); agendarSalvar();
  }
  function limitarSel() {
    ED.sel = Math.max(0, Math.min(ED.sel, ED.edl.clipes.length - 1));
    if (ED.selTipo === "texto" && !ED.edl.textos[ED.selK]) ED.selTipo = "clipe";
    if (ED.selTipo === "sfx" && !ED.edl.sfx[ED.selK]) ED.selTipo = "clipe";
    buscar(Math.min(ED.outT, total() - 0.05));
  }
  function agendarSalvar() {
    $("#ed-salvo").textContent = "salvando…";
    clearTimeout(ED.timerSalvar);
    ED.timerSalvar = setTimeout(async () => {
      const r = await post("/api/editor/salvar", { eid: ED.eid, edl: ED.edl }).catch(() => ({ erro: "sem resposta" }));
      $("#ed-salvo").textContent = r.erro ? "⚠ não salvou" : "✓ salvo sozinho";
    }, 900);
  }

  /* ───────── tela ───────── */
  function montar() {
    if ($("#editor")) return;
    const el = document.createElement("section");
    el.id = "editor";
    el.hidden = true;
    el.innerHTML = `
      <header class="ed-topo">
        <b class="ed-titulo">✏️ Editor</b><span class="ed-nome" id="ed-nome"></span>
        <button type="button" class="ed-ic ed-desf" id="ed-desfazer" title="desfazer (Ctrl+Z)">↶ Desfazer</button>
        <button type="button" class="ed-ic" id="ed-refazer" title="refazer (Ctrl+Shift+Z)">↷</button>
        <select id="ed-formato" title="formato do vídeo final">
          <option value="9:16">📱 9:16 recortado (Shorts)</option>
          <option value="inteiro">📱 9:16 com o vídeo inteiro</option>
          <option value="16:9">🖥️ 16:9 deitado</option>
        </select>
        <div class="ed-modo" id="ed-modo" title="Simples mostra só o essencial; Avançado mostra todas as ferramentas">
          <button type="button" data-modo="simples">Simples</button><button type="button" data-modo="avancado">Avançado</button></div>
        <div class="ed-rec-wrap"><button type="button" class="secundario" id="ed-receitas-bt" title="edições prontas, com 1 clique">🪄 Receitas</button>
          <div class="ed-receitas" id="ed-receitas" hidden></div></div>
        <span class="ed-salvo" id="ed-salvo"></span>
        <span class="respiro"></span>
        <span class="ed-exp-status" id="ed-exp-status"></span>
        <button type="button" class="primario" id="ed-exportar">⬇ Exportar vídeo</button>
        <button type="button" class="ed-ic" id="ed-fechar" title="fechar (Esc) — fica tudo salvo">✕</button>
      </header>
      <div class="ed-guia" id="ed-guia" hidden></div>
      <div class="ed-carregando" id="ed-carregando"><div class="ed-spin"></div><p id="ed-carregando-txt">preparando a prévia…</p>
        <div class="ed-barra"><i id="ed-carregando-barra"></i></div></div>
      <div class="ed-meio" id="ed-meio" hidden>
        <div class="ed-previa">
          <div class="ed-tela" id="ed-tela">
            <div class="ed-vwrap" id="ed-vwrap"><video id="ed-video" preload="auto" playsinline></video><canvas id="ed-gl" class="ed-gl" hidden></canvas></div>
            <canvas class="ed-vinheta" id="ed-vinheta" hidden></canvas>
            <div class="ed-textos" id="ed-textos"></div>
            <div class="ed-leg" id="ed-leg"></div>
            <div class="ed-fade" id="ed-fade"></div>
          </div>
          <div class="ed-transporte">
            <button type="button" class="ed-ic" id="ed-ini" title="começo (Home)">⏮</button>
            <button type="button" class="ed-ic" id="ed-voltar1" title="voltar 1 s (J)">⏪</button>
            <button type="button" class="ed-play" id="ed-play" title="tocar / pausar (Espaço)">▶</button>
            <button type="button" class="ed-ic" id="ed-avancar1" title="avançar 1 s">⏩</button>
            <span class="ed-tempo" id="ed-tempo">0:00.0 / 0:00.0</span>
          </div>
          <p class="ed-dica-tela" id="ed-dica-tela"></p>
        </div>
        <aside class="ed-lado">
          <nav class="ed-abas" id="ed-abas"></nav>
          <div class="ed-painel" id="ed-painel"></div>
        </aside>
      </div>
      <div class="ed-tl-zona" id="ed-tl-zona" hidden>
        <div class="ed-tl-barra" id="ed-ferr"></div>
        <div class="ed-tl" id="ed-tl"><div class="ed-tl-in" id="ed-tl-in">
          <div class="ed-regua" id="ed-regua"></div>
          <div class="ed-trilha ed-tr-clipes" id="ed-tr-clipes"></div>
          <div class="ed-trilha ed-tr-textos" id="ed-tr-textos"></div>
          <div class="ed-trilha ed-tr-sfx" id="ed-tr-sfx"></div>
          <div class="ed-cursor" id="ed-cursor"></div>
          <div class="ed-ima-linha" id="ed-ima-linha" hidden></div>
        </div></div>
      </div>
      <div class="ed-modal-trans" id="ed-modal-trans" hidden><div class="ed-mt-caixa">
        <p id="ed-mt-txt">fazendo a prévia…</p><video id="ed-mt-video" muted loop playsinline></video>
        <button type="button" class="secundario" id="ed-mt-fechar">Fechar</button></div></div>`;
    document.body.appendChild(el);
    ligar();
  }

  function ligar() {
    const v = $("#ed-video");
    $("#ed-fechar").onclick = fechar;
    $("#ed-desfazer").onclick = desfazer;
    $("#ed-refazer").onclick = refazer;
    $("#ed-formato").onchange = (e) => mudar(() => { ED.edl.formato = e.target.value; });
    $("#ed-exportar").onclick = exportar;
    $("#ed-play").onclick = alternarPlay;
    $("#ed-ini").onclick = () => buscar(0);
    $("#ed-voltar1").onclick = () => buscar(ED.outT - 1);
    $("#ed-avancar1").onclick = () => buscar(ED.outT + 1);
    $("#ed-modo").onclick = (e) => {
      const b = e.target.closest("[data-modo]");
      if (!b) return;
      ED.modo = b.dataset.modo; localStorage.setItem("edModo", ED.modo);
      if (!avancado()) ED.ferramenta = "normal";
      if (!avancado() && ["anim-av", "atalhos"].includes(ED.aba)) ED.aba = "clipe";
      renderTudo();
      toast(avancado() ? "Modo Avançado: todas as ferramentas à mostra." : "Modo Simples: só o essencial.");
    };
    $("#ed-receitas-bt").onclick = (e) => { e.stopPropagation(); const r = $("#ed-receitas"); r.hidden = !r.hidden; if (!r.hidden) renderReceitas(); };
    $("#ed-receitas").onclick = (e) => { const b = e.target.closest("[data-receita]"); if (b) { $("#ed-receitas").hidden = true; aplicarReceita(b.dataset.receita); } };
    document.addEventListener("click", (e) => { if (!e.target.closest(".ed-rec-wrap") && $("#ed-receitas")) $("#ed-receitas").hidden = true; });
    $("#ed-guia").onclick = cliqueGuia;
    $("#ed-ferr").onclick = cliqueFerramenta;
    $("#ed-ferr").oninput = (e) => { if (e.target.id === "ed-pps") { ED.pps = Number(e.target.value); renderTimeline(); } };
    $("#ed-abas").onclick = (e) => { const b = e.target.closest("[data-ed-aba]"); if (b) { ED.aba = b.dataset.edAba; renderPainel(); } };
    $("#ed-mt-fechar").onclick = () => { $("#ed-modal-trans").hidden = true; $("#ed-mt-video").pause(); };
    v.addEventListener("seeked", () => { ED.pulando = false; if (!ED.playing) desenharPrevia(); });
    v.addEventListener("loadeddata", () => { if (!ED.playing) desenharPrevia(); });
    // arrastar o vídeo na prévia = enquadramento (9:16 recortado)
    $("#ed-tela").addEventListener("pointerdown", (e) => {
      if (ED.edl.formato !== "9:16" || e.target.closest(".ed-txt")) return;
      const c = ED.edl.clipes[ED.sel];
      if (!c) return;
      const vw = $("#ed-video").getBoundingClientRect().width || 1;
      const x0 = e.clientX, cx0 = c.cx;
      let mexeu = false;
      arrastar((m) => {
        if (!mexeu) { mexeu = true; guardar(); }
        c.cx = Math.max(0, Math.min(1, cx0 - (m.clientX - x0) / vw));
        desenharPrevia();
      }, () => { if (mexeu) { renderPainel(); agendarSalvar(); } });
    });
    // texto na prévia: arrastar para cima/baixo
    $("#ed-textos").addEventListener("pointerdown", (e) => {
      const d = e.target.closest(".ed-txt");
      if (!d) return;
      e.stopPropagation();
      const k = Number(d.dataset.k), t = ED.edl.textos[k];
      ED.selTipo = "texto"; ED.selK = k; ED.aba = "texto"; renderPainel(); renderFerramentas();
      const H = $("#ed-tela").getBoundingClientRect().height, y0 = e.clientY, ty0 = t.y;
      guardar();
      arrastar((m) => { t.y = Math.max(0.03, Math.min(0.95, ty0 + (m.clientY - y0) / H)); desenharPrevia(); }, () => agendarSalvar());
    });
    $("#ed-tl-in").addEventListener("pointerdown", tlPointerDown);
    $("#ed-painel").addEventListener("input", painelInput);
    $("#ed-painel").addEventListener("change", painelChange);
    $("#ed-painel").addEventListener("click", painelClick);
    $("#ed-painel").addEventListener("dblclick", painelDblClick);
    $("#ed-painel").addEventListener("pointerdown", falaPointerDown);
    $("#ed-painel").addEventListener("keydown", painelKeydown);
    $("#ed-painel").addEventListener("mouseover", (e) => { const d = e.target.closest("[data-demo]"); if (d) { const vv = d.querySelector("video"); if (vv) { vv.currentTime = 0; vv.play().catch(() => {}); } } });
    $("#ed-painel").addEventListener("mouseout", (e) => { const d = e.target.closest("[data-demo]"); if (d && !d.contains(e.relatedTarget)) { const vv = d.querySelector("video"); if (vv) vv.pause(); } });
    window.addEventListener("keydown", teclas, true);
    window.addEventListener("resize", () => { if (!$("#editor").hidden) desenharPrevia(); });
  }

  /* ───────── abrir / fechar ───────── */
  async function abrir(alvo) {
    montar();
    const r = await post("/api/editor/abrir", alvo).catch(() => ({ erro: "o app não respondeu" }));
    if (r.erro) return toast(r.erro);
    ED.eid = r.eid; ED.hist = []; ED.fut = []; ED.sel = 0; ED.selTipo = "clipe"; ED.outT = 0; ED.playing = false; ED.s = null;
    ED.exportou = false; ED.falaSel = null; ED.aba = "clipe";
    $("#editor").hidden = false;
    document.body.classList.add("editor-aberto");
    $("#ed-carregando").hidden = false; $("#ed-meio").hidden = true; $("#ed-tl-zona").hidden = true; $("#ed-guia").hidden = true;
    $("#ed-exp-status").textContent = "";
    esperarProxy();
  }
  async function esperarProxy() {
    const e = await getJson("/api/editor/estado?eid=" + encodeURIComponent(ED.eid)).catch(() => null);
    if (!e || e.erro) { $("#ed-carregando-txt").textContent = "⚠ " + ((e && e.erro) || "o app não respondeu"); return; }
    if (e.proxy === "fazendo") {
      $("#ed-carregando-txt").textContent = `preparando a prévia rápida do vídeo… ${e.progresso || 0}%`;
      $("#ed-carregando-barra").style.width = (e.progresso || 0) + "%";
      ED.timerEstado = setTimeout(esperarProxy, 500);
      return;
    }
    if (e.proxy === "erro") { $("#ed-carregando-txt").textContent = "⚠ " + (e.erro || "não consegui preparar a prévia"); return; }
    ED.s = e; ED.edl = normalizar(e.edl);
    ED.totalInicial = e.edl.clipes.length === 1 ? E.durC(e.edl.clipes[0]) : -1;
    $("#ed-nome").textContent = e.nome || e.fonteNome || "";
    $("#ed-carregando").hidden = true; $("#ed-meio").hidden = false; $("#ed-tl-zona").hidden = false;
    const v = $("#ed-video");
    v.src = "/api/editor/proxy?eid=" + encodeURIComponent(ED.eid) + "&t=" + Date.now();
    v.addEventListener("loadedmetadata", () => { buscar(0); renderTudo(); }, { once: true });
    if ((e.fala || {}).estado === "fazendo") acompanharFala();
  }
  function fechar() {
    pausar();
    clearTimeout(ED.timerEstado);
    $("#editor").hidden = true;
    document.body.classList.remove("editor-aberto");
    $("#ed-video").removeAttribute("src"); $("#ed-video").load();
  }

  /* ───────── tocar ───────── */
  function buscar(t) {
    if (!ED.edl) return;
    ED.outT = Math.max(0, Math.min(total() - 0.001, t));
    const p = outParaSrc(ED.outT);
    ED.ci = p.i;
    const v = $("#ed-video");
    ED.pulando = true;
    clearTimeout(ED.timerPulo); ED.timerPulo = setTimeout(() => { ED.pulando = false; }, 400);   // "seeked" pode não vir
    v.currentTime = Math.max(0, p.src - ED.s.offset);
    v.playbackRate = ED.edl.clipes[p.i].vel;
    desenharPrevia(); posCursor();
  }
  function alternarPlay() { ED.playing ? pausar() : tocar(); }
  function tocar(vel) {
    if (!ED.edl) return;
    if (ED.outT >= total() - 0.05) buscar(0);
    ED.velL = vel || 1;
    ED.playing = true;
    const v = $("#ed-video");
    v.playbackRate = Math.min(16, ED.edl.clipes[ED.ci].vel * ED.velL);
    v.play().catch(() => {});
    $("#ed-play").textContent = "⏸";
    requestAnimationFrame(tique);
  }
  function pausar() {
    ED.playing = false;
    const v = $("#ed-video");
    if (v) v.pause();
    if ($("#ed-play")) $("#ed-play").textContent = "▶";
  }
  function tique() {
    if (!ED.playing) return;
    const v = $("#ed-video"), cs = ED.edl.clipes;
    if (!ED.pulando) {
      const c = cs[ED.ci], src = v.currentTime + ED.s.offset;
      if (src >= c.fim - 0.03 || v.ended) {
        if (ED.ci + 1 < cs.length) {
          ED.ci++;
          ED.pulando = true;
          clearTimeout(ED.timerPulo); ED.timerPulo = setTimeout(() => { ED.pulando = false; }, 400);
          v.currentTime = cs[ED.ci].ini - ED.s.offset;
          v.playbackRate = Math.min(16, cs[ED.ci].vel * ED.velL);
          ED.outT = inicioC(ED.ci);
        } else { ED.outT = total(); pausar(); }
      } else {
        ED.outT = inicioC(ED.ci) + Math.max(0, src - c.ini) / c.vel;
      }
    }
    desenharPrevia(); posCursor();
    requestAnimationFrame(tique);
  }

  /* ───────── cor na placa de vídeo (WebGL) — a MESMA conta do studio/cor.py (effects.rs do FilmCraft) ───────── */
  const SHADER_COR = `precision mediump float;
varying vec2 vUv; uniform sampler2D tex; uniform int look; uniform float forca, contraste, sat, vib;
float sc(float v, float k) { float x = clamp(v, 0.0, 1.0); return x + (x * x * (3.0 - 2.0 * x) - x) * k; }
vec3 scv(vec3 c, float k) { return vec3(sc(c.r, k), sc(c.g, k), sc(c.b, k)); }
vec3 aplicarLook(vec3 c) {
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  if (look == 1) { return scv(c + vec3(0.0, 0.08, 0.1) * (1.0 - l) + vec3(0.1, 0.04, -0.06) * l, 0.35); }
  if (look == 2) { vec3 q = vec3(c.r * 1.06 + 0.02, c.g + 0.01, c.b * 0.9); return mix(q, vec3(l), 0.15) * 0.94 + 0.04; }
  if (look == 3) { return scv(vec3(c.r * 0.9, c.g * 0.98, c.b * 1.1 + 0.02), 0.2); }
  if (look == 4) { return scv(mix(c, vec3(l), 0.55), 0.6); }
  if (look == 5) { return 0.08 + mix(c, vec3(l), 0.25) * 0.84; }
  if (look == 6) { return scv(vec3(l), 0.3); }
  if (look == 7) { return scv(vec3(c.r * 1.1 + 0.03, c.g * 1.02 + 0.01, c.b * 0.82), 0.15); }
  if (look == 8) { return vec3(c.r * 0.75, c.g * 0.85, c.b * 1.15) * 0.8; }
  return c;
}
void main() {
  vec3 c = texture2D(tex, vUv).rgb;
  if (abs(contraste) > 0.0001) {
    float k = 1.0 + contraste; vec3 q = clamp(c, 0.0, 1.0); vec3 s = q * q * (3.0 - 2.0 * q);
    c = k >= 1.0 ? q + (s - q) * (k - 1.0) : 0.5 + (q - 0.5) * k;
  }
  if (look > 0) { c = c + (aplicarLook(c) - c) * forca; }
  if (abs(sat - 1.0) > 0.0001 || abs(vib) > 0.0001) {
    float l3 = dot(c, vec3(0.2126, 0.7152, 0.0722));
    float cur = max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b));
    c = l3 + (c - l3) * (sat * (1.0 + vib * (1.0 - clamp(cur, 0.0, 1.0))));
  }
  gl_FragColor = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;
  const NUM_LOOK = { "": 0, cinema: 1, quente: 2, frio: 3, dramatico: 4, desbotado: 5, pb: 6, dourado: 7, noite: 8 };
  function criarGL(canvas) {
    const gl = canvas.getContext("webgl", { preserveDrawingBuffer: true, premultipliedAlpha: false });
    if (!gl) return null;
    const sh = (tipo, src) => { const s = gl.createShader(tipo); gl.shaderSource(s, src); gl.compileShader(s); return s; };
    const pr = gl.createProgram();
    gl.attachShader(pr, sh(gl.VERTEX_SHADER, "attribute vec2 p; varying vec2 vUv; void main(){ vUv = vec2((p.x+1.0)/2.0, (1.0-p.y)/2.0); gl_Position = vec4(p,0.0,1.0); }"));
    gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, SHADER_COR));
    gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return null;
    gl.useProgram(pr);
    const b = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, b);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(pr, "p");
    gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const tx = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tx);
    [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T].forEach((p) => gl.texParameteri(gl.TEXTURE_2D, p, gl.CLAMP_TO_EDGE));
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    const u = (n) => gl.getUniformLocation(pr, n);
    const U = { look: u("look"), forca: u("forca"), contraste: u("contraste"), sat: u("sat"), vib: u("vib") };
    return {
      desenhar(video, cor) {
        if (!video.videoWidth) return false;
        gl.viewport(0, 0, canvas.width, canvas.height);
        try { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, video); } catch (_) { return false; }
        gl.uniform1i(U.look, NUM_LOOK[cor.look || ""] || 0);
        gl.uniform1f(U.forca, Number(cor.forca ?? 100) / 100);
        gl.uniform1f(U.contraste, Number(cor.contraste || 0) / 100);
        gl.uniform1f(U.sat, Number(cor.sat ?? 100) / 100);
        gl.uniform1f(U.vib, Number(cor.vib || 0) / 100);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        return true;
      },
    };
  }
  let GL = null, GLmini = null;
  /** vinheta do FilmCraft (vignette: d, edge, smoothstep) numa máscara pequena, multiplicada por cima da tela */
  function desenharVinheta(q, deitado) {
    const cv = $("#ed-vinheta");
    cv.hidden = !(q > 0);
    if (!(q > 0)) return;
    const chave = q + (deitado ? "d" : "e");
    if (cv.dataset.chave === chave) return;
    cv.dataset.chave = chave;
    const W = deitado ? 192 : 108, H = deitado ? 108 : 192;
    cv.width = W; cv.height = H;
    const ctx = cv.getContext("2d"), img = ctx.createImageData(W, H), va = -Math.abs(q) / 20;
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      const nx = ((x + 0.5) / W - 0.5) * 2, ny = ((y + 0.5) / H - 0.5) * 2;
      const d = Math.sqrt(nx * nx + ny * ny) / Math.SQRT2;
      const e = Math.max(0, Math.min(1, (d - 0.45) / 0.45));
      const k = Math.max(0, 1 + va * 0.2 * (e * e * (3 - 2 * e)));
      const o = (y * W + x) * 4;
      img.data[o] = img.data[o + 1] = img.data[o + 2] = Math.round(255 * k); img.data[o + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
  }

  /* ───────── prévia ───────── */
  function desenharPrevia() {
    if (!ED.edl || !ED.s) return;
    const tela = $("#ed-tela"), v = $("#ed-video"), wrap = $("#ed-vwrap"), cv = $("#ed-gl");
    const f = ED.edl.formato;
    tela.classList.toggle("deitado", f === "16:9");
    const TW = tela.clientWidth, TH = tela.clientHeight;
    const ar = (ED.s.largura || 16) / (ED.s.altura || 9);
    const p = outParaSrc(ED.outT), c = ED.edl.clipes[p.i];
    let w, h, x, y;
    if (f === "9:16") { h = TH; w = TH * ar; x = Math.max(TW - w, Math.min(0, TW / 2 - c.cx * w)); y = 0; }
    else { w = TW; h = TW / ar; x = 0; y = (TH - h) / 2; }
    const pos = { width: w + "px", height: h + "px", left: x + "px", top: y + "px" };
    Object.assign(v.style, pos);
    // cor (filtro) — na GPU, com a mesma conta da exportação
    const usarGL = !corNeutra(c.cor);
    if (usarGL && !GL) GL = criarGL(cv) || false;
    if (usarGL && GL) {
      Object.assign(cv.style, pos);
      const cw = Math.min(Math.round(w * (window.devicePixelRatio || 1)), v.videoWidth || 960), ch = Math.round(cw / ar);
      if (cv.width !== cw || cv.height !== ch) { cv.width = cw; cv.height = ch; }
      cv.hidden = !GL.desenhar(v, c.cor);
      v.style.opacity = cv.hidden ? 1 : 0;
    } else { cv.hidden = true; v.style.opacity = 1; }
    desenharVinheta(ED.edl.vinheta || 0, f === "16:9");
    $("#ed-dica-tela").textContent = f === "9:16" ? "↔ arraste o vídeo para escolher o que aparece neste trecho" : "";
    // zoom: o de ênfase antigo × a animação suave (pontos de animação)
    const zLeg = (c.zooms || []).filter((zz) => p.local >= zz.t && p.local <= zz.t + zz.d).reduce((a, zz) => a + zz.f, 0);
    const z = (1 + zLeg) * E.valorEm(c.anim.zoom, p.local, 1);
    wrap.style.transform = Math.abs(z - 1) > 1e-3 ? `scale(${z})` : "";
    const dC = durC(c);
    let esc = 0;
    if (c.fadeIn && p.local < 0.3) esc = 1 - p.local / 0.3;
    if (c.fadeOut && p.local > dC - 0.3) esc = Math.max(esc, (p.local - (dC - 0.3)) / 0.3);
    $("#ed-fade").style.opacity = esc;
    const vol = ((c.volVoz ?? 100) + (separado() ? (c.volJogo ?? 100) : (c.volVoz ?? 100))) / 200;
    v.volume = Math.max(0, Math.min(1, vol));
    const esc2 = TH / 1920;
    $("#ed-textos").innerHTML = ED.edl.textos.map((t, k) => (ED.outT >= t.t0 && ED.outT <= t.t1)
      ? `<div class="ed-txt${ED.selTipo === "texto" && ED.selK === k ? " sel" : ""}" data-k="${k}" style="top:${t.y * 100}%;font-size:${t.tam * esc2}px;color:${escapa(t.cor)};-webkit-text-stroke:${Math.max(1, t.tam * esc2 / 12)}px #000" title="arraste para cima/baixo">${escapa(t.texto)}</div>` : "").join("");
    const leg = $("#ed-leg");
    if (ED.edl.legenda.ativa) {
      const ws = ED.ws.length ? ED.ws : palavrasSeq();
      const w0 = ws.find((ww) => ED.outT >= ww.start && ED.outT <= ww.end + 0.15);
      leg.textContent = w0 ? w0.text.toUpperCase() : "";
      leg.style.fontSize = (90 * esc2) + "px";
    } else leg.textContent = "";
    $("#ed-tempo").textContent = `${fmt(ED.outT)} / ${fmt(total())}`;
    if (ED.aba === "fala") marcarPalavraAtual();
  }
  const separado = () => { const fx = (ED.s && ED.s.faixas) || {}; return fx.modo === "separado" && fx.voz && fx.jogo; };

  /* ───────── guia de 3 passos ───────── */
  function passosFeitos() {
    const cortou = ED.edl.clipes.length > 1 || Math.abs(total() - ED.totalInicial) > 0.3 || ED.edl.clipes.some((c) => c.vel !== 1);
    const pos = ED.edl.textos.length > 0 || ED.edl.legenda.ativa;
    return [cortou, pos, ED.exportou];
  }
  function renderGuia() {
    const g = $("#ed-guia"), st = localStorage.getItem("edGuia");
    if (st === "pulado") { g.hidden = true; return; }
    g.hidden = false;
    const f = passosFeitos(), atual = f.indexOf(false);
    const P = [["1", "Corte o que não presta", "toque ▶ e, na parte chata, aperte ✂️ Dividir e depois 🗑 Apagar — ou 🤫 Tirar pausas na aba 💬 Fala", "corte"],
               ["2", "Ponha legenda ou texto", "aba 💬 Fala → Colocar legenda, ou 🔤 Texto aqui na barra de baixo", "legenda"],
               ["3", "Exporte", "botão ⬇ Exportar vídeo, lá em cima à direita", "exportar"]];
    g.innerHTML = P.map(([n, t, d, id], k) => `<button type="button" class="ed-passo${f[k] ? " feito" : ""}${k === atual ? " atual" : ""}" data-passo="${id}" title="${escapa(d)}">
        <i>${f[k] ? "✔" : n}</i><span><b>${t}</b><small>${k === atual ? escapa(d) : f[k] ? "feito" : ""}</small></span></button>${k < 2 ? '<span class="ed-seta">→</span>' : ""}`).join("")
      + `<span class="respiro"></span><button type="button" class="link" data-passo="pular">Pular o guia</button>`;
  }
  function cliqueGuia(e) {
    const b = e.target.closest("[data-passo]");
    if (!b) return;
    const p = b.dataset.passo;
    if (p === "pular") { localStorage.setItem("edGuia", "pulado"); renderGuia(); return toast("Guia escondido. Para ver de novo: aba ⌨️ Ajuda."); }
    if (p === "corte") { ED.aba = "clipe"; renderPainel(); piscar("#ed-ferr [data-f='dividir']"); }
    if (p === "legenda") { ED.aba = "fala"; renderPainel(); }
    if (p === "exportar") piscar("#ed-exportar");
  }
  function piscar(sel) { const el = $(sel); if (!el) return; el.classList.remove("ed-pisca"); void el.offsetWidth; el.classList.add("ed-pisca"); }

  /* ───────── barra de ferramentas (muda com o que está escolhido) ───────── */
  function renderFerramentas() {
    const F = $("#ed-ferr");
    const pps = ED.pps;
    let ctx = "";
    if (ED.selTipo === "texto" && ED.edl.textos[ED.selK]) {
      ctx = `<span class="ed-ctx">🔤 Texto escolhido:</span>
        <button type="button" class="secundario" data-f="texto-editar">✏️ Mudar o texto</button>
        <button type="button" class="secundario" data-f="texto-apagar">🗑 Apagar texto</button>
        <button type="button" class="link" data-f="voltar-clipe">voltar ao vídeo</button>`;
    } else if (ED.selTipo === "sfx" && ED.edl.sfx[ED.selK]) {
      ctx = `<span class="ed-ctx">${ED.edl.sfx[ED.selK].tipo === "hit" ? "💥 Impacto" : "💨 Whoosh"} escolhido:</span>
        <button type="button" class="secundario" data-f="sfx-apagar">🗑 Apagar som</button>
        <button type="button" class="link" data-f="voltar-clipe">voltar ao vídeo</button>`;
    } else {
      ctx = `<button type="button" class="secundario" data-f="dividir" title="divide no cursor vermelho (S)">✂️ Dividir</button>
        <button type="button" class="secundario" data-f="apagar" title="apaga o trecho escolhido e junta o resto (Delete)">🗑 Apagar e juntar</button>
        <button type="button" class="secundario" data-f="zoom" title="zoom rápido e suave no cursor (Z)">👊 Zoom aqui</button>
        <button type="button" class="secundario" data-f="texto" title="texto no cursor (T)">🔤 Texto aqui</button>
        ${avancado() ? `<button type="button" class="secundario" data-f="duplicar" title="cópia do trecho logo depois">⧉ Duplicar</button>` : ""}`;
    }
    const ferr = avancado() ? `<div class="ed-seg ed-modos-corte" title="o que acontece quando você arrasta as pontas ou o trecho">
        ${[["normal", "✂️ Normal", "pontas: cortar e juntar · meio: mudar de lugar"], ["rolar", "⇄ Mover o corte", "mexe a divisa entre dois trechos (um cresce, o outro encolhe)"],
           ["trocar", "🎞 Trocar o pedaço", "o trecho fica no lugar, mas mostra outro pedaço do vídeo"], ["deslizar", "⇆ Deslizar", "anda com o trecho entre os vizinhos"],
           ["esticar", "⏱ Esticar", "puxar a ponta muda a velocidade (mesmo pedaço, mais rápido/lento)"]]
          .map(([id, n, d]) => `<button type="button" data-ferr="${id}" class="${ED.ferramenta === id ? "ativo" : ""}" title="${d}">${n}</button>`).join("")}</div>` : "";
    F.innerHTML = `${ctx}<span class="respiro"></span>${ferr}
      <button type="button" class="ed-ic${ED.ima ? " ligado" : ""}" data-f="ima" title="ímã: as pontas grudam no cursor e nas marcas">🧲</button>
      <label class="ed-zoomtl" title="aproximar a linha do tempo">🔎 <input type="range" id="ed-pps" min="10" max="240" value="${pps}"></label>`;
  }
  function cliqueFerramenta(e) {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.ferr) { ED.ferramenta = b.dataset.ferr; renderFerramentas(); return dicaFerramenta(); }
    switch (b.dataset.f) {
      case "dividir": return dividir();
      case "apagar": return apagarClipe();
      case "zoom": return zoomAqui();
      case "texto": return textoAqui();
      case "duplicar": return duplicar();
      case "ima": ED.ima = !ED.ima; renderFerramentas(); return toast(ED.ima ? "🧲 Ímã ligado." : "Ímã desligado.");
      case "texto-editar": ED.aba = "texto"; renderPainel(); setTimeout(() => { const i = $(`#ed-painel [data-t-campo='texto'][data-k='${ED.selK}']`); if (i) { i.focus(); i.select(); } }, 30); return;
      case "texto-apagar": return mudar(() => { ED.edl.textos.splice(ED.selK, 1); ED.selTipo = "clipe"; });
      case "sfx-apagar": return mudar(() => { ED.edl.sfx.splice(ED.selK, 1); ED.selTipo = "clipe"; });
      case "voltar-clipe": ED.selTipo = "clipe"; renderTudo(); return;
      default: break;
    }
  }
  function dicaFerramenta() {
    const d = { normal: "✂️ Normal: arraste as pontas para cortar (o resto anda junto); arraste o trecho para mudar a ordem.",
                rolar: "⇄ Mover o corte: arraste a ponta entre dois trechos — um cresce e o outro encolhe, o tamanho total fica igual.",
                trocar: "🎞 Trocar o pedaço: arraste o trecho para os lados — ele fica no mesmo lugar, mas mostra outro pedaço do vídeo.",
                deslizar: "⇆ Deslizar: arraste o trecho — ele anda entre os vizinhos (o de trás cresce, o da frente encolhe).",
                esticar: "⏱ Esticar: puxe a ponta — o mesmo pedaço fica mais rápido (menor) ou mais lento (maior)." };
    toast(d[ED.ferramenta], 5000);
  }

  /* ───────── linha do tempo ───────── */
  function renderTimeline() {
    if (!ED.edl) return;
    const pps = ED.pps, T = total();
    $("#ed-tl-in").style.width = Math.max($("#ed-tl").clientWidth, T * pps + 160) + "px";
    let regua = "";
    const passo = pps >= 120 ? 0.5 : pps >= 40 ? 1 : pps >= 20 ? 5 : 10;
    for (let t = 0; t <= T + passo; t += passo) {
      const forte = Math.abs(t / (passo * 5) - Math.round(t / (passo * 5))) < 1e-6;
      regua += `<span class="ed-tick${forte ? " forte" : ""}" style="left:${t * pps}px">${forte ? fmt(t).replace(/\.0$/, "") : ""}</span>`;
    }
    $("#ed-regua").innerHTML = regua;
    let acc = 0;
    const cs = ED.edl.clipes;
    $("#ed-tr-clipes").innerHTML = cs.map((c, i) => {
      const d = durC(c);
      const marcas = `${c.vel !== 1 ? ` · ${String(n2(c.vel)).replace(".", ",")}×` : ""}${c.anim.zoom.length || c.zooms.length ? " · 👊" : ""}${!corNeutra(c.cor) ? " · 🎨" : ""}${c.fadeIn || c.fadeOut ? " · ◐" : ""}`;
      let html = `<div class="ed-clipe${i === ED.sel && ED.selTipo === "clipe" ? " sel" : ""}" data-i="${i}" style="left:${acc * pps}px;width:${Math.max(4, d * pps)}px">
        <canvas class="ed-onda" width="${Math.max(4, Math.round(d * pps))}" height="44"></canvas>
        <span class="ed-clipe-rot">${i + 1}${marcas}</span>
        <i class="ed-alca e" data-alca="e" title="arraste para cortar o começo"></i><i class="ed-alca d" data-alca="d" title="arraste para cortar o fim"></i></div>`;
      acc += d;
      if (i < cs.length - 1) {
        const tem = c.trans.tipo;
        html += `<button type="button" class="ed-tr-marca${tem ? " tem" : ""}" data-corte="${i}" style="left:${acc * pps}px" title="${tem ? "transição: " + escapa(nomeTrans(tem)) : "pôr uma transição aqui"}">${tem ? "✨" : "+"}</button>`;
      }
      return html;
    }).join("");
    document.querySelectorAll("#ed-tr-clipes .ed-onda").forEach((cv) => desenharOnda(cv, cs[Number(cv.parentElement.dataset.i)]));
    $("#ed-tr-textos").innerHTML = ED.edl.textos.map((t, k) =>
      `<div class="ed-bloco-txt${ED.selTipo === "texto" && ED.selK === k ? " sel" : ""}" data-k="${k}" style="left:${t.t0 * pps}px;width:${Math.max(6, (t.t1 - t.t0) * pps)}px" title="arraste para mudar a hora">🔤 ${escapa(t.texto)}</div>`).join("");
    $("#ed-tr-sfx").innerHTML = ED.edl.sfx.map((x, k) =>
      `<div class="ed-marca-sfx${ED.selTipo === "sfx" && ED.selK === k ? " sel" : ""}" data-k="${k}" style="left:${x.t * pps}px" title="${x.tipo === "hit" ? "impacto" : "whoosh"} — arraste para mover">${x.tipo === "hit" ? "💥" : "💨"}</div>`).join("");
    posCursor();
  }
  function desenharOnda(cv, c) {
    const o = ED.s.onda || { porSegundo: 20, picos: [] }, ctx = cv.getContext("2d");
    const W = cv.width, H = cv.height;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "rgba(200,240,49,.55)";
    for (let x = 0; x < W; x++) {
      const s0 = c.ini + (x / W) * (c.fim - c.ini), s1 = c.ini + ((x + 1) / W) * (c.fim - c.ini);
      const a = Math.floor((s0 - ED.s.offset) * o.porSegundo), b = Math.max(a + 1, Math.floor((s1 - ED.s.offset) * o.porSegundo));
      let m = 0;
      for (let k = a; k < b; k++) m = Math.max(m, o.picos[k] || 0);
      const h = Math.max(1, (m / 100) * (H - 4));
      ctx.fillRect(x, (H - h) / 2, 1, h);
    }
  }
  function posCursor() {
    const c = $("#ed-cursor");
    if (!c) return;
    c.style.left = (ED.outT * ED.pps) + "px";
    const tl = $("#ed-tl"), x = ED.outT * ED.pps;
    if (ED.playing && (x > tl.scrollLeft + tl.clientWidth - 40 || x < tl.scrollLeft)) tl.scrollLeft = x - 80;
  }
  /** ímã: gruda `t` no cursor, nas pontas dos trechos e nas marcas de texto/som se estiver a menos de 8 px */
  function ima(t, ignorar) {
    const linha = $("#ed-ima-linha");
    if (!ED.ima) { linha.hidden = true; return E.snap(t, fps()); }
    const alvos = [ED.outT, 0, total()];
    let acc = 0;
    ED.edl.clipes.forEach((c) => { acc += durC(c); alvos.push(acc); });
    ED.edl.textos.forEach((x, k) => { if (!(ignorar && ignorar.texto === k)) alvos.push(x.t0, x.t1); });
    ED.edl.sfx.forEach((x, k) => { if (!(ignorar && ignorar.sfx === k)) alvos.push(x.t); });
    const raio = 8 / ED.pps;
    let melhor = null;
    alvos.forEach((a) => { if (Math.abs(a - t) < raio && (melhor === null || Math.abs(a - t) < Math.abs(melhor - t))) melhor = a; });
    linha.hidden = melhor === null;
    if (melhor !== null) { linha.style.left = (melhor * ED.pps) + "px"; return melhor; }
    return E.snap(t, fps());
  }
  function tlPointerDown(e) {
    const tl = $("#ed-tl-in"), r = tl.getBoundingClientRect();
    const tAt = (cx) => (cx - r.left) / ED.pps;
    const alca = e.target.closest("[data-alca]"), clip = e.target.closest(".ed-clipe"), corte = e.target.closest("[data-corte]");
    const btxt = e.target.closest(".ed-bloco-txt"), bsfx = e.target.closest(".ed-marca-sfx");
    pausar();
    if (corte) { ED.sel = Number(corte.dataset.corte); ED.selTipo = "clipe"; ED.aba = "trans"; renderTudo(); return; }
    if (alca && clip) return arrastarPonta(Number(clip.dataset.i), alca.dataset.alca, e);
    if (clip) return arrastarTrecho(Number(clip.dataset.i), clip, e, tAt);
    if (btxt || bsfx) {        // mover texto / som no tempo
      const lista = btxt ? ED.edl.textos : ED.edl.sfx, k = Number((btxt || bsfx).dataset.k), item = lista[k], x0 = e.clientX;
      const a0 = btxt ? item.t0 : item.t, d = btxt ? item.t1 - item.t0 : 0;
      ED.selTipo = btxt ? "texto" : "sfx"; ED.selK = k; ED.aba = btxt ? "texto" : "som";
      renderFerramentas();
      let mexeu = false;
      return arrastar((m) => {
        if (!mexeu) { mexeu = true; guardar(); }
        const t = n2(Math.max(0, Math.min(total() - 0.1, ima(a0 + (m.clientX - x0) / ED.pps, btxt ? { texto: k } : { sfx: k }))));
        if (btxt) { item.t0 = t; item.t1 = n2(t + d); } else item.t = t;
        renderTimeline();
      }, () => { $("#ed-ima-linha").hidden = true; renderTimeline(); renderPainel(); if (mexeu) agendarSalvar(); });
    }
    // clicou na régua/área vazia: pula para lá e escolhe o trecho que está embaixo do cursor
    const pular = (cx) => { buscar(tAt(cx)); const i = outParaSrc(ED.outT).i; if (i !== ED.sel || ED.selTipo !== "clipe") { ED.sel = i; ED.selTipo = "clipe"; renderTimeline(); renderPainel(); renderFerramentas(); } };
    pular(e.clientX);
    arrastar((m) => pular(m.clientX), () => {});
  }
  /** pontas do trecho: Normal = aparar e juntar (ripple); Mover o corte = roll; Esticar = rate stretch */
  function arrastarPonta(i, borda, e) {
    const base = JSON.parse(JSON.stringify(ED.edl.clipes)), x0 = e.clientX;
    ED.sel = i; ED.selTipo = "clipe";
    let mexeu = false;
    const fimBase = E.inicioC(base, i) + E.durC(base[i]);
    arrastar((m) => {
      if (!mexeu) { mexeu = true; guardar(); }
      let dt = (m.clientX - x0) / ED.pps;
      if (borda === "d") dt = ima(fimBase + dt) - fimBase;
      const L = lim();
      if (ED.ferramenta === "rolar") {
        const k = borda === "d" ? i : i - 1;
        if (k < 0 || k >= base.length - 1) return;
        ED.edl.clipes = E.rolar(base, k, dt, L).clipes;
      } else if (ED.ferramenta === "esticar") {
        ED.edl.clipes = E.esticar(base, i, borda, dt, L).clipes;
      } else {
        ED.edl.clipes = E.aparar(base, i, borda, borda === "e" ? dt : dt, L).clipes;
      }
      renderTimeline();
      const c = ED.edl.clipes[i];
      buscar(borda === "e" ? inicioC(i) : inicioC(i) + durC(c) - 0.05);
    }, () => { $("#ed-ima-linha").hidden = true; if (mexeu) { renderTudo(); agendarSalvar(); } });
  }
  /** meio do trecho: Normal = mudar a ordem; Trocar o pedaço = slip; Deslizar = slide */
  function arrastarTrecho(i, el, e, tAt) {
    const x0 = e.clientX, base = JSON.parse(JSON.stringify(ED.edl.clipes));
    ED.sel = i; ED.selTipo = "clipe";
    let mexeu = false;
    if (ED.ferramenta === "trocar" || ED.ferramenta === "deslizar") {
      return arrastar((m) => {
        const dt = (m.clientX - x0) / ED.pps;
        if (!mexeu && Math.abs(m.clientX - x0) > 3) { mexeu = true; guardar(); }
        if (!mexeu) return;
        ED.edl.clipes = ED.ferramenta === "trocar" ? E.trocarPedaco(base, i, -dt * base[i].vel, lim()).clipes : E.deslizar(base, i, dt, lim()).clipes;
        renderTimeline(); buscar(inicioC(i) + 0.01);
      }, (m) => { if (!mexeu) { buscar(tAt(m.clientX)); renderTudo(); return; } renderTudo(); agendarSalvar(); });
    }
    arrastar((m) => { if (Math.abs(m.clientX - x0) > 6) { mexeu = true; el.classList.add("arrastando"); el.style.transform = `translateX(${m.clientX - x0}px)`; } }, (m) => {
      if (!mexeu) { buscar(tAt(m.clientX)); renderTimeline(); renderPainel(); renderFerramentas(); return; }
      const tSolto = tAt(m.clientX);
      let destino = 0, acc = 0;
      ED.edl.clipes.forEach((c, k) => { if (tSolto > acc + durC(c) / 2) destino = k + (k >= i ? 0 : 1); acc += durC(c); });
      destino = Math.max(0, Math.min(ED.edl.clipes.length - 1, destino));
      if (destino === i) return renderTimeline();
      mudar(() => { const [c] = ED.edl.clipes.splice(i, 1); ED.edl.clipes.splice(destino, 0, c); ED.sel = destino; });
    });
  }
  function arrastar(mover, soltar) {
    const up = (m) => { window.removeEventListener("pointermove", mover); window.removeEventListener("pointerup", up); soltar(m); };
    window.addEventListener("pointermove", mover);
    window.addEventListener("pointerup", up);
  }

  /* ───────── ações ───────── */
  function dividir() {
    const r = E.dividir(ED.edl.clipes, ED.outT, 0.15);
    if (!r) return toast("Leve o cursor vermelho para o MEIO de um trecho e aperte ✂️ Dividir.");
    mudar(() => { ED.edl.clipes = r.clipes; ED.sel = r.i; ED.selTipo = "clipe"; });
    toast("Dividido ✂️ — agora escolha a parte ruim e aperte 🗑 Apagar e juntar.");
  }
  function apagarClipe() {
    if (ED.selTipo === "texto") return mudar(() => { ED.edl.textos.splice(ED.selK, 1); ED.selTipo = "clipe"; });
    if (ED.selTipo === "sfx") return mudar(() => { ED.edl.sfx.splice(ED.selK, 1); ED.selTipo = "clipe"; });
    if (ED.edl.clipes.length <= 1) return toast("Não dá para apagar tudo 🙂 — precisa sobrar pelo menos 1 trecho. Use ✂️ Dividir antes.");
    mudar(() => { ED.edl.clipes.splice(ED.sel, 1); });
    buscar(Math.min(inicioC(ED.sel), total() - 0.05));
    toast("Apagado e juntado. Errou? ↶ Desfazer (Ctrl+Z).");
  }
  function duplicar() {
    const c = ED.edl.clipes[ED.sel];
    mudar(() => { ED.edl.clipes.splice(ED.sel + 1, 0, JSON.parse(JSON.stringify(c))); ED.sel++; });
  }
  /** "zoom punch": entra rápido e suave, segura, volta suave — pontos de animação com curva (keyframe.rs) */
  function zoomPunch(c, t, forca) {
    const f = 1 + (forca || 0.3), d = durC(c);
    const a = Math.max(0, t - 0.02), b = Math.min(d, t + 0.15), h = Math.min(d, t + 0.55), z = Math.min(d, t + 0.85);
    let k = c.anim.zoom.filter((x) => x.t < a - 0.05 || x.t > z + 0.05);
    k = E.porPonto(k, n2(a), 1); k = E.porPonto(k, n2(b), f); k = E.porPonto(k, n2(h), f); k = E.porPonto(k, n2(z), 1);
    k.forEach((x) => { if (x.t >= a - 1e-6 && x.t <= z + 1e-6) x.interp = "bezier"; });
    c.anim.zoom = k;
  }
  function zoomAqui() {
    const p = outParaSrc(ED.outT);
    mudar(() => { zoomPunch(ED.edl.clipes[p.i], p.local, 0.3); ED.sel = p.i; ED.selTipo = "clipe"; ED.aba = "anim"; });
    toast("👊 Zoom suave colocado. Toque ▶ para ver. Mude a força na aba 👊 Animação.");
  }
  function textoAqui() {
    mudar(() => {
      ED.edl.textos.push({ t0: n2(ED.outT), t1: n2(Math.min(total(), ED.outT + 2.5)), texto: "TEXTO AQUI", y: 0.2, tam: 90, cor: "#FFFFFF" });
      ED.aba = "texto"; ED.selTipo = "texto"; ED.selK = ED.edl.textos.length - 1;
    });
    setTimeout(() => { const ins = document.querySelectorAll("#ed-painel [data-t-campo='texto']"); if (ins.length) { ins[ins.length - 1].focus(); ins[ins.length - 1].select(); } }, 50);
  }
  /** momento mais alto do vídeo final (pela forma de onda) — sem IA */
  function momentoMaisAlto() {
    const o = ED.s.onda || { porSegundo: 20, picos: [] }, T = total();
    let melhor = { t: T / 2, v: -1 };
    for (let t = Math.min(0.5, T / 4); t < T - Math.min(0.5, T / 4); t += 1 / o.porSegundo) {
      const p = outParaSrc(t), k = Math.floor((p.src - ED.s.offset) * o.porSegundo);
      let v = 0;
      for (let j = k - 2; j <= k + 2; j++) v += o.picos[j] || 0;   // média curtinha: um estalo isolado não ganha
      if (v > melhor.v) melhor = { t, v };
    }
    return melhor.t;
  }

  /* ───────── fala: pausas e vícios (sem IA) ───────── */
  /** pedaços do ORIGINAL → pedaços do vídeo final (um silêncio pode cair em mais de um trecho) */
  function srcParaFinal(ini, fim) {
    const out = [];
    let pos = 0;
    ED.edl.clipes.forEach((c) => {
      const a = Math.max(ini, c.ini), b = Math.min(fim, c.fim);
      if (b > a) out.push({ ini: pos + (a - c.ini) / c.vel, fim: pos + (b - c.ini) / c.vel });
      pos += durC(c);
    });
    return out;
  }
  async function tirarPausas(minimo, comoReceita) {
    toast("🤫 Procurando os silêncios na sua voz…");
    const r = await post("/api/editor/silencios", { eid: ED.eid, minimo, limiar: -35 }).catch(() => ({ erro: "o app não respondeu" }));
    if (r.erro) { toast("⚠ " + r.erro); return 0; }
    const manter = 0.12, q = 1 / fps();       // como o find_pauses do FilmCraft: deixa um respiro dos dois lados
    const rs = [];
    r.silencios.forEach((s) => srcParaFinal(s.ini, s.fim).forEach((x) => {
      let a = E.snap(x.ini + manter, fps()); if (a < x.ini + manter - 1e-9) a += q;
      const b = E.snap(x.fim - manter, fps());
      if (b - a >= 0.1) rs.push({ ini: a, fim: b });
    }));
    if (!rs.length) { toast("Não achei pausas longas — o vídeo já está bem corrido 👍"); return 0; }
    const res = E.apagarIntervalos(ED.edl.clipes, rs);
    if (res.clipes.length > 110) { toast("Pausas demais para tirar de uma vez — aumente o tamanho mínimo da pausa."); return 0; }
    const fn = () => { ED.edl.clipes = res.clipes; };
    if (comoReceita) fn(); else mudar(fn);
    limitarSel();
    if (!comoReceita) toast(`🤫 Tirei ${rs.length} pausa(s) — ${res.removido.toFixed(1)} s a menos. Não gostou? ↶ Desfazer.`, 5000);
    return rs.length;
  }
  function tirarVicios() {
    const ws = palavrasSeq(true), hits = E.acharVicios(ws);
    if (!hits.length) return toast("Nenhum \"éé\", \"né\" ou \"tipo assim\" encontrado 👍");
    const rs = E.intervalosVicios(ws, hits, fps());
    const res = E.apagarIntervalos(ED.edl.clipes, rs);
    mudar(() => { ED.edl.clipes = res.clipes; });
    limitarSel();
    toast(`🗣️ Tirei ${hits.length} vício(s) de fala — ${res.removido.toFixed(1)} s. ↶ Desfazer se não gostou.`, 5000);
  }
  async function transcrever() {
    const r = await post("/api/editor/transcrever", { eid: ED.eid }).catch(() => ({ erro: "o app não respondeu" }));
    if (r.erro) return toast("⚠ " + r.erro);
    ED.s.fala = { estado: "fazendo", fase: "começando…" };
    renderPainel();
    acompanharFala();
  }
  async function acompanharFala() {
    const e = await getJson("/api/editor/estado?eid=" + encodeURIComponent(ED.eid)).catch(() => null);
    if (!e || $("#editor").hidden) return;
    ED.s.fala = e.fala || {};
    if (ED.s.fala.estado === "fazendo") {
      const f = $("#ed-fala-fase");
      if (f) f.textContent = ED.s.fala.fase || "ouvindo…";
      return setTimeout(acompanharFala, 1000);
    }
    if (ED.s.fala.estado === "pronto") {
      ED.s.palavras = e.palavras || [];
      if (ED.s.palavras.length && !ED.edl.legenda.ativa) mudar(() => { ED.edl.legenda.ativa = true; }, true);
      toast(`🎙️ Pronto: ${ED.s.palavras.length} palavras. Agora dá para editar pelo texto.`);
    } else if (ED.s.fala.estado === "erro") toast("⚠ " + (ED.s.fala.erro || "não consegui transcrever"), 6000);
    renderPainel();
  }

  /* ───────── receitas (edições prontas, sem IA) ───────── */
  const RECEITAS = [
    ["jogada", "🎮 Short de jogada", "zoom suave no momento mais alto + whoosh e impacto + filtro Dramático + legenda (se tiver fala)"],
    ["pausas", "🤫 Tirar as pausas", "corta os silêncios da sua voz (mais de 0,6 s), deixando um respiro"],
    ["cinema", "🎬 Cara de cinema", "filtro Cinema (azul e laranja) em tudo + vinheta nas bordas"],
    ["suave", "✨ Cortes suaves", "transição Dissolver de 0,4 s em todos os cortes"],
  ];
  function renderReceitas() {
    $("#ed-receitas").innerHTML = `<p class="ed-nota">Um clique e pronto. Tudo pode ser desfeito com ↶.</p>` +
      RECEITAS.map(([id, n, d]) => `<button type="button" class="ed-receita" data-receita="${id}"><b>${n}</b><span>${d}</span></button>`).join("");
  }
  async function aplicarReceita(id) {
    pausar();
    if (id === "pausas") return tirarPausas(0.6);
    guardar();
    const cs = ED.edl.clipes;
    if (id === "jogada") {
      const t = momentoMaisAlto(), p = outParaSrc(t);
      zoomPunch(cs[p.i], p.local, 0.3);
      ED.edl.sfx = ED.edl.sfx.filter((x) => Math.abs(x.t - t) > 0.6);
      ED.edl.sfx.push({ t: n2(Math.max(0, t - 0.3)), tipo: "sweep" }, { t: n2(t), tipo: "hit" });
      cs.forEach((c) => { c.cor.look = "dramatico"; c.cor.forca = 60; });
      if ((ED.s.palavras || []).length) ED.edl.legenda.ativa = true;
      buscar(Math.max(0, t - 1.5));
      toast(`🎮 Pronto! Zoom e sons em ${fmt(t)} (o momento mais alto). ${(ED.s.palavras || []).length ? "" : "Para legenda, use 💬 Fala → Transcrever."}`, 6000);
    } else if (id === "cinema") {
      cs.forEach((c) => { c.cor.look = "cinema"; c.cor.forca = 80; });
      ED.edl.vinheta = Math.max(ED.edl.vinheta || 0, 35);
      toast("🎬 Filtro Cinema + vinheta aplicados.");
    } else if (id === "suave") {
      if (cs.length < 2) { ED.hist.pop(); return toast("Precisa de pelo menos 2 trechos (use ✂️ Dividir e apague algo antes)."); }
      cs.slice(0, -1).forEach((c) => { c.trans = { tipo: "dissolver", d: 0.4 }; });
      toast(`✨ Dissolver em ${cs.length - 1} corte(s).`);
    }
    renderTudo(); agendarSalvar();
  }

  /* ───────── painel da direita ───────── */
  const nomeTrans = (id) => ((ED.s.transicoes || []).find((t) => t.id === id) || { nome: id }).nome;
  function abas() {
    const L = [["clipe", "✂️ Trecho"], ["fala", "💬 Fala"], ["texto", "🔤 Texto"], ["filtro", "🎨 Filtros"], ["trans", "✨ Transição"],
               ["anim", "👊 Animação"], ["som", "🔊 Som"], ["atalhos", "❔ Ajuda"]];
    $("#ed-abas").innerHTML = L.map(([id, n]) => `<button type="button" data-ed-aba="${id}" class="${ED.aba === id ? "ativo" : ""}">${n}</button>`).join("");
  }
  const DICAS = {
    clipe: "Um <b>trecho</b> é um pedaço do vídeo. Clique nele na linha de baixo para escolher. Mude a velocidade e o volume aqui.",
    fala: "Edite o vídeo <b>pelo texto</b>: selecione palavras (clique e arraste) e aperte Apagar — o vídeo é cortado junto. Os botões de cima limpam pausas e \"éé\" sozinhos.",
    texto: "Leve o cursor vermelho até o momento e clique em <b>🔤 Texto aqui</b>. Na prévia, arraste o texto para cima ou para baixo.",
    filtro: "Clique num filtro para mudar as cores <b>do trecho escolhido</b>. As miniaturas usam a imagem do seu vídeo.",
    trans: "Transição é o efeito na <b>passagem</b> de um trecho para o outro. Passe o mouse para ver como fica.",
    anim: "<b>👊 Zoom aqui</b> aproxima rápido e volta suave no ponto do cursor — ótimo para a hora da jogada.",
    som: "Os sons entram onde está o cursor. Arraste a marquinha na linha do tempo para mudar.",
  };
  function dica(aba) {
    if (!DICAS[aba] || localStorage.getItem("edDica_" + aba)) return "";
    return `<div class="ed-dica"><span>💡 ${DICAS[aba]}</span><button type="button" class="link" data-dica-ok="${aba}">Entendi</button></div>`;
  }
  function renderPainel() {
    if (!ED.edl) return;
    abas();
    const P = $("#ed-painel"), c = ED.edl.clipes[ED.sel];
    const cab = `<h4>Trecho ${ED.sel + 1} de ${ED.edl.clipes.length} <small>${durC(c).toFixed(1)} s no vídeo${avancado() ? ` · ${fmt(c.ini)}–${fmt(c.fim)} do original` : ""}</small></h4>`;
    let h = dica(ED.aba);
    if (ED.aba === "clipe") {
      const V = avancado() ? VEL_AVANCADO : VEL_SIMPLES;
      h += cab + `<div class="ed-campo"><span>⏩ Velocidade</span><div class="ed-seg">${V.map((x) => `<button type="button" data-vel="${x}" class="${Math.abs(x - c.vel) < 1e-3 ? "ativo" : ""}">${String(x).replace(".", ",")}×</button>`).join("")}</div>
          ${V.includes(c.vel) ? "" : `<p class="ed-nota">agora: ${c.vel.toFixed(2).replace(".", ",")}× (esticado)</p>`}</div>
        ${separado()
          ? `<label class="ed-campo"><span>🎙️ Volume da sua voz <b>${c.volVoz}%</b></span><input type="range" min="0" max="200" step="5" data-c-campo="volVoz" value="${c.volVoz}"></label>
             <label class="ed-campo"><span>🎮 Volume do jogo <b>${c.volJogo}%</b></span><input type="range" min="0" max="200" step="5" data-c-campo="volJogo" value="${c.volJogo}"></label>`
          : `<label class="ed-campo"><span>🔊 Volume <b>${c.volVoz}%</b></span><input type="range" min="0" max="200" step="5" data-c-campo="volVoz" value="${c.volVoz}"></label>`}
        <div class="ed-campo"><span>◐ Entrar / sair suave</span>
          <label class="ed-ck"><input type="checkbox" data-c-campo="fadeIn" ${c.fadeIn ? "checked" : ""}> surgir do preto no começo</label>
          <label class="ed-ck"><input type="checkbox" data-c-campo="fadeOut" ${c.fadeOut ? "checked" : ""}> sumir no preto no fim</label></div>
        ${ED.edl.formato === "9:16" ? `<div class="ed-campo"><span>↔ O que aparece na tela</span><p class="ed-nota">Arraste o vídeo na prévia para os lados.</p>
          <button type="button" class="secundario" data-acao-ed="cx-todos">usar este enquadramento em todos os trechos</button></div>` : ""}
        <div class="ed-linha-botoes"><button type="button" class="secundario" data-acao-ed="duplicar">⧉ Duplicar</button>
          <button type="button" class="secundario" data-acao-ed="apagar">🗑 Apagar e juntar</button></div>`;
    } else if (ED.aba === "fala") {
      h += painelFala();
    } else if (ED.aba === "texto") {
      h += `<h4>Textos na tela (${ED.edl.textos.length})</h4>` + (ED.edl.textos.map((t, k) => `<div class="ed-cartao${ED.selTipo === "texto" && ED.selK === k ? " sel" : ""}">
          <input data-t-campo="texto" data-k="${k}" value="${escapa(t.texto)}" maxlength="120">
          <div class="ed-linha">aparece de <input type="number" step="0.1" min="0" data-t-campo="t0" data-k="${k}" value="${t.t0}" style="width:70px"> até
            <input type="number" step="0.1" min="0" data-t-campo="t1" data-k="${k}" value="${t.t1}" style="width:70px"> s</div>
          <div class="ed-linha">🎨 <input type="color" data-t-campo="cor" data-k="${k}" value="${escapa(t.cor)}"> tamanho
            <input type="number" min="30" max="200" data-t-campo="tam" data-k="${k}" value="${t.tam}" style="width:64px">
            <button type="button" class="link perigo-link" data-texto-tirar="${k}">🗑</button></div>
        </div>`).join("") || `<p class="ed-nota">Nenhum texto ainda.</p>`) +
        `<button type="button" class="secundario" data-acao-ed="texto">🔤 Texto aqui (no cursor)</button>`;
    } else if (ED.aba === "filtro") {
      h += cab + painelFiltros(c);
    } else if (ED.aba === "trans") {
      h += painelTrans();
    } else if (ED.aba === "anim") {
      h += cab + painelAnim(c);
    } else if (ED.aba === "som") {
      const ms = ED.s.musicas || [], mu = ED.edl.musica;
      h += `<h4>Efeitos sonoros</h4>
        <div class="ed-linha-botoes"><button type="button" class="secundario" data-sfx="hit">💥 Impacto aqui</button><button type="button" class="secundario" data-sfx="sweep">💨 Whoosh aqui</button></div>
        ${ED.edl.sfx.map((x, k) => `<div class="ed-linha">${x.tipo === "hit" ? "💥 impacto" : "💨 whoosh"} em ${x.t.toFixed(1)} s <button type="button" class="link perigo-link" data-sfx-tirar="${k}">✕</button></div>`).join("")}
        <h4>🎵 Música de fundo</h4>
        <select data-mu="nome"><option value="">sem música</option>${ms.map((m) => `<option value="${escapa(m)}"${m === mu.nome ? " selected" : ""}>${escapa(m)}</option>`).join("")}</select>
        <label class="ed-campo"><span>Volume da música <b>${mu.vol}%</b></span><input type="range" min="0" max="100" step="5" data-mu="vol" value="${mu.vol}"></label>
        ${ms.length ? "" : `<p class="ed-nota">Nenhuma música na pasta. Adicione no Novo vídeo → 5 · Música.</p>`}`;
    } else {
      h += `<h4>Como usar</h4>
        <ol class="ed-ajuda"><li><b>Corte</b>: toque ▶; na parte chata aperte ✂️ Dividir, escolha a parte e 🗑 Apagar e juntar.</li>
          <li><b>Legenda/texto</b>: aba 💬 Fala → Transcrever e marque "Colocar legenda"; ou 🔤 Texto aqui.</li>
          <li><b>Exporte</b>: ⬇ Exportar vídeo. Fica na pasta Editados.</li></ol>
        <p class="ed-nota">Errou? <b>↶ Desfazer</b> (Ctrl+Z). Tudo é salvo sozinho — pode fechar e voltar depois.</p>
        <button type="button" class="secundario" data-acao-ed="guia">Mostrar o guia de 3 passos de novo</button>
        <h4>Atalhos do teclado</h4><table class="ed-atalhos">
        <tr><td><kbd>Espaço</kbd></td><td>tocar / pausar</td></tr><tr><td><kbd>S</kbd></td><td>dividir no cursor</td></tr>
        <tr><td><kbd>Delete</kbd></td><td>apagar e juntar</td></tr><tr><td><kbd>J</kbd> <kbd>K</kbd> <kbd>L</kbd></td><td>voltar 1 s · pausar · tocar (L de novo = mais rápido)</td></tr>
        <tr><td><kbd>←</kbd> <kbd>→</kbd></td><td>um quadro para trás / frente (com Shift: 1 s)</td></tr>
        <tr><td><kbd>Z</kbd></td><td>zoom suave no cursor</td></tr><tr><td><kbd>T</kbd></td><td>texto no cursor</td></tr>
        <tr><td><kbd>Ctrl</kbd>+<kbd>Z</kbd></td><td>desfazer</td></tr><tr><td><kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Z</kbd></td><td>refazer</td></tr>
        <tr><td><kbd>Home</kbd></td><td>voltar ao começo</td></tr><tr><td><kbd>Esc</kbd></td><td>fechar o editor (fica salvo)</td></tr></table>`;
    }
    P.innerHTML = h;
    if (ED.aba === "filtro") miniaturasFiltros();
    if (ED.aba === "fala") { ED.wsAtual = -1; marcarPalavraAtual(); }
  }

  function painelFala() {
    const temFala = (ED.s.palavras || []).length > 0, fz = ED.s.fala || {};
    let h = `<h4>Limpar a fala <small>sem IA — pelo volume da sua voz</small></h4>
      <div class="ed-linha">pausas maiores que <select id="ed-pausa-min">${[0.4, 0.6, 0.8, 1, 1.5, 2].map((x) => `<option value="${x}"${x === 0.6 ? " selected" : ""}>${String(x).replace(".", ",")} s</option>`).join("")}</select></div>
      <div class="ed-linha-botoes"><button type="button" class="secundario" data-acao-ed="pausas">🤫 Tirar pausas</button>
        <button type="button" class="secundario" data-acao-ed="vicios"${temFala ? "" : " disabled title='primeiro transcreva a fala'"}>🗣️ Tirar "éé", "né"…</button></div>`;
    if (fz.estado === "fazendo") {
      h += `<div class="ed-cartao"><b><span class="ed-spin mini"></span> Transcrevendo…</b><span class="ed-nota" id="ed-fala-fase">${escapa(fz.fase || "")}</span></div>`;
    } else if (!temFala) {
      h += `<h4>Editar pelo texto</h4><p class="ed-nota">Para ver o que foi falado (e pôr legenda), o app escuta o áudio com o Whisper <b>no seu PC</b> (placa de vídeo). Leva poucos segundos por minuto de vídeo.</p>
        <button type="button" class="primario" data-acao-ed="transcrever">🎙️ Transcrever a fala</button>
        ${fz.estado === "erro" ? `<p class="ed-nota perigo">⚠ ${escapa(fz.erro || "")}</p>` : ""}`;
    } else {
      ED.ws = palavrasSeq(true);
      const ws = ED.ws, sel = ED.falaSel, achou = new Set();
      if (ED.busca) E.buscar(ws, ED.busca).forEach(([a, b]) => { for (let k = a; k < b; k++) achou.add(k); });
      h += `<label class="ed-ck"><input type="checkbox" data-leg="ativa" ${ED.edl.legenda.ativa ? "checked" : ""}> <b>Colocar legenda no vídeo</b> (estilo do canal)</label>
        <div class="ed-linha"><input id="ed-busca" placeholder="🔎 procurar palavra…" value="${escapa(ED.busca)}" style="flex:1"></div>
        <div class="ed-fala-acoes" id="ed-fala-acoes">${sel ? `<b>${Math.abs(sel[1] - sel[0]) + 1} palavra(s)</b>
          <button type="button" class="secundario" data-acao-ed="fala-ouvir">▶ Ouvir</button>
          <button type="button" class="secundario perigo-bt" data-acao-ed="fala-apagar">✂️ Apagar do vídeo</button>
          <button type="button" class="link" data-acao-ed="fala-limpar">cancelar</button>` : `<span class="ed-nota">Clique e arraste nas palavras para escolher. Duplo clique corrige a legenda.</span>`}</div>
        <div class="ed-fala" id="ed-fala">${E.paragrafos(ws, 1.0).map(([a, b]) => `<p><small>${fmt(ws[a].start)}</small>${ws.slice(a, b).map((w, j) => {
          const k = a + j, s = sel && k >= Math.min(...sel) && k <= Math.max(...sel);
          return `<span class="ed-w${s ? " sel" : ""}${achou.has(k) ? " achou" : ""}${w.text ? "" : " vazia"}" data-w="${k}">${escapa(w.text || "∅")}</span>`;
        }).join(" ")}</p>`).join("")}</div>`;
    }
    return h;
  }
  function marcarPalavraAtual() {
    if (!ED.ws.length) return;
    const k = E.palavraEm(ED.ws, ED.outT) ?? -1;
    if (k === ED.wsAtual) return;
    const ant = document.querySelector("#ed-fala .ed-w.agora");
    if (ant) ant.classList.remove("agora");
    ED.wsAtual = k;
    const el = k >= 0 && document.querySelector(`#ed-fala [data-w="${k}"]`);
    if (el) { el.classList.add("agora"); if (ED.playing) el.scrollIntoView({ block: "nearest" }); }
  }
  function falaPointerDown(e) {
    const w = e.target.closest("#ed-fala [data-w]");
    if (!w || e.detail > 1) return;
    const k0 = Number(w.dataset.w);
    ED.falaSel = e.shiftKey && ED.falaSel ? [ED.falaSel[0], k0] : [k0, k0];
    pintarSel();
    buscar(ED.ws[k0].start + 0.001);
    const mover = (m) => {
      const el = document.elementFromPoint(m.clientX, m.clientY), ww = el && el.closest && el.closest("#ed-fala [data-w]");
      if (ww) { ED.falaSel = [ED.falaSel[0], Number(ww.dataset.w)]; pintarSel(); }
    };
    arrastar(mover, () => { renderFalaAcoes(); });
  }
  function pintarSel() {
    const [a, b] = [Math.min(...ED.falaSel), Math.max(...ED.falaSel)];
    document.querySelectorAll("#ed-fala [data-w]").forEach((el) => { const k = Number(el.dataset.w); el.classList.toggle("sel", k >= a && k <= b); });
  }
  function renderFalaAcoes() {
    const box = $("#ed-fala-acoes");
    if (!box) return;
    const sel = ED.falaSel;
    box.innerHTML = sel ? `<b>${Math.abs(sel[1] - sel[0]) + 1} palavra(s)</b>
      <button type="button" class="secundario" data-acao-ed="fala-ouvir">▶ Ouvir</button>
      <button type="button" class="secundario perigo-bt" data-acao-ed="fala-apagar">✂️ Apagar do vídeo</button>
      <button type="button" class="link" data-acao-ed="fala-limpar">cancelar</button>` : `<span class="ed-nota">Clique e arraste nas palavras para escolher.</span>`;
  }
  function apagarFalaSel() {
    const [a, b] = [Math.min(...ED.falaSel), Math.max(...ED.falaSel)];
    const r = E.intervaloPalavras(ED.ws, a, b, fps());
    if (!r) return;
    const res = E.apagarIntervalos(ED.edl.clipes, [r]);
    if (!res.clipes.length || E.total(res.clipes) < 0.2) return toast("Não dá para apagar o vídeo todo 🙂");
    ED.falaSel = null;
    mudar(() => { ED.edl.clipes = res.clipes; });
    limitarSel();
    buscar(Math.max(0, r.ini - 0.5));
    toast(`✂️ Cortei ${res.removido.toFixed(1)} s do vídeo. ↶ Desfazer se errou.`);
  }

  function painelFiltros(c) {
    const looks = ED.s.looks || [{ id: "", nome: "Nenhum" }];
    let h = `<div class="ed-looks">${looks.map((l) => `<button type="button" class="ed-look${(c.cor.look || "") === l.id ? " ativo" : ""}" data-look="${l.id}">
        <canvas width="54" height="96" data-mini="${l.id}"></canvas><span>${escapa(l.nome.replace(/ \(.*\)/, ""))}</span></button>`).join("")}</div>
      ${c.cor.look ? `<label class="ed-campo"><span>Força do filtro <b>${Math.round(c.cor.forca)}%</b></span><input type="range" min="0" max="100" step="5" data-cor="forca" value="${c.cor.forca}"></label>` : ""}`;
    if (avancado()) {
      h += `<label class="ed-campo"><span>Contraste <b>${c.cor.contraste}</b></span><input type="range" min="-100" max="100" step="5" data-cor="contraste" value="${c.cor.contraste}"></label>
        <label class="ed-campo"><span>Saturação (cores mais fortes) <b>${c.cor.sat}%</b></span><input type="range" min="0" max="200" step="5" data-cor="sat" value="${c.cor.sat}"></label>
        <label class="ed-campo"><span>Vibração (realça só o que está apagado) <b>${c.cor.vib}</b></span><input type="range" min="-100" max="100" step="5" data-cor="vib" value="${c.cor.vib}"></label>`;
    }
    h += `<div class="ed-linha-botoes"><button type="button" class="secundario" data-acao-ed="cor-todos">usar este filtro em todos os trechos</button></div>
      <h4>Vinheta <small>bordas mais escuras — no vídeo todo</small></h4>
      <label class="ed-campo"><span>Quanto <b>${ED.edl.vinheta || 0}</b></span><input type="range" min="0" max="100" step="5" data-vinheta="1" value="${ED.edl.vinheta || 0}"></label>`;
    return h;
  }
  /** miniaturas com a imagem do SEU vídeo (quadro atual) passando pela mesma conta de cor */
  function miniaturasFiltros() {
    const v = $("#ed-video");
    if (!v.videoWidth) return;
    if (!GLmini) {
      const cv = document.createElement("canvas");
      cv.width = 160; cv.height = Math.round(160 * v.videoHeight / v.videoWidth);
      GLmini = { cv, gl: criarGL(cv) };
    }
    if (!GLmini.gl) return;
    const c = ED.edl.clipes[ED.sel], ar = v.videoWidth / v.videoHeight;
    document.querySelectorAll("#ed-painel canvas[data-mini]").forEach((m) => {
      const cor = { ...c.cor, look: m.dataset.mini, forca: m.dataset.mini ? Math.max(60, c.cor.forca) : 100 };
      if (!GLmini.gl.desenhar(v, cor)) return;
      const ctx = m.getContext("2d"), W = GLmini.cv.width, H = GLmini.cv.height;
      const sw = Math.min(W, H * 9 / 16 * (ar > 1 ? 1 : ar)), sx = Math.max(0, Math.min(W - sw, c.cx * W - sw / 2));
      ctx.drawImage(GLmini.cv, sx, 0, sw, H, 0, 0, m.width, m.height);
    });
  }

  function painelTrans() {
    const cs = ED.edl.clipes, k = ED.sel;
    if (cs.length < 2) return `<h4>Transições</h4><p class="ed-nota">Só existe 1 trecho. Use ✂️ Dividir (e apague algo) para ter um corte — aí dá para pôr uma transição nele.</p>`;
    if (k >= cs.length - 1) return `<h4>Transições</h4><p class="ed-nota">O trecho ${k + 1} é o último. Escolha um trecho que tenha outro depois, ou clique no <b>+</b> entre dois trechos na linha do tempo.</p>`;
    const tr = cs[k].trans, L = [{ id: "", nome: "Nenhuma (corte seco)" }, ...(ED.s.transicoes || [])];
    return `<h4>Passagem do trecho ${k + 1} → ${k + 2}</h4>
      <div class="ed-trs">${L.map((t) => `<button type="button" class="ed-tr${(tr.tipo || "") === t.id ? " ativo" : ""}" data-trans="${t.id}"${t.id ? ` data-demo="${t.id}"` : ""}>
        ${t.id ? `<video muted loop playsinline preload="metadata" src="/api/editor/demo-transicao?tipo=${encodeURIComponent(t.id)}#t=0.95"></video>` : `<div class="ed-tr-seco">✂️</div>`}
        <span>${escapa(t.nome)}</span></button>`).join("")}</div>
      ${tr.tipo ? `<div class="ed-campo"><span>Duração</span><div class="ed-seg">${[0.3, 0.5, 0.8, 1.2].map((d) => `<button type="button" data-trans-d="${d}" class="${Math.abs(d - tr.d) < 1e-3 ? "ativo" : ""}">${String(d).replace(".", ",")} s</button>`).join("")}</div></div>
        <div class="ed-linha-botoes"><button type="button" class="primario" data-acao-ed="trans-ver">▶ Ver a transição de verdade</button>
        <button type="button" class="secundario" data-acao-ed="trans-todos">usar em todos os cortes</button></div>` : ""}
      <p class="ed-nota">A transição acontece no meio do corte e não muda o tamanho do vídeo.</p>`;
  }
  async function verTransicao() {
    const m = $("#ed-modal-trans"), vv = $("#ed-mt-video");
    m.hidden = false; vv.removeAttribute("src"); $("#ed-mt-txt").innerHTML = `<span class="ed-spin mini"></span> fazendo a prévia (2 s, de verdade)…`;
    const r = await post("/api/editor/previa-transicao", { eid: ED.eid, edl: ED.edl, k: ED.sel }).catch(() => ({ erro: "o app não respondeu" }));
    if (r.erro) { $("#ed-mt-txt").textContent = "⚠ " + r.erro; return; }
    $("#ed-mt-txt").textContent = `${nomeTrans(ED.edl.clipes[ED.sel].trans.tipo)} — trecho ${ED.sel + 1} → ${ED.sel + 2}`;
    vv.src = `/api/editor/previa-transicao?eid=${encodeURIComponent(ED.eid)}&k=${ED.sel}&t=${Date.now()}`;
    vv.play().catch(() => {});
  }

  function painelAnim(c) {
    const k = c.anim.zoom;
    let h = `<div class="ed-linha-botoes"><button type="button" class="primario" data-acao-ed="punch">👊 Zoom aqui (no cursor)</button>
        <button type="button" class="secundario" data-acao-ed="lento">🐢 Zoom lento no trecho todo</button>
        ${k.length || c.zooms.length ? `<button type="button" class="link perigo-link" data-acao-ed="anim-limpar">tirar animações</button>` : ""}</div>`;
    if (!k.length) return h + `<p class="ed-nota">Sem animação neste trecho.</p>`;
    const pico = Math.max(...k.map((x) => x.v));
    h += `<label class="ed-campo"><span>Força do zoom <b>${Math.round((pico - 1) * 100)}%</b></span><input type="range" min="5" max="80" step="5" data-anim-forca="1" value="${Math.round((pico - 1) * 100)}"></label>`;
    if (avancado()) {
      h += `<h4>Pontos de animação <small>o zoom vai de um ponto ao outro</small></h4>` + k.map((x, j) => `<div class="ed-linha">
          <button type="button" class="link" data-kf-ir="${j}" title="ir até este ponto">⏱ ${x.t.toFixed(2)} s</button>
          zoom <input type="number" min="100" max="300" step="5" data-kf-v="${j}" value="${Math.round(x.v * 100)}" style="width:62px">%
          <select data-kf-interp="${j}">${E.INTERP.map((i) => `<option value="${i}"${x.interp === i ? " selected" : ""}>${INTERP_NOME[i]}</option>`).join("")}</select>
          <button type="button" class="link perigo-link" data-kf-tirar="${j}">✕</button></div>`).join("") +
        `<button type="button" class="secundario" data-acao-ed="kf-aqui">+ ponto no cursor</button>`;
    }
    return h;
  }

  /* ───────── eventos do painel ───────── */
  let timerPainel = null;
  function historicoSuave() { if (!timerPainel) guardar(); clearTimeout(timerPainel); timerPainel = setTimeout(() => { timerPainel = null; }, 800); }
  function rotuloRange(el, txt) { const b = el.previousElementSibling && el.previousElementSibling.querySelector("b"); if (b) b.textContent = txt; }
  function painelInput(e) {
    const el = e.target, c = ED.edl.clipes[ED.sel];
    if (el.id === "ed-busca") {
      ED.busca = el.value; ED.buscaI = -1;
      const achou = new Set();
      if (ED.busca) E.buscar(ED.ws, ED.busca).forEach(([a, b]) => { for (let k = a; k < b; k++) achou.add(k); });
      document.querySelectorAll("#ed-fala [data-w]").forEach((w) => w.classList.toggle("achou", achou.has(Number(w.dataset.w))));
      return;
    }
    if (el.dataset.cCampo && el.type !== "checkbox") {
      historicoSuave(); c[el.dataset.cCampo] = Number(el.value); rotuloRange(el, el.value + "%"); renderTimeline(); desenharPrevia(); agendarSalvar();
    } else if (el.dataset.cor) {
      historicoSuave();
      c.cor[el.dataset.cor] = Number(el.value);
      rotuloRange(el, el.dataset.cor === "forca" || el.dataset.cor === "sat" ? el.value + "%" : el.value);
      desenharPrevia(); agendarSalvar();
    } else if (el.dataset.vinheta) {
      historicoSuave(); ED.edl.vinheta = Number(el.value); rotuloRange(el, el.value); desenharPrevia(); agendarSalvar();
    } else if (el.dataset.animForca) {
      historicoSuave();
      const f = 1 + Number(el.value) / 100, pico = Math.max(...c.anim.zoom.map((x) => x.v));
      c.anim.zoom.forEach((x) => { if (pico > 1) x.v = n2(1 + (x.v - 1) * (f - 1) / (pico - 1)); });
      rotuloRange(el, el.value + "%"); desenharPrevia(); agendarSalvar();
    } else if (el.dataset.tCampo) {
      historicoSuave();
      const t = ED.edl.textos[Number(el.dataset.k)], k = el.dataset.tCampo;
      t[k] = (k === "texto" || k === "cor") ? el.value : Number(el.value);
      if (t.t1 < t.t0 + 0.2) t.t1 = n2(t.t0 + 0.2);
      renderTimeline(); desenharPrevia(); agendarSalvar();
    } else if (el.dataset.mu === "vol") {
      historicoSuave(); ED.edl.musica.vol = Number(el.value); rotuloRange(el, el.value + "%"); agendarSalvar();
    }
  }
  function painelChange(e) {
    const el = e.target, c = ED.edl.clipes[ED.sel];
    if (el.dataset.cCampo && el.type === "checkbox") mudar(() => { c[el.dataset.cCampo] = el.checked; });
    else if (el.dataset.leg) mudar(() => { ED.edl.legenda.ativa = el.checked; });
    else if (el.dataset.mu === "nome") mudar(() => { ED.edl.musica.nome = el.value; });
    else if (el.dataset.kfV) mudar(() => { c.anim.zoom[Number(el.dataset.kfV)].v = Math.max(1, Math.min(3, Number(el.value) / 100)); });
    else if (el.dataset.kfInterp) mudar(() => { c.anim.zoom[Number(el.dataset.kfInterp)].interp = el.value; });
    else if (el.classList.contains("ed-w-input")) salvarPalavra(el);
    else if (["cor", "vinheta", "animForca"].some((k) => el.dataset[k]) || el.dataset.cCampo) renderTimeline();
  }
  function painelKeydown(e) {
    const el = e.target;
    if (el.id === "ed-busca" && e.key === "Enter") {
      e.preventDefault();
      const hits = E.buscar(ED.ws, ED.busca);
      if (!hits.length) return toast("Não achei essa palavra.");
      ED.buscaI = (ED.buscaI + 1) % hits.length;
      const [a, b] = hits[ED.buscaI];
      ED.falaSel = [a, b - 1]; pintarSel(); renderFalaAcoes(); buscar(ED.ws[a].start + 0.001);
      const w = document.querySelector(`#ed-fala [data-w="${a}"]`); if (w) w.scrollIntoView({ block: "center" });
    } else if (el.classList.contains("ed-w-input") && e.key === "Enter") { e.preventDefault(); el.blur(); }
  }
  function painelDblClick(e) {
    const w = e.target.closest("#ed-fala [data-w]");
    if (!w) return;
    const k = Number(w.dataset.w), ws = ED.ws[k];
    const inp = document.createElement("input");
    inp.className = "ed-w-input"; inp.value = ws.text; inp.dataset.idx = ws.index; inp.size = Math.max(3, ws.text.length + 1);
    w.replaceWith(inp); inp.focus(); inp.select();
    inp.addEventListener("blur", () => salvarPalavra(inp), { once: true });
  }
  function salvarPalavra(inp) {
    if (inp.dataset.feito) return;
    inp.dataset.feito = "1";
    mudar(() => { ED.edl.legenda.palavras[inp.dataset.idx] = inp.value; });
  }
  function painelClick(e) {
    const b = e.target.closest("button");
    if (!b) return;
    const c = ED.edl.clipes[ED.sel];
    if (b.dataset.dicaOk) { localStorage.setItem("edDica_" + b.dataset.dicaOk, "1"); return renderPainel(); }
    if (b.dataset.vel) return mudar(() => { ED.edl.clipes = E.mudarVelocidade(ED.edl.clipes, ED.sel, Number(b.dataset.vel)); });
    if (b.dataset.look !== undefined) return mudar(() => { c.cor.look = b.dataset.look; if (b.dataset.look && !c.cor.forca) c.cor.forca = 100; });
    if (b.dataset.trans !== undefined) return mudar(() => { c.trans.tipo = b.dataset.trans; c.trans.d = c.trans.d || 0.5; });
    if (b.dataset.transD) return mudar(() => { c.trans.d = Number(b.dataset.transD); });
    if (b.dataset.textoTirar) return mudar(() => { ED.edl.textos.splice(Number(b.dataset.textoTirar), 1); ED.selTipo = "clipe"; });
    if (b.dataset.sfxTirar) return mudar(() => { ED.edl.sfx.splice(Number(b.dataset.sfxTirar), 1); ED.selTipo = "clipe"; });
    if (b.dataset.sfx) { mudar(() => { ED.edl.sfx.push({ t: n2(ED.outT), tipo: b.dataset.sfx }); }); return toast(b.dataset.sfx === "hit" ? "💥 Impacto colocado." : "💨 Whoosh colocado."); }
    if (b.dataset.kfIr) return buscar(inicioC(ED.sel) + c.anim.zoom[Number(b.dataset.kfIr)].t);
    if (b.dataset.kfTirar) return mudar(() => { c.anim.zoom.splice(Number(b.dataset.kfTirar), 1); });
    switch (b.dataset.acaoEd) {
      case "apagar": return apagarClipe();
      case "duplicar": return duplicar();
      case "texto": return textoAqui();
      case "cx-todos": mudar(() => { ED.edl.clipes.forEach((x) => { x.cx = c.cx; }); }); return toast("Enquadramento aplicado em todos os trechos.");
      case "cor-todos": mudar(() => { ED.edl.clipes.forEach((x) => { x.cor = { ...c.cor }; }); }); return toast("🎨 Filtro aplicado em todos os trechos.");
      case "trans-todos": mudar(() => { ED.edl.clipes.slice(0, -1).forEach((x) => { x.trans = { ...c.trans }; }); }); return toast("✨ Transição em todos os cortes.");
      case "trans-ver": return verTransicao();
      case "pausas": return tirarPausas(Number(($("#ed-pausa-min") || {}).value || 0.6));
      case "vicios": return tirarVicios();
      case "transcrever": return transcrever();
      case "fala-ouvir": { const a = Math.min(...ED.falaSel); buscar(ED.ws[a].start + 0.001); return tocar(); }
      case "fala-apagar": return apagarFalaSel();
      case "fala-limpar": ED.falaSel = null; pintarSelVazia(); return renderFalaAcoes();
      case "punch": return zoomAqui();
      case "lento": return mudar(() => { c.anim.zoom = [{ t: 0, v: 1, interp: "linear" }, { t: n2(durC(c)), v: 1.15, interp: "linear" }]; });
      case "anim-limpar": return mudar(() => { c.anim.zoom = []; c.zooms = []; });
      case "kf-aqui": {
        const p = outParaSrc(ED.outT);
        if (p.i !== ED.sel) return toast("Leve o cursor para dentro do trecho escolhido.");
        return mudar(() => { c.anim.zoom = E.porPonto(c.anim.zoom, n2(p.local), n2(E.valorEm(c.anim.zoom, p.local, 1))); });
      }
      case "guia": localStorage.removeItem("edGuia"); return renderGuia();
      default: break;
    }
  }
  function pintarSelVazia() { document.querySelectorAll("#ed-fala .ed-w.sel").forEach((el) => el.classList.remove("sel")); }
  function renderTudo() {
    if (!ED.edl) return;
    $("#ed-formato").value = ED.edl.formato;
    document.querySelectorAll("#ed-modo [data-modo]").forEach((b) => b.classList.toggle("ativo", b.dataset.modo === ED.modo));
    $("#ed-desfazer").disabled = !ED.hist.length;
    renderGuia(); renderFerramentas(); renderTimeline(); renderPainel(); desenharPrevia();
  }

  /* ───────── teclado ───────── */
  function teclas(e) {
    const ed = $("#editor");
    if (!ed || ed.hidden) return;
    const k = e.key, alvo = e.target, digitando = /^(INPUT|TEXTAREA|SELECT)$/.test(alvo.tagName) && alvo.type !== "range" && alvo.type !== "checkbox";
    if (k === "Escape") {
      e.preventDefault(); e.stopPropagation();
      if (!$("#ed-modal-trans").hidden) { $("#ed-modal-trans").hidden = true; return; }
      if (digitando) alvo.blur(); else fechar();
      return;
    }
    if (digitando) return;
    e.stopPropagation();       // as teclas do Revisar (A/R/E…) não valem dentro do editor
    if (!ED.edl) return;
    const ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && (k === "z" || k === "Z")) { e.preventDefault(); e.shiftKey ? refazer() : desfazer(); return; }
    if (ctrl && (k === "y" || k === "Y")) { e.preventDefault(); refazer(); return; }
    if (ctrl) return;
    const passo = e.shiftKey ? 1 : 1 / fps();
    switch (k) {
      case " ": e.preventDefault(); alternarPlay(); break;
      case "s": case "S": e.preventDefault(); dividir(); break;
      case "Delete": case "Backspace":
        e.preventDefault();
        if (ED.aba === "fala" && ED.falaSel) apagarFalaSel(); else apagarClipe();
        break;
      case "j": case "J": pausar(); buscar(ED.outT - 1); break;
      case "k": case "K": pausar(); break;
      case "l": case "L": tocar(ED.playing ? Math.min(2, ED.velL + 0.5) : 1); break;
      case "ArrowLeft": e.preventDefault(); pausar(); buscar(ED.outT - passo); break;
      case "ArrowRight": e.preventDefault(); pausar(); buscar(ED.outT + passo); break;
      case "z": case "Z": zoomAqui(); break;
      case "t": case "T": e.preventDefault(); textoAqui(); break;
      case "Home": buscar(0); break;
      default: break;
    }
  }

  /* ───────── exportar ───────── */
  async function exportar() {
    pausar();
    if (!ED.edl || !ED.edl.clipes.length || total() < 0.3) return toast("O vídeo está vazio — sobrou menos de meio segundo. Use ↶ Desfazer.");
    const st = $("#ed-exp-status"), bt = $("#ed-exportar");
    const r = await post("/api/editor/exportar", { eid: ED.eid, edl: ED.edl }).catch(() => ({ erro: "o app não respondeu" }));
    if (r.erro) return toast(r.erro);
    bt.disabled = true;
    const ver = async () => {
      const e = await getJson("/api/editor/estado?eid=" + encodeURIComponent(ED.eid)).catch(() => null);
      const x = e && e.exportar;
      if (!x || x.estado === "fazendo") {
        st.innerHTML = `<span class="ed-spin mini"></span> exportando… ${x && x.progresso ? x.progresso + "%" : ""}`;
        return setTimeout(ver, 800);
      }
      bt.disabled = false;
      if (x.estado === "erro") { st.textContent = "⚠ não exportou"; toast("Erro ao exportar: " + x.erro, 8000); return; }
      ED.exportou = true; renderGuia();
      st.innerHTML = `<span title="${escapa(x.nome)}">✅ exportado</span> <button type="button" class="link" id="ed-abrir-pasta">📂 abrir a pasta</button>`;
      $("#ed-abrir-pasta").onclick = () => post("/api/abrir-pasta", { pasta: "Editados" });
      toast("Vídeo exportado ✅ — está na pasta Editados.");
    };
    ver();
  }

  window.abrirEditor = abrir;
})();
