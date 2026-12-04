/* Clutch Studio — editor manual (Etapa 9 do redesenho). Sem framework, usa $, post, getJson, toast e escapa do app.js.
   O que se edita é um EDL (lista de edição) com os tempos do vídeo ORIGINAL; a prévia toca um proxy leve (540p)
   e o servidor (studio/editor.py) renderiza o resultado final com o ffmpeg em qualidade cheia. */
(() => {
  "use strict";
  const ED = { eid: "", s: null, edl: null, hist: [], fut: [], sel: 0, playing: false, outT: 0, ci: 0, pps: 60,
               pulando: false, timerSalvar: null, timerEstado: null, aba: "clipe", velL: 1 };
  const VEL = [0.5, 0.75, 1, 1.25, 1.5, 2];
  const n2 = (x) => Math.round(x * 100) / 100;
  const fmt = (t) => { t = Math.max(0, t); const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s < 10 ? "0" : ""}${s.toFixed(1)}`; };

  /* ───────── tempo: vídeo final × vídeo original ───────── */
  const durC = (c) => (c.fim - c.ini) / c.vel;
  const total = () => ED.edl.clipes.reduce((a, c) => a + durC(c), 0);
  const inicioC = (i) => ED.edl.clipes.slice(0, i).reduce((a, c) => a + durC(c), 0);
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
  function palavrasFinais() {   // mesmo cálculo do studio/editor.py (_palavras_remapeadas)
    const ws = ED.s.palavras || [], ed = (ED.edl.legenda || {}).palavras || {};
    const out = [];
    let pos = 0;
    ED.edl.clipes.forEach((c) => {
      ws.forEach((w, i) => {
        if (w.start >= c.ini && w.start < c.fim) {
          const txt = (ed[i] ?? w.word).trim();
          if (txt) out.push({ i, word: txt, start: pos + (w.start - c.ini) / c.vel, end: pos + (Math.min(w.end, c.fim) - c.ini) / c.vel });
        }
      });
      pos += durC(c);
    });
    return out;
  }

  /* ───────── desfazer / salvar ───────── */
  function mudar(fn, semHist) {
    if (!semHist) { ED.hist.push(JSON.stringify(ED.edl)); if (ED.hist.length > 150) ED.hist.shift(); ED.fut = []; }
    fn();
    ED.sel = Math.max(0, Math.min(ED.sel, ED.edl.clipes.length - 1));
    renderTudo();
    agendarSalvar();
  }
  function desfazer() {
    if (!ED.hist.length) return toast("Nada para desfazer.");
    ED.fut.push(JSON.stringify(ED.edl)); ED.edl = JSON.parse(ED.hist.pop()); renderTudo(); agendarSalvar();
  }
  function refazer() {
    if (!ED.fut.length) return toast("Nada para refazer.");
    ED.hist.push(JSON.stringify(ED.edl)); ED.edl = JSON.parse(ED.fut.pop()); renderTudo(); agendarSalvar();
  }
  function agendarSalvar() {
    $("#ed-salvo").textContent = "salvando…";
    clearTimeout(ED.timerSalvar);
    ED.timerSalvar = setTimeout(async () => {
      const r = await post("/api/editor/salvar", { eid: ED.eid, edl: ED.edl }).catch(() => ({ erro: "sem resposta" }));
      $("#ed-salvo").textContent = r.erro ? "⚠ não salvou" : "✓ salvo";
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
        <button type="button" class="ed-ic" id="ed-desfazer" title="desfazer (Ctrl+Z)">↶</button>
        <button type="button" class="ed-ic" id="ed-refazer" title="refazer (Ctrl+Shift+Z)">↷</button>
        <select id="ed-formato" title="formato do vídeo final">
          <option value="9:16">📱 9:16 recortado (Shorts)</option>
          <option value="inteiro">📱 9:16 com o vídeo inteiro</option>
          <option value="16:9">🖥️ 16:9 deitado</option>
        </select>
        <span class="ed-salvo" id="ed-salvo"></span>
        <span class="respiro"></span>
        <span class="ed-exp-status" id="ed-exp-status"></span>
        <button type="button" class="primario" id="ed-exportar">⬇ Exportar vídeo</button>
        <button type="button" class="ed-ic" id="ed-fechar" title="fechar (Esc)">✕</button>
      </header>
      <div class="ed-carregando" id="ed-carregando"><div class="ed-spin"></div><p id="ed-carregando-txt">preparando a prévia…</p>
        <div class="ed-barra"><i id="ed-carregando-barra"></i></div></div>
      <div class="ed-meio" id="ed-meio" hidden>
        <div class="ed-previa">
          <div class="ed-tela" id="ed-tela">
            <div class="ed-vwrap" id="ed-vwrap"><video id="ed-video" preload="auto" playsinline></video></div>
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
          <p class="ed-dica-tela" id="ed-dica-tela">↔ arraste o vídeo para escolher o que aparece</p>
        </div>
        <aside class="ed-lado">
          <nav class="ed-abas" id="ed-abas">
            <button type="button" data-ed-aba="clipe">✂️ Trecho</button><button type="button" data-ed-aba="texto">🔤 Texto</button>
            <button type="button" data-ed-aba="legenda">💬 Legenda</button><button type="button" data-ed-aba="som">🔊 Som</button>
            <button type="button" data-ed-aba="atalhos">⌨️</button>
          </nav>
          <div class="ed-painel" id="ed-painel"></div>
        </aside>
      </div>
      <div class="ed-tl-zona" id="ed-tl-zona" hidden>
        <div class="ed-tl-barra">
          <button type="button" class="secundario" id="ed-dividir" title="dividir no cursor (S)">✂️ Dividir</button>
          <button type="button" class="secundario" id="ed-apagar" title="apagar o trecho escolhido (Delete)">🗑 Apagar</button>
          <button type="button" class="secundario" id="ed-zoom-aqui" title="zoom de ênfase no cursor (Z)">🔍 Zoom aqui</button>
          <button type="button" class="secundario" id="ed-texto-aqui" title="texto no cursor (T)">🔤 Texto aqui</button>
          <span class="respiro"></span>
          <label class="ed-zoomtl">🔎 <input type="range" id="ed-pps" min="10" max="240" value="60"></label>
        </div>
        <div class="ed-tl" id="ed-tl"><div class="ed-tl-in" id="ed-tl-in">
          <div class="ed-regua" id="ed-regua"></div>
          <div class="ed-trilha ed-tr-clipes" id="ed-tr-clipes"></div>
          <div class="ed-trilha ed-tr-textos" id="ed-tr-textos"></div>
          <div class="ed-trilha ed-tr-sfx" id="ed-tr-sfx"></div>
          <div class="ed-cursor" id="ed-cursor"></div>
        </div></div>
      </div>`;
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
    $("#ed-dividir").onclick = dividir;
    $("#ed-apagar").onclick = apagarClipe;
    $("#ed-zoom-aqui").onclick = zoomAqui;
    $("#ed-texto-aqui").onclick = textoAqui;
    $("#ed-pps").oninput = (e) => { ED.pps = Number(e.target.value); renderTimeline(); };
    $("#ed-abas").onclick = (e) => { const b = e.target.closest("[data-ed-aba]"); if (b) { ED.aba = b.dataset.edAba; renderPainel(); } };
    v.addEventListener("seeked", () => { ED.pulando = false; if (!ED.playing) desenharPrevia(); });
    // arrastar o vídeo na prévia = enquadramento (9:16 recortado)
    $("#ed-tela").addEventListener("pointerdown", (e) => {
      if (ED.edl.formato !== "9:16" || e.target.closest(".ed-txt")) return;
      const c = ED.edl.clipes[ED.sel];
      if (!c) return;
      const vw = $("#ed-video").getBoundingClientRect().width || 1;
      const x0 = e.clientX, cx0 = c.cx;
      let mexeu = false;
      const mover = (m) => {
        if (!mexeu) { mexeu = true; ED.hist.push(JSON.stringify(ED.edl)); ED.fut = []; }
        c.cx = Math.max(0, Math.min(1, cx0 - (m.clientX - x0) / vw));
        desenharPrevia();
      };
      const soltar = () => { window.removeEventListener("pointermove", mover); window.removeEventListener("pointerup", soltar); if (mexeu) { renderPainel(); agendarSalvar(); } };
      window.addEventListener("pointermove", mover);
      window.addEventListener("pointerup", soltar);
    });
    // texto na prévia: arrastar para cima/baixo
    $("#ed-textos").addEventListener("pointerdown", (e) => {
      const d = e.target.closest(".ed-txt");
      if (!d) return;
      e.stopPropagation();
      const t = ED.edl.textos[Number(d.dataset.k)];
      const H = $("#ed-tela").getBoundingClientRect().height, y0 = e.clientY, ty0 = t.y;
      ED.hist.push(JSON.stringify(ED.edl)); ED.fut = [];
      const mover = (m) => { t.y = Math.max(0.03, Math.min(0.95, ty0 + (m.clientY - y0) / H)); desenharPrevia(); };
      const soltar = () => { window.removeEventListener("pointermove", mover); window.removeEventListener("pointerup", soltar); agendarSalvar(); };
      window.addEventListener("pointermove", mover);
      window.addEventListener("pointerup", soltar);
    });
    // linha do tempo
    $("#ed-tl-in").addEventListener("pointerdown", tlPointerDown);
    $("#ed-painel").addEventListener("input", painelInput);
    $("#ed-painel").addEventListener("click", painelClick);
    window.addEventListener("keydown", teclas, true);
    window.addEventListener("resize", () => { if (!$("#editor").hidden) { desenharPrevia(); } });
  }

  /* ───────── abrir / fechar ───────── */
  async function abrir(alvo) {
    montar();
    const r = await post("/api/editor/abrir", alvo).catch(() => ({ erro: "o app não respondeu" }));
    if (r.erro) return toast(r.erro);
    ED.eid = r.eid; ED.hist = []; ED.fut = []; ED.sel = 0; ED.outT = 0; ED.playing = false; ED.s = null;
    $("#editor").hidden = false;
    document.body.classList.add("editor-aberto");
    $("#ed-carregando").hidden = false; $("#ed-meio").hidden = true; $("#ed-tl-zona").hidden = true;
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
    ED.s = e; ED.edl = e.edl;
    $("#ed-nome").textContent = e.nome || e.fonteNome || "";
    $("#ed-carregando").hidden = true; $("#ed-meio").hidden = false; $("#ed-tl-zona").hidden = false;
    const v = $("#ed-video");
    v.src = "/api/editor/proxy?eid=" + encodeURIComponent(ED.eid) + "&t=" + Date.now();
    v.addEventListener("loadedmetadata", () => { buscar(0); renderTudo(); }, { once: true });
    if (!localStorage.getItem("edDicaVista")) {
      localStorage.setItem("edDicaVista", "1");
      toast("Dica: Espaço toca/pausa, S divide, Delete apaga, Ctrl+Z desfaz. Veja tudo na aba ⌨️.");
    }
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
    v.playbackRate = ED.edl.clipes[ED.ci].vel * ED.velL;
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
          v.playbackRate = cs[ED.ci].vel * ED.velL;
          ED.outT = inicioC(ED.ci);
        } else { ED.outT = total(); pausar(); }
      } else {
        ED.outT = inicioC(ED.ci) + Math.max(0, src - c.ini) / c.vel;
      }
    }
    desenharPrevia(); posCursor();
    requestAnimationFrame(tique);
  }

  /* ───────── prévia ───────── */
  function desenharPrevia() {
    if (!ED.edl || !ED.s) return;
    const tela = $("#ed-tela"), v = $("#ed-video"), wrap = $("#ed-vwrap");
    const f = ED.edl.formato;
    tela.classList.toggle("deitado", f === "16:9");
    const TW = tela.clientWidth, TH = tela.clientHeight;
    const ar = (ED.s.largura || 16) / (ED.s.altura || 9);
    const p = outParaSrc(ED.outT), c = ED.edl.clipes[p.i];
    let w, h, x, y;
    if (f === "9:16") { h = TH; w = TH * ar; x = Math.max(TW - w, Math.min(0, TW / 2 - c.cx * w)); y = 0; }
    else { w = TW; h = TW / ar; x = 0; y = (TH - h) / 2; }
    Object.assign(v.style, { width: w + "px", height: h + "px", left: x + "px", top: y + "px" });
    $("#ed-dica-tela").textContent = f === "9:16" ? "↔ arraste o vídeo para escolher o que aparece neste trecho" : "";
    // zoom de ênfase e fade
    const z = (c.zooms || []).filter((zz) => p.local >= zz.t && p.local <= zz.t + zz.d).reduce((a, zz) => a + zz.f, 0);
    wrap.style.transform = z ? `scale(${1 + z})` : "";
    const dC = durC(c);
    let esc = 0;
    if (c.fadeIn && p.local < 0.3) esc = 1 - p.local / 0.3;
    if (c.fadeOut && p.local > dC - 0.3) esc = Math.max(esc, (p.local - (dC - 0.3)) / 0.3);
    $("#ed-fade").style.opacity = esc;
    // volume da prévia
    const vol = ((c.volVoz ?? 100) + (separado() ? (c.volJogo ?? 100) : (c.volVoz ?? 100))) / 200;
    v.volume = Math.max(0, Math.min(1, vol));
    // textos
    const esc2 = TH / 1920;
    $("#ed-textos").innerHTML = ED.edl.textos.map((t, k) => (ED.outT >= t.t0 && ED.outT <= t.t1)
      ? `<div class="ed-txt" data-k="${k}" style="top:${t.y * 100}%;font-size:${t.tam * esc2}px;color:${escapa(t.cor)};-webkit-text-stroke:${Math.max(1, t.tam * esc2 / 12)}px #000" title="arraste para cima/baixo">${escapa(t.texto)}</div>` : "").join("");
    // legenda (uma palavra por vez, como o karaokê)
    const leg = $("#ed-leg");
    if ((ED.edl.legenda || {}).ativa) {
      const w0 = palavrasFinais().find((w) => ED.outT >= w.start && ED.outT <= w.end + 0.15);
      leg.textContent = w0 ? w0.word.toUpperCase() : "";
      leg.style.fontSize = (90 * esc2) + "px";
    } else leg.textContent = "";
    $("#ed-tempo").textContent = `${fmt(ED.outT)} / ${fmt(total())}`;
  }
  const separado = () => { const f = (ED.s && ED.s.faixas) || {}; return f.modo === "separado" && f.voz && f.jogo; };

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
    $("#ed-tr-clipes").innerHTML = ED.edl.clipes.map((c, i) => {
      const d = durC(c), html = `<div class="ed-clipe${i === ED.sel ? " sel" : ""}" data-i="${i}" style="left:${acc * pps}px;width:${Math.max(4, d * pps)}px">
        <canvas class="ed-onda" width="${Math.max(4, Math.round(d * pps))}" height="44"></canvas>
        <span class="ed-clipe-rot">${i + 1}${c.vel !== 1 ? ` · ${c.vel}×` : ""}${c.zooms.length ? " · 🔍" : ""}${c.fadeIn || c.fadeOut ? " · ◐" : ""}</span>
        <i class="ed-alca e" data-alca="e" title="arraste para cortar o começo"></i><i class="ed-alca d" data-alca="d" title="arraste para cortar o fim"></i></div>`;
      acc += d;
      return html;
    }).join("");
    document.querySelectorAll("#ed-tr-clipes .ed-onda").forEach((cv) => desenharOnda(cv, ED.edl.clipes[Number(cv.parentElement.dataset.i)]));
    $("#ed-tr-textos").innerHTML = ED.edl.textos.map((t, k) =>
      `<div class="ed-bloco-txt" data-k="${k}" style="left:${t.t0 * pps}px;width:${Math.max(6, (t.t1 - t.t0) * pps)}px" title="arraste para mudar a hora">🔤 ${escapa(t.texto)}</div>`).join("");
    $("#ed-tr-sfx").innerHTML = ED.edl.sfx.map((x, k) =>
      `<div class="ed-marca-sfx" data-k="${k}" style="left:${x.t * pps}px" title="${x.tipo === "hit" ? "impacto" : "whoosh"} — arraste para mover">${x.tipo === "hit" ? "💥" : "💨"}</div>`).join("");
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
  function tlPointerDown(e) {
    const tl = $("#ed-tl-in"), r = tl.getBoundingClientRect();
    const tAt = (cx) => (cx - r.left) / ED.pps;
    const alca = e.target.closest("[data-alca]"), clip = e.target.closest(".ed-clipe");
    const btxt = e.target.closest(".ed-bloco-txt"), bsfx = e.target.closest(".ed-marca-sfx");
    pausar();
    if (alca && clip) {        // aparar o começo/fim do trecho
      const i = Number(clip.dataset.i), c = ED.edl.clipes[i], x0 = e.clientX, ini0 = c.ini, fim0 = c.fim;
      ED.hist.push(JSON.stringify(ED.edl)); ED.fut = []; ED.sel = i;
      const mover = (m) => {
        const ds = (m.clientX - x0) / ED.pps * c.vel;
        if (alca.dataset.alca === "e") c.ini = n2(Math.max(ED.s.offset, Math.min(c.fim - 0.3, ini0 + ds)));
        else c.fim = n2(Math.min(ED.s.fimProxy, Math.max(c.ini + 0.3, fim0 + ds)));
        renderTimeline(); buscar(alca.dataset.alca === "e" ? inicioC(i) : inicioC(i) + durC(c) - 0.05);
      };
      return arrastar(mover, () => { renderPainel(); agendarSalvar(); });
    }
    if (clip) {                // escolher / mudar de lugar
      const i = Number(clip.dataset.i), x0 = e.clientX;
      ED.sel = i;
      let mexeu = false;
      const mover = (m) => { if (Math.abs(m.clientX - x0) > 6) { mexeu = true; clip.classList.add("arrastando"); clip.style.transform = `translateX(${m.clientX - x0}px)`; } };
      return arrastar(mover, (m) => {
        if (!mexeu) { buscar(tAt(m.clientX)); renderTimeline(); renderPainel(); return; }
        const tSolto = tAt(m.clientX);
        let destino = 0, acc = 0;
        ED.edl.clipes.forEach((c, k) => { if (tSolto > acc + durC(c) / 2) destino = k + (k >= i ? 0 : 1); acc += durC(c); });
        destino = Math.max(0, Math.min(ED.edl.clipes.length - 1, destino));
        if (destino === i) return renderTimeline();
        mudar(() => { const [c] = ED.edl.clipes.splice(i, 1); ED.edl.clipes.splice(destino, 0, c); ED.sel = destino; });
      });
    }
    if (btxt || bsfx) {        // mover texto / som no tempo
      const lista = btxt ? ED.edl.textos : ED.edl.sfx, k = Number((btxt || bsfx).dataset.k), item = lista[k], x0 = e.clientX;
      const a0 = btxt ? item.t0 : item.t, d = btxt ? item.t1 - item.t0 : 0;
      ED.hist.push(JSON.stringify(ED.edl)); ED.fut = [];
      if (btxt) ED.aba = "texto"; else ED.aba = "som";
      const mover = (m) => {
        const t = n2(Math.max(0, Math.min(total() - 0.1, a0 + (m.clientX - x0) / ED.pps)));
        if (btxt) { item.t0 = t; item.t1 = n2(t + d); } else item.t = t;
        renderTimeline();
      };
      return arrastar(mover, () => { renderPainel(); agendarSalvar(); });
    }
    // clicou na régua/área vazia: pula para lá e escolhe o trecho que está embaixo do cursor
    const pular = (cx) => { buscar(tAt(cx)); const i = outParaSrc(ED.outT).i; if (i !== ED.sel) { ED.sel = i; renderTimeline(); renderPainel(); } };
    pular(e.clientX);
    arrastar((m) => pular(m.clientX), () => {});
  }
  function arrastar(mover, soltar) {
    const up = (m) => { window.removeEventListener("pointermove", mover); window.removeEventListener("pointerup", up); soltar(m); };
    window.addEventListener("pointermove", mover);
    window.addEventListener("pointerup", up);
  }

  /* ───────── ferramentas ───────── */
  function dividir() {
    const p = outParaSrc(ED.outT), c = ED.edl.clipes[p.i];
    if (p.src - c.ini < 0.2 || c.fim - p.src < 0.2) return toast("Coloque o cursor no meio de um trecho para dividir.");
    mudar(() => {
      const a = JSON.parse(JSON.stringify(c)), b = JSON.parse(JSON.stringify(c));
      a.fim = n2(p.src); b.ini = n2(p.src);
      a.zooms = c.zooms.filter((z) => z.t < p.local); b.zooms = c.zooms.filter((z) => z.t >= p.local).map((z) => ({ ...z, t: n2(z.t - p.local) }));
      a.fadeOut = false; b.fadeIn = false;
      ED.edl.clipes.splice(p.i, 1, a, b);
      ED.sel = p.i + 1;
    });
    toast("Dividido ✂️ — agora dá para apagar ou mover cada parte.");
  }
  function apagarClipe() {
    if (ED.edl.clipes.length <= 1) return toast("Precisa sobrar pelo menos 1 trecho.");
    mudar(() => { ED.edl.clipes.splice(ED.sel, 1); });
    buscar(Math.min(ED.outT, total() - 0.05));
  }
  function zoomAqui() {
    const p = outParaSrc(ED.outT);
    mudar(() => { ED.edl.clipes[p.i].zooms.push({ t: n2(p.local), d: 0.5, f: 0.12 }); ED.sel = p.i; ED.aba = "clipe"; });
    toast("🔍 Zoom de ênfase colocado (meio segundo).");
  }
  function textoAqui() {
    mudar(() => { ED.edl.textos.push({ t0: n2(ED.outT), t1: n2(Math.min(total(), ED.outT + 2.5)), texto: "TEXTO AQUI", y: 0.2, tam: 90, cor: "#FFFFFF" }); ED.aba = "texto"; });
    setTimeout(() => { const ins = document.querySelectorAll("#ed-painel [data-t-campo='texto']"); if (ins.length) { ins[ins.length - 1].focus(); ins[ins.length - 1].select(); } }, 50);
  }

  /* ───────── painel da direita ───────── */
  function renderPainel() {
    if (!ED.edl) return;
    document.querySelectorAll("#ed-abas [data-ed-aba]").forEach((b) => b.classList.toggle("ativo", b.dataset.edAba === ED.aba));
    const P = $("#ed-painel"), c = ED.edl.clipes[ED.sel];
    if (ED.aba === "clipe") {
      P.innerHTML = `<h4>Trecho ${ED.sel + 1} de ${ED.edl.clipes.length} <small>${fmt(c.ini)}–${fmt(c.fim)} do original · ${durC(c).toFixed(1)} s no vídeo</small></h4>
        <div class="ed-campo"><span>⏩ Velocidade</span><div class="ed-seg">${VEL.map((x) => `<button type="button" data-vel="${x}" class="${x === c.vel ? "ativo" : ""}">${x}×</button>`).join("")}</div></div>
        ${separado()
          ? `<label class="ed-campo"><span>🎙️ Volume da sua voz <b>${c.volVoz}%</b></span><input type="range" min="0" max="200" step="5" data-c-campo="volVoz" value="${c.volVoz}"></label>
             <label class="ed-campo"><span>🎮 Volume do jogo <b>${c.volJogo}%</b></span><input type="range" min="0" max="200" step="5" data-c-campo="volJogo" value="${c.volJogo}"></label>`
          : `<label class="ed-campo"><span>🔊 Volume do vídeo <b>${c.volVoz}%</b></span><input type="range" min="0" max="200" step="5" data-c-campo="volVoz" value="${c.volVoz}"></label>
             <p class="ed-nota">Voz e jogo separados só aparecem quando o OBS grava em faixas diferentes.</p>`}
        <div class="ed-campo"><span>◐ Transição</span>
          <label class="ed-ck"><input type="checkbox" data-c-campo="fadeIn" ${c.fadeIn ? "checked" : ""}> surgir do preto</label>
          <label class="ed-ck"><input type="checkbox" data-c-campo="fadeOut" ${c.fadeOut ? "checked" : ""}> sumir no preto</label></div>
        <div class="ed-campo"><span>🔍 Zooms de ênfase (${c.zooms.length})</span>
          ${c.zooms.map((z, k) => `<div class="ed-linha">em ${z.t.toFixed(1)} s · força <input type="number" min="3" max="40" step="1" value="${Math.round(z.f * 100)}" data-zoom-f="${k}" style="width:60px">% <button type="button" class="link perigo-link" data-zoom-tirar="${k}">✕</button></div>`).join("") || `<p class="ed-nota">Clique em 🔍 Zoom aqui (ou Z) no momento forte.</p>`}</div>
        ${ED.edl.formato === "9:16" ? `<div class="ed-campo"><span>↔ Enquadramento</span><p class="ed-nota">Arraste o vídeo na prévia. Posição: ${Math.round(c.cx * 100)}%</p>
          <button type="button" class="secundario" data-acao-ed="cx-todos">usar este enquadramento em todos os trechos</button></div>` : ""}
        <div class="ed-linha-botoes"><button type="button" class="secundario" data-acao-ed="duplicar">⧉ Duplicar</button>
          <button type="button" class="secundario" data-acao-ed="apagar">🗑 Apagar trecho</button></div>`;
    } else if (ED.aba === "texto") {
      P.innerHTML = `<h4>Textos na tela (${ED.edl.textos.length})</h4>` + (ED.edl.textos.map((t, k) => `<div class="ed-cartao">
          <input data-t-campo="texto" data-k="${k}" value="${escapa(t.texto)}" maxlength="120">
          <div class="ed-linha">de <input type="number" step="0.1" min="0" data-t-campo="t0" data-k="${k}" value="${t.t0}" style="width:70px"> a
            <input type="number" step="0.1" min="0" data-t-campo="t1" data-k="${k}" value="${t.t1}" style="width:70px"> s</div>
          <div class="ed-linha">🎨 <input type="color" data-t-campo="cor" data-k="${k}" value="${escapa(t.cor)}"> tamanho
            <input type="number" min="30" max="200" data-t-campo="tam" data-k="${k}" value="${t.tam}" style="width:64px">
            <button type="button" class="link perigo-link" data-texto-tirar="${k}">🗑</button></div>
        </div>`).join("") || `<p class="ed-nota">Nenhum texto. Leve o cursor até o momento e clique em 🔤 Texto aqui (ou T).</p>`) +
        `<p class="ed-nota">Na prévia, arraste o texto para cima ou para baixo.</p>`;
    } else if (ED.aba === "legenda") {
      const ws = palavrasTodas();
      P.innerHTML = `<h4>Legenda automática</h4>
        <label class="ed-ck"><input type="checkbox" data-leg="ativa" ${ED.edl.legenda.ativa ? "checked" : ""}${(ED.s.palavras || []).length ? "" : " disabled"}> colocar a legenda (estilo do canal)</label>
        ${(ED.s.palavras || []).length ? `<p class="ed-nota">Corrija uma palavra clicando nela. Apague o texto para tirar a palavra.</p>
          <div class="ed-palavras">${ws.map((w) => `<input class="ed-pal" data-pal="${w.i}" value="${escapa(w.word)}" size="${Math.max(3, w.word.length)}" title="${fmt(w.start)}">`).join(" ")}</div>`
          : `<p class="ed-nota">Este vídeo ainda não foi transcrito pelo app. A legenda automática funciona quando você abre o editor a partir de um momento do <b>Revisar</b>. Aqui você pode usar 🔤 textos.</p>`}`;
    } else if (ED.aba === "som") {
      const ms = ED.s.musicas || [], mu = ED.edl.musica || { nome: "", vol: 25 };
      P.innerHTML = `<h4>Efeitos sonoros</h4>
        <div class="ed-linha-botoes"><button type="button" class="secundario" data-sfx="hit">💥 Impacto aqui</button><button type="button" class="secundario" data-sfx="sweep">💨 Whoosh aqui</button></div>
        ${ED.edl.sfx.map((x, k) => `<div class="ed-linha">${x.tipo === "hit" ? "💥 impacto" : "💨 whoosh"} em ${x.t.toFixed(1)} s <button type="button" class="link perigo-link" data-sfx-tirar="${k}">✕</button></div>`).join("") || `<p class="ed-nota">Os sons entram onde está o cursor. Arraste a marquinha na linha do tempo para mudar.</p>`}
        <h4>🎵 Música de fundo</h4>
        <select data-mu="nome"><option value="">sem música</option>${ms.map((m) => `<option value="${escapa(m)}"${m === mu.nome ? " selected" : ""}>${escapa(m)}</option>`).join("")}</select>
        <label class="ed-campo"><span>Volume da música <b>${mu.vol}%</b></span><input type="range" min="0" max="100" step="5" data-mu="vol" value="${mu.vol}"></label>
        ${ms.length ? "" : `<p class="ed-nota">Nenhuma música na pasta. Adicione no Novo vídeo → 5 · Música.</p>`}`;
    } else {
      P.innerHTML = `<h4>Atalhos do teclado</h4><table class="ed-atalhos">
        <tr><td><kbd>Espaço</kbd></td><td>tocar / pausar</td></tr><tr><td><kbd>S</kbd></td><td>dividir no cursor</td></tr>
        <tr><td><kbd>Delete</kbd></td><td>apagar o trecho escolhido</td></tr><tr><td><kbd>J</kbd> <kbd>K</kbd> <kbd>L</kbd></td><td>voltar 1 s · pausar · tocar (L de novo = mais rápido)</td></tr>
        <tr><td><kbd>←</kbd> <kbd>→</kbd></td><td>um quadro para trás / frente (com Shift: 1 s)</td></tr>
        <tr><td><kbd>Z</kbd></td><td>zoom de ênfase no cursor</td></tr><tr><td><kbd>T</kbd></td><td>texto no cursor</td></tr>
        <tr><td><kbd>Ctrl</kbd>+<kbd>Z</kbd></td><td>desfazer</td></tr><tr><td><kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Z</kbd></td><td>refazer</td></tr>
        <tr><td><kbd>Home</kbd></td><td>voltar ao começo</td></tr><tr><td><kbd>Esc</kbd></td><td>fechar o editor (fica salvo)</td></tr></table>
        <p class="ed-nota">Mouse: arraste as pontas de um trecho para cortar, arraste o trecho para mudar a ordem, clique na régua para pular.</p>`;
    }
  }
  function palavrasTodas() {     // palavras dentro dos trechos, na ordem do vídeo final (com as correções)
    const ed = (ED.edl.legenda || {}).palavras || {}, out = [], ws = ED.s.palavras || [];
    let pos = 0;
    ED.edl.clipes.forEach((c) => {
      ws.forEach((w, i) => { if (w.start >= c.ini && w.start < c.fim) out.push({ i, word: ed[i] ?? w.word, start: pos + (w.start - c.ini) / c.vel }); });
      pos += durC(c);
    });
    return out;
  }
  let timerPainel = null;
  function painelInput(e) {
    const el = e.target, c = ED.edl.clipes[ED.sel];
    const historico = () => { if (!timerPainel) { ED.hist.push(JSON.stringify(ED.edl)); ED.fut = []; } clearTimeout(timerPainel); timerPainel = setTimeout(() => { timerPainel = null; }, 800); };
    if (el.dataset.cCampo) {
      historico();
      const k = el.dataset.cCampo;
      c[k] = el.type === "checkbox" ? el.checked : Number(el.value);
      if (el.type === "range") el.previousElementSibling.querySelector("b").textContent = el.value + "%";
      renderTimeline(); desenharPrevia(); agendarSalvar();
    } else if (el.dataset.zoomF) {
      historico(); c.zooms[Number(el.dataset.zoomF)].f = Math.max(0.03, Math.min(0.4, Number(el.value) / 100)); agendarSalvar();
    } else if (el.dataset.tCampo) {
      historico();
      const t = ED.edl.textos[Number(el.dataset.k)], k = el.dataset.tCampo;
      t[k] = (k === "texto" || k === "cor") ? el.value : Number(el.value);
      if (t.t1 < t.t0 + 0.2) t.t1 = n2(t.t0 + 0.2);
      renderTimeline(); desenharPrevia(); agendarSalvar();
    } else if (el.dataset.pal) {
      historico();
      ED.edl.legenda.palavras = ED.edl.legenda.palavras || {};
      ED.edl.legenda.palavras[el.dataset.pal] = el.value;
      desenharPrevia(); agendarSalvar();
    } else if (el.dataset.leg) {
      mudar(() => { ED.edl.legenda.ativa = el.checked; });
    } else if (el.dataset.mu) {
      historico();
      ED.edl.musica = ED.edl.musica || { nome: "", vol: 25 };
      ED.edl.musica[el.dataset.mu] = el.dataset.mu === "vol" ? Number(el.value) : el.value;
      if (el.type === "range") el.previousElementSibling.querySelector("b").textContent = el.value + "%";
      agendarSalvar();
    }
  }
  function painelClick(e) {
    const b = e.target.closest("button");
    if (!b) return;
    const c = ED.edl.clipes[ED.sel];
    if (b.dataset.vel) mudar(() => { c.vel = Number(b.dataset.vel); });
    else if (b.dataset.zoomTirar) mudar(() => { c.zooms.splice(Number(b.dataset.zoomTirar), 1); });
    else if (b.dataset.textoTirar) mudar(() => { ED.edl.textos.splice(Number(b.dataset.textoTirar), 1); });
    else if (b.dataset.sfxTirar) mudar(() => { ED.edl.sfx.splice(Number(b.dataset.sfxTirar), 1); });
    else if (b.dataset.sfx) { mudar(() => { ED.edl.sfx.push({ t: n2(ED.outT), tipo: b.dataset.sfx }); }); toast(b.dataset.sfx === "hit" ? "💥 Impacto colocado." : "💨 Whoosh colocado."); }
    else if (b.dataset.acaoEd === "apagar") apagarClipe();
    else if (b.dataset.acaoEd === "duplicar") mudar(() => { ED.edl.clipes.splice(ED.sel + 1, 0, JSON.parse(JSON.stringify(c))); ED.sel++; });
    else if (b.dataset.acaoEd === "cx-todos") { mudar(() => { ED.edl.clipes.forEach((x) => { x.cx = c.cx; }); }); toast("Enquadramento aplicado em todos os trechos."); }
  }
  function renderTudo() {
    if (!ED.edl) return;
    $("#ed-formato").value = ED.edl.formato;
    renderTimeline(); renderPainel(); desenharPrevia();
  }

  /* ───────── teclado ───────── */
  function teclas(e) {
    const ed = $("#editor");
    if (!ed || ed.hidden) return;
    const k = e.key, alvo = e.target, digitando = /^(INPUT|TEXTAREA|SELECT)$/.test(alvo.tagName) && alvo.type !== "range" && alvo.type !== "checkbox";
    if (k === "Escape") { e.preventDefault(); e.stopPropagation(); if (digitando) alvo.blur(); else fechar(); return; }
    if (digitando) return;
    e.stopPropagation();       // as teclas do Revisar (A/R/E…) não valem dentro do editor
    if (!ED.edl) return;
    const ctrl = e.ctrlKey || e.metaKey;
    if (ctrl && (k === "z" || k === "Z")) { e.preventDefault(); e.shiftKey ? refazer() : desfazer(); return; }
    if (ctrl && (k === "y" || k === "Y")) { e.preventDefault(); refazer(); return; }
    if (ctrl) return;
    const passo = e.shiftKey ? 1 : 1 / 30;
    switch (k) {
      case " ": e.preventDefault(); alternarPlay(); break;
      case "s": case "S": e.preventDefault(); dividir(); break;
      case "Delete": case "Backspace": e.preventDefault(); apagarClipe(); break;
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
      if (x.estado === "erro") { st.textContent = "⚠ não exportou"; toast("Erro ao exportar: " + x.erro); return; }
      st.innerHTML = `<span title="${escapa(x.nome)}">✅ exportado</span> <button type="button" class="link" id="ed-abrir-pasta">📂 abrir a pasta</button>`;
      $("#ed-abrir-pasta").onclick = () => post("/api/abrir-pasta", { pasta: "Editados" });
      toast("Vídeo exportado ✅ — está na pasta Editados.");
    };
    ver();
  }

  window.abrirEditor = abrir;
})();
