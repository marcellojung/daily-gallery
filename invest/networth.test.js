/* 순자산·자산 비중 계산 시험: node invest/networth.test.js */
var assert = require("assert"), N = require("./networth.js");
function data(over) {
  return Object.assign({ now: "2026-12", months: [{ ym: "2026-10", value: 1000 }, { ym: "2026-12", value: 1300 }],
    holds: [{ ym: "2026-10", name: "A", value: 1000 }, { ym: "2026-12", name: "A", value: 900 }, { ym: "2026-12", name: "B", value: 400 }],
    nw: { items: [{ id: 1, name: "예금", grp: "cash", vals: [["2026-10", 700]] }, { id: 2, name: "집", grp: "home", vals: [["2026-11", 5000], ["2026-12", 5200]] }, { id: 3, name: "대출", grp: "loan", vals: [["2026-10", 2000], ["2026-12", 1900]] }],
      cls: { A: ["국내주식", 0], B: ["해외주식", 0] }, target: null, debt: ["loan", "deposit"], classes: ["국내주식", "해외주식", "채권", "금·원자재", "가상자산", "현금", "기타"] } }, over);
}
var near = function (a, b) { assert(Math.abs(a - b) < 1e-6, a + " ≠ " + b); }, D = data(), t, m, by;

// 적지 않은 달은 앞의 값이 이어지고, 빚은 뺀다
assert.deepStrictEqual(["2026-09", "2026-10", "2026-11", "2026-12"].map(function (y) { return N.worth(D, y).net; }), [0, 1000 + 700 - 2000, 1000 + 700 + 5000 - 2000, 1300 + 700 + 5200 - 1900]);
assert.strictEqual(N.worth(D, "2026-11").from, "2026-10");
// 그래프: 적기 전 달은 처음 적은 값으로
assert.strictEqual(N.worth(D, "2026-10", true).net, 1000 + 700 + 5000 - 2000);
// 새로 적은 집(5000)은 늘어난 돈이 아니다
assert.deepStrictEqual(N.change(D, "2026-10", "2026-11"), { d: 0, fresh: 1 });
assert.deepStrictEqual(N.change(D, "2026-11", "2026-12"), { d: 300 + 200 + 100, fresh: 0 });
// 비중: 집과 대출은 빼고 현금은 더한다
m = N.mix(D, "2026-12", 0); assert.strictEqual(m.total, 2000);
assert.deepStrictEqual(m.rows.map(function (r) { return [r.c, r.v, r.p, r.gap]; }), [["국내주식", 900, 45, null], ["해외주식", 400, 20, null], ["현금", 700, 35, null]]);
// 목표: 맞추려면 옮길 돈의 합은 0, 새 돈은 모자란 곳에만
D.nw.target = { "국내주식": 40, "해외주식": 40, "채권": 20 };
m = N.mix(D, "2026-12", 500); by = {}; m.rows.forEach(function (r) { by[r.c] = r; });
near(by["국내주식"].gap, 5); near(by["채권"].gap, -20); near(by["현금"].gap, 35);
near(m.rows.reduce(function (s, r) { return s + r.move; }, 0), 0);
near(m.rows.reduce(function (s, r) { return s + r.put; }, 0), 500);
near(m.rows.reduce(function (s, r) { return s + r.after; }, 0), 100);
assert.strictEqual(by["현금"].put, 0); near(by["해외주식"].put / by["채권"].put, 600 / 500);
// 자료가 없을 때
t = N.mix(data({ months: [], holds: [], nw: Object.assign({}, D.nw, { items: [] }) }), "2026-12", 100);
assert.strictEqual(t.total, 0); assert(t.rows.every(function (r) { return r.p === 0; }));
console.log("순자산·자산 비중 시험 통과");
