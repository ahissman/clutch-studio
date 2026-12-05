/* Clutch Studio — núcleo de edição (sem tela): cortes, edição pela fala e animações suaves.
 *
 * Portado do FilmCraft (https://github.com/storytold/filmcraft), arquivos
 *   crates/edit/src/lib.rs          → aparar (trim ripple), rolar (roll), trocarPedaco (slip),
 *                                     deslizar (slide), esticar (rate stretch)
 *   crates/edit/src/transcript.rs   → palavrasDaSequencia, palavraEm, paragrafos, buscar, intervaloPalavras,
 *                                     acharPausas, acharVicios, intervalosVicios, juntarIntervalos,
 *                                     apagarIntervalos (ripple_delete_ranges)
 *   crates/project/src/keyframe.rs  → valorEm, suavizar (ease), bezierYparaX (cubic_bezier_y_for_x)
 * Copyright (c) 2026 ArtCraft Team and the FilmCraft contributors.
 * Licenciado sob MIT OR Apache-2.0 (à escolha). Texto da licença MIT:
 *   Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
 *   associated documentation files (the "Software"), to deal in the Software without restriction,
 *   including without limitation the rights to use, copy, modify, merge, publish, distribute,
 *   sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
 *   furnished to do so, subject to the following conditions: The above copyright notice and this
 *   permission notice shall be included in all copies or substantial portions of the Software.
 *   THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED.
 *
 * Adaptação ao Clutch: o FilmCraft trabalha com várias trilhas e "ticks" inteiros; aqui a linha do tempo
 * é UMA trilha magnética (sem buracos) de `clipes` {ini, fim (segundos do vídeo original), vel}, então
 * o começo de cada trecho é a soma dos anteriores. Tempos em segundos (float), arredondados a 1 µs.
 * Testes portados de crates/edit/src/tests.rs, transcript/tests.rs e keyframe.rs: web/testes/edicao.test.js
 */
