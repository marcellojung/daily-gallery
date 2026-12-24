/* 갈아타기 계산식 (화면 없음). 단위는 만원. 기준값은 movecalc-config.js, 화면은 movecalc.js, 시험은 movecalc.test.js */
(function (root) {
  "use strict";
  var EPS = 1e-6;
  function n(v) { var x = Number(v); return isFinite(x) && x > 0 ? x : 0; }
  function up(v) { return Math.ceil(v - EPS); }      // 비용은 만원 단위로 올림
  function down(v) { return Math.floor(v + EPS); }   // 빌릴 수 있는 돈은 만원 미만 버림

  // 중개보수 상한
  function fee(price, vat, C) {
    price = n(price); if (!price) return { amount: 0, rate: 0 };
    var b = C.fee.filter(function (x) { return x.under == null || price < x.under; })[0];
    var a = price * b.rate / 100; if (b.max) a = Math.min(a, b.max);
    if (vat) a = a * (100 + C.vat) / 100;
    return { amount: up(a), rate: b.rate, max: b.max || null };
  }

  // 취득세 + 지방교육세 + 농어촌특별세
  function acqTax(price, homes, adjusted, big, C) {
    price = n(price); var T = C.tax, k = (T.homes[homes] || T.homes["1"])[adjusted ? 1 : 0], rate, edu, rural;
    if (k === "base") {
      rate = price <= T.low.upto ? T.low.rate : price <= T.mid.upto ? Math.round((price * 2 / T.mid.div - 3) * 100 + EPS) / 100 : T.high.rate;
      edu = rate * T.edu_of_rate / 100; rural = big ? T.rural : 0;
    } else { rate = T.heavy[k].rate; edu = T.heavy[k].edu; rural = big ? T.heavy[k].rural : 0; }
    var total = rate + edu + rural;
    return { rate: rate, edu: edu, rural: rural, total: total, heavy: k !== "base", amount: price ? up(price * total / 100) : 0 };
  }

  // 두 날짜(YYYY-MM-DD) 사이의 꽉 찬 햇수
  function fullYears(a, b) { return Math.max(0, +b.slice(0, 4) - +a.slice(0, 4) - (b.slice(5) < a.slice(5) ? 1 : 0)); }
  function addYears(d, y) { return (+d.slice(0, 4) + y) + d.slice(4); }
  function at(list, d) { return list.filter(function (x) { return !x.to || d <= x.to; })[0]; }

  // 양도소득세 + 지방소득세. o: sell 매도가, buy 살 때 가격, buyDate·sellDate(잔금일), live 산 햇수, cost 필요경비(매도 중개보수 포함),
  // homes "1"·"2t"(일시적 2주택)·"2"·"3"(3주택 이상), adjBuy·adjSell 살 때·팔 때 조정대상지역, joint 부부 반씩
  function gainTax(o, C) {
    var G = C.gain, E = G.exempt, sell = n(o.sell), out = { amount: 0, notes: [] };
    if (!n(o.buy) || !o.buyDate) { out.missing = true; return out; }
    if (o.sellDate < o.buyDate) { out.missing = true; out.error = "현재 집을 판 날이 산 날보다 빨라요"; return out; }
    var hold = fullYears(o.buyDate, o.sellDate), live = Math.floor(n(o.live)), one = o.homes !== "2" && o.homes !== "3", people = o.joint ? 2 : 1;
    if (live > hold) { live = hold; out.notes.push("실제 산 기간이 보유 기간보다 길어 " + hold + "년으로 계산했어요"); }
    out.hold = hold; out.live = live; out.people = people; out.sellDate = o.sellDate;
    out.gain = sell - n(o.buy) - n(o.cost);
    if (out.gain <= 0) { out.kind = "loss"; return out; }

    var needLive = !!o.adjBuy && o.buyDate >= E.live_from, taxable = out.gain;
    if (one) {
      if (hold < E.hold) out.notes.push(addYears(o.buyDate, E.hold).replace(/-/g, ".") + "부터는 보유 2년을 채워요" + (needLive && live < E.live ? ". 비과세에는 거주 2년도 필요해요" : " (1주택 비과세 조건)"));
      else if (needLive && live < E.live) out.notes.push("조정대상지역에서 산 집이라 2년 이상 살아야 비과세를 받아요");
      else {
        out.exempt = true;
        if (sell <= E.upto) { out.kind = "exempt"; return out; }
        taxable = out.gain * (sell - E.upto) / sell;   // 12억 초과분만 과세
      }
    }
    var add = 0;
    if (!one && o.adjSell) add = hold < 2 ? G.heavy.full[o.homes] : at(G.heavy.steps, o.sellDate).add[o.homes];
    var D = at(G.deduct, o.sellDate), rate = 0, best = one && live >= E.live;
    if (hold >= 3 && !add) {
      var T = best ? D.one : D.normal;
      var h = T.hold ? Math.min(hold * T.hold[0], T.hold[1]) : 0, l = T.live && live >= 2 ? Math.min(live * T.live[0], T.live[1]) : 0;
      rate = T.max ? Math.max(h, l) : h + l;
    }
    var ded = taxable * rate / 100;
    if (D.cap && ded > D.cap) { ded = D.cap; out.capped = D.cap; }
    var L = G.long_basic, basic = best && hold >= 3 && live >= L.live && sell <= L.upto && o.sellDate >= L.from ? L.amount : G.basic;
    var base = Math.max(0, (taxable - ded) / people - basic);   // 한 사람 몫
    var prev = 0, tax = 0, top = 0;
    G.brackets.forEach(function (b) { if (base > prev) { tax += (Math.min(base, b[0] == null ? base : b[0]) - prev) * b[1] / 100; top = b[1]; } prev = b[0]; });
    tax += base * add / 100; top += base ? add : 0;
    var s = G.short.filter(function (x) { return hold < x.under; })[0];
    if (s && base * s.rate / 100 >= tax) { tax = base * s.rate / 100; top = base ? s.rate : 0; out.short = true; }
    out.kind = "tax"; out.taxable = taxable; out.rate = rate; out.deduct = ded; out.basic = basic; out.base = base; out.top = top; out.add = add;
    out.tax = tax * people; out.local = out.tax * G.local / 100; out.amount = up(out.tax + out.local);
    return out;
  }

  // 원리금균등: 매달 갚는 돈(원)
  function monthly(principal, rate, years) {
    var p = n(principal) * 10000, m = Math.round(n(years) * 12), r = n(rate) / 1200;
    if (!p || !m) return 0;
    return r ? p * r / (1 - Math.pow(1 + r, -m)) : p / m;
  }
  // 거꾸로: 매달 won원을 갚을 때 빌릴 수 있는 원금(만원)
  function principal(won, rate, years) {
    var m = Math.round(n(years) * 12), r = n(rate) / 1200;
    if (!(won > 0) || !m) return 0;
    return down((r ? won * (1 - Math.pow(1 + r, -m)) / r : won * m) / 10000);
  }

  function dsr(o, C) {
    var a = C.dsr.areas[o.area] || C.dsr.areas.metro, w = a.weight[o.kind] == null ? 100 : a.weight[o.kind];
    var add = n(o.stress) * w / 100, cap = (n(o.income) * n(o.ratio) / 100 - n(o.debt)) * 10000 / 12;
    return { weight: w, add: add, rate: n(o.rate) + add, cap: Math.max(0, cap), plain: principal(cap, o.rate, o.years), stressed: principal(cap, n(o.rate) + add, o.years) };
  }

  // region: metro 수도권 · outreg 수도권 밖 규제지역 · local 수도권 밖 비규제, regulated: 수도권 안에서 규제지역인지
  // own: none 무주택 · sell 1주택(처분조건부) · keep 1주택(팔지 않음) · multi 2주택 이상
  function loanRef(o, C) {
    var L = C.loan, reg = o.region === "outreg" || (o.region === "metro" && !!o.regulated), notes = [];
    var tbl = L.ltv[reg ? "regulated" : o.region === "metro" ? "metro" : "local"], who = o.own === "keep" || o.own === "multi" ? o.own : "none";
    var market = n(o.market), appraised = n(o.appraised) || market;
    if (o.first) { if (o.own === "none") who = "first"; else notes.push("생애최초는 세대원 모두 집을 가진 적이 없어야 해서 적용하지 않았어요"); }
    if (o.low && who !== "first") {
      if (o.own !== "none") notes.push("서민·실수요 우대는 무주택 세대주만 받아서 적용하지 않았어요");
      else if (market > L.low_price) notes.push("서민·실수요 우대는 주택가격 8억원 이하만 받아서 적용하지 않았어요");
      else if (n(o.income) > L.low_income) notes.push("서민·실수요 우대는 부부합산 연소득 9천만원 이하만 받아서 적용하지 않았어요");
      else who = "low";
    }
    var ltv = tbl[who], capped = reg || o.region === "metro", cap = null;
    if (capped) cap = L.caps.filter(function (x) { return x.upto == null || market <= x.upto; })[0].cap;
    var parts = [["ltv", down(appraised * ltv / 100)]];
    if (o.dsr != null) parts.push(["dsr", o.dsr]);
    if (cap != null) parts.push(["cap", cap]);
    var amount = Math.min.apply(null, parts.map(function (p) { return p[1]; }));
    return { ltv: ltv, ltvAmount: parts[0][1], cap: cap, dsr: o.dsr == null ? null : o.dsr, amount: amount, by: parts.filter(function (p) { return p[1] === amount; })[0][0], who: who, limited: capped, notes: notes };
  }

  // 일정: 날짜순(같은 날이면 매수 먼저)으로 현금을 더하고 뺀다
  function schedule(o) {
    var ev = [], errs = [];
    [["sell", "매도", 1], ["buy", "매수", -1]].forEach(function (s) {
      var x = o[s[0]], c = n(x.contract), m = n(x.mid), last = "";
      if (c && !x.contractDate) errs.push(s[1] + " 계약금 날짜를 넣어 주세요");
      if (m && !x.midDate) errs.push(s[1] + " 중도금 날짜를 넣어 주세요");
      if (!x.balanceDate) errs.push(s[1] + " 잔금일을 넣어 주세요");
      if (c + m > n(x.price)) errs.push(s[1] + " 계약금과 중도금을 더하면 " + s[1] + "가보다 커요");
      [c ? x.contractDate : "", m ? x.midDate : "", x.balanceDate].forEach(function (d) {
        if (!d) return; if (last && d < last) errs.push(s[1] + " 날짜는 계약금 → 중도금 → 잔금 순서여야 해요"); last = d;
      });
      if (c) ev.push({ date: x.contractDate, side: s[0], step: 0, name: s[1] + " 계약금", delta: s[2] * c });
      if (m) ev.push({ date: x.midDate, side: s[0], step: 1, name: s[1] + " 중도금", delta: s[2] * m });
      var rest = n(x.price) - c - m;
      ev.push(s[0] === "sell"
        ? { date: x.balanceDate, side: "sell", step: 2, name: "매도 잔금", delta: rest - n(o.oldLoan) - n(o.sellCost), parts: [["잔금", rest], ["기존 대출 상환", -n(o.oldLoan)], ["매도 비용", n(o.gainTax) - n(o.sellCost)], ["양도세", -n(o.gainTax)]] }
        : { date: x.balanceDate, side: "buy", step: 2, name: "매수 잔금", delta: n(o.newLoan) - rest - n(o.buyCost), parts: [["잔금", -rest], ["새 대출", n(o.newLoan)], ["매수 비용", -n(o.buyCost)]] });
    });
    if (errs.length) return { errors: errs.filter(function (e, i) { return errs.indexOf(e) === i; }) };
    ev.sort(function (a, b) { return a.date < b.date ? -1 : a.date > b.date ? 1 : a.side !== b.side ? (a.side === "buy" ? -1 : 1) : a.step - b.step; });
    var bal = n(o.cash), min = bal, at = null;
    ev.forEach(function (e) { bal += e.delta; e.balance = bal; if (bal < min) { min = bal; at = e; } });
    return { events: ev, start: n(o.cash), end: bal, extra: Math.max(0, -min), at: min < 0 ? at : null };
  }

  // 관심단지 실거래(scripts/realestate.py의 complexes) → 고를 수 있는 단지·타입. 해제된 거래는 last·monthly에서 이미 빠져 있다
  function picks(complexes) {
    return (complexes || []).map(function (c) {
      return { name: c.name, items: (c.types || []).filter(function (t) { return t.last; }).map(function (t) {
        var m = (t.monthly || [])[(t.monthly || []).length - 1];
        return { key: [c.lawd, c.seq || c.name, t.type].join("|"), name: c.name, area: t.area, date: t.last[0], price: t.last[1], floor: t.last[2], median: m ? { ym: m[0], price: Math.round(m[1]), n: m[2] } : null };
      }) };
    }).filter(function (c) { return c.items.length; });
  }

  // 전체. i는 화면에서 모은 입력값
  function run(i, C) {
    var out = { errors: [] };
    if (!n(i.sellPrice)) out.errors.push("현재 집의 예상 매도가를 넣어 주세요");
    if (!n(i.buyPrice)) out.errors.push("새집 매수가를 넣어 주세요");
    if (n(i.loan) && !n(i.years)) out.errors.push("새 대출 기간을 넣어 주세요");
    if (n(i.loan) && i.rate === "") out.errors.push("새 대출 금리를 넣어 주세요");
    if (out.errors.length) return out;
    out.sellFee = i.sellFeeMode === "direct" ? n(i.sellFee) : fee(i.sellPrice, i.sellVat, C).amount;
    if (i.gainTaxMode === "auto") {
      out.gain = gainTax({ sell: i.sellPrice, buy: i.oldPrice, buyDate: i.oldDate, sellDate: i.sBalD || i.today, live: i.oldLive, cost: n(i.oldCost) + out.sellFee, homes: i.oldHomes, adjBuy: i.adjBuy, adjSell: i.adjSell, joint: i.joint }, C);
      if (out.gain.error) { out.errors.push(out.gain.error); return out; }
    }
    out.gainTax = out.gain ? out.gain.amount : n(i.gainTax);
    out.sellCost = out.sellFee + n(i.prepay) + out.gainTax + n(i.sellEtc);
    out.net = n(i.sellPrice) - n(i.oldLoan) - out.sellCost;
    out.tax = i.taxMode === "direct" ? n(i.tax) : acqTax(i.buyPrice, i.homes, i.adjusted, i.big, C).amount;
    out.buyFee = i.buyFeeMode === "direct" ? n(i.buyFee) : fee(i.buyPrice, i.buyVat, C).amount;
    out.buyExtra = n(i.legal) + n(i.moving) + n(i.interior) + n(i.buyEtc);
    out.buyCost = out.tax + out.buyFee + out.buyExtra;
    out.need = n(i.buyPrice) + out.buyCost - out.net - n(i.loan);
    out.short = out.need - n(i.cash);
    out.monthly = Math.round(monthly(i.loan, i.rate, i.years));
    if (n(i.income)) {
      if (i.rate === "" || !n(i.years)) out.dsrError = "DSR을 보려면 새 대출의 금리와 기간이 있어야 해요";
      else out.dsr = dsr({ area: i.stressArea, kind: i.kind, stress: i.stress, ratio: i.ratio, income: i.income, debt: i.debt, rate: i.rate, years: i.years }, C);
    }
    if (i.region) out.ref = loanRef({ region: i.region, regulated: i.regulated, first: i.first, low: i.low, own: i.own, market: n(i.market) || n(i.buyPrice), appraised: i.appraised, income: i.income, dsr: out.dsr ? out.dsr.stressed : null }, C);
    if (["sContract", "sMid", "bContract", "bMid", "sContractD", "sMidD", "bContractD", "bMidD", "bBalD"].some(function (k) { return i[k]; }))
      out.plan = schedule({
        cash: i.cash, oldLoan: i.oldLoan, sellCost: out.sellCost, gainTax: out.gainTax, newLoan: i.loan, buyCost: out.buyCost,
        sell: { price: i.sellPrice, contract: i.sContract, contractDate: i.sContractD, mid: i.sMid, midDate: i.sMidD, balanceDate: i.sBalD },
        buy: { price: i.buyPrice, contract: i.bContract, contractDate: i.bContractD, mid: i.bMid, midDate: i.bMidD, balanceDate: i.bBalD }
      });
    return out;
  }

  var API = { fee: fee, acqTax: acqTax, gainTax: gainTax, monthly: monthly, principal: principal, dsr: dsr, loanRef: loanRef, schedule: schedule, picks: picks, run: run };
  root.MoveCore = API;
  if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
