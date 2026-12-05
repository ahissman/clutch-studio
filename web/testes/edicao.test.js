/* Testes do núcleo de edição (web/edicao.js). Rodar: node web/testes/edicao.test.js
 *
 * Portados do FilmCraft (https://github.com/storytold/filmcraft) — crates/edit/src/transcript/tests.rs,
 * crates/edit/src/tests.rs e crates/project/src/keyframe.rs (testes). Fixture: interview.transcript.json
 * (crates/edit/tests/fixtures). Copyright (c) 2026 ArtCraft Team and the FilmCraft contributors,
 * MIT OR Apache-2.0. Adaptação: a linha do tempo do Clutch é UMA trilha magnética que começa em 0, então
 * os testes que punham o trecho em "2 s" comparam os tempos menos 2 s; o resto é igual ao original.
 */
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const E = require(path.join(__dirname, "..", "edicao.js"));

const TPS = 254016000000;   // TICKS_PER_SECOND do FilmCraft
const R = 25;               // FrameRate { num: 25 }
const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "interview.transcript.json"), "utf8"));
const PALAVRAS = fx.words.map((w) => ({ word: w.text, start: w.start / TPS, end: w.end / TPS, speaker: w.speaker }));
const FILLERS_FC = ["um", "uh", "umm", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm"];   // DEFAULT_FILLERS
const clip = (ini, dur, vel = 1) => ({ ini, fim: ini + dur * vel, vel, zooms: [] });
const whole = () => [clip(0, 10)];
const texts = (w) => w.map((x) => x.text);
const perto = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-4, `${msg || ""} esperado ${b}, veio ${a}`);
let ok = 0, falhou = 0;
function teste(nome, fn) {
  try { fn(); ok++; console.log("  ✓ " + nome); } catch (e) { falhou++; console.log("  ✗ " + nome + "\n    " + e.message); }
}

