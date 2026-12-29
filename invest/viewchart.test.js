// '신호' 차트 그리기 시험: node invest/viewchart.test.js
"use strict";
const assert = require("assert");
const V = require("./viewchart.js");
const n = 250, seq = (f, m = n) => Array.from({ length: m }, (_, i) => f(i)), wave = (i) => 1000 + 100 * Math.sin(i / 15);
const day = (i) => new Date(Date.UTC(2026, 0, 1) + i * 864e5).toISOString().slice(0, 10).replace(/-/g, "");
const C = () => ({
  d: seq(day), o: seq((i) => wave(i) - 3), h: seq((i) => wave(i) + 8), l: seq((i) => wave(i) - 9), c: seq(wave), v: seq(() => 5),
  t: seq((i) => wave(i) + 5), k: seq((i) => wave(i) + 10), a: seq((i) => (i < 78 ? null : 1000 + 20 * Math.sin(i / 9)), n + 26), b: seq((i) => (i < 78 ? null : 1000), n + 26), m20: seq((i) => (i < 19 ? null : wave(i) - 5)), m120: seq((i) => (i < 119 ? null : 1000)),
  ev: {
    volume: { panel: [{ name: "거래량", unit: "", v: seq(() => 5), s: seq(() => 0), cut: seq(() => 7), vol: 1 }] },
    hs: { s: 1, path: [[60, 990], [80, 1050], [100, 940]], dot: [[60, 990, "왼어깨", -1]], seg: [[80, null, 1050, "넥라인"]] },
    cloud: { on: ["cloud", "t", "k", "x"], dot: [[n - 1, wave(n - 1), "<지금>", 1]] },
    us: { panel: [{ name: "간밤", unit: "%", v: seq((i) => (i === n ? 2 : -.2), n + 1), s: seq((i) => (i === n ? 1 : 0), n + 1), cut: 1 }] },
    close: { win: 20, zone: [[n - 1, n - 1, 990, 1000, 1]] },
  },
});
const draw = (o, c = C()) => V.draw(c, Object.assign({ w: 900, h: 560, range: 125 }, o));
const part = (svg, cls) => (svg.match(new RegExp('<path d="([^"]*)" class="' + cls + '[^"]*"', "g")) || []);