(function (raiz) {
  "use strict";
  const US = 1e6;
  const r6 = (x) => Math.round(x * US) / US;

  /* ───────── tempo ───────── */
  const durC = (c) => r6((c.fim - c.ini) / c.vel);
  const inicioC = (cs, i) => r6(cs.slice(0, i).reduce((a, c) => a + durC(c), 0));
  const total = (cs) => r6(cs.reduce((a, c) => a + durC(c), 0));
  const quadro = (fps) => 1 / (fps || 30);
  /* FrameRate::snap (para baixo) e snap_nearest */
  const snap = (t, fps) => r6(Math.floor(r6(t * fps) + 1e-9) / fps);
  const snapPerto = (t, fps) => r6(Math.ceil(r6(t * fps) - 0.5) / fps);   // empate (meio quadro) vai para baixo, como no FilmCraft

  /* ───────── edição pela fala (transcript.rs) ───────── */
  function normalizarPalavra(s) {        // normalize_word: tira pontuação das pontas e põe minúsculas
    return String(s || "").replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "").toLowerCase();
  }

  /** sequence_words: palavras na hora do vídeo FINAL. Uma palavra pertence ao trecho que contém o
   *  MEIO dela (no tempo do original); o começo/fim é cortado ao trecho; a velocidade escala. */
  function palavrasDaSequencia(clipes, palavras) {
    const out = [];
    let pos = 0;
    clipes.forEach((c, ci) => {
      (palavras || []).forEach((w, index) => {
        const ws = Number(w.start), we = Math.max(Number(w.end), ws);
        const meio = ws + (we - ws) / 2;
        if (meio < c.ini || meio >= c.fim) return;
        const a = r6(pos + (Math.max(ws, c.ini) - c.ini) / c.vel);
        const b = r6(pos + (Math.min(we, c.fim) - c.ini) / c.vel);
        out.push({ text: String(w.word ?? w.text ?? ""), start: a, end: Math.max(a, b), clipe: ci, index,
                   speaker: w.speaker ?? null });
      });
      pos += durC(c);
    });
    out.sort((x, y) => x.start - y.start);
    return out;
  }

  function palavraEm(ws, t) {            // word_at
    let i = -1;
    for (let k = 0; k < ws.length && ws[k].start <= t; k++) i = k;
    return i >= 0 && t < ws[i].end ? i : null;
  }

  function paragrafos(ws, gap) {         // paragraphs: separa em troca de quem fala ou pausa ≥ gap
    const out = [];
    let a = 0;
    for (let i = 1; i <= ws.length; i++) {
      if (i === ws.length || ws[i].speaker !== ws[i - 1].speaker || r6(ws[i].start - ws[i - 1].end) >= gap) {
        if (a < i) out.push([a, i]);
        a = i;
      }
    }
    return out;
  }

  function buscar(ws, consulta) {        // search (KMP); a última palavra pode ser só o começo
    const q = String(consulta || "").split(/\s+/).map(normalizarPalavra).filter(Boolean);
    if (!q.length) return [];
    const norm = ws.map((w) => normalizarPalavra(w.text));
    const m = q.length, lead = q.slice(0, m - 1), last = q[m - 1];
    const fail = new Array(lead.length).fill(0);
    for (let i = 1; i < lead.length; i++) {
      let k = fail[i - 1];
      while (k > 0 && lead[i] !== lead[k]) k = fail[k - 1];
      fail[i] = k + (lead[i] === lead[k] ? 1 : 0);
    }
    let starts = [];
    if (!lead.length) starts = norm.map((_, i) => i);
    else {
      let k = 0;
      norm.forEach((w, j) => {
        while (k > 0 && w !== lead[k]) k = fail[k - 1];
        k += w === lead[k] ? 1 : 0;
        if (k === lead.length) { starts.push(j + 1 - k); k = fail[k - 1]; }
      });
    }
    return starts.filter((i) => norm[i + m - 1] !== undefined && norm[i + m - 1].startsWith(last)).map((i) => [i, i + m]);
  }

  function intervaloPalavras(ws, a, b, fps) {   // word_range: palavras a..=b, alinhado aos quadros para fora
    [a, b] = [Math.min(a, b), Math.max(a, b)];
    if (!ws[a] || !ws[b]) return null;
    const s = snap(ws[a].start, fps), e = ws[b].end;
    let e2 = snap(e, fps);
    if (e2 < e - 1e-9 || e2 <= s) e2 = r6(e2 + quadro(fps));
    return { ini: s, fim: e2 };
  }

  function acharPausas(ws, min, manter, fps) {  // find_pauses: deixa `manter` de silêncio dos dois lados
    const out = [];
    for (let i = 0; i + 1 < ws.length; i++) {
      const a = ws[i].end, b = ws[i + 1].start;
      if (r6(b - a) < min || b <= a) continue;
      const s = r6(a + manter), e = r6(b - manter);
      let s2 = snap(s, fps);
      if (s2 < s - 1e-9) s2 = r6(s2 + quadro(fps));
      const e2 = snap(e, fps);
      if (e2 > s2) out.push({ ini: s2, fim: e2 });
    }
    return out;
  }

  /* DEFAULT_FILLERS do FilmCraft (inglês) + vícios de fala do português. "é" sozinho NÃO entra: é o verbo ("o que é isso"). */
  const VICIOS_PADRAO = ["um", "uh", "umm", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm",
                         "éé", "ééé", "eh", "ehh", "hã", "ãh", "ãã", "hum", "humm", "ahn", "ham", "tipo assim", "né"];

  function acharVicios(ws, lista) {     // find_fillers: frases mais longas ganham ("tipo assim" antes de "tipo")
    const norm = ws.map((w) => normalizarPalavra(w.text));
    const frases = (lista || VICIOS_PADRAO).map((f) => String(f).split(/\s+/).map(normalizarPalavra).filter(Boolean))
      .filter((p) => p.length).sort((x, y) => y.length - x.length);
    const out = [];
    let i = 0;
    while (i < norm.length) {
      const hit = frases.find((p) => i + p.length <= norm.length && p.every((w, k) => norm[i + k] === w));
      if (hit) { out.push([i, i + hit.length]); i += hit.length; } else i++;
    }
    return out;
  }

  function intervalosVicios(ws, hits, fps) {   // filler_ranges: nunca entra no quadro das palavras vizinhas
    const out = [];
    hits.forEach(([ha, hb]) => {
      const a = ha, b = hb - 1;
      let s = snapPerto(ws[a].start, fps), e = snapPerto(ws[b].end, fps);
      if (a > 0 && s < ws[a - 1].end - 1e-9) s = r6(snap(ws[a - 1].end, fps) + quadro(fps));
      const n = ws[b + 1];
      if (n && e > n.start + 1e-9) e = snap(n.start, fps);
      if (e > s) out.push({ ini: s, fim: e });
    });
    return out;
  }

  function juntarIntervalos(rs) {       // merge_ranges
    const ord = rs.map((x) => ({ ...x })).sort((x, y) => x.ini - y.ini);
    const out = [];
    ord.forEach((x) => {
      const l = out[out.length - 1];
      if (l && x.ini <= l.fim + 1e-9) l.fim = Math.max(l.fim, x.fim);
      else out.push(x);
    });
    return out;
  }

  const fundo = (x) => (x && typeof x === "object" ? JSON.parse(JSON.stringify(x)) : x);
  const copia = (cs) => cs.map((c) => ({ ...c, zooms: (c.zooms || []).map((z) => ({ ...z })), anim: fundo(c.anim), cor: fundo(c.cor), trans: fundo(c.trans) }));
  /** pontos de animação (Clutch: anim.zoom) antes/depois de `local` — usado ao dividir/tirar um pedaço. */
  const animAntes = (c, local) => (c.anim ? { ...fundo(c.anim), zoom: ((c.anim.zoom) || []).filter((k) => k.t < local).map((k) => ({ ...k })) } : c.anim);
  const animDepois = (c, local) => (c.anim ? { ...fundo(c.anim), zoom: ((c.anim.zoom) || []).filter((k) => k.t >= local).map((k) => ({ ...k, t: r6(k.t - local) })) } : c.anim);

  /** extract: tira o pedaço [ini, fim) do vídeo final e junta o que sobra (trilha magnética). */
  function extrair(clipes, ini, fim) {
    const out = [];
    let pos = 0;
    clipes.forEach((c) => {
      const d = durC(c), a = pos, b = r6(pos + d);
      pos = b;
      if (fim <= a + 1e-9 || ini >= b - 1e-9) { out.push(c); return; }
      if (ini > a + 1e-9) out.push({ ...copia([c])[0], fim: r6(c.ini + (ini - a) * c.vel), fadeOut: false, anim: animAntes(c, ini - a) });
      if (fim < b - 1e-9) out.push({ ...copia([c])[0], ini: r6(c.ini + (fim - a) * c.vel), fadeIn: false, anim: animDepois(c, fim - a),
                                     zooms: (c.zooms || []).filter((z) => a + z.t >= fim).map((z) => ({ ...z, t: r6(a + z.t - fim) })) });
    });
    return out.filter((c) => c.fim - c.ini > 1e-6);
  }

  /** ripple_delete_ranges: apaga vários pedaços de uma vez, da direita para a esquerda. Devolve
   *  { clipes, removido } (o tempo total tirado). */
  function apagarIntervalos(clipes, rs) {
    let cs = clipes, tirado = 0;
    juntarIntervalos(rs).reverse().forEach((r) => {
      if (r.fim - r.ini <= 0) return;
      cs = extrair(cs, r.ini, r.fim);
      tirado = r6(tirado + r.fim - r.ini);
    });
    return { clipes: cs, removido: tirado };
  }

  /* ───────── ferramentas de corte (lib.rs) — `lim` = {inicio, fim, minDur} do vídeo original ───────── */
  /* (copia/animAntes/animDepois ficam lá em cima, antes de extrair) */

  /** clamp_trim + trim em modo Ripple (a trilha é magnética): borda "e" (começo) ou "d" (fim). */
  function limitarAparo(clipes, i, borda, delta, lim) {
    const c = clipes[i], d0 = durC(c), min = lim.minDur;
    if (borda === "e") {
      const maxExt = Math.floor((c.ini - lim.inicio) / c.vel * US) / US;   // mídia antes do começo
      return Math.max(-maxExt, Math.min(r6(d0 - min), delta));
    }
    const sobra = Math.floor((lim.fim - c.fim) / c.vel * US) / US;          // mídia depois do fim
    const lo = -r6(d0 - min);
    return Math.max(lo, Math.min(Math.max(sobra, lo), delta));
  }
  function aparar(clipes, i, borda, delta, lim) {
    const d = limitarAparo(clipes, i, borda, delta, lim), cs = copia(clipes), c = cs[i];
    if (borda === "e") {
      c.ini = r6(c.ini + d * c.vel);
      if (c.anim && c.anim.zoom) c.anim.zoom = c.anim.zoom.map((k) => ({ ...k, t: r6(k.t - d) }));   // a animação fica presa à imagem
    } else c.fim = r6(c.fim + d * c.vel);
    return { clipes: cs, delta: d };
  }

  /** roll: mexe o corte entre o trecho i e o i+1 — um cresce o que o outro encolhe; o total não muda. */
  function rolar(clipes, i, delta, lim) {
    const l = clipes[i], r = clipes[i + 1];
    if (!l || !r) return { clipes, delta: 0 };
    let d = Math.max(-r6(durC(l) - lim.minDur), Math.min(r6(durC(r) - lim.minDur), delta));
    d = Math.min(d, Math.floor((lim.fim - l.fim) / l.vel * US) / US);
    d = Math.max(d, -Math.floor((r.ini - lim.inicio) / r.vel * US) / US);
    if (!d) return { clipes, delta: 0 };
    const cs = copia(clipes);
    cs[i].fim = r6(cs[i].fim + d * l.vel);
    cs[i + 1].ini = r6(cs[i + 1].ini + d * r.vel);
    return { clipes: cs, delta: d };
  }

  /** slip ("trocar o pedaço mostrado"): o trecho fica no mesmo lugar e com o mesmo tamanho, mas mostra
   *  outro pedaço do vídeo original. `dMidia` em segundos do original. */
  function trocarPedaco(clipes, i, dMidia, lim) {
    const c = clipes[i], usado = r6(c.fim - c.ini);
    const novo = Math.max(lim.inicio, Math.min(Math.max(lim.inicio, r6(lim.fim - usado)), r6(c.ini + dMidia)));
    const d = r6(novo - c.ini);
    const cs = copia(clipes);
    cs[i].ini = novo; cs[i].fim = r6(novo + usado);
    return { clipes: cs, delta: d };
  }

  /** slide: anda com o trecho entre os vizinhos; o de trás cresce e o da frente encolhe (ou o contrário). */
  function deslizar(clipes, i, delta, lim) {
    const p = clipes[i - 1], n = clipes[i + 1];
    let d = delta;
    if (p) { d = Math.max(d, -r6(durC(p) - lim.minDur)); d = Math.min(d, Math.floor((lim.fim - p.fim) / p.vel * US) / US); }
    else d = Math.max(d, 0);
    if (n) { d = Math.min(d, r6(durC(n) - lim.minDur)); d = Math.max(d, -Math.floor((n.ini - lim.inicio) / n.vel * US) / US); }
    else d = Math.min(d, 0);
    if (!d) return { clipes, delta: 0 };
    const cs = copia(clipes);
    if (p) cs[i - 1].fim = r6(cs[i - 1].fim + d * p.vel);
    if (n) cs[i + 1].ini = r6(cs[i + 1].ini + d * n.vel);
    return { clipes: cs, delta: d };
  }

  /** rate stretch: puxar a borda muda a duração e a velocidade, mostrando o MESMO pedaço do original. */
  function esticar(clipes, i, borda, delta, lim, velMin = 0.25, velMax = 4) {
    const c = clipes[i], d0 = durC(c), src = r6(c.fim - c.ini);
    let novaDur = borda === "d" ? d0 + delta : d0 - delta;
    novaDur = Math.max(lim.minDur, Math.max(src / velMax, Math.min(src / velMin, novaDur)));
    const cs = copia(clipes);
    cs[i].vel = Math.round(src / novaDur * 10000) / 10000;
    return { clipes: cs, vel: cs[i].vel };
  }

  /** set_speed com ripple: muda a velocidade e o resto anda junto (trilha magnética). */
  function mudarVelocidade(clipes, i, vel) {
    const cs = copia(clipes);
    cs[i].vel = vel;
    return cs;
  }

  /** razor: divide no tempo `t` do vídeo final, sem perder nada do conteúdo. */
  function dividir(clipes, t, minDur) {
    let pos = 0;
    for (let i = 0; i < clipes.length; i++) {
      const c = clipes[i], d = durC(c);
      if (t > pos + minDur && t < pos + d - minDur) {
        const local = r6(t - pos), src = r6(c.ini + local * c.vel);
        const cs = copia(clipes);
        const a = { ...cs[i], fim: src, fadeOut: false, zooms: (c.zooms || []).filter((z) => z.t < local) };
        const b = { ...copia([c])[0], ini: src, fadeIn: false, zooms: (c.zooms || []).filter((z) => z.t >= local).map((z) => ({ ...z, t: r6(z.t - local) })) };
        if (c.anim) { a.anim = animAntes(c, local); b.anim = animDepois(c, local); }
        if (c.trans) { a.trans = { tipo: "", d: c.trans.d || 0.5 }; b.trans = fundo(c.trans); }
        cs.splice(i, 1, a, b);
        return { clipes: cs, i: i + 1 };
      }
      pos += d;
    }
    return null;
  }

  /* ───────── animações suaves (keyframe.rs) ───────── */
  const INTERP = ["linear", "segurar", "bezier", "auto", "continuo", "entrar", "sair"];   // Linear, Hold, Bezier, Auto/Continuous Bezier, Ease In, Ease Out
  function bezierYparaX(x1, y1, x2, y2, x) {   // cubic_bezier_y_for_x (Newton + bisseção)
    const bx = (s) => 3 * (1 - s) * (1 - s) * s * x1 + 3 * (1 - s) * s * s * x2 + s * s * s;
    const by = (s) => 3 * (1 - s) * (1 - s) * s * y1 + 3 * (1 - s) * s * s * y2 + s * s * s;
    const dbx = (s) => 3 * (1 - s) * (1 - s) * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s * s * (1 - x2);
    let s = x;
    for (let k = 0; k < 8; k++) {
      const d = dbx(s);
      if (Math.abs(d) < 1e-9) break;
      const ns = s - (bx(s) - x) / d;
      if (!(ns >= 0 && ns <= 1)) break;
      s = ns;
    }
    if (Math.abs(bx(s) - x) > 1e-7) {
      let lo = 0, hi = 1;
      for (let k = 0; k < 60; k++) { s = (lo + hi) / 2; if (bx(s) < x) lo = s; else hi = s; }
    }
    return by(s);
  }
  function suavizar(a, b, u) {            // ease
    const ia = a.interp || "linear", ib = b.interp || "linear";
    const saiSuave = ["bezier", "auto", "continuo", "sair"].includes(ia);
    const entraSuave = ["bezier", "auto", "continuo", "entrar"].includes(ib) || ["bezier", "continuo"].includes(ia);
    if (!saiSuave && !entraSuave) return u;
    const inf = (v) => Math.max(0.01, Math.min(1, v ?? 1 / 3));
    const x1 = saiSuave ? inf(a.infSaida) : 1 / 3, y1 = saiSuave ? 0 : 1 / 3;
    const x2 = entraSuave ? 1 - inf(b.infEntrada) : 2 / 3, y2 = entraSuave ? 1 : 2 / 3;
    return bezierYparaX(x1, y1, x2, y2, u);
  }
  /** value_at / scalar_at: kfs = [{t, v, interp}] em ordem; antes do 1º / depois do último = segura. */
  function valorEm(kfs, t, padrao = 0) {
    if (!kfs || !kfs.length) return padrao;
    if (t <= kfs[0].t) return kfs[0].v;
    const last = kfs[kfs.length - 1];
    if (t >= last.t) return last.v;
    let i = 0;
    while (i + 1 < kfs.length && kfs[i + 1].t <= t) i++;
    const a = kfs[i], b = kfs[i + 1];
    if (a.t === t) return a.v;
    if (a.interp === "segurar") return a.v;
    const u = (t - a.t) / (b.t - a.t);
    return a.v + (b.v - a.v) * suavizar(a, b, u);
  }
  /** set_at: põe/atualiza um ponto; um ponto novo herda o jeito de mudar do anterior. */
  function porPonto(kfs, t, v) {
    const out = (kfs || []).map((k) => ({ ...k }));
    const j = out.findIndex((k) => Math.abs(k.t - t) < 1e-6);
    if (j >= 0) { out[j].v = v; return out; }
    let i = out.findIndex((k) => k.t > t);
    if (i < 0) i = out.length;
    out.splice(i, 0, { t: r6(t), v, interp: (out[i - 1] && out[i - 1].interp) || "linear" });
    return out;
  }

  const API = { durC, inicioC, total, snap, snapPerto, normalizarPalavra, palavrasDaSequencia, palavraEm, paragrafos,
                buscar, intervaloPalavras, acharPausas, VICIOS_PADRAO, acharVicios, intervalosVicios, juntarIntervalos,
                extrair, apagarIntervalos, limitarAparo, aparar, rolar, trocarPedaco, deslizar, esticar, mudarVelocidade,
                dividir, INTERP, bezierYparaX, suavizar, valorEm, porPonto };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  else raiz.Edicao = API;
})(typeof window !== "undefined" ? window : globalThis);
