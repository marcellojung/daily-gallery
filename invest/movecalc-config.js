/* 갈아타기 계산(투자 탭 6 부동산)의 기준값. 법이나 대출 규제가 바뀌면 이 파일만 고치면 돼요.
 * 금액 단위는 모두 만원, 비율은 %. 고친 뒤에는 checked_at(검토일)도 바꾸고 `node invest/movecalc.test.js`로 확인해요.
 */
(function (root) {
  "use strict";
  var C = {
    checked_at: "2026-12-24",   // 원문을 확인한 날
    review_by: "2027-06-30",    // 이날이 지나면 화면에 '다시 확인' 안내 (지방 스트레스 DSR 완화가 끝나는 날)

    // 주택 매매 중개보수 상한 — 공인중개사법 시행규칙 별표 1. under = 미만, max = 한도액
    fee: [
      { under: 5000, rate: 0.6, max: 25 },
      { under: 20000, rate: 0.5, max: 80 },
      { under: 90000, rate: 0.4 },
      { under: 120000, rate: 0.5 },
      { under: 150000, rate: 0.6 },
      { under: null, rate: 0.7 }
    ],
    vat: 10,

    // 주택 취득세 — 지방세법 제11조 제1항 제8호(기본), 제13조의2(중과), 제151조(지방교육세), 농어촌특별세법 제4·5조
    tax: {
      low: { upto: 60000, rate: 1 },          // 6억 이하 1%
      mid: { upto: 90000, div: 30000 },       // 9억 이하 (가액 × 2 ÷ 3억 − 3)%, 소수 둘째 자리(%)까지 반올림
      high: { rate: 3 },                      // 9억 초과 3%
      edu_of_rate: 10,                        // 지방교육세 = 기본세율의 10% (세율 × 50% × 20%)
      rural: 0.2,                             // 85㎡ 초과 농어촌특별세
      // 중과: 농특세는 제5조 제1항 제6호(표준세율을 2%로 놓고 계산한 취득세의 10%)로 8% → 0.6, 12% → 1.0
      heavy: { x8: { rate: 8, edu: 0.4, rural: 0.6 }, x12: { rate: 12, edu: 0.4, rural: 1.0 } },
      // 취득 후 주택 수 → [조정대상지역 아님, 조정대상지역]
      homes: { "1": ["base", "base"], "2t": ["base", "base"], "2": ["base", "x8"], "3": ["x8", "x12"], "4": ["x12", "x12"] }
    },

    // DSR · 스트레스 DSR — 3단계 스트레스 DSR 행정지도, 2025.10.15 대책
    dsr: {
      ratios: [40, 50],                       // 은행 40, 2금융권 50
      // 금리 유형별 스트레스 금리 적용 비율(%). 30년 만기에 5년 고정·5년 주기인 경우. 고정 기간이 길면 더 낮아요
      kinds: [["var", "변동"], ["mix", "혼합 (5년 고정 뒤 변동)"], ["cyc", "주기 (5년마다 바뀜)"], ["fix", "고정 (만기까지)"]],
      areas: {
        metro: { label: "수도권·규제지역", rate: 3, weight: { "var": 100, mix: 80, cyc: 40, fix: 0 } },
        local: { label: "수도권 밖 비규제", rate: 0.75, weight: { "var": 100, mix: 60, cyc: 30, fix: 0 }, until: "2027-06-30" }
      }
    },

    // 주택구입 목적 주택담보대출 — 2025.6.27, 2025.10.15 대책, 2026.8.13 금융 종합대책에서 유지
    loan: {
      // LTV(%): none 무주택·처분조건부 1주택, first 생애최초, low 서민·실수요, keep 기존 집을 팔지 않는 1주택, multi 2주택 이상
      ltv: {
        regulated: { none: 40, first: 70, low: 60, keep: 0, multi: 0 },
        metro: { none: 70, first: 70, low: 70, keep: 0, multi: 0 },
        local: { none: 70, first: 80, low: 70, keep: 60, multi: 60 }
      },
      // 총액상한: 시가 upto 이하면 cap. 수도권(비규제 포함)과 규제지역에만 적용
      caps: [{ upto: 150000, cap: 60000 }, { upto: 250000, cap: 40000 }, { upto: null, cap: 20000 }],
      low_income: 9000,                       // 서민·실수요: 부부합산 연소득 9천만원 이하
      low_price: 80000,                       // 서민·실수요: 주택가격 8억원 이하
      max_years: 30,                          // 수도권·규제지역 만기 한도
      sell_months: 6                          // 처분조건부 1주택의 기존 집 처분 기한(개월)
    },

    sources: [
      ["중개보수 상한 · 공인중개사법 시행규칙 별표 1", "https://www.law.go.kr/법령/공인중개사법시행규칙/제20조"],
      ["취득세 · 지방세법 제11조", "https://www.law.go.kr/법령/지방세법/제11조"],
      ["다주택 중과 · 지방세법 제13조의2", "https://www.law.go.kr/법령/지방세법/제13조의2"],
      ["농어촌특별세법 제5조", "https://www.law.go.kr/법령/농어촌특별세법/제5조"],
      ["LTV·총액상한 · 금융위 10.15 대책 문답", "https://www.fsc.go.kr/po020201/85466"],
      ["유주택 LTV·만기 30년 · 금융위 6.27 방안", "https://www.fsc.go.kr/no010101/84824"],
      ["규제 유지 · 금융위 2026.8.13 종합대책", "https://www.fsc.go.kr/no010101/87517"],
      ["금리 유형별 비율 · 금융위 3단계 스트레스 DSR", "https://www.fsc.go.kr/no010101/84617"],
      ["2027년 상반기 지방 완화 연장 · 금융위(영문)", "https://www.fsc.go.kr/eng/pr010101/88343"]
    ]
  };
  root.MOVECALC_CONFIG = C;
  if (typeof module !== "undefined" && module.exports) module.exports = C;
})(typeof window !== "undefined" ? window : globalThis);