console.log("transcript.rs");
teste("words_map_through_the_clip", () => {
  const w = E.palavrasDaSequencia([clip(3.5, 3)], PALAVRAS);
  assert.deepEqual(texts(w), ["Um,", "today", "we", "talk", "about", "rivers."]);
  perto(w[0].start, 2.2 - 2); perto(w[0].end, 2.5 - 2); perto(w[5].end, 4.4 - 2);
  assert.equal(w[0].index, 4);
  assert.equal(w[0].speaker, 0);
});
teste("a_cut_word_is_kept_by_its_midpoint_and_clamped", () => {
  const w = E.palavrasDaSequencia([clip(1.4, 1)], PALAVRAS);
  assert.deepEqual(texts(w), ["show."]);
  perto(w[0].start, 0); perto(w[0].end, 0.3);
});
teste("speed_scales_word_times", () => {
  const w = E.palavrasDaSequencia([clip(0, 5, 2)], PALAVRAS);
  assert.equal(w.length, 20);
  perto(w[3].start, 0.6); perto(w[3].end, 0.85);
});
teste("two_clips_of_the_same_media_repeat_words_in_edit_order", () => {
  const w = E.palavrasDaSequencia([clip(5.2, 1), clip(5.2, 1)], PALAVRAS);
  assert.deepEqual(texts(w), ["rivers.", "rivers."]);
  perto(w[1].start, 1.1);
  assert.equal(w[1].clipe, 1);
});
teste("search_word_at_and_paragraphs", () => {
  const w = E.palavrasDaSequencia(whole(), PALAVRAS);
  assert.deepEqual(E.buscar(w, "rivers"), [[9, 10], [17, 18]]);
  assert.deepEqual(E.buscar(w, "YOU kn"), [[18, 20]]);
  assert.deepEqual(E.buscar(w, "talk about"), [[7, 9]]);
  assert.deepEqual(E.buscar(w, "  "), []);
  assert.equal(E.palavraEm(w, 4.2), 5);
  assert.equal(E.palavraEm(w, 2.5), null);
  assert.equal(E.palavraEm(w, 0.1), null);
  assert.deepEqual(E.paragrafos(w, 1.5), [[0, 4], [4, 10], [10, 20]]);
});
teste("word_ranges_snap_outward", () => {
  const w = E.palavrasDaSequencia(whole(), PALAVRAS);
  const r = E.intervaloPalavras(w, 3, 0, R);
  perto(r.ini, 0.48); perto(r.fim, 1.72);
  assert.equal(E.intervaloPalavras(w, 0, 99, R), null);
});
teste("extract_text_closes_the_gap", () => {
  const w = E.palavrasDaSequencia(whole(), PALAVRAS);
  const r = E.intervaloPalavras(w, 0, 3, R);
  const { clipes } = E.apagarIntervalos(whole(), [r]);
  const w2 = E.palavrasDaSequencia(clipes, PALAVRAS);
  assert.equal(w2.length, 16);
  assert.equal(w2[0].text, "Um,");
  perto(w2[0].start, 3.70 - (r.fim - r.ini));
});
teste("pauses_are_found_and_removed_in_one_pass", () => {
  const w = E.palavrasDaSequencia(whole(), PALAVRAS);
  const p = E.acharPausas(w, 1.0, 0.1, R);
  assert.equal(p.length, 1);
  perto(p[0].ini, 1.80); perto(p[0].fim, 3.60);
  const p2 = E.acharPausas(w, 0.4, 0.1, R);
  assert.equal(p2.length, 3);
  const { clipes, removido } = E.apagarIntervalos(whole(), p2);
  perto(removido, p2.reduce((a, x) => a + (x.fim - x.ini), 0));
  const w2 = E.palavrasDaSequencia(clipes, PALAVRAS);
  assert.deepEqual(texts(w2), texts(w));
  perto(w2[4].start - w2[3].end, 0.2);
  perto(w2[w2.length - 1].end, 10.0 - removido);
  assert.deepEqual(E.acharPausas(w2, 0.4, 0.1, R), []);
});
teste("fillers_are_found_with_phrases_and_removed", () => {
  const w = E.palavrasDaSequencia(whole(), PALAVRAS);
  const hits = E.acharVicios(w, FILLERS_FC);
  assert.deepEqual(hits, [[4, 5], [15, 16]]);
  assert.deepEqual(E.acharVicios(w, [...FILLERS_FC, "You know", "you"]), [[4, 5], [15, 16], [18, 20]]);
  const rs = E.intervalosVicios(w, hits, R);
  assert.equal(rs.length, 2);
  perto(rs[0].ini, 3.68); perto(rs[0].fim, 4.00); perto(rs[1].ini, 8.20); perto(rs[1].fim, 8.48);
  const { clipes } = E.apagarIntervalos(whole(), rs);
  const w2 = E.palavrasDaSequencia(clipes, PALAVRAS);
  assert.equal(w2.length, 18);
  assert.deepEqual(E.acharVicios(w2, FILLERS_FC), []);
  assert.equal(clipes.length, 3);
});
teste("merge_ranges_joins_overlaps", () => {
  const r = (a, b) => ({ ini: a, fim: b });
  assert.deepEqual(E.juntarIntervalos([r(5, 6), r(1, 2), r(1.5, 3), r(3, 4)]), [r(1, 4), r(5, 6)]);
});
teste("vícios em português (Clutch)", () => {
  const w = E.palavrasDaSequencia([clip(0, 3)], [{ word: "Éé,", start: 0, end: 0.4 }, { word: "tipo", start: 0.5, end: 0.7 },
    { word: "assim", start: 0.7, end: 0.9 }, { word: "jogada", start: 1, end: 1.5 }, { word: "né?", start: 1.6, end: 1.8 }]);
  assert.deepEqual(E.acharVicios(w), [[0, 1], [1, 3], [4, 5]]);
  const w2 = E.palavrasDaSequencia([clip(0, 3)], [{ word: "o", start: 0, end: 0.1 }, { word: "que", start: 0.1, end: 0.2 },
    { word: "é", start: 0.2, end: 0.3 }, { word: "isso?", start: 0.3, end: 0.6 }]);
  assert.deepEqual(E.acharVicios(w2), [], "o verbo é fica");
});

