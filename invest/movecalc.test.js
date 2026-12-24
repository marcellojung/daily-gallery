/* 갈아타기 계산 시험: node invest/movecalc.test.js */
const test = require("node:test"), eq = require("node:assert").strictEqual, ok = require("node:assert").ok;
const C = require("./movecalc-config.js"), M = require("./movecalc-core.js");
const EX = {
  sellPrice: 60000, oldLoan: 20000, sellFeeMode: "auto", buyPrice: 90000, taxMode: "auto", homes: "1", buyFeeMode: "auto", buyEtc: 200,
  loan: 40000, rate: "4", years: 30, cash: 10000, stressArea: "metro", kind: "var", stress: 3, ratio: 40, income: 10000
};
const DATES = { sContract: 6000, sContractD: "2026-12-10", sBalD: "2026-12-24", bContract: 9000, bContractD: "2026-12-15", bBalD: "2026-12-30" };

test("검증 예시: 기본 계산", () => {
  const r = M.run(EX, C);
  eq(r.sellFee, 240); eq(r.tax, 2970); eq(r.buyFee, 450);
  eq(r.net, 39760); eq(r.need, 13860); eq(r.short, 3860); eq(r.monthly, 1909661);
});
test("검증 예시: 스트레스 DSR", () => {
  const d = M.run(EX, C).dsr; eq(d.plain, 69820); eq(d.stressed, 50102);
});
test("검증 예시: 일정, 대출 36000", () => {
  const p = M.run({ ...EX, ...DATES, loan: 36000 }, C).plan;
  eq(p.extra, 7860); eq(p.at.name, "매수 잔금"); eq(p.events.map((e) => e.balance).join(), "16000,7000,40760,-7860");
});
test("일정의 마지막 잔액은 부족액과 같다", () => {
  for (const loan of [0, 36000, 60000]) { const r = M.run({ ...EX, ...DATES, loan }, C); eq(r.plan.end, -r.short); }
});
test("같은 날이면 매수가 먼저", () => {
  const p = M.run({ ...EX, ...DATES, sBalD: "2026-12-30" }, C).plan;
  eq(p.events.slice(-2).map((e) => e.side).join(), "buy,sell"); ok(p.extra > 3860); eq(p.end, -3860);
});
test("일정 입력 오류", () => {
  ok(M.run({ ...EX, ...DATES, bBalD: "" }, C).plan.errors[0].includes("매수 잔금일"));
  ok(M.run({ ...EX, ...DATES, sBalD: "2026-12-01" }, C).plan.errors[0].includes("순서"));
  ok(M.run({ ...EX, ...DATES, sContract: 70000 }, C).plan.errors[0].includes("커요"));
});
test("중개보수 구간 경계", () => {
  const f = (p, v) => M.fee(p, v, C).amount;
  eq(f(4999), 25); eq(f(5000), 25); eq(f(19999), 80); eq(f(20000), 80); eq(f(89999), 360); eq(f(90000), 450);
  eq(f(119999), 600); eq(f(120000), 720); eq(f(149999), 900); eq(f(150000), 1050); eq(f(60000, true), 264);
});
test("취득세 구간과 중과", () => {
  const t = (p, h, a, b) => M.acqTax(p, h, a, b, C);
  eq(t(60000, "1").amount, 660); eq(t(70000, "1").rate, 1.67); eq(t(75000, "1").rate, 2); eq(t(90000, "1").rate, 3); eq(t(90001, "1").rate, 3);
  eq(t(90000, "1", false, true).amount, 2880 + 270); eq(t(100000, "2").amount, 3300); eq(t(100000, "2t", true).amount, 3300);
  eq(t(100000, "2", true).amount, 8400); eq(t(100000, "2", true, true).amount, 9000); eq(t(100000, "3").amount, 8400);
  eq(t(100000, "3", true).amount, 12400); eq(t(100000, "4", false, true).amount, 13400);
});
test("금리 유형별 가산", () => {
  const w = (area, kind, stress) => M.dsr({ area, kind, stress, income: 10000, ratio: 40, rate: 4, years: 30 }, C).add;
  eq(w("metro", "mix", 3).toFixed(2), "2.40"); eq(w("metro", "cyc", 3).toFixed(2), "1.20"); eq(w("metro", "fix", 3), 0); eq(w("local", "mix", 0.75).toFixed(2), "0.45");
  eq(M.dsr({ area: "metro", kind: "var", stress: 3, income: 1000, debt: 5000, ratio: 40, rate: 4, years: 30 }, C).stressed, 0);
});
test("대출 참고금액", () => {
  const r = (o) => M.loanRef({ own: "sell", market: 90000, ...o }, C);
  let x = r({ region: "metro", regulated: true, dsr: 50102 }); eq(x.amount, 36000); eq(x.by, "ltv");
  x = r({ region: "metro", market: 150000 }); eq(x.cap, 60000); eq(x.amount, 60000);
  eq(r({ region: "metro", market: 150001 }).cap, 40000); eq(r({ region: "metro", market: 250000 }).cap, 40000); eq(r({ region: "outreg", market: 250001 }).cap, 20000);
  x = r({ region: "local", market: 150000 }); eq(x.cap, null); eq(x.amount, 105000);
  eq(r({ region: "metro", own: "keep" }).amount, 0); eq(r({ region: "local", own: "multi" }).ltv, 60);
  eq(r({ region: "outreg", own: "none", first: true }).ltv, 70); eq(r({ region: "local", own: "none", first: true }).ltv, 80);
  eq(r({ region: "outreg", own: "none", low: true, market: 80000, income: 9000 }).ltv, 60);
  eq(r({ region: "outreg", own: "none", low: true, market: 80001 }).ltv, 40); eq(r({ region: "outreg", low: true, first: true }).notes.length, 2);
  eq(r({ region: "metro", regulated: true, appraised: 80000 }).amount, 32000); eq(r({ region: "metro", regulated: true, dsr: 10000 }).by, "dsr");
});
test("관심단지 실거래 고르기", () => {
  const g = M.picks([{ lawd: "11710", seq: "11710-1", name: "가단지", types: [
    { type: 85, area: 84.98, last: ["2026-11-25", 287000, 16, "", false], monthly: [["2026-10", 284000, 5], ["2026-11", 286500.5, 4]] },
    { type: 59, area: 59, last: null, monthly: [] }, { type: 110, area: 110.4, last: ["2026-04-24", 320000, 18, "", false], monthly: [] }] },
  { lawd: "11710", name: "거래 없음", types: [] }]);
  eq(g.length, 1); eq(g[0].items.length, 2); eq(g[0].items[0].key, "11710|11710-1|85"); eq(g[0].items[0].price, 287000);
  eq(g[0].items[0].median.price, 286501); eq(g[0].items[1].median, null); eq(M.picks(undefined).length, 0);
});
test("금리 0%와 빈 입력", () => {
  eq(M.monthly(36000, 0, 30), 1000000); eq(M.principal(1000000, 0, 30), 36000);
  eq(M.run({}, C).errors.length, 2); ok(M.run({ ...EX, rate: "" }, C).errors.length === 1);
});
