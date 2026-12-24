/* 투자 탭 '매매 신호' — 관심종목 가운데 일봉 조건에 맞는 종목 (scripts/tradesig.py). 보여 주기만 하고 주문은 하지 않는다.
   invest.js가 부른다: SigView.panel(신호, [[종목, 이름]…], 도구, 칸) · SigView.badge(신호, 종목) · SigView.detail(신호, 종목, 도구) */
(function () {
  "use strict";
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function item(S, sym) { return (S && S.items && S.items[sym]) || null; }
  function name(S, code) { return ((S.names || {})[code] || [code])[0]; }
  function why(S, code) { return ((S.names || {})[code] || ["", ""])[1]; }
  function can(sym) { return /^(\d{6}\.(KS|KQ)|KRW-.+|[A-Z][A-Z0-9.\-]{0,9})$/.test(sym); }  // 주식·코인만 (지수·환율·선물은 뺌)
  function day(d) { return (+d.slice(4, 6)) + "/" + (+d.slice(6, 8)); }
  function nowSig(x) { return ((x && x.sig) || []).filter(function (g) { return g.now; }); }
  function tag(S, g, x) {
    var live = g.now && x.live;
    return '<span class="sg' + (g.now ? " on" : "") + '" title="' + esc(why(S, g.code) + (live ? " · 장중이라 종가까지 가면서 사라질 수 있어요" : "")) + '">' + esc(name(S, g.code)) + (live ? " · 장중" : "") + "</span>";
  }
  function where(v) { return v == null ? "—" : v > 0 ? "구름 위" : v < 0 ? "구름 아래" : "구름 안"; }

  function badge(S, sym) {
    var x = item(S, sym), g = nowSig(x);
    return g.length ? '<span class="sg on sm" title="' + esc(g.map(function (s) { return name(S, s.code) + ": " + why(S, s.code); }).join("\n")) + '">신호</span>' : "";
  }

  function panel(S, list, T, cls) {
    var opt = { cls: cls, np: true, ex: "일봉 기준 · 주문은 하지 않아요" };
    if (!S) return "";
    list = list.filter(function (w) { return can(w[0]); });
    if (!list.length) return T.panel("SIG", "매매 신호", '<div class="empty-s">관심종목에 국내·해외 주식이나 코인을 넣으면 신호를 찾아 드려요.</div>', opt);
    var rows = list.map(function (w, i) {
      var x = item(S, w[0]), g = (x && x.sig) || [];
      return { s: w[0], n: w[1], x: x, i: i, k: nowSig(x).length ? "2" : g.length ? "1" + g[0].d : "0" };
    }).sort(function (a, b) { return a.k < b.k ? 1 : a.k > b.k ? -1 : a.i - b.i; });
    var on = rows.filter(function (r) { return r.k === "2"; }).length;
    var body = '<div class="sgw"><table class="q sgt"><tr><th>종목</th><th class="l" title="마지막으로 거래된 날의 일봉 기준">지금 신호</th><th class="l">최근 20일 신호</th><th>신호 뒤 등락</th><th>120일선 대비</th><th>일목구름</th><th>RSI</th><th>거래량</th></tr>' +
      rows.map(function (r) {
        var x = r.x, h = '<tr data-sym="' + esc(r.s) + '"><td class="nmc">' + esc(r.n) + "</td>";
        if (!x || x.n == null) return h + '<td class="l mt" colspan="7">' + (x && x.err ? "일봉을 받지 못했어요 · " + esc(x.err) : "일봉을 모으는 중이에요") + "</td></tr>";
        if (x.n < S.need) return h + '<td class="l mt" colspan="7">일봉이 ' + x.n + "일치뿐이라 아직 계산할 수 없어요 (" + S.need + "일 필요)</td></tr>";
        var now = nowSig(x), old = x.sig.filter(function (g) { return !g.now; });
        return h + '<td class="l">' + (now.map(function (g) { return tag(S, g, x) + ' <small class="mt">' + day(g.d) + "</small>" + (g.target ? ' <small class="mt">목표 ' + T.num(r.s, g.target) + "</small>" : ""); }).join(" ") || '<span class="mt">—</span>') +
          '</td><td class="l">' + (old.slice(0, 2).map(function (g) { return tag(S, g, x) + ' <small class="mt">' + day(g.d) + "</small>"; }).join(" ") + (old.length > 2 ? ' <small class="mt">외 ' + (old.length - 2) + "</small>" : "") || '<span class="mt">—</span>') +
          '</td><td class="n ' + (old.length ? T.cls(old[0].since) : "") + '">' + (old.length ? T.pct(old[0].since) : "—") +
          '</td><td class="n">' + T.pct(x.ma) + '</td><td class="n">' + where(x.cloud) + '</td><td class="n">' + (x.rsi == null ? "—" : x.rsi) +
          '</td><td class="n">' + (x.vol == null ? "—" : x.vol.toFixed(1) + "배") + "</td></tr>";
      }).join("") + "</table></div>" +
      '<div class="ivnote" style="padding:8px 10px 0">' + Object.keys(S.names || {}).map(function (c) { return "<b>" + esc(name(S, c)) + "</b> " + esc(why(S, c)); }).join(" · ") +
      "<br>목표는 그날 일목구름의 위쪽(지지가 약하면 아래쪽) 값, 거래량은 20일 평균 대비. 조건에 맞는 종목을 찾아 주는 참고용이고, 매수 권유가 아니에요.</div>";
    return T.panel("SIG", "매매 신호" + (on ? " · 지금 " + on + "종목" : " · 지금은 없음"), body, opt);
  }

  function detail(S, sym, T) {
    var x = item(S, sym); if (!x || !x.sig || !x.sig.length) return "";
    return '<div class="sgd"><h4>매매 신호 <small>최근 20일 · 일봉 기준</small></h4>' + x.sig.map(function (g) {
      return "<div>" + tag(S, g, x) + "<span>" + day(g.d) + (g.now ? " 지금" : "") + " · " + T.num(sym, g.px) + (g.target ? " → 목표 " + T.num(sym, g.target) : "") +
        (g.now ? "" : ' · 그 뒤 <b class="' + T.cls(g.since) + '">' + T.pct(g.since) + "</b>") + "</span><small>" + esc(why(S, g.code)) + "</small></div>";
    }).join("") + "</div>";
  }
  window.SigView = { panel: panel, badge: badge, detail: detail };
})();
