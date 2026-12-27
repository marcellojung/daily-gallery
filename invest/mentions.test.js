/* 종목 이름 찾기 시험: node invest/mentions.test.js */
const test = require("node:test"), { strictEqual: eq, deepStrictEqual: same } = require("node:assert");
const M = require("./mentions.js");
const tag = (sym, name, t) => M.tagHit(t, M.keys(sym, name)), text = (sym, name, t) => M.textHit(t, M.keys(sym, name));

test("태그: 낱말이 똑같을 때만", () => {
  for (const t of ["마이크론", "마이크론 실적", "삼성전자·마이크론", "Micron"]) eq(tag("MU", "마이크론", t), true, t);
  for (const t of ["유니마이크론", "MU", "마이크로소프트"]) eq(tag("MU", "마이크론", t), false, t);
  eq(tag("005930.KS", "삼성전자", "삼성전자우"), false);
  eq(tag("005930.KS", "삼성전자", "삼성전자(파운드리)"), true);
  eq(tag("005380.KS", "현대차", "현대차·기아"), true);
  eq(tag("NVDA", "엔비디아", "탈엔비디아"), false);
});
test("태그: 띄어쓰기와 기호가 달라도", () => {
  eq(tag("BRK-B", "버크셔 해서웨이", "버크셔해서웨이"), true);
  eq(tag("LLY", "일라이 릴리", "일라이릴리"), true);
  eq(tag("^GSPC", "S&P 500", "S&P500"), true);
  eq(tag("TLT", "美 장기채 20년+ (TLT)", "TLT"), true);
});
test("문장: 조사는 붙어도 되고 다른 낱말은 안 됨", () => {
  eq(text("005930.KS", "삼성전자", "삼성전자가 HBM4를 공급하면"), true);
  eq(text("005930.KS", "삼성전자", "삼성전자서비스 파업"), false);
  eq(text("005380.KS", "현대차", "현대차증권 리포트"), false);
  eq(text("CL=F", "WTI 원유", "국제유가는 내려갈 전망"), true);
});
test("문장: 두 글자 이름은 태그로만", () => {
  eq(text("000270.KS", "기아", "기아 문제가 심각한 지역"), false);
  eq(tag("000270.KS", "기아", "기아"), true);
  eq(text("GC=F", "금", "금 이자가 올랐다"), false);
  eq(text("GC=F", "금", "금값이 올랐다"), true);
});
test("이름이 짧은 티커뿐이면 찾지 않음", () => {
  eq(tag("AI", "AI", "AI"), false);
  eq(text("AI", "AI", "AI 투자"), false);
  eq(tag("AMD", "AMD", "AMD"), true);
  eq(tag("SCHD", "SCHD", "SCHD"), true);
});
test("찾기: 요약 대기는 빼고, 이름이 든 아이디어만 골라 줌", () => {
  const v = [
    { id: "a", date: "2026-12-25", title: "반도체", tags: ["마이크론"], ideas: ["마이크론 실적 확인", "금리 확인"], one_liner: "" },
    { id: "b", date: "2026-12-10", title: "마이크론 급등", tags: [], ideas: [], one_liner: "" },
    { id: "c", date: "2026-12-25", title: "마이크론", tags: [], ideas: [], status: "pending" },
    { id: "d", date: "2026-12-25", title: "대만 유니마이크론", tags: ["유니마이크론"], ideas: [], one_liner: "" }
  ], r = M.find(v, "MU", "마이크론");
  same(r.map(x => x.v.id), ["a", "b"]);
  same(r[0].ideas, ["마이크론 실적 확인"]);
  eq(M.recent(r, "2026-12-25", 7), 1);
  eq(M.recent(r, "2026-12-25", 16), 2);
});
