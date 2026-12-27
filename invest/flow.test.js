/* 수급 계산 시험: node invest/flow.test.js */
const test = require("node:test"), { strictEqual: eq, deepStrictEqual: same } = require("node:assert");
const F = require("./flow.js");
const rows = v => v.map((x, i) => ["202612" + String(i + 1).padStart(2, "0"), 100, x[0], x[1], 0, -x[0] - x[1] - (x[2] || 0), x[2] || 0]);

test("합계: 마지막 n일만, 빈 값은 0", () => {
  const r = rows([[100, 0], [1, 2], [-3, 4], [5, -6]]);
  eq(F.sum(r, 2, 3), 3); eq(F.sum(r, 3, 20), 0);
  eq(F.sum([["20261201", 1, null, 2, 0, 0]], 2, 5), 0);
});
test("이어진 날: 마지막 날과 같은 쪽만", () => {
  eq(F.streak(rows([[1, 0], [-1, 0], [2, 0], [3, 0]]), 2), 2);
  eq(F.streak(rows([[1, 0], [-1, 0], [-2, 0]]), 2), -2);
  eq(F.streak(rows([[5, 0], [0, 0]]), 2), 0);
  eq(F.streak([], 2), 0);
});
test("금액 읽기", () => {
  eq(F.won(5515.11), "+5,515억"); eq(F.won(-951.44), "−951억"); eq(F.won(-12012.18), "−1.2조"); eq(F.won(153000), "+15조");
  eq(F.won(0), "0억"); eq(F.won(null), "—"); eq(F.won(-0.4), "−1억 미만");
});
test("눈에 띄는 흐름", () => {
  same(F.notes(rows([[1, 1], [1, 1], [1, -1], [1, 1], [1, 1]])).map(x => x.t), ["둘 다 5일 순매수", "외국인 5일째 순매수"]);
  same(F.notes(rows([[-1, 1], [1, 1], [-1, 1], [1, 1], [-1, -9]])).map(x => x.t), ["둘 다 5일 순매도"]);
  same(F.notes(rows([[1, 1], [1, 1]])), []);
  same(F.notes(rows([[-20, 5, 100], [10, -30, 100]])).map(x => x.t), ["기타법인 20일 +200억"]);  // 자사주 매입
});