console.log("lib.rs (cortes) — 24 fps, mídia de 1000 quadros, mínimo 1 quadro");
const F = (n) => n / 24;
const LIM = { inicio: 0, fim: F(1000), minDur: F(1) };
const spans = (cs) => { let p = 0; return cs.map((c) => { const s = [Math.round(p * 24), Math.round(E.durC(c) * 24)]; p += E.durC(c); return s; }); };
const put = (dur, srcIn) => ({ ini: F(srcIn), fim: F(srcIn + dur), vel: 1, zooms: [] });
teste("razor_keeps_content_continuous", () => {
  const cs = [put(100, 200)];
  const r = E.dividir(cs, F(40), F(1));
  assert.deepEqual(spans(r.clipes), [[0, 40], [40, 60]]);
  perto(r.clipes[1].ini, F(240));         // o conteúdo continua o mesmo depois do corte
});
teste("extract_and_lift (extract)", () => {
  const cs = E.extrair([put(100, 0)], F(30), F(40));
  assert.deepEqual(spans(cs), [[0, 30], [30, 60]]);
});
teste("ripple_trim_shifts_following", () => {
  let cs = [put(10, 0), put(10, 0)];
  cs = E.aparar(cs, 0, "d", F(4), LIM).clipes;
  assert.deepEqual(spans(cs), [[0, 14], [14, 10]]);
  cs = E.aparar(cs, 0, "e", F(2), LIM).clipes;
  assert.deepEqual(spans(cs), [[0, 12], [12, 10]]);
});
teste("roll_slip_slide", () => {
  let cs = [put(10, 10), put(10, 10), put(10, 10)];
  cs = E.rolar(cs, 0, F(3), LIM).clipes;
  assert.deepEqual(spans(cs), [[0, 13], [13, 7], [20, 10]]);
  perto(cs[1].ini, F(13));
  const s = E.trocarPedaco(cs, 2, -F(50), LIM);
  perto(s.delta, -F(10), "slip clamps at media start");
  cs = s.clipes;
  cs = E.deslizar(cs, 1, F(2), LIM).clipes;
  assert.deepEqual(spans(cs), [[0, 15], [15, 7], [22, 8]]);
});
teste("rate_stretch_and_speed", () => {
  const r = E.esticar([put(10, 0)], 0, "d", F(10), LIM);
  perto(r.vel, 0.5);
  const cs = E.mudarVelocidade(r.clipes, 0, 2.0);
  assert.deepEqual(spans(cs), [[0, 5]]);
});
teste("trim respeita o começo da mídia e o tamanho mínimo", () => {
  const cs = [put(10, 5)];
  perto(E.limitarAparo(cs, 0, "e", -F(50), LIM), -F(5));
  perto(E.limitarAparo(cs, 0, "d", -F(50), LIM), -F(9));
});

console.log("keyframe.rs");
teste("linear_and_hold", () => {
  let k = [{ t: 0, v: 0, interp: "linear" }];
  k = E.porPonto(k, 100, 10);
  assert.equal(E.valorEm(k, 50), 5);
  assert.equal(E.valorEm(k, -5), 0);
  assert.equal(E.valorEm(k, 500), 10);
  k[0].interp = "segurar";
  assert.equal(E.valorEm(k, 99), 0);
});
teste("set_at_before_first_keyframe_uses_default_interp", () => {
  let k = [{ t: 100, v: 0, interp: "segurar" }];
  k = E.porPonto(k, 0, 5);
  assert.equal(k[0].interp, "linear");
  assert.equal(k[1].interp, "segurar");
  k = E.porPonto(k, 200, 7);
  assert.equal(k[2].interp, "segurar");
});
teste("bezier_eases", () => {
  const k = [{ t: 0, v: 0, interp: "bezier" }, { t: 1000, v: 100, interp: "bezier" }];
  assert.ok(E.valorEm(k, 100) < 10, "começo suave é lento");
  assert.ok(Math.abs(E.valorEm(k, 500) - 50) < 1, "meio simétrico");
  let last = -1;
  for (let i = 0; i <= 100; i++) { const v = E.valorEm(k, i * 10); assert.ok(v >= last - 1e-9); last = v; }
});

console.log("Clutch — animação e cor acompanham o trecho");
teste("dividir separa os pontos de animação e copia a cor", () => {
  const c = { ini: 0, fim: 4, vel: 1, zooms: [], cor: { look: "pb" }, trans: { tipo: "zoom", d: 0.5 },
              anim: { zoom: [{ t: 1, v: 1, interp: "bezier" }, { t: 3, v: 1.3, interp: "bezier" }] } };
  const r = E.dividir([c], 2, 0.1);
  assert.equal(r.clipes[0].anim.zoom.length, 1);
  perto(r.clipes[1].anim.zoom[0].t, 1);
  r.clipes[0].cor.look = "cinema";
  assert.equal(r.clipes[1].cor.look, "pb", "cada parte tem a sua cor");
  assert.equal(r.clipes[0].trans.tipo, "");
  assert.equal(r.clipes[1].trans.tipo, "zoom");
});
teste("aparar o começo mantém a animação presa à imagem", () => {
  const c = { ini: 0, fim: 4, vel: 1, zooms: [], anim: { zoom: [{ t: 2, v: 1.3, interp: "linear" }] } };
  const r = E.aparar([c], 0, "e", 0.5, { inicio: 0, fim: 10, minDur: 0.1 });
  perto(r.clipes[0].anim.zoom[0].t, 1.5);
  perto(c.anim.zoom[0].t, 2, "o original não muda");
});

console.log(`\n${ok} passaram, ${falhou} falharam`);
process.exit(falhou ? 1 : 0);
