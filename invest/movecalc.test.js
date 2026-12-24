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
// 신한은행 우병탁 전문위원 계산(서울경제 2026.8.3)과 비교. 기사에 필요경비가 없어, 현행 세액이 맞는 필요경비를 넣고 나머지 해가 맞는지 본다
const G = (o) => M.gainTax({ homes: "1", buyDate: "2010-01-04", ...o }, C);
const near = (a, b) => ok(Math.abs(a - b) <= 2, a + " ≠ " + b);
test("양도세: 기사 사례와 비교", () => {
  const on = (o, y) => G({ ...o, buyDate: y - 10 + "-03-02", sellDate: y + "-06-01" }).amount;
  let o = { sell: 300000, buy: 80000, cost: 4509, live: 2 };          // 8억 → 30억, 10년 보유 2년 거주
  near(on(o, 2027), 26993); near(on(o, 2028), 36550); near(on(o, 2029), 46383);
  o = { sell: 164000, buy: 71000, cost: 3227, live: 10 };             // 7.1억 → 16.4억, 10년 거주 기본공제
  near(on(o, 2026), 615); near(on(o, 2027), 244); near(on(o, 2028), 244); near(on(o, 2029), 244);
  o = { sell: 560000, buy: 160000, cost: 10823, live: 10 };           // 16억 → 56억, 공제 한도에 걸림
  near(on(o, 2027), 24185); near(on(o, 2028), 44985); near(on(o, 2029), 94485); eq(G({ ...o, buyDate: "2019-01-02", sellDate: "2029-02-01" }).capped, 100000);
});
test("양도세: 비과세와 거주 요건", () => {
  const b = { sell: 120000, buy: 50000, buyDate: "2020-05-10", sellDate: "2026-12-24" };
  eq(G(b).kind, "exempt"); eq(G(b).amount, 0); eq(G({ ...b, homes: "2t" }).kind, "exempt");
  eq(G({ ...b, adjBuy: true }).kind, "tax"); eq(G({ ...b, adjBuy: true, live: 2 }).kind, "exempt"); eq(G({ ...b, adjBuy: true, buyDate: "2017-08-02" }).kind, "exempt");
  eq(G({ ...b, adjBuy: true }).rate, 12); eq(G({ ...b, sell: 40000 }).kind, "loss"); ok(G({ sell: 100000 }).missing);
  eq(G({ ...b, buyDate: "2024-12-25" }).kind, "tax"); eq(G({ ...b, buyDate: "2024-12-24" }).kind, "exempt");
  ok(G({ ...b, buyDate: "2027-01-01" }).error);
});
test("양도세: 세율과 단기 보유", () => {
  const b = { sell: 60000, buy: 49750, homes: "2" };   // 과세표준 1억
  let r = G({ ...b, buyDate: "2024-01-02", sellDate: "2026-12-24" }); eq(r.base, 10000); eq(Math.round(r.tax), 1956); eq(r.amount, 2152); eq(r.top, 35);
  eq(G({ ...b, buyDate: "2026-01-02", sellDate: "2026-12-24" }).amount, 7700); eq(G({ ...b, buyDate: "2025-01-02", sellDate: "2026-12-24" }).amount, 6600);
  r = G({ ...b, buyDate: "2024-01-02", sellDate: "2026-12-24", joint: true }); eq(r.base, 4875); eq(r.amount, 1332);  // (84 + 3,475 × 15%) × 2명 × 1.1
});
test("양도세: 다주택 중과", () => {
  const a = (homes, sellDate, o) => { const r = G({ sell: 60000, buy: 49750, homes, adjSell: true, buyDate: "2015-01-02", sellDate, ...o }); return [r.add, r.rate].join(); };
  eq(a("2", "2026-05-09"), "0,22"); eq(a("2", "2026-12-24"), "5,0"); eq(a("3", "2027-12-31"), "10,0"); eq(a("2", "2028-01-01"), "10,0"); eq(a("3", "2028-06-01"), "15,0"); eq(a("3", "2029-01-01"), "30,0");
  eq(a("2", "2027-06-01", { buyDate: "2026-01-02" }), "20,0"); eq(a("2", "2027-06-01", { adjSell: false }), "0,24"); eq(a("2t", "2027-06-01", { sell: 130000 }), "0,24");
});
test("양도세: 10년 거주 기본공제와 2028년 표", () => {
  const b = { sell: 300000, buy: 100000, live: 10, buyDate: "2016-01-04" };
  eq(G({ ...b, sellDate: "2026-12-31" }).basic, 250); eq(G({ ...b, sellDate: "2027-01-01" }).basic, 2500); eq(G({ ...b, sell: 300001, sellDate: "2027-01-01" }).basic, 250); eq(G({ ...b, live: 9, sellDate: "2027-01-01" }).basic, 250);
  const r = (o) => G({ sell: 100000, buy: 50000, homes: "2", buyDate: "2020-01-02", ...o }).rate;
  eq(r({ sellDate: "2028-02-01" }), 8); eq(r({ sellDate: "2028-02-01", live: 5 }), 10); eq(r({ sellDate: "2029-02-01", live: 1 }), 0); eq(r({ sellDate: "2029-02-01", live: 5 }), 10);
});
test("양도세가 매도 비용과 일정에 들어간다", () => {
  const g = { gainTaxMode: "auto", oldPrice: 40000, oldDate: "2025-03-02", oldHomes: "1", today: "2026-12-24" };
  const r = M.run({ ...EX, ...DATES, ...g }, C);
  eq(r.gain.short, true); eq(r.gainTax, r.gain.amount); eq(r.net, 39760 - r.gainTax); eq(r.plan.end, -r.short);
  eq(M.run({ ...EX, ...g, oldDate: "" }, C).net, 39760); ok(M.run({ ...EX, ...g, oldDate: "" }, C).gain.missing); eq(M.run({ ...EX, gainTaxMode: "direct", gainTax: 500 }, C).net, 39260);
  eq(M.run({ ...EX, sBalD: "2026-12-24" }, C).plan, undefined);
});
test("금리 0%와 빈 입력", () => {
  eq(M.monthly(36000, 0, 30), 1000000); eq(M.principal(1000000, 0, 30), 36000);
  eq(M.run({}, C).errors.length, 2); ok(M.run({ ...EX, rate: "" }, C).errors.length === 1);
});