for (const pick of [null, "hs", "cloud", "us", "close", "volume", "없는 것"]) for (const range of [63, 125, 250]) assert.ok(!/NaN|undefined|Infinity/.test(draw({ pick, range }).svg), pick + " " + range);
let g = draw({});
assert.strictEqual((g.svg.match(/M[\d.]+ [\d.]+V[\d.]+/g) || []).length, 125, "보이는 봉 수만큼 꼬리를 그린다");
assert.strictEqual(g.end, n - 1 + 26, "구름이 앞서 가는 26일 자리까지 보인다");
assert.ok(part(g.svg, "vc-cloud up").length && part(g.svg, "vc-cloud dn").length, "양운과 음운을 나눠 칠한다");
assert.strictEqual(g.at(g.x(200)), 200);
assert.strictEqual(g.at(-50), g.from); assert.strictEqual(g.at(5000), g.end);
assert.ok(!draw({ hide: { cloud: true } }).svg.includes("vc-cloud") && !/class="vc-ln t"/.test(draw({ hide: { t: true } }).svg), "끈 선은 그리지 않는다");
assert.ok(!g.svg.includes(" dim") && draw({ pick: "hs" }).svg.includes('vc-ln m20 dim'), "근거를 고르면 나머지 선은 물러난다");
assert.ok(!draw({ pick: "cloud" }).svg.includes("vc-ln t dim") && draw({ pick: "cloud" }).svg.includes("vc-ln m20 dim"));
assert.ok(!draw({ pick: "us" }).svg.includes(" dim"), "아래 칸만 바뀌는 관점은 위 차트를 그대로 둔다");
assert.ok(draw({ pick: "hs", range: 63 }).from <= 60, "오래된 모양은 기간을 늘려서라도 다 보인다");
assert.strictEqual(draw({ pick: "close" }).from, n - 20);
assert.ok(draw({ pick: "cloud" }).svg.includes("&lt;지금>") || draw({ pick: "cloud" }).svg.includes("&lt;지금&gt;"), "자료에 든 글은 태그로 해석하지 않는다");
assert.ok(draw({ stop: [980, "받침"], target: [1040, "저항"] }).svg.includes("받침 980") && !draw({ stop: [980, "받침"], pick: "hs" }).svg.includes("받침 980"));
// 후행스팬은 종가를 26일 앞자리에
assert.strictEqual(V.read(C(), 100).x, wave(126)); assert.strictEqual(V.read(C(), n - 1).x, null);
assert.deepStrictEqual(Object.values(V.read(C(), n + 3)).filter((v) => v != null).length, 1, "앞날에는 구름만 있다");
assert.deepStrictEqual([V.amount(5344, "억"), V.amount(-44000, "억"), V.amount(0.04, "%"), V.amount(-1.36, "%p"), V.amount(220459, "")], ["+5,344억", "−4.4조", "+0.0%", "−1.4%p", "22만"]);
// ---- 확대·축소와 옆으로 옮기기
const all = n + 26;
assert.deepStrictEqual([V.fit(C(), -40, 80), V.fit(C(), 999, 80), V.fit(C(), 999, 15), V.fit(C(), 10, 3), V.fit(C(), 10, 9999)], [[0, 80], [all - 80, 80], [n - 5, 15], [10, 15], [0, all]], "창은 있는 자료 안에 머물고 봉이 5개는 보인다");
const z1 = V.zoom(C(), [100, 100], .5, .3);
assert.deepStrictEqual(z1, [115, 50], "붙잡은 자리(왼쪽에서 30%)의 봉은 확대해도 그 자리다");
assert.deepStrictEqual(V.zoom(C(), z1, 2, .3), [100, 100], "확대했다가 같은 만큼 줄이면 처음으로 돌아온다");
const tails = (svg) => (svg.match(/M[\d.-]+ [\d.-]+V[\d.-]+/g) || []).length;
for (const pick of [null, "hs", "cloud", "us", "close", "volume"]) for (const view of [[0, 15], [0, all], [40.4, 33.3], [85.5, 60], [n - 5, 15], [n - 30.7, 56], [200, 76]]) {
  const q = draw({ pick, view }), s1 = q.svg;
  assert.ok(!/NaN|undefined|Infinity/.test(s1), pick + " " + view);
  assert.strictEqual(tails(s1), q.bars); assert.ok(q.bars >= 5 && q.end <= n + 25);
  for (const t of s1.match(/<text x="[-\d.]+"/g) || []) { const x = +t.slice(9, -1); assert.ok(x >= 0 && x <= 900, pick + " " + view + " 글자가 차트 밖에 있다 " + x); }
}
g = draw({ view: [40.5, 40] });
assert.ok(!g.svg.includes("vc-tag") && !g.svg.includes("vc-now"), "지난날만 볼 때는 지금 가격표가 없다");
assert.ok(draw({ view: [200, 76] }).svg.includes("vc-tag"));
assert.ok(!draw({ view: [120, 40], pick: "hs" }).svg.includes("왼어깨") && draw({ view: [50, 60], pick: "hs" }).svg.includes("왼어깨"), "창 밖의 근거는 그리지 않는다");
assert.ok(draw({ view: [n - 20, 40] }).slot > 5 * draw({ range: 999 }).slot && draw({ range: 999 }).whole && !g.whole);
assert.strictEqual(draw({ view: [0, all] }).svg, draw({ range: 999 }).svg, "전부 보기와 1년은 같다");

