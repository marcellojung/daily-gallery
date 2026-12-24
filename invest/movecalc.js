/* 투자 탭 6 부동산 › '갈아타기 계산' 화면
 * 계산식은 movecalc-core.js, 기준값은 movecalc-config.js. 입력값은 이 맥의 앱 저장소(localStorage)에만 두고 어디에도 보내지 않아요.
 * invest.js의 viewRE()가 MoveCalc.html()을 불러 그리고, 그 뒤로는 여기서만 다시 그려요(입력 중인 칸이 지워지지 않게).
 */
(function () {
  "use strict";
  var KIT = window.InvestKit, C = window.MOVECALC_CONFIG, CORE = window.MoveCore;
  if (!KIT || !C || !CORE) return;
  var esc = KIT.esc, panel = KIT.panel, KEY = "dailyGallery.moveCalc";
  var DEF = {
    sellFeeMode: "auto", gainTaxMode: "auto", oldHomes: "1", taxMode: "auto", buyFeeMode: "auto", homes: "1", big: "", yearsPick: "30",
    stressArea: "metro", kind: "var", stress: String(C.dsr.areas.metro.rate), ratio: "40", region: "", own: "sell"
  };
  var EXAMPLE = {
    sellPrice: "60000", oldLoan: "20000", oldPrice: "45000", oldDate: "2020-03-10", oldLive: "3", buyPrice: "90000", buyEtc: "200", loan: "40000", rate: "4", cash: "10000", income: "10000",
    region: "metro", regulated: true, market: "90000",
    sContract: "6000", sContractD: "2026-12-10", sBalD: "2026-12-24", bContract: "9000", bContractD: "2026-12-15", bBalD: "2026-12-30"
  };
  var S = Object.assign({}, DEF), R = null, stale = false, arm = "", armT = 0;
  try {
    var old = JSON.parse(localStorage.getItem(KEY) || "{}");
    if (old.gainTax && !old.gainTaxMode) old.gainTaxMode = "direct";  // 자동 계산이 생기기 전에 적어 둔 양도세는 그대로
    S = Object.assign(S, old);
  } catch (e) {}
  function save() { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) {} }

  // ---------------------------------------------------------------- 숫자
  function num(v) { return Number(v) || 0; }
  function comma(v) { return v === "" || v == null ? "" : Number(v).toLocaleString("en-US"); }
  function man(v) { return (v < 0 ? "−" : "") + Math.abs(Math.round(v)).toLocaleString("en-US") + "만"; }
  function eok(v) {  // 60000 → 6억, 13860 → 1억 3,860만
    var a = Math.abs(Math.round(v)), e = Math.floor(a / 10000), r = a % 10000;
    return (v < 0 ? "−" : "") + (e ? e + "억" + (r ? " " + r.toLocaleString("en-US") + "만" : "") : r.toLocaleString("en-US") + "만") + "원";
  }
  function p2(v) { return String(Math.round(v * 1000) / 1000); }
  function day(d) { return (R && R.plan && R.plan.events && R.plan.events[0].date.slice(0, 4) !== R.plan.events[R.plan.events.length - 1].date.slice(0, 4) ? d.slice(2, 4) + "." : "") + +d.slice(5, 7) + "/" + +d.slice(8, 10); }
  function years() { return S.yearsPick === "etc" ? S.years || "" : S.yearsPick; }
  function today() { return new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" }); }
  function input() { var i = Object.assign({}, S); i.today = today(); i.years = years(); i.rate = S.rate == null ? "" : S.rate; return i; }

  // ---------------------------------------------------------------- 입력칸
  function money(k, label, o) {
    o = o || {};
    return '<label class="mv-f"><span>' + label + '<small data-mv-h="' + k + '"></small></span><input data-mv="' + k + '" data-mv-money inputmode="numeric" autocomplete="off" value="' + esc(comma(S[k])) + '" placeholder="' + esc(o.ph || "0") + '"' + (o.ro ? " readonly tabindex=\"-1\"" : "") + "><em>만원</em></label>";
  }
  function dec(k, label, unit, ph) {
    return '<label class="mv-f"><span>' + label + '</span><input data-mv="' + k + '" data-mv-dec inputmode="decimal" autocomplete="off" value="' + esc(S[k] == null ? "" : S[k]) + '" placeholder="' + esc(ph || "") + '"><em>' + unit + "</em></label>";
  }
  function date(k, label) { return '<label class="mv-f"><span>' + label + '</span><input type="date" data-mv="' + k + '" value="' + esc(S[k] || "") + '" max="2099-12-31"></label>'; }
  function select(k, label, opts) {
    return '<label class="mv-f"><span>' + label + '</span><select data-mv="' + k + '">' + opts.map(function (o) { return '<option value="' + esc(o[0]) + '"' + (String(S[k]) === String(o[0]) ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("") + "</select></label>";
  }
  function check(k, label) { return '<label class="mv-c"><input type="checkbox" data-mv="' + k + '"' + (S[k] ? " checked" : "") + "> " + label + "</label>"; }
  function seg(k, opts) { return '<span class="seg">' + opts.map(function (o) { return '<button type="button" data-mv-seg="' + k + "|" + o[0] + '" class="' + (String(S[k]) === String(o[0]) ? "on" : "") + '">' + esc(o[1]) + "</button>"; }).join("") + "</span>"; }
  // 자동/직접을 고르는 칸
  function auto(k, label, extra) {
    var on = S[k + "Mode"] !== "direct";
    return '<div class="mv-a">' + (on
      ? '<div class="mv-f"><span>' + label + '</span><output data-mv-auto="' + k + '">—</output><em>만원</em></div>'
      : money(k, label)) + '<div class="mv-ao">' + seg(k + "Mode", [["auto", "자동"], ["direct", "직접"]]) + (on ? extra || "" : "") + "</div>" + (on ? '<p class="mv-n" data-mv-note="' + k + '"></p>' : "") + "</div>";
  }

  // ---------------------------------------------------------------- 관심단지 실거래가로 채우기 (고를 때만 넣고, 새 거래가 올라와도 적힌 값은 바꾸지 않는다)
  var PICK = { sell: "sellPrice", buy: "buyPrice" };
  function groups() { return CORE.picks(KIT.deals ? KIT.deals() : []); }
  function picked(side) { var k = S[side + "Cx"], hit = null; if (k) groups().forEach(function (g) { g.items.forEach(function (x) { if (x.key === k) hit = x; }); }); return hit; }
  function pickInner(side) {
    var gs = groups(), cur = S[side + "Cx"] || "";
    if (!gs.length) return '<p class="mv-n">실거래가 화면에서 관심단지를 넣으면 최근 거래가로 채울 수 있어요.</p>';
    return '<label class="mv-f"><span>관심단지 실거래가로 채우기</span><select data-mv-cx="' + side + '"><option value="">' + (cur && !picked(side) ? "전에 고른 단지의 거래가 없어요" : "단지와 타입을 고르세요") + "</option>" + gs.map(function (g) {
      return '<optgroup label="' + esc(g.name) + '">' + g.items.map(function (x) {
        return '<option value="' + esc(x.key) + '"' + (x.key === cur ? " selected" : "") + ">" + esc(g.name + " " + Math.round(x.area) + "㎡ (" + KIT.pyeong(x.area) + "평형) · " + eok(x.price)) + "</option>";
      }).join("") + "</optgroup>";
    }).join("") + '</select></label><p class="mv-n" data-mv-cxn="' + side + '"></p>';
  }
  function aptName(side) { var x = picked(side); return x ? x.name + "(" + KIT.pyeong(x.area) + "평형)" : ""; }
  function pick(side) { return '<div class="mv-pick" data-mv-pick="' + side + '">' + pickInner(side) + "</div>"; }
  function pickNote(side) {
    var x = picked(side); if (!x) return "";
    var now = num(S[PICK[side]]), m = x.median, dt = x.date.replace(/-/g, ".");
    function use(kind, v, t) { return now === v ? "" : ' <button type="button" class="mv-l2" data-mv-fill="' + side + "|" + kind + '">' + t + "</button>"; }
    return "마지막 거래 " + dt + " · " + x.floor + "층 · " + eok(x.price) + use("last", x.price, "이 값으로") +
      (m && m.n > 1 ? "<br>" + +m.ym.slice(5) + "월 중위가 " + eok(m.price) + " (" + m.n + "건)" + use("median", m.price, "이 값으로") : "") +
      (now !== x.price && !(m && now === m.price) ? "<br>지금 적힌 값은 실거래가와 달라요." : "");
  }
  function fill(side, kind) {
    var x = picked(side); if (!x) return;
    var k = PICK[side], was = S[k];
    S[k] = String(kind === "median" && x.median ? x.median.price : x.price);
    if (side === "buy") {
      S.big = x.area > 85 ? "1" : "";
      if (S.market && S.market === was) S.market = "";  // 시가를 예전 매수가와 똑같이 적어 뒀다면 새 매수가를 따라가게
    }
    if (R) stale = true; save(); paint();
  }
  // 실거래 자료를 새로 받았을 때: 고르는 목록만 바꾼다
  var sig = "";
  function pickSig() { return JSON.stringify(groups()); }
  function refresh() {
    var now = pickSig(), el = document.getElementById("iv-mv"); if (!el || now === sig) return;
    if (document.activeElement && document.activeElement.hasAttribute("data-mv-cx")) return;  // 고르는 중이면 다음에
    sig = now;
    el.querySelectorAll("[data-mv-pick]").forEach(function (b) { b.innerHTML = pickInner(b.getAttribute("data-mv-pick")); });
    live();
  }

  // ---------------------------------------------------------------- 화면
  function sellPanel() {
    return panel("1", "현재 집", pick("sell") + '<div class="mv-g">' + money("sellPrice", "예상 매도가") + money("oldLoan", "기존 대출 잔액") + "</div>" +
      auto("sellFee", "매도 중개보수", check("sellVat", "부가세 10%")) +
      '<div class="mv-g">' + money("prepay", "중도상환수수료") + money("sellEtc", "기타") + "</div>" + gainBox(), { cls: "mv-p" });
  }
  function gainBox() {
    var h = "<h4>양도세</h4>" + auto("gainTax", "양도세 (지방소득세 포함)", check("joint", "부부 공동명의 (반씩)"));
    if (S.gainTaxMode === "direct") return h;
    var many = S.oldHomes === "2" || S.oldHomes === "3";
    return h + '<div class="mv-g">' + money("oldPrice", "살 때 가격") + date("oldDate", "산 날 (잔금일)") + dec("oldLive", "실제 산 기간", "년", "예: 2") + date("sBalD", "파는 날 (잔금일)") +
      money("oldCost", "취득세·중개보수·공사비") + select("oldHomes", "팔 때 주택 수", [["1", "1주택"], ["2t", "일시적 2주택"], ["2", "2주택"], ["3", "3주택 이상"]]) + "</div>" +
      '<div class="mv-r">' + (many ? check("adjSell", "팔 때 조정대상지역") : check("adjBuy", "살 때 조정대상지역")) + "</div>" +
      '<p class="mv-n">취득세와 중개보수는 이 집을 살 때 낸 돈이에요. 공사비는 섀시·확장·보일러 교체처럼 집값을 올린 것만 넣어요(도배·장판은 안 돼요). 매도 중개보수는 알아서 빼요. 파는 날을 비우면 오늘로 계산해요.' + (S.oldHomes === "2t" ? " 일시적 2주택은 첫 집을 사고 1년 뒤에 새집을 사서, 새집 취득일부터 3년 안에(두 집 모두 조정대상지역이면 2년) 첫 집을 팔 때예요." : "") + "</p>";
  }
  function buyPanel() {
    var heavy = S.homes !== "1" && S.homes !== "2t";
    return panel("2", "새집", pick("buy") + '<div class="mv-g">' + money("buyPrice", "매수가") + select("homes", "취득 후 주택 수", [["1", "1주택"], ["2t", "일시적 2주택"], ["2", "2주택"], ["3", "3주택"], ["4", "4주택 이상"]]) + "</div>" +
      auto("tax", "취득세 (지방교육세·농특세 포함)", seg("big", [["", "85㎡ 이하"], ["1", "85㎡ 초과"]]) + (heavy ? check("adjusted", "조정대상지역") : "")) +
      auto("buyFee", "매수 중개보수", check("buyVat", "부가세 10%")) +
      '<div class="mv-g">' + money("legal", "등기·법무") + money("moving", "이사") + money("interior", "인테리어") + money("buyEtc", "기타") + "</div>", { cls: "mv-p" });
  }
  function loanPanel() {
    return panel("3", "새 대출 · 보유 현금", '<div class="mv-g">' + money("loan", "새 대출금") + dec("rate", "연 금리", "%", "예: 4") +
      select("yearsPick", "기간", [["10", "10년"], ["15", "15년"], ["20", "20년"], ["30", "30년"], ["40", "40년"], ["etc", "직접 입력"]]) + (S.yearsPick === "etc" ? dec("years", "기간 직접", "년", "예: 25") : "") +
      money("cash", "보유 현금") + '</div><p class="mv-n">원리금균등 상환으로 계산해요.</p>', { cls: "mv-p" });
  }
  function opt(code, title, body) {
    return '<details class="pn mv-p mv-o" data-mv-open="' + code + '"' + (S["open" + code] ? " open" : "") + '><summary><span class="code">' + code + "</span>" + title + '<span class="ex">선택</span></summary><div class="bd">' + body + "</div></details>";
  }
  function dsrPanel() {
    var a = C.dsr.areas[S.stressArea] || C.dsr.areas.metro;
    return opt("4", "스트레스 DSR", '<div class="mv-g">' + money("income", "연소득") + money("debt", "기존 빚의 연 원리금") + "</div>" +
      '<div class="mv-r"><span>DSR 비율</span>' + seg("ratio", C.dsr.ratios.map(function (r) { return [r, r + "% " + (r === 40 ? "은행" : "2금융권")]; })) + "</div>" +
      '<div class="mv-g">' + select("stressArea", "새집 지역", Object.keys(C.dsr.areas).map(function (k) { return [k, C.dsr.areas[k].label]; })) +
      dec("stress", "스트레스 금리", "%p") + select("kind", "금리 유형", C.dsr.kinds.map(function (k) { return [k[0], k[1] + " · " + a.weight[k[0]] + "%"]; })) + "</div>" +
      '<p class="mv-n">새집을 사면서 갚을 현재 집 대출은 기존 빚에서 빼 주세요. ' + (a.until ? "이 지역의 낮은 기준은 " + a.until.replace(/-/g, ".") + "까지예요." : "3.0%p는 하한이라 은행 고시에 따라 더 높을 수 있어요.") + " 혼합·주기 비율은 30년 만기에 5년 고정·5년 주기일 때예요.</p>");
  }
  function refPanel() {
    return opt("5", "대출 참고금액", '<div class="mv-g">' + select("region", "새집 지역", [["", "고르세요"], ["metro", "수도권"], ["outreg", "수도권 밖 규제지역"], ["local", "수도권 밖 비규제"]]) +
      select("own", "주택 보유 상태", [["none", "무주택"], ["sell", "1주택 · 기존 집 처분 조건"], ["keep", "1주택 · 팔지 않음"], ["multi", "2주택 이상"]]) + "</div>" +
      '<div class="mv-r">' + (S.region === "metro" ? check("regulated", "규제지역") : "") + check("first", "생애최초") + check("low", "서민·실수요") + "</div>" +
      '<div class="mv-g">' + money("market", "시가", { ph: "비우면 매수가" }) + money("appraised", "담보평가액", { ph: "비우면 시가" }) + "</div>" +
      '<p class="mv-n">시가는 KB시세나 한국부동산원 가격으로 총액상한 구간을, 담보평가액은 LTV를 계산할 때 써요. 규제지역은 바뀔 수 있으니 계약 전에 확인해 주세요.</p>');
  }
  function planPanel() {
    function side(p, name) {
      return '<h4>' + name + '</h4><div class="mv-g">' + money(p + "Contract", "계약금") + date(p + "ContractD", "계약금 날짜") + money(p + "Mid", "중도금") + date(p + "MidD", "중도금 날짜") + date(p + "BalD", "잔금일") + "</div>";
    }
    return opt("6", "계약·잔금 일정", side("s", "매도 (받는 돈)") + side("b", "매수 (내는 돈)") +
      '<p class="mv-n">잔금은 매매가에서 계약금과 중도금을 뺀 돈이에요. 기존 대출 상환과 매도 비용·양도세는 매도 잔금일에, 새 대출과 매수 비용은 매수 잔금일에 넣어요. 같은 날이면 매수를 먼저 계산해요.</p>');
  }
  function bar() {
    return '<div class="mv-bar"><button type="button" class="mv-b on" data-mv-do="run">계산</button>' +
      '<button type="button" class="mv-b' + (arm === "example" ? " sure" : "") + '" data-mv-do="example">' + (arm === "example" ? "입력을 바꿀까요?" : "예시 불러오기") + "</button>" +
      '<button type="button" class="mv-x' + (arm === "reset" ? " sure" : "") + '" data-mv-do="reset">' + (arm === "reset" ? "모두 지울까요?" : "초기화") + "</button></div>";
  }
  function row(l, v, c) { return '<div class="' + (c || "") + '"><span>' + l + "</span><b>" + v + "</b></div>"; }

  function apt(l, name) { return name ? row(l, esc(name), "mv-apt") : ""; }  // 관심단지에서 고른 집만 이름이 있다
  function result() {
    if (!R) return panel("=", "계산 결과", '<div class="empty-s">현재 집과 새집 가격을 넣고 <b>계산</b>을 눌러 주세요.<br>처음이면 <b>예시 불러오기</b>로 볼 수 있어요.</div>');
    if (R.errors.length) return panel("=", "계산 결과", '<div class="re-warn">' + R.errors.map(esc).join("<br>") + "</div>");
    var i = R.input, lack = R.short > 0;
    var h = (stale ? '<div class="re-warn mv-stale">입력이 바뀌었어요. <b>계산</b>을 다시 눌러 주세요.</div>' : "") +
      '<div class="mv-big' + (lack ? " up" : "") + '"><span>' + (lack ? "부족한 돈" : R.short < 0 ? "남는 돈" : "딱 맞아요") + "</span><b>" + eok(Math.abs(R.short)) + "</b>" +
      (R.monthly ? "<small>새 대출 월 상환액 " + R.monthly.toLocaleString("en-US") + "원</small>" : "") + "</div>" +
      '<div class="mv-t">' + apt("매도 아파트", R.apt.sell) + row("매도가", man(num(i.sellPrice))) + row("기존 대출 상환", man(-num(i.oldLoan))) + row("매도 비용", man(R.gainTax - R.sellCost)) + row("양도세" + (R.gain ? "<small>" + (R.gain.missing ? "아직 계산 안 됨" : R.gain.kind === "exempt" ? "비과세" : R.gain.kind === "loss" ? "차익 없음" : "") + "</small>" : ""), man(-R.gainTax)) + row("매도 순수령", man(R.net), "sum") +
      apt("매수 아파트", R.apt.buy) + row("매수가", man(num(i.buyPrice))) + row("취득세", man(R.tax)) + row("매수 중개보수", man(R.buyFee)) + row("부대비용", man(R.buyExtra)) + row("매도 순수령", man(-R.net)) + row("새 대출", man(-num(i.loan))) +
      row("추가 필요 현금", man(R.need), "sum") + row("보유 현금", man(-num(i.cash))) + row(lack ? "부족액" : "남는 돈", man(Math.abs(R.short)), "sum" + (lack ? " up" : "")) + "</div>" +
      (R.net < 0 ? '<div class="re-warn">집을 팔아도 기존 대출과 비용을 다 갚지 못해요.</div>' : "");
    if (R.gain && R.gain.missing) h += '<div class="re-warn">양도세가 빠져 있어요. 현재 집을 살 때 가격과 산 날을 넣으면 계산해요.</div>';
    var out = panel("=", "계산 결과", h);
    if (R.gain && !R.gain.missing) out += panel("세금", "양도세", gainView(R.gain));
    if (R.dsrError) out += panel("DSR", "DSR로 본 대출 원금", '<div class="re-warn">' + esc(R.dsrError) + "</div>");
    if (R.dsr) {
      var d = R.dsr, over = num(i.loan) > d.stressed;
      out += panel("DSR", "DSR로 본 대출 원금", '<div class="mv-t">' + row("월 상환 한도", Math.floor(d.cap).toLocaleString("en-US") + "원") + row("약정금리 " + p2(num(i.rate)) + "%", eok(d.plain)) +
        row("스트레스 가산 +" + p2(d.add) + "%p → " + p2(d.rate) + "%", eok(d.stressed), "sum") + "</div>" + (over ? '<div class="re-warn">입력한 새 대출금이 스트레스 DSR 기준보다 ' + eok(num(i.loan) - d.stressed) + " 많아요.</div>" : ""));
    }
    if (R.ref) {
      var f = R.ref, by = { ltv: "LTV", dsr: "DSR", cap: "총액상한" }[f.by], same = num(S.loan) === f.amount;
      var warn = f.notes.slice();
      if (f.limited && num(i.years) > C.loan.max_years) warn.push("수도권·규제지역 주택담보대출은 만기가 " + C.loan.max_years + "년까지예요");
      if (f.limited && i.own === "sell") warn.push("기존 집을 " + C.loan.sell_months + "개월 안에 처분하는 조건이에요");
      if (f.dsr == null) warn.push("연소득을 넣지 않아 DSR은 빼고 계산했어요");
      if (R.dsr && (i.region === "local") !== (i.stressArea === "local")) warn.push("4번과 5번의 새집 지역이 서로 달라요");
      out += panel("LTV", "대출 참고금액", '<div class="mv-t">' + row("LTV " + f.ltv + "%", eok(f.ltvAmount)) + row("DSR (가산 후)", f.dsr == null ? "—" : eok(f.dsr)) + row("총액상한", f.cap == null ? "없음" : eok(f.cap)) +
        row("참고금액 <small>" + by + " 기준</small>", eok(f.amount), "sum") + "</div>" + (warn.length ? '<div class="re-warn">' + warn.map(esc).join("<br>") + "</div>" : "") +
        '<div class="mv-use"><button type="button" class="mv-b" data-mv-do="use"' + (same || stale ? " disabled" : "") + ">" + (same ? "새 대출금과 같아요" : "이 금액을 새 대출금으로") + "</button></div>");
    }
    if (R.plan) out += panel("일정", "날짜별 현금", R.plan.errors ? '<div class="re-warn">' + R.plan.errors.map(esc).join("<br>") + "</div>" : plan(R.plan));
    return out;
  }
  function gainView(g) {
    var held = g.hold + "년 보유 · " + g.live + "년 거주", warn = g.notes.slice(), h = '<div class="mv-t">' + row("양도차익 <small>" + held + "</small>", man(g.gain));
    if (g.kind === "exempt") h += row("1주택 비과세 <small>12억원 이하</small>", "0만", "sum");
    else if (g.kind === "loss") h += row("양도세", "0만", "sum");
    else {
      if (g.exempt) h += row("과세 대상 <small>12억원 초과분</small>", man(g.taxable));
      h += row("장기보유특별공제 <small>" + (g.capped ? "한도 " + eok(g.capped) : g.rate + "%") + "</small>", man(-g.deduct)) + row("기본공제" + (g.people > 1 ? " <small>" + man(g.basic) + " × 2명</small>" : ""), man(-g.basic * g.people)) +
        row("과세표준" + (g.people > 1 ? " <small>한 사람 몫</small>" : ""), man(g.base)) + row("양도소득세 <small>" + (g.short ? "단기 보유 " : "최고 ") + g.top + "%" + (g.add && !g.short ? " (중과 " + g.add + "%p 포함)" : "") + "</small>", man(g.tax)) + row("지방소득세", man(g.local)) + row("합계", eok(g.amount), "sum");
      if (g.add && g.sellDate >= "2026-05-10" && g.sellDate <= "2026-12-31" && g.hold >= 2) warn.push("중과 " + g.add + "%p는 2027년 1월 1일 이후 신고 기한 안에 신고할 때예요. 올해 안에 신고하면 더 높아요");
    }
    h += "</div>" + (warn.length ? '<div class="re-warn">' + warn.map(esc).join("<br>") + "</div>" : "");
    return h + '<p class="mv-n">' + g.sellDate.replace(/-/g, ".") + "에 파는 것으로 계산했어요. 같은 해에 다른 부동산을 팔았거나 상속·증여·임대주택·입주권이면 달라져요." + (g.amount ? " 실제로는 잔금일이 있는 달의 말일부터 2개월 안에 내지만, 여기서는 잔금일에 내는 것으로 봐요." : "") + "</p>";
  }
  function plan(p) {
    var msg = p.extra ? '<div class="mv-big up"><span>최대 추가 조달액</span><b>' + eok(p.extra) + "</b><small>" + day(p.at.date) + " " + esc(p.at.name) + " 때 가장 모자라요</small></div>"
      : '<div class="mv-big"><span>최대 추가 조달액</span><b>0원</b><small>모든 날짜에 현금이 모자라지 않아요</small></div>';
    return msg + '<div class="mv-scr"><table class="q"><thead><tr><th>날짜</th><th>내용</th><th>들고 나는 돈</th><th>남은 현금</th></tr></thead><tbody><tr><td class="nmc">시작</td><td></td><td></td><td class="n">' + man(p.start) + "</td></tr>" +
      p.events.map(function (e) {
        return '<tr><td class="nmc">' + day(e.date) + '</td><td class="mv-l">' + esc(e.name) + (e.parts ? "<small>" + e.parts.filter(function (x) { return x[1]; }).map(function (x) { return x[0] + " " + man(x[1]); }).join(" · ") + "</small>" : "") + '</td><td class="n">' + (e.delta > 0 ? "+" : "") + man(e.delta) + '</td><td class="n' + (e.balance < 0 ? " mv-neg" : "") + '"><b>' + man(e.balance) + "</b></td></tr>";
      }).join("") + "</tbody></table></div>" + (p.extra && p.end > -p.extra ? '<p class="mv-n">일정이 끝나면 ' + (p.end < 0 ? eok(-p.end) + "이 모자라요." : eok(p.end) + "이 남아요. 그 사이에만 잠깐 필요한 돈이에요.") + "</p>" : "");
  }
  function foot() {
    var late = today() > C.review_by;
    return '<div class="foot">' + (late ? '<div class="re-warn">기준값을 확인한 지 오래됐어요. 법과 대출 규제가 바뀌었는지 확인하고 <code>invest/movecalc-config.js</code>를 고쳐 주세요.</div>' : "") +
      "<b>기준값 검토일 " + C.checked_at.replace(/-/g, ".") + "</b> · 다음 확인 " + C.review_by.replace(/-/g, ".") + " · 참고용 계산이라 실제 세금과 대출 한도는 세무서·은행에서 확인해 주세요. 입력값은 이 맥에만 저장돼요.<br>" +
      C.sources.map(function (s) { return '<a href="' + esc(encodeURI(s[1])) + '" target="_blank" rel="noopener">' + esc(s[0]) + " ↗</a>"; }).join(" · ") + "</div>";
  }
  function inner() {
    sig = pickSig();
    return '<div class="mv-w"><div class="mv-in">' + sellPanel() + buyPanel() + loanPanel() + dsrPanel() + refPanel() + planPanel() + '</div><div class="mv-out">' + bar() + '<div id="mv-res">' + result() + "</div></div></div>" + foot();
  }
  function html() { setTimeout(live, 0); return '<div id="iv-mv">' + inner() + "</div>"; }

  // 다시 그리기: 쓰던 칸으로 돌아간다
  function paint() {
    var el = document.getElementById("iv-mv"); if (!el) return;
    var ae = document.activeElement, at = ae && el.contains(ae) ? ["data-mv", "data-mv-cx", "data-mv-seg", "data-mv-do"].filter(function (a) { return ae.hasAttribute(a); })[0] : null, v = at && ae.getAttribute(at);
    el.innerHTML = inner(); live();
    if (at) { var f = el.querySelector("[" + at + '="' + v + '"]'); if (f) f.focus({ preventScroll: true }); }
  }
  function paintResult() { var el = document.getElementById("mv-res"); if (el) el.innerHTML = result(); }
  // 자동 값과 '6억' 같은 읽기 도움말은 적는 동안 바로 바뀐다
  function live() {
    var el = document.getElementById("iv-mv"); if (!el) return;
    el.querySelectorAll("[data-mv-h]").forEach(function (h) { var v = num(S[h.getAttribute("data-mv-h")]); h.textContent = v >= 10000 ? eok(v) : ""; });
    el.querySelectorAll("[data-mv-cxn]").forEach(function (p) { p.innerHTML = pickNote(p.getAttribute("data-mv-cxn")); });
    function put(k, v, note) {
      var o = el.querySelector('[data-mv-auto="' + k + '"]'), t = el.querySelector('[data-mv-note="' + k + '"]');
      if (o) o.textContent = v ? comma(v) : "—"; if (t) t.textContent = note;
    }
    function feeNote(f) { return f.rate ? "상한 " + f.rate + "%" + (f.max ? " · 최대 " + f.max + "만원" : "") + " · 실제 금액은 중개사와 협의해요" : "가격을 넣으면 법정 상한으로 계산해요"; }
    var a = CORE.fee(S.sellPrice, S.sellVat, C), b = CORE.fee(S.buyPrice, S.buyVat, C), t = CORE.acqTax(S.buyPrice, S.homes, S.adjusted, S.big, C);
    put("sellFee", a.amount, feeNote(a)); put("buyFee", b.amount, feeNote(b));
    if (S.gainTaxMode !== "direct") {
      var g = CORE.gainTax({ sell: S.sellPrice, buy: S.oldPrice, buyDate: S.oldDate, sellDate: S.sBalD || today(), live: S.oldLive, cost: num(S.oldCost) + (S.sellFeeMode === "direct" ? num(S.sellFee) : a.amount), homes: S.oldHomes, adjBuy: S.adjBuy, adjSell: S.adjSell, joint: S.joint }, C), ok = num(S.sellPrice) && !g.missing;
      put("gainTax", ok ? g.amount : 0, !ok ? g.error || "매도가, 살 때 가격, 산 날을 넣으면 계산해요" : g.kind === "exempt" ? "1주택 비과세예요 (매도가 12억원 이하)" : g.kind === "loss" ? "차익이 없어 양도세도 없어요" :
        "양도차익 " + eok(g.gain) + " · " + g.hold + "년 보유" + (g.rate ? " · 공제 " + g.rate + "%" : "") + (g.exempt ? " · 12억원 초과분만 과세" : g.add ? " · 다주택 중과" : ""));
      var go = el.querySelector('[data-mv-auto="gainTax"]'); if (go && ok && !g.amount) go.textContent = "0";
    }
    put("tax", t.amount, t.amount ? (t.heavy ? "중과 " : "취득세 ") + p2(t.rate) + "% + 지방교육세 " + p2(t.edu) + "%" + (t.rural ? " + 농특세 " + p2(t.rural) + "%" : "") + (S.homes === "2t" ? " · 기존 집을 기한 안에 팔아야 해요" : "") : "매수가를 넣으면 계산해요");
  }
  function changed() { save(); live(); if (R && !stale) { stale = true; paintResult(); } }
  function calc() { var i = input(); R = CORE.run(i, C); R.input = i; R.apt = { sell: aptName("sell"), buy: aptName("buy") }; stale = false; save(); }

  // ---------------------------------------------------------------- 입력 처리
  function mine(e) { return e.target && e.target.closest ? e.target.closest("#iv-mv") : null; }
  function doIt(what) {
    if (what === "example" || what === "reset") {
      var dirty = Object.keys(S).some(function (k) { return k.indexOf("open") !== 0 && S[k] && S[k] !== DEF[k]; });
      if (dirty && arm !== what) {  // 앱 화면에서는 confirm() 창이 뜨지 않아 두 번 눌러 확인
        arm = what; paint(); clearTimeout(armT); armT = setTimeout(function () { arm = ""; paint(); }, 4000); return;
      }
      clearTimeout(armT); arm = "";
      S = Object.assign({}, DEF, what === "example" ? EXAMPLE : {}, what === "example" ? { open4: true, open5: true, open6: true } : {});
      R = null; stale = false; save();
      if (what === "example") calc();
      paint(); return;
    }
    if (what === "use") { if (!R || !R.ref || stale) return; S.loan = String(R.ref.amount); }
    calc(); paint();
    if (what === "run") { var o = document.querySelector("#iv-mv .mv-out"); if (o && o.getBoundingClientRect().top < 0 || o && o.getBoundingClientRect().top > window.innerHeight - 200) o.scrollIntoView({ block: "start" }); }
  }
  document.addEventListener("click", function (e) {
    if (!mine(e)) return;
    var b = e.target.closest("[data-mv-do]"); if (b) { doIt(b.getAttribute("data-mv-do")); return; }
    var f = e.target.closest("[data-mv-fill]"); if (f) { var a = f.getAttribute("data-mv-fill").split("|"); fill(a[0], a[1]); return; }
    var s = e.target.closest("[data-mv-seg]"); if (!s) return;
    var p = s.getAttribute("data-mv-seg").split("|"); if (String(S[p[0]] || "") === p[1]) return;
    S[p[0]] = p[1]; if (R) stale = true; save(); paint();
  });
  document.addEventListener("input", function (e) {
    var t = e.target, k = mine(e) && t.getAttribute("data-mv"); if (!k || t.type === "checkbox" || t.tagName === "SELECT") return;
    if (t.hasAttribute("data-mv-money")) {
      var right = t.value.length - t.selectionEnd, v = t.value.replace(/\D/g, "").replace(/^0+(?=\d)/, "").slice(0, 9);
      S[k] = v; t.value = comma(v);
      var c = Math.max(0, t.value.length - right); try { t.setSelectionRange(c, c); } catch (x) {}
    } else if (t.hasAttribute("data-mv-dec")) {
      var d = t.value.replace(/,/g, ".").replace(/[^\d.]/g, "").replace(/(\..*)\./g, "$1").slice(0, 6);
      if (d !== t.value) t.value = d; S[k] = d;
    } else S[k] = t.value;
    document.querySelectorAll('#iv-mv [data-mv="' + k + '"]').forEach(function (x) { if (x !== t) x.value = t.value; });  // 매도 잔금일은 1번과 6번에 같이 있다
    changed();
  });
  document.addEventListener("change", function (e) {
    var cx = mine(e) && e.target.getAttribute("data-mv-cx");
    if (cx) { S[cx + "Cx"] = e.target.value; if (e.target.value) fill(cx, "last"); else changed(); return; }
    var t = e.target, k = mine(e) && t.getAttribute("data-mv"); if (!k || (t.type !== "checkbox" && t.tagName !== "SELECT")) return;
    S[k] = t.type === "checkbox" ? t.checked : t.value;
    if (k === "stressArea") S.stress = String(C.dsr.areas[S.stressArea].rate);
    if (R) stale = true; save(); paint();
  });
  document.addEventListener("toggle", function (e) {
    var k = mine(e) && e.target.getAttribute("data-mv-open"); if (k) { S["open" + k] = e.target.open; save(); }
  }, true);
  // 투자 탭의 숫자·R 단축키가 선택 상자나 버튼에서 눌리지 않게
  document.addEventListener("keydown", function (e) {
    if (!mine(e) || e.isComposing) return;
    if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); doIt("run"); }
    if (e.target.tagName === "SELECT") e.stopPropagation();
  }, true);

  window.MoveCalc = { html: html, refresh: refresh };
})();
