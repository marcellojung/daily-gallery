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

  // ---------- 신호 성적표 (scripts/tradesig.py score): 지난 3년 신호가 난 날 샀다면 며칠 뒤 어땠나 ----------
  var FEW = 30;  // 이보다 적으면 우연일 수 있다고 알린다
  function ym(d) { return d.slice(0, 4) + "." + d.slice(4, 6); }
  /** 여러 종목의 기록을 신호마다 더한다 → {from, rows: [{code, n, d5, d20, any, win, t: [닿음, 전체]}]}. any = 같은 종목들을 아무 날에 샀을 때의 20일 뒤 평균 */
  function stat(S, syms) {
    var from = "", by = {};
    syms.forEach(function (s) {
      var x = (item(S, s) || {}).score; if (!x) return;
      if (!from || x.from < from) from = x.from;
      var b = x.base["20"], avg = b[0] ? b[1] / b[0] : 0;
      Object.keys(x.sig).forEach(function (c) {
        var g = x.sig[c], o = by[c] = by[c] || { n: 0, a: [0, 0], b: [0, 0, 0], any: 0, t: [0, 0] };
        o.n += g.n; o.a[0] += g["5"][0]; o.a[1] += g["5"][1];
        o.b = o.b.map(function (v, i) { return v + g["20"][i]; }); o.any += g["20"][0] * avg;
        o.t[0] += g.t[1]; o.t[1] += g.t[0];
      });
    });
    return { from: from, rows: Object.keys(S.names || {}).filter(function (c) { return by[c]; }).map(function (c) {
      var o = by[c], n = o.b[0];
      return { code: c, n: o.n, d5: o.a[0] ? o.a[1] / o.a[0] : null, d20: n ? o.b[1] / n : null, any: n ? o.any / n : null, win: n ? Math.round(o.b[2] / n * 100) : null, m: n, t: o.t };
    }) };
  }
  function gapText(r) { var g = r.d20 - r.any; return (g > 0 ? "+" : g < 0 ? "−" : "") + Math.abs(g).toFixed(1) + "%p"; }
  function report(S, syms, T) {
    var R = stat(S, syms); if (!R.rows.length) return "";
    var few = R.rows.some(function (r) { return r.n < FEW; });
    return '<h4 class="sgh">신호 성적표 <small>' + ym(R.from) + "부터 · 신호가 난 날 종가에 샀다면</small></h4>" +
      '<div class="sgw"><table class="q sgt"><tr><th>신호</th><th>횟수</th><th title="거래일 기준">5일 뒤 평균</th><th title="거래일 기준">20일 뒤 평균</th><th title="같은 종목들을 신호와 상관없이 아무 날에나 샀을 때의 20일 뒤 평균">아무 날 샀다면</th><th title="신호가 난 날에 산 쪽이 얼마나 나았는지">차이</th><th>20일 뒤 오른 비율</th><th title="신호와 함께 나온 목표 가격에 20일 안에 닿은 비율">목표에 닿음</th></tr>' +
      R.rows.map(function (r) {
        var h = '<tr><td class="nmc" title="' + esc(why(S, r.code)) + '">' + esc(name(S, r.code)) + '</td><td class="n">' + r.n + "번" + (r.n < FEW ? ' <small class="mt">적음</small>' : "") + "</td>";
        if (!r.m) return h + '<td class="l mt" colspan="6">아직 20일이 지난 신호가 없어요</td></tr>';
        return h + '<td class="n ' + T.cls(r.d5) + '">' + T.pct(r.d5) + '</td><td class="n ' + T.cls(r.d20) + '">' + T.pct(r.d20) + '</td><td class="n">' + T.pct(r.any) + '</td><td class="n ' + T.cls(r.d20 - r.any) + '"><b>' + gapText(r) +
          '</b></td><td class="n">' + r.win + '%</td><td class="n">' + (r.t[1] ? Math.round(r.t[0] / r.t[1] * 100) + "%" : "—") + "</td></tr>";
      }).join("") + "</table></div>" +
      '<div class="ivnote" style="padding:6px 10px 0">지금 관심종목만으로 계산해서 실제보다 좋아 보일 수 있고, 수수료·세금은 빼지 않았어요.' + (few ? " <b>적음</b>은 " + FEW + "번이 안 돼 우연일 수 있다는 뜻이에요." : "") + " 지난 성적이 앞으로도 이어진다는 뜻은 아니에요.</div>";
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
      "<br>목표는 그날 일목구름의 위쪽(지지가 약하면 아래쪽) 값, 거래량은 20일 평균 대비. 조건에 맞는 종목을 찾아 주는 참고용이고, 매수 권유가 아니에요.</div>" + report(S, list.map(function (w) { return w[0]; }), T);
    return T.panel("SIG", "매매 신호" + (on ? " · 지금 " + on + "종목" : " · 지금은 없음"), body, opt);
  }

  function detail(S, sym, T) {
    var x = item(S, sym), past = x && x.score ? stat(S, [sym]) : null; if (!x || !x.sig || !x.sig.length && !past) return "";
    var old = past ? past.rows.filter(function (r) { return r.m; }).map(function (r) {
      return "<b>" + esc(name(S, r.code)) + "</b> " + r.m + "번 · 20일 뒤 평균 " + T.pct(r.d20) + " (" + r.win + "% 오름)";
    }) : [];
    var hist = past ? '<p class="al-n">' + ym(past.from) + "부터 이 종목 성적: " + (old.length ? old.join(" / ") + ". 아무 날에 샀다면 평균 " + T.pct(x.score.base["20"][1] / x.score.base["20"][0]) + ". 횟수가 적으니 참고만 하세요." : "신호가 없었어요.") + "</p>" : "";
    return '<div class="sgd"><h4>매매 신호 <small>최근 20일 · 일봉 기준</small></h4>' + (x.sig.length ? "" : '<p class="al-n">최근 20일 안에 난 신호가 없어요.</p>') + x.sig.map(function (g) {
      return "<div>" + tag(S, g, x) + "<span>" + day(g.d) + (g.now ? " 지금" : "") + " · " + T.num(sym, g.px) + (g.target ? " → 목표 " + T.num(sym, g.target) : "") +
        (g.now ? "" : ' · 그 뒤 <b class="' + T.cls(g.since) + '">' + T.pct(g.since) + "</b>") + "</span><small>" + esc(why(S, g.code)) + "</small></div>";
    }).join("") + hist + "</div>";
  }
  window.SigView = { panel: panel, badge: badge, detail: detail, stat: stat };
})();
