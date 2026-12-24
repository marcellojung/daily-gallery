/* 투자 탭 종목 상세 '실적·공시' — 국내 상장 회사 (scripts/company.py). 창을 열 때 받아 오고, 받은 것은 10분 동안 다시 쓴다.
 * invest.js의 openDetail이 CompanyView.detail(종목)을 넣고, 요청은 alerts.js의 통로(AlertView.call)를 함께 쓴다. */
(function () {
  "use strict";
  var KIT = window.InvestKit, esc = KIT.esc, mem = {}, KEEP = 10 * 60 * 1000;
  function link(url, text) { return '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(text) + " ↗</a>"; }
  function won(v) {  // 억원 → 읽기 쉬운 단위
    if (v == null) return "—";
    var a = Math.abs(v), s = v < 0 ? "−" : "";
    return a >= 1e4 ? s + (a / 1e4).toLocaleString("en-US", { maximumFractionDigits: a >= 1e6 ? 0 : 1 }) + "조" : s + Math.round(a).toLocaleString("en-US") + "억";
  }
  function yoy(v, p) {
    if (v == null || p == null) return "";
    if (p <= 0) return v > 0 ? '<small class="up">흑자 전환</small>' : "";
    if (v < 0) return '<small class="dn">적자 전환</small>';
    var r = Math.round((v / p - 1) * 100);
    return '<small class="' + KIT.cls(r) + '">' + (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(r).toLocaleString("en-US") + "%</small>";
  }
  function table(f) {
    var ys = f.years, row = function (name, cell) { return "<tr><td>" + name + "</td>" + ys.map(function (y, i) { return '<td class="' + (y.e ? "est" : "") + '">' + cell(y, ys[i - 1]) + "</td>"; }).join("") + "</tr>"; };
    var money = function (k) { return function (y, p) { return won(y[k]) + (p ? yoy(y[k], p[k]) : ""); }; };
    var rate = function (k, unit) { return function (y) { return y[k] == null ? "—" : y[k].toFixed(1).replace("-", "−") + unit; }; };
    var has = function (k) { return ys.some(function (y) { return y[k] != null; }); };
    return '<div class="sgw"><table class="co-t"><tr><th></th>' + ys.map(function (y) { return '<th class="' + (y.e ? "est" : "") + '">' + esc(y.y) + (y.e ? " 추정" : "") + "</th>"; }).join("") + "</tr>" +
      row("매출", money("sales")) + row("영업이익", money("op")) + row("순이익", money("net")) +
      row("영업이익률", function (y) { return y.sales > 0 && y.op != null ? (y.op / y.sales * 100).toFixed(1).replace("-", "−") + "%" : "—"; }) +
      (has("roe") ? row("ROE", rate("roe", "%")) : "") + (has("debt") ? row("부채비율", rate("debt", "%")) : "") + (has("per") ? row("PER", rate("per", "배")) : "") + "</table></div>" +
      '<p class="al-n">' + (f.src === "kis" ? "한국투자증권 종목추정실적" : "OpenDART") + (f.note ? " · " + esc(f.note) : "") +
      (ys.some(function (y) { return y.e; }) ? " · 추정은 증권사 예상치라 실제와 다를 수 있어요" : "") + "</p>";
  }
  function links(sym) {
    var code = sym.slice(0, 6), name = KIT.nm(sym);
    return '<p class="al-n">' + link("https://dart.fss.or.kr/html/search/SearchCompany_M2.html?textCrpNM=" + encodeURIComponent(name), "DART 공시 전체") + " · " +
      link("https://stock.naver.com/domestic/stock/" + code + "/notice", "네이버 공시") + " · " +
      link("https://comp.fnguide.com/SVO2/ASP/SVD_Main.asp?pGB=1&gicode=A" + code, "FnGuide 기업 정보") + "</p>";
  }
  function body(sym, c) {
    if (!KIT.native) return "<h4>실적·공시</h4><p class=\"al-n\">맥 앱에서만 받아 와요.</p>" + links(sym);
    if (!c) return '<h4>실적·공시</h4><p class="al-n">받아 오는 중…</p>';
    var err = (c.errs || []).length ? '<p class="al-n"><b class="up">' + esc(c.errs.join(" · ")) + "</b></p>" : "";
    var disc = !c.key ? '<p class="al-n">최근 공시와 새 공시 알림을 보려면 <b>OpenDART 무료 인증키</b>가 필요해요. ' + link("https://opendart.fss.or.kr", "인증키 신청") + " → <code>keys.env</code>에 <code>OPENDART_API_KEY=받은키</code> 한 줄을 넣어 주세요.</p>"
      : (c.disc || []).length ? '<div class="co-d">' + c.disc.map(function (x) {
        return '<a href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=' + esc(x.no) + '" target="_blank" rel="noopener"><time>' + esc(x.d.slice(2, 4) + "." + x.d.slice(4, 6) + "." + x.d.slice(6, 8)) + "</time><span>" + esc(x.t) + "</span><small>" + esc(x.who) + "</small></a>";
      }).join("") + '</div><p class="al-n">최근 1년 · 임원·주요주주 지분 보고와 계열사 내부거래는 뺐어요</p>'
        : err ? "" : '<p class="al-n">최근 1년 안에 보여 줄 공시가 없어요.</p>';
    return "<h4>실적 <small>연간 · 억원·조원</small></h4>" + (c.fin ? table(c.fin) : '<p class="al-n">' + (err ? "실적을 받지 못했어요." : c.key ? "실적 자료가 없어요 (ETF이거나 상장한 지 얼마 안 된 종목)." : "한투에 실적 추정이 없는 종목이에요. OpenDART 인증키를 넣으면 사업보고서로 보여 줘요.") + "</p>") +
      '<h4 class="co-h">최근 공시</h4>' + disc + err + links(sym);
  }
  function load(sym) {
    var m = mem[sym]; if (m && Date.now() - m.at < KEEP) return;
    window.AlertView.call({ op: "company", symbol: sym }, function (res) {
      var c = res.ok ? res.company : { fin: m && m.c.fin, disc: m && m.c.disc, key: true, errs: [res.error || "받지 못했어요"] };
      if (res.ok && !c.errs.length) mem[sym] = { at: Date.now(), c: c };
      var box = document.getElementById("iv-co");
      if (box && box.getAttribute("data-s") === sym) box.innerHTML = body(sym, c);
    });
  }
  function detail(sym) {
    if (!/^\d{5}[0-9A-Z]\.(KS|KQ)$/.test(sym)) return "";
    if (KIT.native) setTimeout(function () { load(sym); }, 0);
    return '<div class="sgd" id="iv-co" data-s="' + esc(sym) + '">' + body(sym, mem[sym] && mem[sym].c) + "</div>";
  }
  window.CompanyView = { detail: detail };
})();
