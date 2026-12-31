/* 투자 탭 '신호' — 국외·국내·내 종목을 같은 잣대로 롱·숏·관망으로 판단하고, 그 근거를 차트에 표시한다 (scripts/viewsig.py). 주문은 하지 않는다.
 * ViewSig.html(자료): 화면 전체. 자료 = {names, us, kr, stocks: [판단…], brief, tested, record}
 * 판단 = {sym, name, bar, side, score, stop, target, views: [{k, v, w, fact}]}
 * 차트 자료는 data/view-charts.js (scripts/viewproof.py), 그리는 일은 viewchart.js
 * 30분·1시간 봉과 일봉 끝의 흐린 오늘 봉은 보고 있는 동안만 앱에 물어본다 (scripts/intraday.py). 판단에는 쓰지 않는다
 * 직접 그은 선은 data/view-lines.js (scripts/viewlines.py, 앱은 DB·브라우저는 localStorage). 판단에는 쓰지 않는다 */
(function (root) {
  "use strict";
  var KIT = root.InvestKit || {}, esc = KIT.esc || function (s) { return String(s == null ? "" : s); };
  var TABS = [["us", "국외"], ["kr", "국내"], ["st", "내 종목"]], cur = "us", last = null;
  var KEEP = "dailyGallery.viewChart", YEAR = 999, RANGE = [[63, "3개월"], [125, "6개월"], [YEAR, "1년"]], st = { range: YEAR, hide: {}, pick: null, stock: null, view: null, tf: 0, r: { 60: 22, 30: 5 }, src: null };  // view: 직접 확대한 창 [첫 자리, 칸 수], tf: 몇 분 봉(0 = 일봉), r: 분봉에서 보일 날 수, src: 나스닥 분봉을 무엇으로 보나
  var STEP = [[0, "일봉"], [60, "1시간"], [30, "30분"]], DAYS = [[3, "3일"], [5, "1주"], [22, "1달"]];
  try { var old = JSON.parse(root.localStorage.getItem(KEEP)); if (old) { st.range = (old.v === 2 && old.range) || YEAR; st.hide = old.hide || {}; st.tf = old.tf || 0; st.r = old.r || st.r; st.src = old.src || null; } } catch (e) {}
  var WORD = { "1": "롱", "0": "중립", "-1": "숏" };

  function sign(n) { return (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n); }
  /** 점수 → 글. 관망 / 약한 롱 / 롱 / 약한 숏 / 숏 */
  function verdict(x) {
    if (x.side === "FLAT") return "관망";
    return (x.strong ? "" : "약한 ") + (x.side === "LONG" ? "롱" : "숏");
  }
  function tone(v) { return v > 0 ? "up" : v < 0 ? "dn" : "fl"; }
  function day(d) { return d ? +d.slice(4, 6) + "/" + +d.slice(6, 8) + (d.length > 8 ? " " + d.slice(8, 10) + ":" + d.slice(10) : "") : ""; }
  function weight(w) { return w >= 3 ? "높음" : w === 2 ? "중간" : w ? "낮음" : "참고"; }
  function price(sym, v) { return (KIT.num ? KIT.num(sym, v) : String(v)).replace(/\.00$/, ""); }
  /** 차트의 값: 큰 값은 정수로. 딱 절반은 짝수 쪽 (판단 글을 쓰는 파이썬과 같은 반올림이라야 숫자가 어긋나지 않는다) */
  function short(sym, v) {
    if (Math.abs(v) < 1000) return price(sym, v);
    var r = Math.round(v); return price(sym, Math.abs(v % 1) === .5 && r % 2 ? r - 1 : r);
  }
  /** 숫자가 쉼표나 괄호에서 줄이 나뉘지 않게 */
  function fact(t) { return String(t || "").split(/(\([^()\s]+\)|\d[\d,.]*\d)/).map(function (x, i) { return i % 2 ? '<span class="nb">' + esc(x) + "</span>" : esc(x); }).join(""); }
  function count(x) {
    var n = { "1": 0, "0": 0, "-1": 0 };
    x.views.forEach(function (v) { if (v.v != null) n[v.v]++; });
    return "롱 " + n["1"] + " · 중립 " + n["0"] + " · 숏 " + n["-1"];
  }
  function pill(v) { return '<span class="vs-p ' + (v == null ? "no" : tone(v)) + '">' + (v == null ? "—" : WORD[v]) + "</span>"; }

  function gauge(x) {
    return '<div class="vs-g" role="img" aria-label="점수 ' + sign(x.score) + ', 왼쪽이 숏 오른쪽이 롱"><i></i><b class="' + tone(x.side === "FLAT" ? 0 : x.score) + '" style="left:' + (50 + x.score / 2) + '%"></b></div>' +
      '<div class="vs-gx"><span>숏 −100</span><span>관망</span><span>롱 +100</span></div>';
  }
  /** 관점 목록. 누르면 그 근거를 차트에 표시한다 */
  function rows(D, x) {
    return '<div class="vs-l"><div class="vs-r vs-h"><span>관점 <small>누르면 차트에 근거를 표시해요</small></span><span>비중</span><span>판단</span></div>' + x.views.map(function (v) {
      return '<button type="button" class="vs-r" data-vs-pick="' + esc(v.k) + '" aria-pressed="' + (st.pick === v.k) + '"><span><b>' + esc((D.names[v.k] || [v.k])[0]) + "</b><small>" + fact(v.fact) + "</small></span><span>" + weight(v.w) + "</span>" + pill(v.v) + "</button>";
    }).join("") + "</div>";
  }
  function detail(D, x) { return '<div class="vs-m"><div class="vs-c vs-cc" id="vs-chart" data-vs-sym="' + esc(x.sym) + '"></div>' + rows(D, x) + "</div>"; }
  function lines(x) {
    var out = [];
    var flat = x.side === "FLAT";
    if (x.stop != null) out.push([flat ? "아래 받침" : "깨지는 가격", price(x.sym, x.stop) + (x.stopWhy ? " (" + x.stopWhy + ")" : "")]);
    if (x.target != null) out.push([flat ? "위 저항" : "먼저 볼 목표", price(x.sym, x.target) + (x.targetWhy ? " (" + x.targetWhy + ")" : "")]);
    return out;
  }
  var STANCE = { "2": "롱", "1": "약한 롱", "0": "관망", "-1": "약한 숏", "-2": "숏" };
  function brief(D, k, x) {
    var b = D.brief && D.brief[k]; if (!b) return [];
    var said = b.views.filter(function (v) { return v.main; }).map(function (v) { return (D.names[v.k] ? D.names[v.k][0] : v.k === "news" ? "재료" : "그 밖") + ": " + v.think; }).join(" / ");
    var row = [[day(D.brief.date) + " 브리핑", STANCE[b.stance] + (b.act ? " · " + b.act : "")]].concat(said ? [["그렇게 본 이유", said]] : [], b.next == null ? [] : [["바로 다음 장", b.next > 0 ? "오를 것으로 봄" : b.next < 0 ? "내릴 것으로 봄" : "옆으로 갈 것으로 봄"]]);
    if (D.brief.date <= x.bar) return row;  // 브리핑 뒤에 장이 더 열렸으면 같은 자료로 한 판단이 아니라서 견주지 않는다
    var his = b.stance > 0 ? "LONG" : b.stance < 0 ? "SHORT" : "FLAT";
    return row.concat([["비교", his === x.side ? "계산한 판단과 같음" : "계산은 " + verdict(x) + ", 브리핑은 " + STANCE[b.stance] + (his === "FLAT" || x.side === "FLAT" ? "으로 다름" : "으로 반대")]]);
  }
  /** 지난 시세로 시험한 결과를 그대로 알린다 */
  function tested(t) {
    if (!t) return "";
    var p = function (v) { return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(2) + "%"; };
    var up = t["long"] > t.any, head = t.ok ? "지난 시세에서 나았음" : up ? "지난 시세에서 뚜렷하지 않음" : "지난 시세에서 통하지 않음";
    return '<div class="vs-e ' + (t.ok ? "ok" : "") + '"><b>' + head + "</b> " + esc(t.from) + "부터 5거래일 뒤 평균은 롱이 나온 날 " + p(t["long"]) + ", 숏이 나온 날 " + p(t["short"]) + ", 아무 날 " + p(t.any) + " (롱 " + t.n.toLocaleString("en-US") + "번" + (t.note ? ", " + esc(t.note) : "") + ")." +
      (t.ok ? "" : up ? " 이만한 차이는 우연으로도 " + t.chance + "% 확률로 나와요." : "") + (t.ok ? "" : " 아직 매매 기준으로 쓸 수 없어요.") +
      (t.same ? " 브리핑이 방향을 말한 " + t.same[1] + "일 가운데 " + t.same[0] + "일은 점수도 같은 쪽이었어요." : "") + "</div>";
  }
  /** 규칙을 정한 뒤 나온 브리핑만 센 기록. 규칙을 만든 자료가 아니라서 이쪽이 진짜 성적이다 */
  function record(R, k) {
    var r = R && R[k]; if (!r) return "";
    var t = !r.n ? "아직 없어요. " + day(R.from) + " 뒤에 나온 브리핑부터 하루 하나씩 쌓아요."
      : r.n + "일 쌓임. " + (r.said ? "브리핑이 방향을 말한 " + r.said + "일 가운데 " + r.same + "일은 점수도 같은 쪽이었어요." : "아직 방향을 말한 날이 없어요.");
    if (r.next) t += " 바로 다음 장은 " + r.next + "번 말해 " + r.hit + "번 맞았고, 시초가에서 종가까지 평균 " + (r.gain > 0 ? "+" : r.gain < 0 ? "−" : "") + Math.abs(r.gain).toFixed(2) + "%였어요 (KODEX 200).";
    return '<div class="vs-e"><b>규칙을 정한 뒤의 기록</b> ' + esc(t) + "</div>";
  }
  function dl(rs) { return rs.length ? "<dl>" + rs.map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") + "</dl>" : ""; }
  function card(x, more) {
    return '<div class="vs-c vs-top"><div class="vs-t"><div><small>' + esc(x.name) + " 종합 판단</small><strong class=\"" + tone(x.side === "FLAT" ? 0 : x.score) + '">' + verdict(x) + " <em>" + sign(x.score) + "</em></strong></div><small>" + count(x) + "</small></div>" +
      '<div class="vs-q">' + gauge(x) + "</div>" + dl(more) + "</div>";
  }
  function market(D, k) {
    var x = D[k]; if (!x) return '<div class="empty-s">지수 일봉을 모으는 중이에요. 다음 새로고침 때 나와요.</div>';
    var b = brief(D, k, x);
    return card(x, lines(x)) + detail(D, x) + (b.length ? '<div class="vs-c vs-b">' + dl(b) + "</div>" : "") + tested(D.tested && D.tested[k]) + record(D.record, k);
  }
  function stocks(D) {
    if (!D.stocks || !D.stocks.length) return '<div class="empty-s">관심종목에 주식을 넣으면 같은 기준으로 판단해 드려요.</div>';
    return tested(D.tested && D.tested.stock) + '<div class="vs-s">' + D.stocks.map(function (x) {
      var on = st.stock === x.sym;
      if (!x.views) return '<div class="vs-w"><b>' + esc(x.name) + "</b><small>일봉이 " + (x.n || 0) + "일치뿐이라 아직 판단할 수 없어요</small></div>";
      return '<div class="vs-i"><button type="button" class="vs-w" data-vs-stock="' + esc(x.sym) + '" aria-expanded="' + on + '"><b>' + esc(x.name) + '</b><span class="vs-d" aria-hidden="true">' + x.views.map(function (v) {
        return '<i class="' + (v.v == null ? "no" : tone(v.v)) + '" title="' + esc((D.names[v.k] || [v.k])[0]) + '"></i>';
      }).join("") + '</span><span class="vs-v ' + tone(x.side === "FLAT" ? 0 : x.score) + '">' + verdict(x) + " <em>" + sign(x.score) + "</em></span></button>" + (on ? card(x, lines(x)) + detail(D, x) : "") + "</div>";
    }).join("") + "</div>";
  }
  function html(D) {
    DATA = D;
    if (!D) return '<div class="pn"><div class="bd"><div class="empty-s" style="padding:40px 10px">신호를 계산할 일봉을 받는 중이에요. 새로고침(R)을 한 번 눌러 주세요.</div></div></div>';
    var x = cur === "st" ? (D.stocks || []).filter(function (s) { return s.views; })[0] : D[cur];
    return '<div class="vs" id="iv-vs"><div class="vs-n" role="tablist">' + TABS.map(function (t) {
      return '<button type="button" role="tab" data-vs-tab="' + t[0] + '" aria-selected="' + (t[0] === cur) + '">' + t[1] + "</button>";
    }).join("") + "<small>" + (x ? (cur === "st" ? "종목마다 마지막으로 끝난 장 기준" : day(x.bar) + " 마감 기준") : "") + "</small></div>" +
      (cur === "st" ? stocks(D) : market(D, cur)) +
      '<div class="ivnote">끝난 장의 일봉으로만 계산해서 장중에는 바뀌지 않아요. 참고용이고 매수·매도 권유가 아니며, 주문은 하지 않아요.</div></div>';
  }

  // ---------------------------------------------------------------- 차트 붙이기
  var DATA = null, G = null, asked = "", X = null;  // 화면 자료, 그려 둔 차트, 불러오는 중인 표시, 보고 있는 판단
  function el(q, p) { return (p || root.document).querySelector(q); }
  function all(q, f) { Array.prototype.forEach.call(root.document.querySelectorAll(q), f); }
  /** 위에 붙어 있는 머리글 아래 자리 (좁은 창에서는 두 줄이 된다) */
  function head() { var h = el("header"), y = (h ? h.offsetHeight : 0) + 12, v = el("#iv-vs"); if (v) v.style.setProperty("--vs-y", y + "px"); return y; }
  function save() { try { root.localStorage.setItem(KEEP, JSON.stringify({ v: 2, range: st.range, hide: st.hide, tf: st.tf, r: st.r, src: st.src })); } catch (e) {} }
  function find(sym) { return [DATA.us, DATA.kr].concat(DATA.stocks || []).filter(function (x) { return x && x.sym === sym && x.views; })[0]; }
  /** 차트 자료는 장이 끝날 때 한 번 바뀐다. 표시(charts)가 달라졌을 때만 다시 읽는다 */
  function load(done) {
    var want = DATA.charts, have = root.VIEW_CHARTS;
    if (have && have.at === want) return true;
    if (!want || asked === want) return false;
    asked = want;
    var s = root.document.createElement("script");
    s.src = "data/view-charts.js?v=" + want;
    s.onload = s.onerror = function () { s.remove(); if (!root.VIEW_CHARTS || root.VIEW_CHARTS.at !== want) asked = ""; done(); };
    root.document.head.appendChild(s);
    return false;
  }
  // ---------------------------------------------------------------- 30분·1시간 봉
  var INTRA = {}, TODAY = {}, busy = {}, later = null, FUT = "NQ=F", ETF = "QQQ";  // 심볼마다 받은 봉, 일봉에 얹을 오늘 봉, 묻는 중, 선을 긋는 동안 도착한 답
  /** 나스닥 선물 분봉은 지난 것을 받을 곳이 없어 모으는 중이다. 이틀치쯤 쌓일 때까지는 QQQ를 먼저 보인다 */
  function few() { var b = INTRA[FUT], s = b && b.s && b.s[60]; return !!b && !(s && s.d.length >= 40); }
  /** 차트에 그리는 심볼. 국외의 분봉은 선물과 QQQ 가운데 고른 것 */
  function src() { return st.tf && X.sym === FUT ? st.src || (few() ? ETF : FUT) : X.sym; }
  /** 지금 그리는 봉 자료 */
  function chart() {
    if (st.tf) return ((INTRA[src()] || {}).s || {})[st.tf];
    var C = root.VIEW_CHARTS && root.VIEW_CHARTS.s[X.sym], b = (TODAY[X.sym] || {}).bar;
    if (C) C.now = b && b.prev === C.d[C.d.length - 1] ? b : null;  // 바로 다음 봉일 때만. 장이 끝나 굳은 봉이 들어오면 저절로 빠진다
    return C;
  }
  function title() { return (src() === X.sym ? X.name : src()) + " " + (st.tf === 30 ? "30분 봉" : st.tf ? "1시간 봉" : "일봉"); }
  /** 고른 기간이 몇 봉인가. 분봉은 봉이 있는 날로 센다 */
  function range(C) {
    if (!st.tf) return st.range;
    for (var i = C.d.length - 1, k = 1; i > 0; i--) if (C.d[i].slice(0, 8) !== C.d[i - 1].slice(0, 8) && ++k > st.r[st.tf]) break;
    return Math.max(15, C.d.length - i);
  }
  function ask() {
    var sym = src(), day = !st.tf, k = (day ? "d " : "") + sym, b = (day ? TODAY : INTRA)[sym];
    if (!KIT.native || busy[k] || (b && Date.now() - b.got < (day && !b.bar ? 180000 : b.more && !b.error ? 4000 : 60000))) return;  // 장이 없을 때는 3분마다
    busy[k] = true;
    call({ op: day ? "today" : "intra", sym: sym }, function (res) { busy[k] = false; (day ? take1 : take)(sym, res); });
  }
  /** 오늘 봉을 새로 받았다. 봉 자리는 그대로라 다시 그리기만 한다 */
  function take1(sym, res) {
    if (edit.drag || edit.first) { later = function () { take1(sym, res); }; return; }
    TODAY[sym] = { bar: res.ok ? res.today : (TODAY[sym] || {}).bar, got: Date.now() };
    if (st.tf || !X || X.sym !== sym || !G || !el("#vs-chart")) return;
    var i = G.i; why(); paint(); if (i != null && !hover) point(i);
  }
  /** 새로 받은 봉으로 바꾼다. 보던 자리는 그대로, 마지막 봉을 보고 있었으면 새 봉을 따라간다 */
  function take(sym, res) {
    if (edit.drag || edit.first) { later = function () { take(sym, res); }; return; }  // 선을 긋는 중에는 봉 자리가 밀리지 않게
    var V = root.ViewChart, open = st.tf && X && el("#vs-chart"), was = open && src() === sym && G && chart(), at = was && G.i != null ? was.d[Math.min(G.i, G.n - 1)] : null;
    INTRA[sym] = Object.assign(res.ok && res.intra ? res.intra : Object.assign({}, INTRA[sym], { error: res.error || "분봉을 받지 못했어요" }), { got: Date.now() });
    if (!open) return;
    var C = chart();
    if (!was || !C || src() !== sym) { draw(); return; }
    if (st.view) {
      var end = st.view[0] + st.view[1] >= was.d.length, old = C.d[0] <= was.d[0] ? V.slotOf(C, was.d[0]) : -V.slotOf(was, C.d[0]);
      st.view = V.fit(C, st.view[0] + (end ? C.d.length - was.d.length : old), st.view[1]);
    }
    why(); paint();
    if (at && !hover) point(V.slotOf(C, at));
  }
  /** 다시 그린 뒤 invest.js가 부른다 */
  function draw(again) {
    var box = root.document && el("#vs-chart"); if (!box || !DATA) return;
    X = find(box.getAttribute("data-vs-sym")); if (!X) { G = null; return; }
    var ready = st.tf || load(function () { draw(true); }), C = chart(), R = st.tf ? DAYS : RANGE;
    ask();
    if (!C && !st.tf) { G = null; box.innerHTML = '<div class="empty-s">' + (ready || again === true ? "차트 자료가 아직 없어요. 새로고침(R)을 한 번 눌러 주세요." : "차트를 불러오는 중이에요…") + "</div>"; return; }
    var name = function (t) { return st.tf ? t.replace(/일선/, "봉선").replace(/(\d)일/g, "$1봉").replace("오늘", "마지막") : t; };
    box.innerHTML = '<div class="vc-top"><div class="vs-n" role="group" aria-label="봉">' + STEP.map(function (r) { return '<button type="button" data-vc-step="' + r[0] + '" aria-pressed="' + (r[0] === st.tf) + '">' + r[1] + "</button>"; }).join("") +
      (st.tf && X.sym === FUT ? '</div><div class="vs-n" role="group" aria-label="무엇으로 볼까">' + [[FUT, "선물"], [ETF, "QQQ"]].map(function (r) { return '<button type="button" data-vc-src="' + r[0] + '" aria-pressed="' + (r[0] === src()) + '">' + r[1] + "</button>"; }).join("") : "") +
      '</div><div class="vs-n" role="group" aria-label="기간">' + R.map(function (r) { return '<button type="button" data-vc-range="' + r[0] + '" aria-pressed="false">' + r[1] + "</button>"; }).join("") + '</div><div class="vs-n vc-zoom" role="group" aria-label="확대·축소"><button type="button" data-vc-do="out" aria-label="축소" title="축소 (− 키)">−</button><span class="num"></span><button type="button" data-vc-do="in" aria-label="확대" title="확대 (+ 키, 트랙패드 두 손가락 벌리기, ⌘+스크롤)">+</button></div><div class="vs-n vc-tool" role="group" aria-label="선 긋기"></div>' + (root.GalleryIdeas ? '<div class="vs-n"><button type="button" class="vc-idea" data-vc-do="idea" title="보고 있는 차트를 이미지로 담고 생각을 적어요">＋ 아이디어</button></div>' : "") + '<div class="vc-ohlc num" aria-live="polite"></div></div>' +
      '<div class="vc-key">' + root.ViewChart.LINES.map(function (l) { return '<button type="button" data-vc-line="' + l[0] + '" aria-pressed="' + !st.hide[l[0]] + '" title="' + esc(name(l[2])) + '"><i class="' + l[0] + '"></i>' + name(l[1]) + ' <b class="num" data-vc-v="' + l[0] + '"></b></button>'; }).join("") + '<span class="vc-mykey"></span></div>' +
      '<div class="vc-why"></div><div class="vc-svg" tabindex="0" role="group" aria-label="' + esc(title()) + ' 차트. 좌우 화살표로 봉을 옮기고 +와 −로 확대·축소해요"></div>';
    if (edit.sym !== src()) { edit = { sym: src() }; st.view = null; }
    if (!C) {
      G = null; tools(); why();
      var bad = (INTRA[src()] || {}).error;
      el(".vc-svg").innerHTML = '<div class="empty-s">' + (!KIT.native ? "30분·1시간 봉은 맥 앱에서만 받아 와요." : bad ? esc(bad) + "<br>1분 뒤에 다시 받아 볼게요." : "봉을 받아 오는 중이에요. 처음 한 번은 몇 초 걸려요.") + "</div>";
      return;
    }
    tools(); why(); paint();
  }
  /** 봉 크기·볼 것을 바꾼다 */
  function step(tf, from) {
    if (tf) { st.pick = null; all("button.vs-r", function (b) { b.setAttribute("aria-pressed", "false"); }); }  // 관점의 근거는 일봉에만 있다
    st.tf = tf; if (from) st.src = from;
    st.view = null; edit = {}; hover = null; save(); draw();
    var b = el(from ? '[data-vc-src="' + from + '"]' : '[data-vc-step="' + tf + '"]'); if (b) b.focus({ preventScroll: true });
  }
  /** 고른 관점이 무엇을 보고 어떻게 판단했나 */
  function why() {
    var box = el(".vc-why"), v = X.views.filter(function (v) { return v.k === st.pick; })[0], n = v && (DATA.names[v.k] || [v.k, "", ""]);
    if (!box) return;
    var mine = says(); box.classList.toggle("on", !!v || !!mine);
    if (mine) { box.innerHTML = mine; return; }  // 선을 긋거나 고른 동안에는 그 이야기를 한다
    var ev = (v && !st.tf && ((chart() || {}).ev || {})[v.k]) || {};
    box.innerHTML = v ? pill(v.v) + "<div>" + ((v.fact || "").indexOf(n[0]) === 0 ? "" : "<b>" + esc(n[0]) + "</b> ") + fact(v.fact) + "<small>" + esc(n[2]) + (ev.panel ? ". 아래 칸은 기준(점선)을 넘은 날만 색이 진해요" : "") + (ev.win ? ". 마지막 " + ev.win + "일만 크게 보여요" : "") + "</small></div>" + undos() + '<button type="button" data-vs-pick="" aria-label="근거 표시 끄기">✕</button>'
      : st.tf ? fresh() + undos() : "<div>" + (X.side === "FLAT" ? "점선은 아래 받침과 위 저항이에요." : "점선은 판단이 깨지는 가격과 먼저 볼 목표예요.") + " 관점을 누르면 그 근거를 차트에 표시해요." + soon((chart() || {}).now) + "</div>" + undos();
  }
  /** 흐리게 얹은 오늘 봉이 무엇인지 */
  function soon(t) { return t ? "<small>흐린 봉은 " + (t.live ? "진행 중인 " : "막 끝나 곧 확정될 ") + day(t.d) + " 장이에요 (" + (t.delay ? t.delay + "분 늦은 시세, " : "") + day(t.upto) + "까지). 판단과 선에는 넣지 않아요</small>" : ""; }
  /** 분봉이 얼마나 새것인지, 판단과 어떤 사이인지 */
  function fresh() {
    var b = INTRA[src()]; if (!b || !b.s) return "<div></div>";
    return "<div>" + (b.error ? "방금은 새로 받지 못했어요. " + day(b.upto) + "까지 받은 봉이에요." : b.delay ? b.delay + "분 늦은 시세예요. " + day(b.upto) + "까지 받았고, 보는 동안 1분마다 새로 받아요." : "보는 동안 1분마다 새로 받아요. 마지막으로 받은 때는 " + day(b.upto) + "이에요.") +
      "<small>" + (src() === ETF && X.sym !== ETF ? "QQQ는 나스닥100 ETF라 선물과 가격이 달라요. 롱·숏 판단은 나스닥 선물의 끝난 일봉으로만 해요" : X.sym === FUT && few() ? "선물의 분봉은 " + day(b.since) + "부터 모으고 있어요. 그 전은 QQQ로 보세요" : "롱·숏 판단은 끝난 일봉으로만 해서 이 차트로는 바뀌지 않아요") + "</small></div>";
  }
  function paint() {
    var box = el(".vc-svg"), C = chart(); if (!box || !C) return;
    var w = Math.max(320, box.clientWidth), flat = X.side === "FLAT", same = src() === X.sym, num = function (v) { return short(src(), v); };
    var h = w < 620 ? 460 : Math.max(480, Math.min(640, root.innerHeight - 296));  // 창 하나에 차트가 다 들어오게
    G = root.ViewChart.draw(C, { w: w, h: h, range: range(C), view: st.view, pick: st.tf ? null : st.pick, hide: st.hide, num: num, mine: st.hide.my ? [] : shown(), sel: edit.sel, label: title() + " 캔들과 일목균형표",
      stop: !same || X.stop == null ? null : [X.stop, flat ? "받침" : "깨지는 가격"], target: !same || X.target == null ? null : [X.target, flat ? "저항" : "목표"] });
    G.w = w; box.innerHTML = G.svg; head();
    box.classList.toggle("vc-wide", !G.whole);  // 옆에 더 볼 것이 있으면 끌어서 옮길 수 있다
    el(".vc-zoom span").textContent = G.bars + "봉";
    el('[data-vc-do="out"]').setAttribute("aria-disabled", G.whole); el('[data-vc-do="in"]').setAttribute("aria-disabled", G.view[1] <= 15);  // disabled로 끄면 키보드로 누르던 자리를 잃는다
    all("[data-vc-range]", function (q) { q.setAttribute("aria-pressed", !st.view && +q.getAttribute("data-vc-range") === (st.tf ? st.r[st.tf] : st.range)); });
    if (hover && !(edit.drag && edit.drag.pan)) point(G.at(hover.x), hover.y); else point(null);
  }
  var WEEK = "일월화수목금토";
  /** 봉 하나의 값을 읽어 준다. i가 없으면 오늘 봉, 관점을 골랐거나 오늘 봉이 없으면 판단에 쓴 마지막 봉 */
  function point(i, y) {
    if (!G) return;
    var C = chart(), T = C.now, at = i == null ? (T && !st.pick ? G.n : G.n - 1) : i, on = T && at === G.n, num = function (v) { return short(src(), v); }, r = root.ViewChart.read(C, on ? at - 1 : at), cx = el(".vc-svg .vc-cx"), o = el(".vc-ohlc");
    G.i = i;
    if (on && i != null) r.cloud = root.ViewChart.read(C, at).cloud;  // 오늘 자리의 값은 구름만 있다. 선은 마지막으로 끝난 봉의 것을 그대로 둔다
    if (at < G.n || on) {
      var b = on ? T : { d: C.d[at], o: C.o[at], h: C.h[at], l: C.l[at], c: C.c[at] }, d = b.d, p = at ? (b.c / C.c[at - 1] - 1) * 100 : 0;
      o.textContent = +d.slice(4, 6) + "/" + +d.slice(6, 8) + " " + WEEK[new Date(+d.slice(0, 4), d.slice(4, 6) - 1, +d.slice(6, 8)).getDay()] + (st.tf ? " " + d.slice(8, 10) + ":" + d.slice(10) : "") + "  시 " + num(b.o) + "  고 " + num(b.h) + "  저 " + num(b.l) + (on && T.live ? "  지금 " : "  종 ") + num(b.c) + "  " + (p > 0 ? "+" : p < 0 ? "−" : "") + Math.abs(p).toFixed(2) + "%";
    } else o.textContent = at - G.n + (T ? 0 : 1) + (st.tf ? "봉" : "거래일") + " 뒤 (구름만 미리 나와요)";
    root.ViewChart.LINES.forEach(function (l) { el('[data-vc-v="' + l[0] + '"]').textContent = r[l[0]] == null ? "—" : l[0] === "cloud" ? num(r.cloud[0]) + "~" + num(r.cloud[1]) : num(r[l[0]]); });
    if (r.x == null) el('[data-vc-v="x"]').textContent = "";  // 후행스팬은 26일 앞자리까지만 있다
    G.panels.forEach(function (p, q) {
      var a = p.v || p.line, j = i == null ? a.length - 1 : i; if (i == null) while (j > 0 && a[j] == null) j--;
      var t = el('[data-vc-p="' + q + '"]'); if (t && on && p.vol && T.v) t.textContent = root.ViewChart.amount(T.v, p.unit);
      else if (t) t.textContent = a[j] == null ? "" : p.line ? num(a[j]) : root.ViewChart.amount(a[j], p.unit);
    });
    if (i == null) { cx.setAttribute("visibility", "hidden"); return; }
    cx.setAttribute("visibility", "visible");
    var v = cx.querySelector(".vc-cxl"), h = cx.querySelector(".vc-cxh"), yy = y == null ? G.y(on ? T.c : C.c[Math.min(at, G.n - 1)]) : y;
    v.setAttribute("x1", G.x(at)); v.setAttribute("x2", G.x(at)); h.setAttribute("y1", yy); h.setAttribute("y2", yy);
  }
  function pick(k) {
    st.pick = k && st.pick !== k ? k : null;
    all("button.vs-r", function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-vs-pick") === st.pick); });
    if (st.pick && st.tf) { st.tf = 0; st.view = null; hover = null; save(); draw(); }  // 근거는 일봉에서 잰 것이라 일봉으로 돌아가서 보인다
    if (!G) return;
    if (st.view) {
      var C = chart(), ev = st.pick && C.ev[st.pick], n = C.d.length;
      if (ev && (ev.win || root.ViewChart.span(C, ev, 1).low < st.view[0] || st.view[0] + st.view[1] < n)) st.view = null;
    }
    why(); paint();
    var c = el("#vs-chart").getBoundingClientRect(), y = head();  // 근거가 그려진 아래 칸까지 보이게 차트를 머리글 바로 밑으로
    if (st.pick && Math.abs(c.top - y) > 4 && (c.top < y || c.bottom > root.innerHeight)) root.scrollBy({ top: c.top - y, behavior: root.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  // ---------------------------------------------------------------- 선 긋기
  // LINES: 심볼마다 그은 선. 화면이 원본이고, 바뀔 때마다 그 심볼의 선을 통째로 저장한다
  var KEEPL = "dailyGallery.viewLines", LINES = root.VIEW_LINES || {}, HIST = {}, edit = {};  // edit = {sym, tool: 고른 도구, first: 첫 점, drag: 끄는 중, sel: 고른 선}
  if (!KIT.native) try { LINES = JSON.parse(root.localStorage.getItem(KEEPL)) || LINES; } catch (e) {}
  function mineOf(sym) { return LINES[sym] || []; }
  /** 이 차트에 보일 선. 수평선은 어느 봉에서나, 추세선은 그은 봉에서만 */
  function shown() { return mineOf(src()).filter(function (m) { return m.t === "h" || (m.f || 0) === st.tf; }); }
  function chosen() { return mineOf(src()).filter(function (m) { return m.id === edit.sel; })[0]; }
  // 앱과 주고받기: 번호 60만 번대 (70만 = 가격 알림, 80만 = 내 성과, 90만 = 뉴스 스탠드)
  var N = 600000, pend = {}, before = root.onAdminData;
  root.onAdminData = function (r, res) {
    if (!(r > 600000 && r < 700000)) { if (before) before(r, res); return; }
    var cb = pend[r]; delete pend[r]; if (cb) cb(res || { ok: false });
  };
  function call(payload, cb) {
    var r = ++N; pend[r] = cb;
    root.webkit.messageHandlers.gallery.postMessage({ action: "admin", req: r, payload: payload });
    setTimeout(function () { if (pend[r]) { delete pend[r]; cb({ ok: false, error: "앱이 답하지 않아요" }); } }, 60000);
  }
  function store(sym) {
    if (!KIT.native) { try { root.localStorage.setItem(KEEPL, JSON.stringify(LINES)); } catch (e) {} return; }
    call({ op: "lines", sym: sym, lines: mineOf(sym) }, function (res) { if (!res.ok) KIT.toast(esc(res.error || "선을 저장하지 못했어요")); });
  }
  /** 바뀐 선을 남기고 저장한다. was = 되돌릴 때 돌아갈 목록 */
  function commit(list, was) {
    var k = src(), h = HIST[k] = HIST[k] || []; h.push(was || mineOf(k)); if (h.length > 50) h.shift();
    LINES[k] = list; store(k);
  }
  /** 두 점 [봉, 가격]으로 추세선의 자리를 채운다. 앞의 점이 늘 먼저 */
  function span2(m, p, q) {
    var C = chart(), V = root.ViewChart, a = p[0] <= q[0] ? p : q, b = a === p ? q : p;
    return Object.assign({}, m, { a: [V.dayOf(C, a[0]), tidy(a[1])], b: [V.dayOf(C, b[0]), tidy(b[1])], n: b[0] - a[0] });
  }
  function tidy(v) { return +v.toFixed(Math.abs(v) < 10 ? 4 : 2); }
  function id() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }
  function redraw(extra, hint) {
    var g = G && el(".vc-my"); if (g) g.innerHTML = st.hide.my ? "" : G.mine(shown().concat(extra || []), edit.sel, hint);
  }
  var ICON = { l: "M2 12L14 4", h: "M1 8H15" };
  function tools() {
    var box = el(".vc-tool"), key = el(".vc-mykey"), n = shown().length; if (!box) return;
    var b = function (k, t, tip) { return '<button type="button" data-vc-do="' + k + '" aria-pressed="' + (edit.tool === k) + '" title="' + tip + '"><svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="' + ICON[k] + '"/></svg>' + t + "</button>"; };
    box.innerHTML = b("l", "추세선", "끌어서 긋거나 두 점을 차례로 눌러요. 봉의 고가·저가에 붙어요 (⌥를 누르면 붙지 않음)") + b("h", "수평선", "가격 자리를 한 번 눌러요");
    key.innerHTML = n ? '<button type="button" data-vc-line="my" aria-pressed="' + !st.hide.my + '" title="직접 그은 선"><i class="my"></i>내 선 <b class="num">' + n + "</b></button>" : "";
    var s = el(".vc-svg"); if (s) s.classList.toggle("vc-pen", !!edit.tool);
  }
  function undos() {
    return ((HIST[src()] || []).length ? '<button type="button" class="ln" data-vc-do="undo" title="⌘Z">되돌리기</button>' : "") + (shown().length ? '<button type="button" class="ln" data-vc-do="clear">내 선 모두 지우기</button>' : "");
  }
  /** 긋는 법, 또는 고른 선의 값과 단추 */
  function says() {
    var m = edit.sel && chosen(), num = function (v) { return short(src(), v); };
    if (edit.tool) return "<div>" + (edit.tool === "h" ? "<b>수평선</b> 그을 가격 자리를 한 번 누르세요." : edit.first ? "<b>추세선</b> 두 번째 점을 누르세요." : "<b>추세선</b> 끌어서 긋거나, 두 점을 차례로 누르세요.") +
      "<small>가까운 봉의 고가·저가에 붙어요. ⌥를 누르고 있으면 붙지 않아요</small></div>" + '<button type="button" data-vc-do="stop" aria-label="선 긋기 끄기">✕</button>';
    if (!m) return "";
    var C = chart(), n = C.d.length - 1, v = C.now ? root.ViewChart.lineAt(C, m, n + 1) : null; if (v == null) v = root.ViewChart.lineAt(C, m, n);
    var far = v == null || v <= 0 ? null : (v / (C.now ? C.now.c : C.c[n]) - 1) * 100;
    var gap = far == null ? "" : Math.abs(far) < .05 ? "지금 가격과 같음" : "지금 가격보다 " + Math.abs(far).toFixed(1) + "% " + (far > 0 ? "위" : "아래");
    return "<div>" + (m.t === "h" ? "<b>수평선</b> " + num(m.a[1]) + "<small>" + gap + ". 끌어서 옮길 수 있어요</small>"
      : "<b>추세선</b> " + day(m.a[0]) + " " + num(m.a[1]) + " → " + day(m.b[0]) + " " + num(m.b[1]) + "<small>" + (v == null ? "끝 점을 끌어서 고치고, 선을 끌어서 옮겨요" : "마지막 봉 자리에서 " + num(v) + " (" + gap + ")") + "</small>") + "</div>" +
      (m.t === "l" ? '<button type="button" class="ln" data-vc-do="long" aria-pressed="' + !!m.x + '">오른쪽으로 연장</button>' : "") + '<button type="button" class="ln" data-vc-do="del">지우기</button><button type="button" data-vc-do="stop" aria-label="선 고르기 끄기">✕</button>';
  }
  function act(k) {
    if (!G) return;
    if (k === "in" || k === "out") { scale(k === "in" ? .7 : 1 / .7); return; }
    if (k === "idea") { idea(); return; }
    var list = mineOf(src()), h = HIST[src()] || [], see = shown();
    if (k === "l" || k === "h") {
      edit = { sym: src(), tool: edit.tool === k ? null : k };
      if (st.hide.my) { st.hide.my = false; save(); }
    } else {
      if (k === "undo" && h.length) { LINES[src()] = h.pop(); store(src()); }
      if (k === "clear") commit(list.filter(function (m) { return see.indexOf(m) < 0; }));
      if (k === "del") commit(list.filter(function (m) { return m.id !== edit.sel; }));
      if (k === "long") commit(list.map(function (m) { return m.id === edit.sel ? Object.assign({}, m, { x: m.x ? 0 : 1 }) : m; }));
      edit = { sym: src(), sel: k === "long" ? edit.sel : null };
    }
    tools(); why(); redraw();
  }
  /** 보고 있는 차트를 그은 선까지 이미지로 담아 아이디어 창을 연다 */
  function idea() {
    point(null);
    var keys = [];
    all('.vc-key button[aria-pressed="true"]', function (b) {
      var i = b.querySelector("i"), k = i.className, c = getComputedStyle(i).borderTopColor;
      if (k !== "cloud") keys.push([k === "my" ? "내 선" : b.firstChild.nextSibling.textContent.trim(), c]);
    });
    root.GalleryIdeas.add({ sym: X.sym, name: X.name, view: (src() === X.sym ? "" : src() + " ") + (st.tf === 30 ? "30분 봉" : st.tf ? "1시간 봉" : "일봉"), svg: el(".vc-svg svg"), sub: el(".vc-ohlc").textContent.replace(/\s{2,}/g, "  "), keys: keys });
  }
  // ---------------------------------------------------------------- 확대·축소와 옆으로 옮기기
  var hover = null, due = 0;  // 마우스가 있는 자리, 다음 화면에 그릴 예약
  /** 창 [첫 자리, 칸 수]을 바꾼다. 빠르게 이어지면 화면이 바뀔 때마다 한 번만 그린다 */
  function look(view) {
    if (!G) return;
    st.view = root.ViewChart.fit(chart(), view[0], view[1]);
    if (!due) due = root.requestAnimationFrame(function () { due = 0; if (G && el(".vc-svg")) paint(); });
  }
  /** k배로 넓힌다 (1보다 작으면 확대). x가 없으면 마지막 봉을, 그 봉이 안 보이면 가운데를 붙잡는다 */
  function scale(k, x) {
    if (!G) return;
    var v = st.view || G.view, n = G.n, u = x != null ? G.share(x) : n - 1 < v[0] + v[1] ? (n - v[0]) / v[1] : .5;
    look(root.ViewChart.zoom(chart(), v, k, Math.max(0, Math.min(1, u))));
  }
  function wheel(e) {
    var s = G && e.target.closest && e.target.closest(".vc-svg"); if (!s) return;
    var step = e.deltaMode ? 16 : 1, dx = e.deltaX * step, dy = e.deltaY * step;
    if (e.ctrlKey || e.metaKey) { e.preventDefault(); scale(Math.exp(Math.max(-60, Math.min(60, dy)) * (e.ctrlKey && Math.abs(dy) < 40 ? .01 : .004)), spot(e).x); }  // 크롬은 두 손가락 벌리기를 잘게 나눈 ctrl+스크롤로 보낸다. 큰 값은 마우스 휠 한 칸
    else if (Math.abs(dx) > Math.abs(dy) && !G.whole) { e.preventDefault(); var v = st.view || G.view; look([v[0] + dx / G.slot, v[1]]); }  // 위아래 스크롤은 화면을 넘기는 데 그대로 쓴다
  }
  // 사파리·맥 앱은 두 손가락 벌리기를 gesture 사건으로 보낸다
  var pinch = null;
  function gesture(e) {
    var s = G && e.target.closest && e.target.closest(".vc-svg"); if (!s) { pinch = null; return; }
    e.preventDefault();
    if (e.type === "gesturestart") pinch = { v: (st.view || G.view).slice(), x: spot(e).x };
    else if (pinch && e.scale > 0) look(root.ViewChart.zoom(chart(), pinch.v, 1 / e.scale, G.share(pinch.x)));
  }
  function spot(e) { var r = el(".vc-svg").getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
  function snap(e) { var p = spot(e), q = G.snap(p.x, p.y, e.altKey); return st.tf ? [Math.min(q[0], G.n - 1), q[1]] : q; }  // 분봉은 앞날의 시각을 정할 수 없어 있는 봉까지만
  function add(m) { commit(mineOf(src()).concat([m])); edit = { sym: src(), sel: m.id }; tools(); why(); redraw(); }
  function press(e) {
    var s = G && !e.button && e.target.closest && e.target.closest(".vc-svg"); if (!s) return;
    var hit = e.target.closest("[data-my]"), p = spot(e), was = edit.sel;
    if (edit.tool === "h") { add({ id: id(), t: "h", a: [root.ViewChart.dayOf(chart(), snap(e)[0]), tidy(snap(e)[1])] }); return; }
    if (edit.tool === "l") {
      if (edit.first) { edit.drag = { x: -99, y: -99 }; return; }  // 두 번째 점: 떼는 자리로 정한다
      edit.first = snap(e); edit.drag = p; why();
    } else if (hit) {
      edit.sel = hit.getAttribute("data-my");
      edit.drag = { x: p.x, y: p.y, end: hit.getAttribute("data-my-end") || "all", was: mineOf(src()), one: chosen() };
    } else { edit.sel = null; if (!G.whole) edit.drag = { pan: G.view.slice(), x: p.x, y: p.y }; }
    if (edit.drag) { e.preventDefault(); s.focus({ preventScroll: true }); try { s.setPointerCapture(e.pointerId); } catch (x) {} }
    if (was !== edit.sel) { tools(); why(); redraw(); }
  }
  function move(e) {
    if (!G || !el(".vc-svg") || !(edit.tool || edit.drag)) return;
    if (!edit.drag && !(e.target.closest && e.target.closest(".vc-svg"))) { redraw(); return; }
    var q = snap(e), d = edit.drag;
    if (d && d.pan) { var dx = spot(e).x - d.x; if (d.on || Math.abs(dx) > 3) { d.on = true; el(".vc-svg").classList.add("vc-grab"); look([d.pan[0] - dx / G.slot, d.pan[1]]); } return; }
    if (edit.tool) { redraw(edit.first ? [span2({ id: "new", t: "l" }, edit.first, q)] : [], q); return; }
    var p = spot(e), m = d.one, C = chart(); if (!m) return;
    if (!d.on && Math.abs(p.x - d.x) + Math.abs(p.y - d.y) < 4) return;  // 고르기만 하려는 손떨림
    d.on = true;
    var k = m.t === "h" ? null : root.ViewChart.place(C, m), next;
    if (m.t === "h") next = Object.assign({}, m, { a: [m.a[0], tidy(q[1])] });
    else if (d.end === "all") {
      var far = G.at(p.x) - G.at(d.x), rise = G.v(p.y) - G.v(d.y);
      if (st.tf) far = k[0] < 0 ? 0 : Math.max(-k[0], Math.min(G.n - 1 - k[1], far));
      next = span2(m, [k[0] + far, m.a[1] + rise], [k[1] + far, m.b[1] + rise]);
    } else next = d.end === "a" ? span2(m, q, [k[1], m.b[1]]) : span2(m, [k[0], m.a[1]], q);
    LINES[src()] = d.was.map(function (o) { return o.id === m.id ? next : o; });
    redraw(null, d.end === "all" ? null : q); why();
  }
  function lift(e) {
    var d = edit.drag; if (!G || !d) return;
    edit.drag = null; el(".vc-svg").classList.remove("vc-grab");
    if (d.pan) return;
    if (edit.tool === "l") {
      var p = spot(e), q = snap(e);
      if (Math.abs(p.x - d.x) + Math.abs(p.y - d.y) < 8 || (q[0] === edit.first[0] && q[1] === edit.first[1])) return;  // 누르기만 했으면 두 번째 점을 기다린다
      add(span2(st.tf ? { id: id(), t: "l", x: 0, f: st.tf } : { id: id(), t: "l", x: 0 }, edit.first, q));
    } else if (d.on) { var now = mineOf(src()); LINES[src()] = d.was; commit(now, d.was); tools(); why(); redraw(); }
  }
  /** 화면을 통째로 다시 그리되 누른 단추는 있던 자리에 둔다 */
  function redo(q) {
    var a = el(q), y = a && a.getBoundingClientRect().top;
    last = null; edit = {}; hover = null; KIT.render();
    a = el(q); if (a) { a.focus({ preventScroll: true }); if (y != null) root.scrollBy(0, a.getBoundingClientRect().top - y); }
  }
  /** 1분마다 다시 그릴 때 달라진 것이 없으면 보던 차트를 그대로 둔다 */
  function same(D) {
    if ((edit.drag || edit.first) && el("#iv-vs")) { last = null; return true; }  // 선을 긋는 중에는 다음 번에
    var j = JSON.stringify(D || null), keep = j === last && !!el("#iv-vs");
    last = j; return keep;
  }
  if (root.document) {
    root.document.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-vs-tab],[data-vs-pick],[data-vs-stock],[data-vc-step],[data-vc-src],[data-vc-range],[data-vc-line],[data-vc-do]"), v; if (!b) return;
      if ((v = b.getAttribute("data-vs-tab"))) { if (v !== cur) st.pick = null; cur = v; redo('[data-vs-tab="' + v + '"]'); }
      else if ((v = b.getAttribute("data-vs-stock"))) { st.pick = null; st.stock = st.stock === v ? null : v; redo('[data-vs-stock="' + v + '"]'); }
      else if ((v = b.getAttribute("data-vc-range"))) { if (st.tf) st.r[st.tf] = +v; else st.range = +v; st.view = null; save(); paint(); }
      else if ((v = b.getAttribute("data-vc-step"))) { if (+v !== st.tf) step(+v); }
      else if ((v = b.getAttribute("data-vc-src"))) step(st.tf, v);
      else if ((v = b.getAttribute("data-vc-line"))) { st.hide[v] = !st.hide[v]; save(); b.setAttribute("aria-pressed", !st.hide[v]); paint(); }
      else if ((v = b.getAttribute("data-vc-do"))) act(v);
      else { edit = { sym: edit.sym }; if (G) { tools(); redraw(); } pick(b.getAttribute("data-vs-pick")); }
    });
    root.document.addEventListener("wheel", wheel, { passive: false });
    ["gesturestart", "gesturechange", "gestureend"].forEach(function (t) { root.document.addEventListener(t, gesture, { passive: false }); });
    root.document.addEventListener("pointerdown", press);
    root.document.addEventListener("pointermove", move);
    root.document.addEventListener("pointerup", lift);
    root.document.addEventListener("pointercancel", function () { if (edit.drag) { el(".vc-svg").classList.remove("vc-grab"); if (edit.drag.was) LINES[src()] = edit.drag.was; edit = { sym: edit.sym, sel: edit.drag.was ? edit.sel : null }; tools(); why(); redraw(); } });
    root.document.addEventListener("pointermove", function (e) {
      var s = G && e.target.closest && e.target.closest(".vc-svg");
      if (!s) { hover = null; if (G && G.i != null && !(root.document.activeElement && root.document.activeElement.classList.contains("vc-svg"))) point(null); return; }
      var r = s.getBoundingClientRect(); hover = { x: e.clientX - r.left, y: Math.max(16, Math.min(G.bottom, e.clientY - r.top)) };
      if (!(edit.drag && edit.drag.pan)) point(G.at(hover.x), hover.y);
    });
    root.document.addEventListener("keydown", function (e) {
      if (!G || !el(".vc-svg") || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || el("#nm")) return;
      var size = { "+": "in", "=": "in", "-": "out", "_": "out" }[e.key], app = KIT.native && e.metaKey;  // ⌘+·⌘−는 앱에서만. 브라우저에서는 화면 전체 확대라서 건드리지 않는다
      if ((size || e.key === "0") && !e.altKey && !e.ctrlKey && (!e.metaKey || app)) { e.preventDefault(); if (size) act(size); else { st.view = null; paint(); } return; }
      var undo = (e.metaKey || e.ctrlKey) && !e.shiftKey && (e.key === "z" || e.key === "ㅋ");
      if (undo && (HIST[src()] || []).length) { e.preventDefault(); act("undo"); }
      else if (edit.sel && (e.key === "Delete" || e.key === "Backspace")) { e.preventDefault(); act("del"); }
      else if (e.key === "Escape" && (edit.sel || edit.tool)) { edit = { sym: edit.sym }; tools(); why(); redraw(); }
    });
    root.document.addEventListener("keydown", function (e) {
      if (!G || !e.target.classList || !e.target.classList.contains("vc-svg")) return;
      var go = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (go) {
        e.preventDefault(); hover = null;
        var to = Math.max(0, Math.min(G.n + 25, (G.i == null ? Math.min(chart().now && !st.pick ? G.n : G.n - 1, G.end) : G.i) + go)), v = st.view || G.view;
        if (to < v[0] || to + 1 > v[0] + v[1]) { st.view = root.ViewChart.fit(chart(), v[0] + go, v[1]); paint(); }  // 창 끝에 닿으면 따라 옮긴다
        point(Math.max(G.from, Math.min(G.end, to)));
      }
      else if (e.key === "Escape") point(null);
    });
    setInterval(function () {  // 보고 있는 동안만 분봉과 오늘 봉을 새로 받는다
      var b = X && el("#vs-chart"); if (!b || !b.offsetParent || root.document.visibilityState === "hidden" || edit.drag || edit.first) return;
      if (later) { var f = later; later = null; f(); }
      ask();
    }, 1000);
    var wait = 0;
    root.addEventListener("resize", function () { clearTimeout(wait); wait = setTimeout(function () { var b = el(".vc-svg"); if (G && b && b.clientWidth !== G.w) paint(); }, 120); });
  }
  root.ViewSig = { html: html, draw: draw, short: short, same: same, verdict: verdict, count: count };
  if (typeof module !== "undefined") module.exports = root.ViewSig;
})(typeof window !== "undefined" ? window : globalThis);