// ---- 직접 그은 선
const c0 = C(), iso = (d) => new Date(Date.UTC(+d.slice(0, 4), d.slice(4, 6) - 1, +d.slice(6))).getUTCDay();
for (let i = -12; i < n + 30; i++) assert.strictEqual(V.slotOf(c0, V.dayOf(c0, i)), i, "날짜와 봉 자리는 서로 되돌릴 수 있다 " + i);
for (let i = n; i < n + 30; i++) assert.ok(iso(V.dayOf(c0, i)) % 6, "앞날은 평일로 센다");
const cut = (k) => { const x = C(); for (const q of Object.keys(x)) if (Array.isArray(x[q])) x[q] = x[q].slice(k); return x; };
const hole = C(), gone = hole.d.splice(50, 1)[0];
assert.strictEqual(V.slotOf(hole, gone), 49, "장이 없던 날은 바로 앞의 봉");
const M = { id: "a", t: "l", a: [c0.d[5], 100], b: [c0.d[105], 200], n: 100, x: 1 };
assert.deepStrictEqual([V.place(c0, M), V.place(cut(20), M), V.place(cut(150), M)[1] - V.place(cut(150), M)[0]], [[5, 105], [-15, 85], 100], "첫 점이 1년 밖으로 밀려나도 기울기가 그대로다");
assert.deepStrictEqual([V.lineAt(c0, M, 55), V.lineAt(c0, M, 205), V.lineAt(cut(20), M, 185), V.lineAt(c0, M, 4)], [150, 300, 300, null]);
assert.strictEqual(V.lineAt(c0, Object.assign({}, M, { x: 0 }), 106), null, "연장하지 않은 선은 끝 점에서 멈춘다");
assert.strictEqual(V.lineAt(c0, { t: "h", a: [c0.d[5], 77] }, 3), 77);
const near = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-6, msg + " " + a + " " + b);
g = draw({ range: 63 });
assert.deepStrictEqual(g.snap(g.x(230) + 2, g.y(c0.h[230]) - 5), [230, c0.h[230]], "가까운 고가에 붙는다");
near(g.snap(g.x(230) + 2, g.y(c0.h[230]) - 5, true)[1], g.v(g.y(c0.h[230]) - 5), "⌥를 누르면 붙지 않는다");
near(g.v(g.y(1000)), 1000, "가격과 자리는 서로 되돌릴 수 있다");
assert.strictEqual(g.snap(g.x(n + 10), g.y(1000))[0], n + 10, "앞날 자리에도 점을 찍을 수 있다");
const mine = [Object.assign({}, M, { a: [c0.d[200], 1000], b: [c0.d[240], 1050], n: 40 }), { id: '"><b>', t: "h", a: [c0.d[5], 1040] }, { id: "far", t: "h", a: [c0.d[5], 9e6] }];
let s = draw({ mine, sel: "a", num: (v) => "₩" + v }).svg;
assert.ok((s.match(/class="vc-mine/g) || []).length === 3 && (s.match(/data-my-end/g) || []).length === 2 && !s.includes('"><b>') && !/NaN|undefined|Infinity/.test(s));
assert.ok(s.includes("₩1040") && !s.includes("₩9000000"), "보이는 수평선만 눈금에 가격을 적는다");
assert.strictEqual(draw({ mine }).y(1000), draw({}).y(1000), "그은 선 때문에 차트의 눈금이 움직이지 않는다");
// 판단 글(파이썬)과 같은 반올림
globalThis.InvestKit = { num: (_s, v) => String(v) };
const S = require("./viewsig.js");
assert.deepStrictEqual([S.short("x", 24976.5), S.short("x", 5593.47), S.short("x", 5594.5), S.short("x", 1001.5), S.short("x", 5.028)], ["24976", "5593", "5594", "1002", "5.028"]);
// ---- 30분·1시간 봉
{
  const at = (i) => { const t = new Date(Date.UTC(2026, 11, 1) + i * 36e5); return t.toISOString().slice(0, 16).replace(/[-T:]/g, ""); };
  const H = () => Object.assign(C(), { m: 60, d: seq(at), r: seq((i) => (i % 24 >= 14 && i % 24 < 21 ? 1 : 0)), ev: { volume: C().ev.volume } });
  const axis = (s) => (s.match(/class="vc-tick"[^>]*>[^<]+/g) || []).map((t) => t.replace(/.*>/, ""));
  for (const view of [null, [0, 15], [0, all], [40.4, 33.3], [n - 5, 15]]) assert.ok(!/NaN|undefined|Infinity/.test(draw({ view, range: 125 }, H()).svg), "분봉 " + view);
  const near = draw({ view: [n - 40, 66] }, H()).svg, wide = draw({ view: [0, all] }, H()).svg;
  assert.ok(axis(near).some((t) => /^\d+\/\d+$/.test(t)) && axis(near).some((t) => /^\d+시$/.test(t)), "가까이 보면 날짜와 시각이 함께 보인다");
  assert.ok(axis(wide).filter((t) => /^\d+\/\d+$/.test(t)).length >= 8 && !axis(wide).some((t) => /월$/.test(t)), "멀리 보면 날짜만");
  assert.strictEqual((wide.match(/class="vc-open"/g) || []).length, 10, "미국 본장을 날마다 한 번 깐다");
  assert.ok(near.includes("본장") && !g.svg.includes("vc-open") && !draw({}, Object.assign(H(), { r: undefined })).svg.includes("vc-open"));
  const xs = (near.match(/<text x="[\d.]+" y="[\d.]+" class="vc-tick" text-anchor="middle">\d+(시|\/\d+)/g) || []).map((t) => +t.slice(9, t.indexOf('"', 9))).sort((a, b) => a - b);
  assert.ok(xs.length > 3 && xs.every((x, i) => !i || x - xs[i - 1] >= 40), "축 글자가 겹치지 않는다 " + xs);
  assert.strictEqual(V.dayOf(H(), n + 9), at(n - 1), "앞날의 시각은 정하지 않는다");
  assert.deepStrictEqual([V.slotOf(H(), at(7)), V.slotOf(H(), at(n + 40)), V.slotOf(H(), "202611010000")], [7, n - 1, -1]);
  const line = { id: "q", t: "l", x: 0, f: 60, a: [at(200), wave(200)], b: [at(230), wave(230)], n: 30 };
  assert.ok(draw({ mine: [line], view: [180, 90] }, H()).svg.includes("vc-mine"));
}
// ---- 일봉 끝에 얹는 오늘 봉
{
  const last = day(n - 1), T = { d: day(n + 2), prev: last, o: 1000, h: 1300, l: 990, c: 1200, v: 9, live: true };
  const N = (over) => Object.assign(C(), { now: Object.assign({}, T, over) }), svg = (o, c) => draw(o, c).svg;
  for (const pick of [null, "hs", "cloud", "us", "close", "volume"]) for (const view of [null, [0, 15], [0, all], [n - 5, 15], [n - 30.7, 56]]) assert.ok(!/NaN|undefined|Infinity/.test(svg({ pick, view }, N())), pick + " " + view);
  const a = svg({}, N()), b = svg({});
  assert.strictEqual((a.match(/class="vc-today/g) || []).length, 2, "캔들과 거래량을 하나씩 얹는다");
  assert.ok(a.includes(">1200<") && !b.includes("vc-today"), "가격표는 오늘 봉의 지금 가격");
  assert.strictEqual(tails(a), tails(b) + 1);
  assert.strictEqual((svg({}, N({ v: null })).match(/class="vc-today/g) || []).length, 1, "거래량을 모르면 캔들만");
  assert.ok(!svg({ view: [100, 60] }, N()).includes("vc-today") && !svg({ view: [100, 60] }, N()).includes("vc-tag"), "지난날만 볼 때는 없다");
  const g2 = draw({}, N()), pathOf = (s, c) => (s.match(new RegExp('<path d="([^"]*)" class="vc-ln ' + c)) || [])[1].split("L").length;
  assert.strictEqual(pathOf(a, "m20"), pathOf(b, "m20"), "선은 끝난 봉까지만");
  assert.ok(g2.y(1300) > 0, "오늘 고가가 화면 안에 든다");
  assert.deepStrictEqual(g2.snap(g2.x(n) + 1, g2.y(1300) + 1, false), [n, 1300], "오늘 봉에도 선이 붙는다");
  assert.deepStrictEqual([V.dayOf(N(), n - 1), V.dayOf(N(), n), V.slotOf(N(), T.d), V.slotOf(N(), day(n)), V.slotOf(N(), last)], [last, T.d, n, n - 1, n - 1], "쉬는 날을 건너뛴 오늘의 날짜를 안다");
  assert.strictEqual(V.slotOf(N(), V.dayOf(N(), n + 5)), n + 5);
  assert.ok(!svg({}, Object.assign(N(), { m: 60, d: seq((i) => day(i) + "0900") })).includes("vc-today"), "분봉에는 얹지 않는다");
}
console.log("통과");
