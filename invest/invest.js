/* 투자 탭: 블룸버그 터미널처럼 보는 시세판 — 종합 · 국내주식 · 해외주식 · 채권·원자재
 * 데이터: scripts/market.py가 만든 window.MARKET (data/market-data.js)
 *   앱(맥): {action: "market", req, payload} → scripts/market.py --json → window.onMarketData(req, 결과)
 *           투자 탭을 보고 있는 동안 1분마다 새로 받는다(탭에 들어올 때 1분이 지났으면 바로).
 *   브라우저: data/market-data.js를 1분마다 다시 읽기만 한다(관심종목은 이 브라우저에만 저장).
 * index.html의 route()가 #invest/<all|kr|us|fx|cr>[/인포그래픽 날짜]에서 window.renderInvest(sub, 날짜)를 부른다.
 * 시황 인포그래픽은 '종합' 화면 가운데에 들어 있다(#info/날짜 주소는 #invest/all/날짜로 바뀜).
 */
(function () {
  "use strict";
  var native = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.gallery);
  var SUBS = [["all", "종합", "1"], ["kr", "국내주식", "2"], ["us", "해외주식", "3"], ["fx", "채권·원자재", "4"], ["cr", "가상자산", "5"], ["re", "부동산", "6"], ["eco", "경제지표", "7"], ["pf", "내 성과", "8"], ["sig", "신호", "9"]];
  var MKS = ["kr", "us", "fx", "cr"], MKLABEL = { kr: "국내", us: "해외", fx: "채권·원자재·환율", cr: "가상자산" };
  var infoDate = "";
  // 갱신 주기: 관리 탭 설정(data/settings.js · market_period_sec), 없으면 60초
  function periodMs() {
    var c = window.SETTINGS || {}, s = c.market_period_sec || (M && M.settings && M.settings.period_sec) || 60;
    return Math.max(30, s) * 1000;
  }
  function background() { var c = window.SETTINGS || {}; return c.market_background != null ? !!c.market_background : !!(M && M.settings && M.settings.background); }
  // 색: 다크(인포그래픽과 같은 로즈·더스크) / 라이트(갤러리 바탕 위에서 읽히는 진한 로즈·플럼). setK() 가 그릴 때마다 맞춰요
  var PAL = {
    dark:  { up: "#ff8fa3", dn: "#8f7aa8", fl: "#9c8fa6", hi: "#ffd1da", soft: "#cbbfd3", mute: "#8c7b99", ref: "#a08fae", ln2: "#4a3654",
             grid: "#33233c", ln: "#3a2742", hn: "#2c1d33", cdn: "#a48fc4", ink: "#fff", heat0: [44, 29, 51], heatUp: [214, 84, 120], heatDn: [104, 84, 158],
             cmp: ["#ff8fa3", "#7cc4ff", "#7fdcb0", "#ffc46b", "#c3a6ff", "#ff9f7a", "#9be3e0", "#f5f08b"] },
    light: { up: "#d6456b", dn: "#6a55a0", fl: "#9a8ca3", hi: "#a3264a", soft: "#6b5876", mute: "#8a7a92", ref: "#a596ad", ln2: "#ddd0d8",
             grid: "#efe7ec", ln: "#e8dfe5", hn: "#d9d0dc", cdn: "#6a55a0", ink: "#2a1a30", heat0: [158, 144, 166], heatUp: [214, 69, 107], heatDn: [96, 76, 160],
             cmp: ["#d6456b", "#2f7fd0", "#1f9a6a", "#c98a10", "#7d5bd0", "#d9663a", "#1f8f8f", "#8a8a1a"] }
  };
  var K = PAL.dark, UP, DN, FL, CMP_COL;
  function setK() {
    K = PAL[document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark"];
    UP = K.up; DN = K.dn; FL = K.fl; CMP_COL = K.cmp;
  }
  setK();
  var M = null, NAME = {}, MUL = {}, FXSET = {};
  var cur = "all", loading = false, lastTry = 0, lastErr = "", reqN = 0, pend = {};
  var LS_W = "dailyGallery.investWatch", LS_SUB = "dailyGallery.investSub";
  var localWatch = null;
  try { localWatch = JSON.parse(localStorage.getItem(LS_W) || "null"); } catch (e) {}
  try { cur = localStorage.getItem(LS_SUB) || "all"; } catch (e) {}

  // ---------------------------------------------------------------- 도우미
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function onTab() { return location.hash.indexOf("#invest") === 0; }
  function Q(s) { return M && M.quotes ? M.quotes[s] : null; }
  function cls(v) { return v > 0 ? "up" : v < 0 ? "dn" : "fl"; }
  function col(v) { return v > 0 ? UP : v < 0 ? DN : FL; }
  function fmt(v, d) { if (v == null || isNaN(v)) return "—"; return Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function decOf(sym, v) {
    var q = Q(sym), a = Math.abs(v || 0);
    if (q && q.cur === "KRW" && sym.charAt(0) !== "^" && !/=X$/.test(sym) && a >= 100) return 0;
    if (a > 0 && a < 0.01) return 8;  // 시바이누·페페 같은 아주 싼 코인
    if (a >= 1) return 2;
    if (a >= 0.1) return 4;
    return 5;
  }
  function mul(sym) { return MUL[sym] || 1; }
  function price(sym) { var q = Q(sym); if (!q || q.p == null) return "—"; var v = q.p * mul(sym); return fmt(v, decOf(sym, v)); }
  function chg(sym) {
    var q = Q(sym); if (!q || q.ch == null) return "—";
    var v = q.ch * mul(sym), d = decOf(sym, q.p * mul(sym));
    return (v > 0 ? "▲" : v < 0 ? "▼" : "") + fmt(Math.abs(v), d);
  }
  function pct(v) { if (v == null || isNaN(v)) return "—"; return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(2) + "%"; }
  function isYield(sym) { var c = (M && M.config) || {}, r = (c.rates_us || []).concat(c.rates_other || []); return r.some(function (x) { return x[0] === sym; }); }
  function bp(sym) { var q = Q(sym); if (!q || q.ch == null) return "—"; var v = Math.round(q.ch * 100); return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v) + "bp"; }
  function nm(sym) { return NAME[sym] || sym; }
  function kst(ts, withDate) {
    if (!ts) return "";
    var d = new Date(ts * 1000), o = { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false };
    if (withDate) { o.month = "2-digit"; o.day = "2-digit"; }
    try { return d.toLocaleString("ko-KR", o); } catch (e) { return d.toTimeString().slice(0, 5); }
  }
  function tzTime(tz) {
    try { return new Date().toLocaleTimeString("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }); } catch (e) { return ""; }
  }
  function vol(v) { if (v == null) return "—"; if (v >= 1e8) return (v / 1e8).toFixed(1) + "억"; if (v >= 1e4) return Math.round(v / 1e4).toLocaleString("en-US") + "만"; return String(v); }
  function marketOf(sym) {
    if (/\.(KS|KQ)$/i.test(sym) || /^\^K(S|Q)/.test(sym) || /^\d{6}$/.test(sym)) return "kr";
    if (/^KRW-/i.test(sym)) return "cr";
    if (FXSET[sym] || /(=F|=X|-USD)$/i.test(sym) || sym === "DX-Y.NYB") return "fx";
    return "us";
  }
  function toast(html) {
    var old = document.querySelector(".toast"); if (old) old.remove();
    var t = document.createElement("div"); t.className = "toast"; t.innerHTML = html;
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, 3200);
  }

  // ---------------------------------------------------------------- 한글 이름 검색 (data/market-names.js, 처음 입력할 때 한 번 읽음)
  var namesLoading = false, namesWait = [], sugFor = null, sugItems = [], sugIdx = 0, NAMEIDX = null;
  function loadNames(cb) {
    if (window.MARKET_NAMES) { if (cb) cb(); return; }
    if (cb) namesWait.push(cb);
    if (namesLoading) return;
    namesLoading = true;
    var s = document.createElement("script");
    s.src = "data/market-names.js?t=" + Math.floor(Date.now() / 3600000);
    s.onload = function () { namesLoading = false; s.remove(); var w = namesWait; namesWait = []; w.forEach(function (f) { f(); }); };
    s.onerror = function () { namesLoading = false; namesWait = []; s.remove(); };
    document.head.appendChild(s);
  }
  function nk(x) { return String(x || "").replace(/[\s·\-_/().,&]/g, "").toLowerCase(); }
  function searchNames(text, mk) {
    var rows = window.MARKET_NAMES || [], q = nk(text), out = [];
    if (!q) return out;
    if (!NAMEIDX || NAMEIDX.n !== rows.length) NAMEIDX = { n: rows.length, k: rows.map(function (r) { return nk(r[0]); }), e: rows.map(function (r) { return nk(r[3]); }), s: rows.map(function (r) { return nk(r[1].replace(/\.(KS|KQ)$/, "").replace(/^KRW-/, "")); }) };
    for (var i = 0; i < rows.length; i++) {
      var k = NAMEIDX.k[i], sc = k === q ? 0 : NAMEIDX.s[i] === q ? 0.5 : k.indexOf(q) === 0 ? 1 : NAMEIDX.s[i].indexOf(q) === 0 ? 2 : NAMEIDX.e[i].indexOf(q) === 0 ? 2.5 : k.indexOf(q) > 0 ? 3 : -1;
      if (sc >= 0) out.push([sc, rows[i]]);
    }
    out.sort(function (a, b) { return a[0] - b[0] || (a[1][2] !== mk) - (b[1][2] !== mk) || (a[1][3] === "ETF") - (b[1][3] === "ETF") || a[1][0].length - b[1][0].length; });
    var seen = {}, res = [];
    for (var j = 0; j < out.length && res.length < 8; j++) { if (seen[out[j][1][1]]) continue; seen[out[j][1][1]] = 1; res.push(out[j][1]); }
    return res;
  }
  function closeSug() { var d = document.getElementById("iv-sug"); if (d) d.remove(); sugFor = null; sugItems = []; }
  function showSug(input) {
    var v = input.value.trim();
    if (!v || /^[1-9]$/.test(v)) { closeSug(); return; }
    if (!window.MARKET_NAMES) { loadNames(function () { if (document.activeElement === input) showSug(input); }); return; }
    var mk = input.getAttribute("data-add") || (cur === "all" ? "" : cur);
    sugItems = searchNames(v, mk); sugIdx = 0; sugFor = input;
    var d = document.getElementById("iv-sug");
    if (!sugItems.length) { if (d) d.remove(); return; }
    if (!d) { d = document.createElement("div"); d.id = "iv-sug"; document.body.appendChild(d); }
    var r = input.getBoundingClientRect();
    d.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 340)) + "px";
    d.style.top = (r.bottom + 6) + "px";
    d.style.minWidth = Math.max(r.width, 300) + "px";
    paintSug();
  }
  function paintSug() {
    var d = document.getElementById("iv-sug"); if (!d) return;
    d.innerHTML = sugItems.map(function (it, i) {
      var code = it[2] === "kr" ? it[1].slice(0, 6) : it[2] === "cr" ? it[1].replace("KRW-", "") : it[1];
      var q = Q(it[1]);
      return '<div class="sg' + (i === sugIdx ? " on" : "") + '" data-pick="' + i + '"><b>' + esc(it[0]) + "</b><small>" + esc(code) + (it[3] === "ETF" ? " · ETF" : "") + "</small>" +
        (q ? '<span class="' + cls(q.chp) + '">' + pct(q.chp) + "</span>" : "") + '<em>' + esc(MKLABEL[it[2]] || "") + "</em></div>";
    }).join("") + '<div class="sgh">↑↓ 고르기 · Enter ' + (sugFor && sugFor.id === "iv-go" ? "상세 보기" : "관심종목에 넣기") + " · Esc 닫기</div>";
  }
  function moveSug(n) { if (!sugItems.length) return; sugIdx = (sugIdx + n + sugItems.length) % sugItems.length; paintSug(); }
  function pickSug(i) {
    var it = sugItems[i], input = sugFor; if (!it || !input) return;
    closeSug(); input.value = "";
    if (input.id === "iv-go") { if (Q(it[1])) openDetail(it[1]); else addWatch(it[2], it[1] + " " + it[0]); }
    else addWatch(it[2], it[1] + " " + it[0]);
  }
  document.addEventListener("input", function (e) {
    var t = e.target;
    if (!onTab() || !t || !t.closest || !t.closest("#iv") || t.tagName !== "INPUT" || !(t.id === "iv-go" || t.hasAttribute("data-add"))) return;
    showSug(t);
  });
  document.addEventListener("focusin", function (e) { var t = e.target; if (onTab() && t && t.closest && t.closest("#iv") && t.tagName === "INPUT") loadNames(); });
  document.addEventListener("mousedown", function (e) {
    var p = e.target.closest && e.target.closest("#iv-sug [data-pick]");
    if (p) { e.preventDefault(); pickSug(+p.getAttribute("data-pick")); return; }
    if (!(e.target.closest && e.target.closest("#iv-sug")) && e.target !== sugFor) closeSug();
  });
  document.addEventListener("change", function (e) { if (e.target && e.target.id === "iv-info-sel") setInfoDate(e.target.value); });
  window.addEventListener("scroll", function () {  // 목록이 입력칸을 따라가게
    var d = document.getElementById("iv-sug");
    if (!d || !sugFor || !sugFor.isConnected) return;
    var r = sugFor.getBoundingClientRect();
    d.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 340)) + "px"; d.style.top = (r.bottom + 6) + "px";
  }, { passive: true });

  // ---------------------------------------------------------------- 가상자산 (업비트)
  function tvFmt(v) { if (v == null) return "—"; if (v >= 1e12) return (v / 1e12).toFixed(2) + "조"; if (v >= 1e8) return Math.round(v / 1e8).toLocaleString("en-US") + "억"; return Math.round(v / 1e4).toLocaleString("en-US") + "만"; }
  // 가상자산 히트맵 기준: 시가총액(기본) / 거래대금 — 이 브라우저에 기억
  var hmBy = "mcap";
  try { hmBy = localStorage.getItem("dailyGallery.cryptoHm") || "mcap"; } catch (e) {}
  function viewCR() {
    var C = (M && M.crypto) || {}, top = (C.top || []).filter(Q), topM = (C.top_mcap || []).filter(Q);
    var by = hmBy === "mcap" && topM.length ? "mcap" : "tv";
    var list = by === "mcap" ? topM : top;
    // 칸 넓이는 제곱근으로 줄임(비트코인 하나가 화면을 다 덮지 않게)
    var basket = list.map(function (s) { var q = Q(s); return [s, nm(s), (by === "mcap" ? "시가총액 상위 " : "24시간 거래대금 상위 ") + list.length, Math.pow((by === "mcap" ? q.mcap : q.tv) || 1, 0.5)]; });
    var hmEx = '<span class="seg">' + [["mcap", "시가총액"], ["tv", "거래대금"]].map(function (o) {
      return '<button data-hm-by="' + o[0] + '" class="' + (by === o[0] ? "on" : "") + '"' + (o[0] === "mcap" && !topM.length ? ' disabled title="시가총액을 아직 못 받았어요(CoinGecko)"' : "") + ">" + o[1] + "</button>";
    }).join("") + "</span>" + legend();
    var kim = (C.kimchi || []).length ? '<table class="q"><tr><th>코인</th><th>업비트(원)</th><th>해외(USDT)</th><th>프리미엄</th></tr>' + C.kimchi.map(function (k) {
      return '<tr data-sym="' + esc(k.s) + '"><td class="nmc">' + esc(k.n) + '</td><td class="n">' + fmt(k.krw, k.krw >= 100 ? 0 : 2) + '</td><td class="n">' + (k.s === "KRW-USDT" ? "환율 " + fmt(C.usdkrw, 1) : fmt(k.usd, k.usd >= 100 ? 2 : 4)) +
        '</td><td class="n"><span class="chp ' + cls(k.prem) + '">' + pct(k.prem) + "</span></td></tr>";
    }).join("") + '</table><div class="ivnote" style="padding:6px 10px 0">업비트 원화 가격 ÷ (업비트 USDT 마켓 가격 × 원/달러 환율) − 1. 테더는 원/달러 환율과 비교.</div>'
      : '<div class="empty-s">김치 프리미엄을 계산하지 못했어요 (원/달러 환율 필요)</div>';
    var t = (C.up || 0) + (C.flat || 0) + (C.down || 0) || 1;
    var brd = C.count ? '<div class="ivnote" style="padding:0">업비트 원화 마켓 ' + C.count + "개 · 상승 <b class=\"up\">" + C.up + "</b> · 보합 " + C.flat + " · 하락 <b class=\"dn\">" + C.down + "</b> · 24시간 거래대금 " + tvFmt(C.tv_total) + (C.mcap_total ? " · 시가총액 합계 " + tvFmt(C.mcap_total) : "") + "</div>" +
      '<div class="breadth"><div style="width:' + (C.up / t * 100) + "%;background:" + UP + '">' + (C.up ? "▲" + C.up : "") + '</div><div style="width:' + (C.flat / t * 100) + '%;background:' + K.ln2 + '"></div><div style="width:' + (C.down / t * 100) + "%;background:" + DN + '">' + (C.down ? "▼" + C.down : "") + "</div></div>" : "";
    var mvt = function (arr) { return '<table class="q">' + (arr || []).slice(0, 5).map(function (x) { return '<tr data-sym="' + esc(x[0]) + '"><td class="nmc">' + esc(x[1]) + '</td><td class="n ' + cls(x[2]) + '">' + pct(x[2]) + "</td></tr>"; }).join("") + "</table>"; };
    var mov = '<div class="mv"><div><h4>상승 상위</h4>' + mvt(C.gainers) + "</div><div><h4>하락 상위</h4>" + mvt(C.losers) + '</div></div><div class="ivnote" style="padding:6px 10px 0">거래대금 상위 100개 중 · 등락은 오늘 09시 기준</div>';
    var vol = '<table class="q"><tr><th>#</th><th style="text-align:left">코인</th><th>현재가</th><th>등락률</th><th>시가총액</th><th>24h 거래대금</th></tr>' + list.slice(0, 15).map(function (s, i) {
      var q = Q(s); return '<tr data-sym="' + esc(s) + '"><td class="n" style="color:' + K.mute + '">' + (i + 1) + '</td><td class="nmc" style="text-align:left">' + esc(nm(s)) + "<small>" + esc(s.replace("KRW-", "")) + '</small></td><td class="n">' + price(s) +
        '</td><td class="n"><span class="chp ' + cls(q.chp) + '">' + pct(q.chp) + '</span></td><td class="n">' + (q.mcap ? tvFmt(q.mcap) : "—") + '</td><td class="n">' + tvFmt(q.tv) + "</td></tr>";
    }).join("") + "</table>";
    return '<div class="grid">' + cfg("crypto").map(function (x) { return '<div class="c3">' + indexCard(x[0], 320, 130) + "</div>"; }).join("") +
      (basket.length ? panel("HMAP", "가상자산 히트맵 · 칸 크기 = " + (by === "mcap" ? "시가총액" : "24시간 거래대금") + " (제곱근)", heatmap(basket, "cr"), { cls: "c8 hmp", np: true, ex: hmEx }) : panel("HMAP", "업비트 히트맵", '<div class="empty-s">업비트 시세를 아직 받지 못했어요</div>', { cls: "c8" })) +
      '<div class="c4 stack">' + panel("KIMP", "김치 프리미엄", kim, { np: true }) + panel("BRD", "업비트 전체 상승·하락", brd || '<div class="empty-s">—</div>') + panel("MOV", "등락 상위", mov) + "</div>" +
      watchPanel(["cr"], "c7") + panel("VOL", (by === "mcap" ? "시가총액" : "거래대금") + " 상위", vol, { cls: "c5", np: true, ex: by === "mcap" ? "시총 = CoinGecko 유통량 × 업비트 가격" : "업비트 원화" }) +
      sigPanel(["cr"], "c12") + newsPanel("cr", 12, "NWS", "가상자산 뉴스", "c12") + "</div>";
  }

  // ---------------------------------------------------------------- 부동산 (아파트 실거래가 · 관심단지 · 지수) — scripts/realestate.py
  var reArm = "";  // 빼기 버튼을 한 번 누른 상태 ("reg:코드" / "cx:키")
  var reView = "deal";  // 부동산 하위 화면: deal(실거래가) | move(갈아타기 계산, movecalc.js)
  try { if (localStorage.getItem("dailyGallery.reView") === "move") reView = "move"; } catch (e) {}
  var RE = window.REALESTATE || null, reLoading = false, reChecking = false, reErr = "", reSig = null, reSel = "", reTried = 0;
  // 평형 필터: 흔히 말하는 'n평형'(공급면적)은 전용면적 × 약 1.32 ÷ 3.3058로 어림 (단지마다 조금씩 다름)
  var rePy = 0;  // 0 = 전체, 20 = 20평대 이하, 30, 40, 50 = 50평대 이상
  try { rePy = +localStorage.getItem("dailyGallery.rePy") || 0; } catch (e) {}
  function pyeong(area) { return Math.round(area * 1.32 / 3.3058); }
  function pyBand(area) { var p = pyeong(area); return p < 30 ? 20 : p < 40 ? 30 : p < 50 ? 40 : 50; }
  function pyOk(area) { return !rePy || pyBand(area) === rePy; }
  var PYS = [[0, "전체"], [20, "20평대 이하"], [30, "30평대"], [40, "40평대"], [50, "50평대 이상"]];
  function won(v) {  // 만원 → '12억 3,000' (짧게: 12.3억)
    if (v == null) return "—";
    var e = Math.floor(v / 10000), r = v % 10000;
    return e ? e + "억" + (r ? " " + r.toLocaleString("en-US") : "") : r.toLocaleString("en-US") + "만";
  }
  function wonS(v) { return v == null ? "—" : v >= 10000 ? (v / 10000).toFixed(v >= 100000 ? 1 : 2).replace(/\.?0+$/, "") + "억" : v.toLocaleString("en-US") + "만"; }
  function md(ymd) { return ymd ? (+ymd.slice(5, 7)) + "." + (+ymd.slice(8, 10)) : ""; }
  function yymd(ymd) { return ymd ? ymd.slice(2, 4) + "." + ymd.slice(5, 7) + "." + ymd.slice(8, 10) : ""; }
  // quiet: 화면은 저장해 둔 것 그대로 두고 뒤에서 확인만 (DB에서 읽고, 주기가 지났을 때만 국토부에 물음)
  function reCall(payload, cb, quiet) {
    if (!native) { if (cb) cb({ ok: false, error: "부동산 자료는 맥 앱에서 받아요" }); return; }
    if (quiet) reChecking = true; else reLoading = true;
    if (cur === "re" && onTab()) render();
    post(Object.assign({ op: "re" }, payload), function (res) {
      reLoading = false; reChecking = false;
      if (res && res.ok && res.data) { RE = res.data; if (res.data.sigungu) reSig = res.data.sigungu; reErr = ""; }
      else reErr = (res && res.error) || "부동산 자료를 받지 못했어요";
      if (cb) cb(res);
      if (cur === "re" && onTab()) render();
    });
  }
  function reLoad() {
    reTried = Date.now();
    var check = function () { if (native) reCall({ sub: "view", with_sigungu: !reSig }, null, true); };
    if (RE) { check(); return; }
    // 처음 열 때: 마지막으로 저장해 둔 화면 자료(data/realestate-data.js)를 바로 보여 주고, 그 뒤에 확인
    var sc = document.createElement("script");
    sc.src = "data/realestate-data.js?t=" + Date.now();
    sc.onload = function () { RE = window.REALESTATE || RE; sc.remove(); if (cur === "re" && onTab()) render(); check(); };
    sc.onerror = function () { sc.remove(); check(); };
    document.head.appendChild(sc);
  }
  function sigName(code) {
    var r = (reSig || []).filter(function (x) { return x[0] === code; })[0];
    if (r) return r[1].replace(/(특별|광역|특별자치)?(시|도)$/, "") + " " + r[2];
    var g = ((RE && RE.regions) || []).filter(function (x) { return x.lawd === code; })[0];
    return g ? g.name : code;
  }
  function deltaHtml(d) {
    if (d.prev == null || d.cancel) return "";
    var diff = d.price - d.prev, p = diff / d.prev * 100;
    return '<span class="' + cls(diff) + '">' + (diff > 0 ? "▲" : diff < 0 ? "▼" : "") + wonS(Math.abs(diff)) + " (" + pct(p) + ")</span>";
  }
  function dealRow(d) {
    var badges = (d.high ? '<span class="rb hi">신고가</span>' : "") + (d.cancel ? '<span class="rb cx">해제</span>' : "") + (d.how === "직거래" ? '<span class="rb">직거래</span>' : "") + (d.new ? '<span class="rb nw">NEW</span>' : "");
    return '<tr data-re-apt="' + esc(d.lawd + "|" + (d.seq || d.apt)) + '"' + (d.cancel ? ' class="stale"' : "") + '><td class="nmc">' + esc(d.apt) + "<small>" + esc(d.region.split(" ").slice(-1)[0] + " " + d.umd) + "</small>" + badges + "</td>" +
      '<td class="n">' + d.area.toFixed(0) + "㎡<small> " + pyeong(d.area) + "평형</small></td>" +
      '<td class="n">' + d.floor + "층</td>" +
      '<td class="n"><b>' + won(d.price) + "</b></td>" +
      '<td class="n">' + deltaHtml(d) + "</td>" +
      '<td class="n">' + yymd(d.ymd) + "</td></tr>";
  }
  function reTrendSvg(tr, W, H) {
    if (!tr || tr.length < 2) return '<div class="empty-s">추이를 그릴 거래가 아직 적어요</div>';
    var n = tr.length, L = 4, R = 70, T = 8, B = 18;
    var pv = tr.map(function (x) { return x[2]; }), cnt = tr.map(function (x) { return x[1]; });
    var lo = Math.min.apply(null, pv), hi = Math.max.apply(null, pv), pad = (hi - lo) * .15 || hi * .02 || 1; lo -= pad; hi += pad;
    var cmax = Math.max.apply(null, cnt) || 1, slot = (W - L - R) / n;
    var X = function (i) { return L + slot * i + slot / 2; }, Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); };
    var bars = cnt.map(function (c, i) { var h = (H - T - B) * .45 * c / cmax; return '<rect x="' + (X(i) - slot * .3).toFixed(1) + '" y="' + (H - B - h).toFixed(1) + '" width="' + (slot * .6).toFixed(1) + '" height="' + h.toFixed(1) + '" fill="' + K.ln2 + '"><title>' + esc(tr[i][0] + " · 거래 " + c + "건") + "</title></rect>"; }).join("");
    var line = '<polyline fill="none" stroke="' + K.up + '" stroke-width="1.8" points="' + pv.map(function (v, i) { return X(i).toFixed(1) + "," + Y(v).toFixed(1); }).join(" ") + '"/>';
    var dots = pv.map(function (v, i) { return '<circle cx="' + X(i).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="2.2" fill="' + K.up + '"><title>' + esc(tr[i][0] + " · 평당 중위 " + wonS(Math.round(v))) + "</title></circle>"; }).join("");
    var lab = '<text x="' + (W - R + 6) + '" y="' + (Y(pv[n - 1]) + 4).toFixed(1) + '" fill="' + K.hi + '" font-size="11" font-weight="700">' + esc(wonS(Math.round(pv[n - 1]))) + "</text>" +
      '<text x="' + L + '" y="' + (H - 4) + '" fill="' + K.mute + '" font-size="10">' + esc(tr[0][0].replace("-", ".")) + '</text><text x="' + (W - R) + '" y="' + (H - 4) + '" fill="' + K.mute + '" font-size="10" text-anchor="end">' + esc(tr[n - 1][0].replace("-", ".")) + "</text>";
    return '<svg viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, sans-serif">' + bars + line + dots + lab + "</svg>";
  }
  function rebSvg(arr, W, H) {
    if (!arr || arr.length < 2) return "";
    var v = arr.map(function (x) { return x[1]; }), lo = Math.min.apply(null, v), hi = Math.max.apply(null, v), n = v.length;
    if (hi === lo) { hi += .1; lo -= .1; }
    var X = function (i) { return 2 + i / (n - 1) * (W - 4); }, Y = function (x) { return 2 + (hi - x) / (hi - lo) * (H - 4); };
    return '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" width="100%" height="' + H + '"><polyline fill="none" stroke="' + col(v[n - 1] - v[0]) + '" stroke-width="1.5" points="' + v.map(function (x, i) { return X(i).toFixed(1) + "," + Y(x).toFixed(1); }).join(" ") + '"/></svg>';
  }
  function cxSpark(t, W, H) {
    var d = (t.deals || []).filter(function (x) { return !x[4]; });
    if (d.length < 2) return "";
    var v = d.map(function (x) { return x[1]; }), lo = Math.min.apply(null, v), hi = Math.max.apply(null, v), n = v.length;
    if (hi === lo) { hi += 1; lo -= 1; }
    var X = function (i) { return 2 + i / (n - 1) * (W - 4); }, Y = function (x) { return 3 + (hi - x) / (hi - lo) * (H - 6); };
    return '<svg viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '"><polyline fill="none" stroke="' + K.up + '" stroke-width="1.3" points="' + v.map(function (x, i) { return X(i).toFixed(1) + "," + Y(x).toFixed(1); }).join(" ") + '"/></svg>';
  }
  // 매물·호가: 공식 공개 API가 없어 앱 안에는 못 싣고, 네이버 부동산 단지 검색을 브라우저로 연다
  function listingUrl(cx) { return "https://m.land.naver.com/search/result/" + encodeURIComponent(((cx.region || "").split(" ").slice(-1)[0] + " " + (cx.umd || "") + " " + (cx.name || cx.apt || "")).replace(/\s+/g, " ").trim()); }
  function cxCard(cx) {
    var rows = (cx.types || []).filter(function (t) { return pyOk(t.area); }).map(function (t) {
      var last = t.last, hi = t.high, j = t.jeonse;
      return "<tr><td class=\"nmc\">" + t.type + "㎡<small>" + pyeong(t.area) + "평형</small>" + cxSpark(t, 70, 18) + "</td>" +
        '<td class="n">' + (last ? "<b>" + won(last[1]) + "</b><small> " + yymd(last[0]) + " · " + last[2] + "층</small>" : "—") + "</td>" +
        '<td class="n">' + (hi ? won(hi[1]) + "<small> " + yymd(hi[0]) + "</small>" : "—") + "</td>" +
        '<td class="n">' + (t.n_year || 0) + "건</td>" +
        '<td class="n">' + (j ? won(j[1]) + "<small> " + yymd(j[0]) + "</small>" : "—") + "</td>" +
        '<td class="n">' + (t.ratio != null ? t.ratio + "%" : "—") + "</td></tr>";
    }).join("");
    return '<div class="re-cx" data-re-apt="' + esc(cx.lawd + "|" + (cx.seq || cx.name)) + '"><div class="re-cxh"><b>' + esc(cx.name) + "</b><small>" + esc(cx.region + " " + (cx.umd || "")) + (cx.built ? " · " + cx.built + "년" : "") + " · 거래 " + cx.n + "건</small>" +
      '<a class="re-ln" href="' + esc(listingUrl(cx)) + '" target="_blank" rel="noopener" title="네이버 부동산에서 이 단지 매물·호가 보기">매물·호가 ↗</a>' +
      '<button class="re-x' + (reArm === "cx:" + cx.lawd + "|" + (cx.seq || cx.name) ? " armed" : "") + '" data-re-cx-del="' + esc(cx.lawd + "|" + (cx.seq || cx.name)) + '" title="관심단지에서 빼기">' + (reArm === "cx:" + cx.lawd + "|" + (cx.seq || cx.name) ? "한 번 더 누르면 빼요" : "✕") + "</button></div>" +
      (rows ? '<table class="q re-t"><thead><tr><th>타입(전용)</th><th>최근 거래</th><th>최고가</th><th>1년</th><th>전세 최근</th><th>전세가율</th></tr></thead><tbody>' + rows + "</tbody></table>"
        : '<div class="empty-s">' + ((cx.types || []).length ? "이 평형대 거래가 없어요" : "이 단지의 거래를 아직 못 받았어요") + "</div>") + "</div>";
  }
  // ---------------------------------------------------------------- 관심단지 가격 비교 (월별 중위 거래가)
  var reCmp = "price";  // price(금액) | rate(시작=100)
  try { reCmp = localStorage.getItem("dailyGallery.reCmp") || "price"; } catch (e) {}
  function cmpSeries(R) {
    // 단지마다: 평형 필터 안에서 최근 1년 거래가 가장 많은 타입 하나
    return (R.complexes || []).map(function (cx, i) {
      var ts = (cx.types || []).filter(function (t) { return pyOk(t.area) && (t.monthly || []).length; });
      if (!ts.length) return null;
      var t = ts.slice().sort(function (a, b) { return (b.n_year - a.n_year) || ((b.monthly || []).length - (a.monthly || []).length); })[0];
      return { name: cx.name, key: cx.lawd + "|" + (cx.seq || cx.name), type: t.type, py: pyeong(t.area), m: t.monthly, last: t.last, high: t.high, n: t.n_year, color: CMP_COL[i % CMP_COL.length] };
    }).filter(Boolean);
  }
  function monthAgo(m, k) { var y = +m.slice(0, 4), mo = +m.slice(5, 7) - k; while (mo < 1) { mo += 12; y--; } return y + "-" + String(mo).padStart(2, "0"); }
  function chgSince(s, k) {  // 마지막 달 중위가 ↔ k개월 전(그 달 또는 그 전 가장 가까운 달) 중위가
    var m = s.m, a = m[m.length - 1], tgt = monthAgo(a[0], k), b = null;
    for (var i = m.length - 1; i >= 0; i--) if (m[i][0] <= tgt) { b = m[i]; break; }
    if (!b && m.length > 1 && m[0][0] <= monthAgo(a[0], k - 1)) b = m[0];  // 받아 둔 기간이 한 달 모자라면 첫 달로
    return b ? (a[1] - b[1]) / b[1] * 100 : null;
  }
  function cmpChart(ser, W, H) {
    var months = {};
    ser.forEach(function (s) { s.m.forEach(function (x) { months[x[0]] = 1; }); });
    var ms = Object.keys(months).sort();
    if (ms.length < 2) return '<div class="empty-s">비교할 달이 아직 적어요</div>';
    var rate = reCmp === "rate";
    var val = function (s, x) { return rate ? x[1] / s.m[0][1] * 100 : x[1]; };
    var all = [];
    ser.forEach(function (s) { s.m.forEach(function (x) { all.push(val(s, x)); }); });
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), pad = (hi - lo) * .08 || hi * .02 || 1; lo -= pad; hi += pad;
    var L = 6, R = 64, T = 10, B = 20, n = ms.length;
    var X = function (m) { return L + ms.indexOf(m) / (n - 1) * (W - L - R); }, Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); };
    var g = "";
    for (var k = 0; k <= 4; k++) { var v = lo + (hi - lo) * k / 4, y = Y(v); g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '" stroke="' + K.grid + '"/><text x="' + (W - R + 6) + '" y="' + (y + 4).toFixed(1) + '" fill="' + K.mute + '" font-size="10">' + esc(rate ? v.toFixed(0) : wonS(Math.round(v / 100) * 100)) + "</text>"; }
    if (rate) g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(100).toFixed(1) + '" y2="' + Y(100).toFixed(1) + '" stroke="' + K.ref + '" stroke-dasharray="3 3"/>';
    var lines = ser.map(function (s) {
      var pts = s.m.map(function (x) { return X(x[0]).toFixed(1) + "," + Y(val(s, x)).toFixed(1); });
      return '<polyline fill="none" stroke="' + s.color + '" stroke-width="2" stroke-linejoin="round" points="' + pts.join(" ") + '"/>' +
        s.m.map(function (x) { return '<circle cx="' + X(x[0]).toFixed(1) + '" cy="' + Y(val(s, x)).toFixed(1) + '" r="2.6" fill="' + s.color + '"><title>' + esc(s.name + " " + s.type + "㎡ · " + x[0] + " · 중위 " + won(x[1]) + " (" + x[2] + "건)") + "</title></circle>"; }).join("");
    }).join("");
    var ticks = ms.filter(function (m, i) { return i === 0 || i === n - 1 || i % Math.ceil(n / 6) === 0; }).map(function (m) {
      var an = m === ms[0] ? "start" : m === ms[n - 1] ? "end" : "middle";
      return '<text x="' + X(m).toFixed(1) + '" y="' + (H - 5) + '" fill="' + K.mute + '" font-size="10" text-anchor="' + an + '">' + esc(m.slice(2).replace("-", ".")) + "</text>";
    }).join("");
    return '<svg class="re-cmp-svg" viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, sans-serif">' + g + ticks + lines + "</svg>";
  }
  function cmpPanel(R) {
    var ser = cmpSeries(R);
    if (!ser.length) return '<div class="empty-s">' + ((R.complexes || []).length ? "이 평형대에 비교할 거래가 없어요" : "관심단지를 두 곳 이상 넣으면 가격 흐름을 나란히 비교해요") + "</div>";
    var tog = '<div class="re-cmp-tog seg">' + [["price", "가격"], ["rate", "상승률 (첫 달=100)"]].map(function (o) { return '<button data-re-cmp="' + o[0] + '" class="' + (reCmp === o[0] ? "on" : "") + '">' + o[1] + "</button>"; }).join("") + "</div>";
    var rows = ser.map(function (s) {
      var a = s.m[s.m.length - 1], c3 = chgSince(s, 3), c6 = chgSince(s, 6), c12 = chgSince(s, 12);
      var fromHigh = s.high && s.last ? (s.last[1] - s.high[1]) / s.high[1] * 100 : null;
      var c = function (v) { return '<td class="n"><span class="chp ' + cls(v) + '">' + (v == null ? "—" : pct(v)) + "</span></td>"; };
      return '<tr data-re-apt="' + esc(s.key) + '"><td class="nmc"><i class="re-dot" style="background:' + s.color + '"></i>' + esc(s.name) + "<small>" + s.type + "㎡ · " + s.py + "평형</small></td>" +
        '<td class="n"><b>' + won(a[1]) + "</b><small> " + esc(a[0].slice(2).replace("-", ".")) + " 중위</small></td>" +
        '<td class="n">' + (s.last ? won(s.last[1]) + "<small> " + yymd(s.last[0]) + "</small>" : "—") + "</td>" +
        c(c3) + c(c6) + c(c12) + '<td class="n">' + (fromHigh == null ? "—" : '<span class="' + cls(fromHigh) + '">' + pct(fromHigh) + "</span>") + "</td>" +
        '<td class="n">' + s.n + "건</td></tr>";
    }).join("");
    return tog + cmpChart(ser, 1280, 300) +
      '<table class="q re-cmp-t"><thead><tr><th>단지 · 비교 타입</th><th>최근 월 중위가</th><th>마지막 거래</th><th>3개월</th><th>6개월</th><th>1년</th><th>기간 최고가 대비</th><th>1년 거래</th></tr></thead><tbody>' + rows + "</tbody></table>" +
      '<div class="ivnote">단지마다 위 평형 필터 안에서 최근 1년 거래가 가장 많은 타입 하나를 골라, 달마다 거래가의 중간값(해제 뺌)으로 비교해요. 거래가 없는 달은 건너뛰어 이어 그려요. 변화율은 마지막 거래 달 중위가 ↔ 3·6·12개월 전 달(없으면 그 전 가장 가까운 달). 기간 최고가 대비 = 마지막 거래 ÷ 받아 둔 기간의 최고 거래가.</div>';
  }
  function viewRE() {
    var tabs = '<div class="mv-tabs"><span class="seg">' + [["deal", "실거래가"], ["move", "갈아타기 계산"]].map(function (o) { return '<button data-re-view="' + o[0] + '" class="' + (reView === o[0] ? "on" : "") + '">' + o[1] + "</button>"; }).join("") + "</span></div>";
    if (reView === "move" && window.MoveCalc) return tabs + window.MoveCalc.html();
    var R = RE || {}, w = R.watch || { regions: [], complexes: [] };
    var status = reLoading ? '<span class="re-spin"></span>국토부에서 받는 중…' :
      (R.refreshed_at ? "국토부 수신 " + kst(R.refreshed_at, true) + (R.next_at ? " · 다음 " + kst(R.next_at) : "") : "") +
      (R.db_count != null ? " · DB " + R.db_count.toLocaleString() + "건" : "") + (R.fetched ? " · 방금 새로 받음" : "") +
      (reChecking ? ' · <span class="re-spin"></span>확인 중' : "");
    var keyMsg = !R.key && RE ? '<div class="re-warn">공공데이터포털 인증키가 없어요. <code>keys.env</code>에 <code>DATA_GO_KR_KEY=…</code>를 넣으면 실거래가를 받아요(아래 안내).</div>' : "";
    var errs = (R.errors || []).filter(function (e) { return e.indexOf("키가 없어요") < 0; });
    var regs = w.regions.map(function (c) {
      var r = (R.regions || []).filter(function (x) { return x.lawd === c; })[0];
      return '<span class="re-chip' + (reSel === c ? " on" : "") + '" data-re-sel="' + c + '">' + esc(r ? r.name : sigName(c)) + (r ? "<small>" + r.count + "</small>" : "") + '<i data-re-reg-del="' + c + '" title="빼기"' + (reArm === "reg:" + c ? ' class="armed">빼기?' : ">✕") + "</i></span>";
    }).join("");
    var sigOpts = (reSig || []).map(function (x) { return '<option value="' + esc(x[1].replace(/(특별|광역|특별자치)?(시|도)$/, "") + " " + x[2]) + '">'; }).join("");
    var sel = reSel && w.regions.indexOf(reSel) >= 0 ? reSel : w.regions[0] || "";
    var apts = (R.apts && R.apts[sel]) || [];
    var aptOpts = apts.map(function (a) { return '<option value="' + esc(a.name + (a.umd ? " (" + a.umd + ")" : "")) + '">'; }).join("");
    var regPanel = '<div class="re-regs">' + (regs || '<span class="empty-s">관심 지역(시군구)을 넣으면 그 지역 아파트 실거래가를 받아요</span>') + "</div>" +
      '<div class="re-add"><input id="iv-re-reg" list="iv-re-sig" placeholder="지역 추가 · 예: 강남구, 분당구, 해운대구" autocomplete="off"><datalist id="iv-re-sig">' + sigOpts + "</datalist></div>" +
      (w.regions.length ? '<div class="re-add"><input id="iv-re-apt" list="iv-re-apts" placeholder="' + esc((sel ? sigName(sel).split(" ").slice(-1)[0] + " " : "") + "관심단지 추가 · 단지 이름") + '" autocomplete="off"><datalist id="iv-re-apts">' + aptOpts + "</datalist></div>" : "") +
      '<div class="re-meta">' + status + (native ? ' <button class="re-btn" data-re-refresh' + (reLoading ? " disabled" : "") + ">↻ 다시 받기</button>" : "") + "</div>" +
      (reErr ? '<div class="re-warn">' + esc(reErr) + "</div>" : "") + (errs.length ? '<div class="re-warn">못 받은 것 · ' + esc(errs.slice(0, 3).join(" · ")) + "</div>" : "");
    var newList = ((R.new || []).length ? R.new : (R.recent || [])).filter(function (d) { return pyOk(d.area); });
    var newTitle = (R.new || []).length ? "관심단지 · 오늘 올라온 실거래" : "관심단지 · 최근 실거래 (계약일 순)";
    var dealTbl = newList.length ? '<table class="q re-deals"><thead><tr><th>단지</th><th>전용</th><th>층</th><th>거래가</th><th>직전 거래 대비</th><th>계약일</th></tr></thead><tbody>' + newList.slice(0, 40).map(dealRow).join("") + "</tbody></table>"
      : '<div class="empty-s">' + (!w.regions.length ? "왼쪽에서 관심 지역을 먼저 넣어 주세요" : !w.complexes.length ? "왼쪽 '관심단지 추가'에 단지 이름을 넣으면 그 단지 실거래만 여기 보여 줘요" : reLoading ? "실거래가를 받는 중이에요…" : "관심단지의 거래를 아직 못 받았어요") + "</div>";
    var cxs = (R.complexes || []).length ? '<div class="re-cxs">' + R.complexes.map(cxCard).join("") + "</div>"
      : '<div class="empty-s">관심 지역을 넣은 뒤 \'관심단지 추가\' 칸에 단지 이름을 넣어 주세요. 그 지역에서 최근 1년 거래된 단지가 후보로 떠요.</div>';
    var idx = (R.regions || []).length ? '<div class="re-idx">' + R.regions.map(function (r) {
      var t = r.trend || [], a = t[t.length - 1], b = t[t.length - 2];
      var ch = a && b ? (a[2] - b[2]) / b[2] * 100 : null;
      return '<div class="re-ix"><div class="re-ixh"><b>' + esc(r.name) + "</b>" + (a ? '<span>평당 ' + wonS(Math.round(a[2])) + ' <i class="' + cls(ch) + '">' + pct(ch) + "</i> · " + a[1] + "건</span>" : "") + "</div>" + reTrendSvg(t, 380, 120) + "</div>";
    }).join("") + "</div>" : '<div class="empty-s">관심 지역을 넣으면 월별 평당 중위가격과 거래량을 그려요</div>';
    var reb = R.reb && R.reb.series ? '<table class="q"><tbody>' + Object.keys(R.reb.series).map(function (k) {
      var arr = R.reb.series[k], a = arr[arr.length - 1], b = arr[arr.length - 2];
      var ch = a && b ? (a[1] - b[1]) / b[1] * 100 : null;
      return '<tr><td class="nmc">' + esc(k) + '</td><td class="n">' + (a ? a[1].toFixed(2) : "—") + '</td><td class="n"><span class="chp ' + cls(ch) + '">' + pct(ch) + '</span></td><td class="sp">' + rebSvg(arr, 110, 26) + "</td></tr>";
    }).join("") + "</tbody></table>" + '<div class="ivnote">' + esc(R.reb.src) + " · 주간 아파트 매매가격지수 · 기준 " + esc((Object.values(R.reb.series)[0] || []).slice(-1).map(function (x) { return x[0]; })[0] || "") + "</div>"
      : '<div class="empty-s">' + (R.reb_key ? "부동산원 지수를 받지 못했어요" : "한국부동산원 R-ONE 인증키(<code>REB_KEY</code>)를 넣으면 주간 아파트 매매가격지수(전국·수도권·서울)를 보여 줘요") + "</div>";
    var pyBar = '<div class="re-pybar"><span>평형</span>' + PYS.map(function (o) { return '<button data-re-py="' + o[0] + '" class="' + (rePy === o[0] ? "on" : "") + '">' + o[1] + "</button>"; }).join("") +
      '<small>공급면적 어림(전용 × 1.32) · 59㎡≈24평형 · 84㎡≈34평형 · 114㎡≈46평형 · 단지마다 1~2평 다를 수 있어요</small></div>';
    return tabs + pyBar + '<div class="grid">' +
      panel("REG", "관심 지역 · 단지", regPanel, { cls: "c4" }) +
      panel("NEW", newTitle, keyMsg + dealTbl, { cls: "c8", np: true, ex: "국토교통부 실거래가 · 신고가·해제 표시" }) +
      panel("CMP", "관심단지 가격 비교 · 월별 중위 거래가", cmpPanel(R), { cls: "c12", ex: "국토교통부 실거래 · 평형 필터 적용" }) +
      panel("APT", "관심단지 · 타입별 시세", cxs, { cls: "c12", np: true, ex: "최근 거래·최고가는 매매, 전세가율 = 최근 전세 ÷ 최근 매매" }) +
      panel("IDX", "지역 실거래 지수 · 평당 중위가격(선) · 거래량(막대)", idx, { cls: "c8", ex: "관심 지역 실거래로 계산, 최근 13개월" }) +
      panel("REB", "부동산원 주간 지수", reb, { cls: "c4" }) +
      "</div>" +
      '<div class="foot">부동산은 국토교통부 실거래가 공개 자료(공공데이터포털)로 관심 지역을 ' + esc(String(Math.round(((R.period_sec || 21600) / 3600)))) + "시간마다 받아요. 거래는 계약 뒤 30일 안에 신고돼서 최근 거래는 늦게 올라와요. " +
      "<b>매물·호가</b>는 공식 공개 API가 없어서(네이버 부동산·아실 등은 비공개) 앱 안에는 싣지 않고, 관심단지의 '매물·호가 ↗'로 네이버 부동산 단지 검색을 열어요. 키: 공공데이터포털에서 '국토교통부_아파트 매매 실거래가 상세 자료'와 '국토교통부_아파트 전월세 실거래가 자료' 활용신청 → 일반 인증키를 앱 폴더 <code>keys.env</code>에 <code>DATA_GO_KR_KEY=…</code>로. 부동산원 지수는 R-ONE에서 인증키를 받아 <code>REB_KEY=…</code>. 관심 지역·단지는 <code>realestate.json</code>.</div>";
  }
  function reDetail(key) {
    var R = RE || {}, p = key.split("|"), cx = (R.complexes || []).filter(function (c) { return c.lawd === p[0] && (c.seq || c.name) === p[1]; })[0];
    if (!cx) {
      var d = (R.new || []).concat(R.recent || []).filter(function (x) { return x.lawd === p[0] && (x.seq || x.apt) === p[1]; })[0];
      if (!d) return;
      reCall({ sub: "complex-add", lawd: d.lawd, seq: d.seq, name: d.apt }, function (res) { toast(res && res.ok ? esc(d.apt) + "을(를) 관심단지에 넣었어요" : "넣지 못했어요"); });
      return;
    }
    var types = (cx.types || []).filter(function (t) { return pyOk(t.area); });
    if (!types.length) types = cx.types || [];  // 이 평형대가 없으면 전체
    var body = types.map(function (t) {
      var deals = (t.deals || []).slice().reverse(), rents = (t.rents || []).slice().reverse();
      var W = 640, H = 150, all = (t.deals || []).filter(function (x) { return !x[4]; }).map(function (x) { return [x[0], x[1], "d"]; }).concat((t.rents || []).filter(function (x) { return !x[2]; }).map(function (x) { return [x[0], x[1], "j"]; }));
      var svg = "";
      if (all.length >= 2) {
        var ds = all.map(function (x) { return Date.parse(x[0]); }), v = all.map(function (x) { return x[1]; });
        var t0 = Math.min.apply(null, ds), t1 = Math.max.apply(null, ds), lo = Math.min.apply(null, v) * .95, hi = Math.max.apply(null, v) * 1.03;
        if (t1 === t0) t1 = t0 + 86400000;
        var X = function (x) { return 10 + (x - t0) / (t1 - t0) * (W - 90); }, Y = function (x) { return 8 + (hi - x) / (hi - lo) * (H - 26); };
        svg = '<svg viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, sans-serif">' + all.map(function (x, i) {
          return '<circle cx="' + X(ds[i]).toFixed(1) + '" cy="' + Y(x[1]).toFixed(1) + '" r="3.2" fill="' + (x[2] === "d" ? K.up : K.dn) + '" opacity=".85"><title>' + esc(x[0] + " · " + (x[2] === "d" ? "매매 " : "전세 ") + won(x[1])) + "</title></circle>";
        }).join("") + '<text x="' + (W - 74) + '" y="' + (Y(hi) + 10).toFixed(1) + '" fill="' + K.soft + '" font-size="10.5">' + esc(wonS(Math.round(hi / 1.03))) + '</text><text x="' + (W - 74) + '" y="' + (Y(lo) - 2).toFixed(1) + '" fill="' + K.soft + '" font-size="10.5">' + esc(wonS(Math.round(lo / .95))) + '</text>' +
          '<text x="10" y="' + (H - 4) + '" fill="' + K.mute + '" font-size="10">' + esc(yymd(all.map(function (x) { return x[0]; }).sort()[0])) + '</text><text x="' + (W - 80) + '" y="' + (H - 4) + '" fill="' + K.mute + '" font-size="10" text-anchor="end">' + esc(yymd(all.map(function (x) { return x[0]; }).sort().slice(-1)[0])) + "</text></svg>";
      }
      return '<div class="re-dt-t"><h4>' + t.type + "㎡ <small>" + pyeong(t.area) + "평형 · 1년 " + t.n_year + "건" + (t.ratio != null ? " · 전세가율 " + t.ratio + "%" : "") + "</small></h4>" + svg +
        '<div class="re-dt-cols"><table class="q"><thead><tr><th>매매</th><th>가격</th><th>층</th></tr></thead><tbody>' + deals.slice(0, 15).map(function (x) {
          return "<tr" + (x[4] ? ' class="stale"' : "") + "><td>" + yymd(x[0]) + (x[3] ? " <small>" + esc(x[3]) + "동</small>" : "") + (x[4] ? ' <span class="rb cx">해제</span>' : "") + '</td><td class="n">' + won(x[1]) + '</td><td class="n">' + x[2] + "층</td></tr>";
        }).join("") + '</tbody></table><table class="q"><thead><tr><th>전월세</th><th>보증금</th><th>월세</th></tr></thead><tbody>' + rents.slice(0, 15).map(function (x) {
          return "<tr><td>" + yymd(x[0]) + '</td><td class="n">' + won(x[1]) + '</td><td class="n">' + (x[2] ? x[2] + "만" : "전세") + "</td></tr>";
        }).join("") + "</tbody></table></div></div>";
    }).join("");
    closeDetail();
    var el = document.createElement("div");
    el.id = "iv-dt";
    el.innerHTML = '<div class="dtb re-dtb" role="dialog" aria-modal="true"><h3>' + esc(cx.name) + " <small>" + esc(cx.region + " " + (cx.umd || "") + (cx.built ? " · " + cx.built + "년 준공" : "")) + '</small><a class="re-ln" href="' + esc(listingUrl(cx)) + '" target="_blank" rel="noopener">네이버 부동산 매물·호가 ↗</a><button data-x aria-label="닫기">✕</button></h3><div class="in">' +
      (body || '<div class="empty-s">거래 자료가 없어요</div>') + '<div class="ivnote">점: 매매(장밋빛) · 전세(보라) · 해제된 거래는 흐리게 · Esc 닫기</div></div></div>';
    el.addEventListener("click", function (e) { if (e.target === el || e.target.closest("[data-x]")) closeDetail(); });
    document.body.appendChild(el);
  }
  function reAddRegion(v) {
    v = (v || "").trim(); if (!v) return;
    var hit = (reSig || []).filter(function (x) { var full = x[1].replace(/(특별|광역|특별자치)?(시|도)$/, "") + " " + x[2]; return full === v || x[2] === v || full.indexOf(v) >= 0 || x[2].replace(/\s/g, "") === v.replace(/\s/g, ""); });
    if (!hit.length) { toast("시군구를 찾지 못했어요: " + esc(v)); return; }
    if (hit.length > 1 && !hit.some(function (x) { return x[2] === v; })) { toast("여러 곳이 맞아요 — 목록에서 골라 주세요"); return; }
    var h = hit.filter(function (x) { return x[2] === v; })[0] || hit[0];
    reSel = h[0];
    reCall({ sub: "region-add", lawd: h[0] }, function (res) { if (res && res.ok) toast(esc(sigName(h[0])) + " 실거래가를 받았어요"); });
  }
  function reAddApt(v) {
    v = (v || "").trim(); if (!v) return;
    var R = RE || {}, sel = reSel && (R.watch || {}).regions.indexOf(reSel) >= 0 ? reSel : ((R.watch || {}).regions || [])[0];
    var name = v.replace(/\s*\([^)]*\)$/, ""), apts = (R.apts && R.apts[sel]) || [];
    var a = apts.filter(function (x) { return x.name === name; })[0] || apts.filter(function (x) { return x.name.indexOf(name) >= 0; })[0];
    if (!a) { toast("이 지역 최근 1년 거래에서 '" + esc(name) + "'을 못 찾았어요"); return; }
    reCall({ sub: "complex-add", lawd: sel, seq: a.seq, name: a.name }, function (res) { if (res && res.ok) toast(esc(a.name) + "을(를) 관심단지에 넣었어요"); });
  }

  function setData(d) {
    if (!d || !d.quotes) return;
    M = d; NAME = {}; MUL = {}; FXSET = {};
    if (d.alerts && window.AlertView) window.AlertView.set(d.alerts);
    var c = d.config || {};
    ["futures_kr", "eco_stocks", "indices_kr", "indices_us", "indices_global", "rates_us", "rates_other", "fx", "cmdty", "crypto", "bond_etf", "basket_kr", "basket_us"].forEach(function (k) {
      (c[k] || []).forEach(function (x) { NAME[x[0]] = x[1]; if (["rates_us", "rates_other", "fx", "cmdty", "crypto", "bond_etf"].indexOf(k) >= 0) FXSET[x[0]] = 1; });
    });
    (c.fx || []).forEach(function (x) { if (x[2] && x[2] !== 1) MUL[x[0]] = x[2]; });
    MKS.forEach(function (k) { watchList(k).forEach(function (w) { if (w.name && !NAME[w.symbol]) NAME[w.symbol] = w.name; }); });
    Object.keys(d.quotes).forEach(function (k) { var q = d.quotes[k]; if (q.src === "upbit" && q.yn && !NAME[k]) NAME[k] = q.yn; });
  }
  function lastFetch() { return M && M.fetched_at ? M.fetched_at * 1000 : 0; }
  function watchList(mk) {
    var base = (M && M.config && M.config.watch && M.config.watch[mk]) || [];
    if (!native && localWatch && localWatch[mk]) return localWatch[mk];
    return base;
  }

  // ---------------------------------------------------------------- 앱과 주고받기
  var TIMEOUT = 150 * 1000;
  function post(payload, cb) {
    var r = ++reqN; pend[r] = cb;
    try { window.webkit.messageHandlers.gallery.postMessage({ action: "market", req: r, payload: payload }); }
    catch (e) { delete pend[r]; cb({ ok: false, error: String(e) }); return; }
    // 앱이 답하지 않으면(예전 버전 앱이 떠 있는 경우 등) 멈춰 있지 않게
    setTimeout(function () {
      if (!pend[r]) return;
      delete pend[r];
      cb({ ok: false, error: "앱이 시세 요청에 답하지 않아요 — 앱을 완전히 종료(⌘Q)한 뒤 다시 열어 주세요" });
    }, TIMEOUT);
  }
  window.onMarketData = function (req, res) {
    var cb = pend[req]; delete pend[req];
    if (cb) cb(res || { ok: false });
  };
  function refresh(force) {
    if (loading) return;
    lastTry = Date.now();
    if (!native) { reloadFile(); return; }
    loading = true; paintStatus();
    post({ op: "refresh", force: !!force }, function (res) {
      loading = false;
      if (res && res.data) setData(res.data);
      lastErr = res && !res.ok ? (res.error || "시세를 받지 못했어요") : (M && M.error) || "";
      if (onTab()) render(); else paintStatus();
      if (force && res && res.cached) toast("방금 받은 시세예요 (30초 안에는 다시 받지 않아요)");
    });
  }
  function reloadFile() {
    var s = document.createElement("script");
    s.src = "data/market-data.js?t=" + Date.now();
    s.onload = function () { s.remove(); if (window.MARKET && window.MARKET !== M) { setData(window.MARKET); if (onTab()) render(); } };
    s.onerror = function () { s.remove(); };
    document.head.appendChild(s);
  }
  function addWatch(mk, raw) {
    var text = String(raw || "").trim(), parts = text.split(/\s+/), sym = (parts.shift() || ""), name = parts.join(" ");
    if (!sym) return;
    var korean = /[^\x00-\x7f]/.test(sym);
    if (korean && window.MARKET_NAMES) {  // 한글 이름 → 목록에서 가장 맞는 것
      var hit = searchNames(text, mk)[0];
      if (hit) { sym = hit[1]; mk = hit[2]; name = hit[0]; korean = false; }
    }
    if (!korean) sym = sym.toUpperCase();
    if (!korean && !/^[A-Z0-9.^=\-]{1,24}$/.test(sym)) { toast("종목코드·티커를 확인해 주세요"); return; }
    if (native) {
      toast("관심종목에 넣는 중… " + esc(name || sym));
      post({ op: "watch-add", market: mk, symbol: korean ? text : sym, name: korean ? "" : name }, function (res) {
        if (res && res.ok && res.data) {
          var a = res.data._added || { market: mk, symbol: lastAdded(mk) };
          setData(res.data); render();
          toast("관심종목에 넣었어요 · " + esc(a.name || nm(a.symbol)) + " → " + esc(MKLABEL[a.market] || "") + (a.market !== cur && cur !== "all" ? ' <a href="#invest/' + a.market + '">보기</a>' : ""));
        } else toast(esc((res && res.error) || "넣지 못했어요"));
      });
      return;
    }
    if (korean) { toast("이름 목록을 불러오는 중이에요 · 잠시 뒤 다시 넣어 주세요"); loadNames(); return; }
    if (/^\d{6}$/.test(sym)) sym += Q(sym + ".KQ") && !Q(sym + ".KS") ? ".KQ" : ".KS";
    localWatch = localWatch || { kr: watchList("kr").slice(), us: watchList("us").slice(), fx: watchList("fx").slice(), cr: watchList("cr").slice() };
    if (localWatch[mk].some(function (w) { return w.symbol === sym; })) { toast("이미 관심종목에 있어요"); return; }
    localWatch[mk] = localWatch[mk] || [];
    localWatch[mk].push({ symbol: sym, name: name || nm(sym) });
    try { localStorage.setItem(LS_W, JSON.stringify(localWatch)); } catch (e) {}
    render();
    toast("이 브라우저에만 저장했어요 · 새 종목 시세는 앱에서 받아요");
  }
  function lastAdded(mk) { var l = watchList(mk); return l.length ? l[l.length - 1].symbol : ""; }
  function removeWatch(mk, sym) {
    if (native) {
      post({ op: "watch-remove", market: mk, symbol: sym }, function (res) {
        if (res && res.ok && res.data) { setData(res.data); render(); toast("관심종목에서 뺐어요 · " + esc(nm(sym))); }
        else toast(esc((res && res.error) || "빼지 못했어요"));
      });
      return;
    }
    localWatch = localWatch || { kr: watchList("kr").slice(), us: watchList("us").slice(), fx: watchList("fx").slice(), cr: watchList("cr").slice() };
    localWatch[mk] = localWatch[mk].filter(function (w) { return w.symbol !== sym; });
    try { localStorage.setItem(LS_W, JSON.stringify(localWatch)); } catch (e) {}
    render();
  }
  function inWatch(sym) { var r = null; MKS.forEach(function (k) { if (watchList(k).some(function (w) { return w.symbol === sym; })) r = k; }); return r; }

  // ---------------------------------------------------------------- 그림
  function spark(sym, w, h, color) {
    var q = Q(sym);
    if (!q || !q.sp || q.sp.length < 2) return '<svg width="' + w + '" height="' + h + '"></svg>';
    var sp = q.sp, sx = q.sx, n = sp.length, lo = Math.min.apply(null, sp), hi = Math.max.apply(null, sp);
    if (q.pc != null) { lo = Math.min(lo, q.pc); hi = Math.max(hi, q.pc); }
    if (hi === lo) { hi += 1; lo -= 1; }
    var X = function (i) { return ((sx ? sx[i] : i / (n - 1)) * (w - 2) + 1).toFixed(1); };
    var Y = function (v) { return (h - 2 - (v - lo) / (hi - lo) * (h - 4)).toFixed(1); };
    var pts = sp.map(function (v, i) { return X(i) + "," + Y(v); }).join(" ");
    var base = q.pc != null ? '<line x1="0" x2="' + w + '" y1="' + Y(q.pc) + '" y2="' + Y(q.pc) + '" stroke="' + K.ln2 + '" stroke-dasharray="2 2" stroke-width="1"/>' : "";
    return '<svg viewBox="0 0 ' + w + " " + h + '" preserveAspectRatio="none" width="' + w + '" height="' + h + '">' + base + '<polyline fill="none" stroke="' + (color || col(q.chp)) + '" stroke-width="1.3" points="' + pts + '"/></svg>';
  }
  // 큰 일중 차트: 전일 종가 점선, 고가·저가 표시, 시간 눈금(한국시간)
  function bigChart(sym, W, H) {
    var q = Q(sym);
    if (!q || !q.sp || q.sp.length < 2) return '<svg viewBox="0 0 ' + W + " " + H + '"><text x="' + W / 2 + '" y="' + H / 2 + '" fill="' + K.mute + '" font-size="12" text-anchor="middle">차트 자료 없음</text></svg>';
    var sp = q.sp.map(function (v) { return v * mul(sym); }), sx = q.sx, n = sp.length, pc = q.pc != null ? q.pc * mul(sym) : null;
    var L = 4, R = 88, T = 10, B = 18, lo = Math.min.apply(null, sp), hi = Math.max.apply(null, sp);
    if (pc != null) { lo = Math.min(lo, pc); hi = Math.max(hi, pc); }
    var padv = (hi - lo) * 0.08 || 1; lo -= padv; hi += padv;
    var X = function (i) { return L + (sx ? sx[i] : i / (n - 1)) * (W - L - R); };
    var Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); };
    var c = col(q.chp), d = decOf(sym, sp[n - 1]);
    var pts = sp.map(function (v, i) { return X(i).toFixed(1) + "," + Y(v).toFixed(1); });
    var yb = pc != null ? Y(pc) : H - B;
    var area = '<polygon points="' + X(0).toFixed(1) + "," + yb.toFixed(1) + " " + pts.join(" ") + " " + X(n - 1).toFixed(1) + "," + yb.toFixed(1) + '" fill="' + c + '" opacity=".13"/>';
    var g = "";
    for (var k = 0; k <= 4; k++) { var yy = T + k * (H - T - B) / 4; g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + yy.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + K.grid + '"/>'; }
    var mx = sp.indexOf(Math.max.apply(null, sp)), mn = sp.indexOf(Math.min.apply(null, sp));
    // 오른쪽 눈금 글자: 고가·저가·현재가·전일 종가 (겹치면 아래로 밀기)
    var lab = [{ y: Y(sp[mx]), t: "고 " + fmt(sp[mx], d), c: K.soft }, { y: Y(sp[mn]), t: "저 " + fmt(sp[mn], d), c: K.soft },
               { y: Y(sp[n - 1]), t: fmt(sp[n - 1], d), c: c, b: 1 }];
    if (pc != null) lab.push({ y: yb, t: (q.bn || "전일") + " " + fmt(pc, d), c: K.ref });
    lab.sort(function (a, b) { return a.y - b.y; });
    for (var li = 0; li < lab.length; li++) {
      lab[li].y = Math.max(lab[li].y, T + 4, li ? lab[li - 1].y + 12 : -1e9);
    }
    var over = lab.length ? lab[lab.length - 1].y - (H - B + 2) : 0;
    if (over > 0) lab.forEach(function (l) { l.y -= over; });
    var labels = (pc != null ? '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + yb.toFixed(1) + '" y2="' + yb.toFixed(1) + '" stroke="' + K.ref + '" stroke-dasharray="3 3"/>' : "") +
      lab.map(function (l) { return '<text x="' + (W - R + 5) + '" y="' + (l.y + 4).toFixed(1) + '" fill="' + l.c + '" font-size="10.5"' + (l.b ? ' font-weight="700"' : "") + ">" + esc(l.t) + "</text>"; }).join("");
    var last = '<circle cx="' + X(n - 1).toFixed(1) + '" cy="' + Y(sp[n - 1]).toFixed(1) + '" r="3" fill="' + c + '"/>';
    var tl = "";
    if (sx && q.rs && q.re) {
      [0, 0.5, 1].forEach(function (f, i) {
        var t = q.rs + (q.re - q.rs) * f;
        tl += '<text x="' + (L + f * (W - L - R)).toFixed(1) + '" y="' + (H - 4) + '" fill="' + K.mute + '" font-size="10.5" text-anchor="' + (i === 0 ? "start" : i === 2 ? "end" : "middle") + '">' + kst(t) + "</text>";
      });
    }
    return '<svg viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + g + area +
      '<polyline fill="none" stroke="' + c + '" stroke-width="1.6" points="' + pts.join(" ") + '"/>' + last + labels + tl + "</svg>";
  }
  // 기간 차트(1주·1달): 시작값 점선, 고가·저가, 날짜 눈금. 쉬는 시간(밤·주말)은 건너뛰고 칸을 이어 그림
  function periodChart(sym, ch, W, H) {
    var pts = (ch && ch.points) || [];
    if (pts.length < 2) return '<svg viewBox="0 0 ' + W + " " + H + '"><text x="' + W / 2 + '" y="' + H / 2 + '" fill="' + K.mute + '" font-size="12" text-anchor="middle">이 기간 차트 자료가 없어요</text></svg>';
    var m = mul(sym), sp = pts.map(function (x) { return x[x.length - 1] * m; }), ts = pts.map(function (x) { return x[0]; }), n = sp.length;
    var L = 4, R = 88, T = 10, B = 18, base = pts[0][1] * m, lo = Math.min.apply(null, sp), hi = Math.max.apply(null, sp);
    lo = Math.min(lo, base); hi = Math.max(hi, base);
    var padv = (hi - lo) * 0.08 || Math.abs(hi) * 0.01 || 1; lo -= padv; hi += padv;
    var X = function (i) { return L + i / (n - 1) * (W - L - R); };
    var Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); };
    var c = col(sp[n - 1] - base), d = decOf(sym, sp[n - 1]);
    var line = sp.map(function (v, i) { return X(i).toFixed(1) + "," + Y(v).toFixed(1); });
    var yb = Y(base);
    var g = "";
    for (var k = 0; k <= 4; k++) { var yy = T + k * (H - T - B) / 4; g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + yy.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + K.grid + '"/>'; }
    // 날짜가 바뀌는 곳에 세로 줄과 날짜 (일봉은 4~5개만)
    var day = function (t) { try { return new Date(t * 1000).toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric" }); } catch (e) { return ""; } };
    var marks = [], prev = "";
    ts.forEach(function (t, i) { var dd = day(t); if (dd !== prev) { marks.push([i, dd]); prev = dd; } });
    if (ch.kind === "1d" || marks.length > 8) { var step = Math.ceil(n / 5); marks = []; for (var i = 0; i < n; i += step) marks.push([i, day(ts[i])]); }
    var lastX = -1e9;
    marks = marks.filter(function (mk) { var x = X(mk[0]); if (x - lastX < 46) return false; lastX = x; return true; });
    var tl = marks.map(function (mk, j) {
      var x = X(mk[0]), anchor = j === 0 && mk[0] === 0 ? "start" : "middle";
      return (mk[0] > 0 && ch.kind !== "1d" ? '<line x1="' + x.toFixed(1) + '" x2="' + x.toFixed(1) + '" y1="' + T + '" y2="' + (H - B) + '" stroke="' + K.ln + '" stroke-dasharray="2 3"/>' : "") +
        '<text x="' + Math.min(x, W - R - 14).toFixed(1) + '" y="' + (H - 4) + '" fill="' + K.mute + '" font-size="10.5" text-anchor="' + anchor + '">' + esc(mk[1]) + "</text>";
    }).join("");
    var mx = sp.indexOf(Math.max.apply(null, sp)), mn = sp.indexOf(Math.min.apply(null, sp));
    var lab = [{ y: Y(sp[n - 1]), t: fmt(sp[n - 1], d), c: c, b: 1 }, { y: yb, t: "시작 " + fmt(base, d), c: K.ref }];
    if (mx !== 0 && mx !== n - 1) lab.push({ y: Y(sp[mx]), t: "고 " + fmt(sp[mx], d), c: K.soft });
    if (mn !== 0 && mn !== n - 1) lab.push({ y: Y(sp[mn]), t: "저 " + fmt(sp[mn], d), c: K.soft });
    lab.sort(function (a, b) { return a.y - b.y; });
    for (var li = 0; li < lab.length; li++) lab[li].y = Math.max(lab[li].y, T + 4, li ? lab[li - 1].y + 12 : -1e9);
    var over = lab[lab.length - 1].y - (H - B + 2);
    if (over > 0) lab.forEach(function (l) { l.y -= over; });
    var area = '<polygon points="' + X(0).toFixed(1) + "," + yb.toFixed(1) + " " + line.join(" ") + " " + X(n - 1).toFixed(1) + "," + yb.toFixed(1) + '" fill="' + c + '" opacity=".13"/>';
    return '<svg viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + g + tl + area +
      '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + yb.toFixed(1) + '" y2="' + yb.toFixed(1) + '" stroke="' + K.ref + '" stroke-dasharray="3 3"/>' +
      '<polyline fill="none" stroke="' + c + '" stroke-width="1.6" points="' + line.join(" ") + '"/>' +
      '<circle cx="' + X(n - 1).toFixed(1) + '" cy="' + Y(sp[n - 1]).toFixed(1) + '" r="3" fill="' + c + '"/>' +
      lab.map(function (l) { return '<text x="' + (W - R + 5) + '" y="' + (l.y + 4).toFixed(1) + '" fill="' + l.c + '" font-size="10.5"' + (l.b ? ' font-weight="700"' : "") + ">" + esc(l.t) + "</text>"; }).join("") + "</svg>";
  }
  // 캔들 차트: 몸통 = 시가~종가(오르면 장밋빛, 내리면 보라), 꼬리 = 고가~저가. 기준선 = 1일은 전일 종가, 1주·1달은 기간 시작가
  function candleChart(sym, ch, W, H, pc) {
    var pts = ((ch && ch.points) || []).filter(function (p) { return p.length >= 5; });
    if (pts.length < 2) return '<svg viewBox="0 0 ' + W + " " + H + '"><text x="' + W / 2 + '" y="' + H / 2 + '" fill="' + K.mute + '" font-size="12" text-anchor="middle">캔들 자료가 없어요</text></svg>';
    var m = mul(sym), n = pts.length;
    var O = pts.map(function (p) { return p[1] * m; }), Hh = pts.map(function (p) { return p[2] * m; }), Lw = pts.map(function (p) { return p[3] * m; }), C = pts.map(function (p) { return p[4] * m; });
    var base = pc != null ? pc * m : O[0], baseName = pc != null ? "전일 " : "시작 ";
    var L = 4, R = 88, T = 10, B = 18;
    var lo = Math.min(Math.min.apply(null, Lw), base), hi = Math.max(Math.max.apply(null, Hh), base);
    var padv = (hi - lo) * 0.06 || Math.abs(hi) * 0.01 || 1; lo -= padv; hi += padv;
    var slot = (W - L - R) / n, bw = Math.max(1, Math.min(14, slot * 0.66));
    var X = function (i) { return L + slot * i + slot / 2; };
    var Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); };
    var d = decOf(sym, C[n - 1]), g = "";
    for (var k = 0; k <= 4; k++) { var yy = T + k * (H - T - B) / 4; g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + yy.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + K.grid + '"/>'; }
    var intraday = ch.kind && /m$/.test(ch.kind) && ch.range === "1d";
    var lab0 = function (t) { try { return new Date(t * 1000).toLocaleString("ko-KR", intraday ? { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false } : { timeZone: "Asia/Seoul", month: "numeric", day: "numeric" }); } catch (e) { return ""; } };
    // 눈금: 1일은 시각, 그 밖엔 날짜가 바뀌는 곳 (가까우면 건너뜀)
    var marks = [], prev = "", lastX = -1e9;
    pts.forEach(function (p, i) {
      var key = intraday ? new Date(p[0] * 1000).getUTCHours() : lab0(p[0]);
      if (key !== prev) { prev = key; if (X(i) - lastX >= 52) { marks.push(i); lastX = X(i); } }
    });
    var tl = marks.map(function (i) {
      return (i > 0 && ch.kind !== "1d" ? '<line x1="' + (X(i) - slot / 2).toFixed(1) + '" x2="' + (X(i) - slot / 2).toFixed(1) + '" y1="' + T + '" y2="' + (H - B) + '" stroke="' + K.ln + '" stroke-dasharray="2 3"/>' : "") +
        '<text x="' + Math.max(L, Math.min(X(i), W - R - 16)).toFixed(1) + '" y="' + (H - 4) + '" fill="' + K.mute + '" font-size="10.5" text-anchor="' + (i === 0 ? "start" : "middle") + '">' + esc(lab0(pts[i][0])) + "</text>";
    }).join("");
    var body = "";
    for (var i = 0; i < n; i++) {
      var up = C[i] >= O[i], cc = up ? K.up : K.cdn, x = X(i);
      var y1 = Y(Math.max(O[i], C[i])), y2 = Y(Math.min(O[i], C[i]));
      var tip = (intraday ? kst(pts[i][0]) : kst(pts[i][0], true).slice(0, 6)) + " · 시 " + fmt(O[i], d) + " 고 " + fmt(Hh[i], d) + " 저 " + fmt(Lw[i], d) + " 종 " + fmt(C[i], d);
      body += '<g><title>' + esc(tip) + '</title><line x1="' + x.toFixed(1) + '" x2="' + x.toFixed(1) + '" y1="' + Y(Hh[i]).toFixed(1) + '" y2="' + Y(Lw[i]).toFixed(1) + '" stroke="' + cc + '" stroke-width="1"/>' +
        '<rect x="' + (x - bw / 2).toFixed(1) + '" y="' + y1.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(1, y2 - y1).toFixed(1) + '" fill="' + cc + '"/></g>';
    }
    var mx = Hh.indexOf(Math.max.apply(null, Hh)), mn = Lw.indexOf(Math.min.apply(null, Lw)), c = col(C[n - 1] - base);
    var lab = [{ y: Y(C[n - 1]), t: fmt(C[n - 1], d), c: c, b: 1 }, { y: Y(base), t: baseName + fmt(base, d), c: K.ref },
               { y: Y(Hh[mx]), t: "고 " + fmt(Hh[mx], d), c: K.soft }, { y: Y(Lw[mn]), t: "저 " + fmt(Lw[mn], d), c: K.soft }];
    lab.sort(function (a, b) { return a.y - b.y; });
    for (var li = 0; li < lab.length; li++) lab[li].y = Math.max(lab[li].y, T + 4, li ? lab[li - 1].y + 12 : -1e9);
    var over = lab[lab.length - 1].y - (H - B + 2);
    if (over > 0) lab.forEach(function (l) { l.y -= over; });
    return '<svg viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + g + tl +
      '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(base).toFixed(1) + '" y2="' + Y(base).toFixed(1) + '" stroke="' + K.ref + '" stroke-dasharray="3 3"/>' + body +
      '<line x1="' + (W - R) + '" x2="' + (W - R + 3) + '" y1="' + Y(C[n - 1]).toFixed(1) + '" y2="' + Y(C[n - 1]).toFixed(1) + '" stroke="' + c + '" stroke-width="2"/>' +
      lab.map(function (l) { return '<text x="' + (W - R + 5) + '" y="' + (l.y + 4).toFixed(1) + '" fill="' + l.c + '" font-size="10.5"' + (l.b ? ' font-weight="700"' : "") + ">" + esc(l.t) + "</text>"; }).join("") + "</svg>";
  }
  // 정사각형에 가까운 칸으로 나누는 트리맵 (squarified)
  function treemap(items, x, y, w, h) {
    var total = items.reduce(function (a, b) { return a + b.v; }, 0), out = [];
    if (!total || w <= 0 || h <= 0) return out;
    var scale = w * h / total;
    var nodes = items.map(function (it) { return { it: it, a: it.v * scale }; }).sort(function (a, b) { return b.a - a.a; });
    var row = [];
    function worst(r, side) {
      var s = 0, mx = 0, mn = Infinity;
      r.forEach(function (n) { s += n.a; mx = Math.max(mx, n.a); mn = Math.min(mn, n.a); });
      return Math.max(side * side * mx / (s * s), (s * s) / (side * side * mn));
    }
    function lay(r) {
      var s = r.reduce(function (a, n) { return a + n.a; }, 0);
      if (w >= h) { var rw = s / h, yy = y; r.forEach(function (n) { var rh = n.a / rw; out.push({ it: n.it, x: x, y: yy, w: rw, h: rh }); yy += rh; }); x += rw; w -= rw; }
      else { var rh2 = s / w, xx = x; r.forEach(function (n) { var cw = n.a / rh2; out.push({ it: n.it, x: xx, y: y, w: cw, h: rh2 }); xx += cw; }); y += rh2; h -= rh2; }
    }
    while (nodes.length) {
      var side = Math.min(w, h), nx = nodes[0];
      if (!row.length || worst(row.concat([nx]), side) <= worst(row, side)) { row.push(nx); nodes.shift(); }
      else { lay(row); row = []; }
    }
    if (row.length) lay(row);
    return out;
  }
  function heat(v) {
    if (v == null) return K.hn;
    var t = Math.min(Math.abs(v) / 3, 1), b = K.heat0, g = v >= 0 ? K.heatUp : K.heatDn;
    if (Math.abs(v) < 0.05) t = 0;
    t = 0.25 + t * 0.75; if (Math.abs(v) < 0.05) t = 0;
    return "rgb(" + b.map(function (c, i) { return Math.round(c + (g[i] - c) * t); }).join(",") + ")";
  }
  var HM = {};
  function heatmap(basket, id) {
    HM[id] = basket;
    return '<div class="hm" data-hm="' + id + '">' + heatInner(basket, 1000, 520) + "</div>";
  }
  function fitHeatmaps() {
    Array.prototype.forEach.call(document.querySelectorAll("#iv .hm[data-hm]"), function (el) {
      var W = el.clientWidth, H = el.clientHeight, b = HM[el.getAttribute("data-hm")];
      if (W > 50 && H > 50 && b) el.innerHTML = heatInner(b, W, H);
    });
  }
  var rsz = null;
  window.addEventListener("resize", function () { if (!onTab()) return; clearTimeout(rsz); rsz = setTimeout(fitHeatmaps, 150); });
  function heatInner(basket, W, H) {
    var LH = 18, secs = [], idx = {};
    basket.forEach(function (b) {
      var s = b[2]; if (!(s in idx)) { idx[s] = secs.length; secs.push({ name: s, v: 0, items: [] }); }
      secs[idx[s]].v += b[3]; secs[idx[s]].items.push({ v: b[3], b: b });
    });
    var P = function (v, t) { return (v / t * 100).toFixed(3) + "%"; };
    var html = "";
    treemap(secs.map(function (s) { return { v: s.v, s: s }; }), 0, 0, W, H).forEach(function (r) {
      var s = r.it.s, avg = sectorAvg(s.items.map(function (i) { return i.b; }));
      html += '<div class="sec" style="left:' + P(r.x, W) + ";top:" + P(r.y, H) + ";width:" + P(r.w, W) + ";height:" + P(r.h, H) + '"><span>' + esc(s.name) + " " + pct(avg) + "</span></div>";
      treemap(s.items, r.x, r.y + LH, r.w, Math.max(1, r.h - LH)).forEach(function (t) {
        var b = t.it.b, q = Q(b[0]), a = t.w * t.h, size = t.w < 46 || t.h < 26 || a < 2600 ? "xs" : a >= 26000 && t.h > 70 ? "l" : a >= 8000 ? "m" : "s";
        html += '<div class="tl ' + size + '" data-sym="' + esc(b[0]) + '" title="' + esc(b[1] + " " + price(b[0]) + " " + pct(q && q.chp)) + '" style="left:' + P(t.x, W) + ";top:" + P(t.y, H) + ";width:" + P(t.w, W) + ";height:" + P(t.h, H) + ";background:" + heat(q && q.chp) + '">' +
          "<b>" + esc(b[1]) + "</b><span>" + pct(q && q.chp) + "</span>" + (size === "l" ? "<span>" + price(b[0]) + "</span>" : "") + "</div>";
      });
    });
    return html;
  }
  function legend() {
    return '<span class="legend"><em>−3%</em>' + [-3, -2, -1, 0, 1, 2, 3].map(function (v) { return '<i style="background:' + heat(v) + '"></i>'; }).join("") + "<em>+3%</em></span>";
  }
  function sectorAvg(items) {
    var s = 0, w = 0;
    items.forEach(function (b) { var q = Q(b[0]); if (q && q.chp != null) { s += q.chp * b[3]; w += b[3]; } });
    return w ? s / w : null;
  }

  // ---------------------------------------------------------------- 판(패널) 조각
  function panel(code, title, body, opt) {
    opt = opt || {};
    return '<section class="pn ' + (opt.cls || "") + '"><h3><span class="code">' + esc(code) + "</span>" + esc(title) + (opt.ex ? '<span class="ex">' + opt.ex + "</span>" : "") + "</h3>" +
      '<div class="bd' + (opt.np ? " np" : "") + '">' + body + "</div></section>";
  }
  function qrow(sym, name, opt) {
    opt = opt || {};
    var q = Q(sym), y = opt.yield;
    return '<tr data-sym="' + esc(sym) + '"' + (q && q.stale ? ' class="stale" title="이번에 받지 못해 지난 값이에요"' : "") + '><td class="nmc">' + esc(name || nm(sym)) + (opt.code ? "<small>" + esc(sym.replace(/\.(KS|KQ)$/, "")) + "</small>" : "") + (opt.del && window.SigView ? window.SigView.badge(M && M.signals, sym) : "") + (opt.del && window.AlertView ? window.AlertView.badge(sym) : "") + "</td>" +
      '<td class="n">' + (y ? (q && q.p != null ? q.p.toFixed(3) + "%" : "—") : price(sym)) + "</td>" +
      '<td class="n ' + cls(q && q.ch) + '">' + (y ? bp(sym) : chg(sym)) + "</td>" +
      '<td class="n"><span class="chp ' + cls(q && q.chp) + '">' + pct(q && q.chp) + "</span></td>" +
      (opt.extra ? opt.extra(sym, q) : "") +
      (opt.noSpark ? "" : '<td class="sk">' + spark(sym, 90, 22) + "</td>") +
      (opt.del ? '<td class="x"><button class="del" data-del="' + esc(opt.del + "|" + sym) + '" title="관심종목에서 빼기">×</button></td>' : "") + "</tr>";
  }
  function qtable(groups, opt) {
    opt = opt || {};
    var head = "<tr><th>종목</th><th>현재가</th><th>대비</th><th>등락률</th>" + (opt.extraHead || "") + (opt.noSpark ? "" : "<th>일중</th>") + (opt.del ? "<th></th>" : "") + "</tr>";
    var cols = 4 + (opt.extraCols || 0) + (opt.noSpark ? 0 : 1) + (opt.del ? 1 : 0);
    var body = groups.map(function (g) {
      return (g.title ? '<tr class="grp"><td colspan="' + cols + '">' + esc(g.title) + "</td></tr>" : "") + g.rows.map(function (r) {
        return qrow(r[0], r[1], { yield: r[2] === "y", code: opt.code, del: g.del, extra: opt.extra, noSpark: opt.noSpark });
      }).join("");
    }).join("");
    return '<table class="q">' + head + body + "</table>";
  }
  function rangeCell(sym, q) {
    var pos = function (v, lo, hi) { return lo != null && hi != null && hi > lo && v != null ? Math.max(0, Math.min(1, (v - lo) / (hi - lo))) : null; };
    var d = pos(q && q.p, q && q.lo, q && q.hi), y = pos(q && q.p, q && q.l52, q && q.h52);
    var bar = function (p, t) { return p == null ? "—" : '<span class="rng" title="' + esc(t) + '"><i style="left:' + (p * 100).toFixed(1) + '%"></i></span>'; };
    return '<td class="n">' + bar(d, "일중 " + (q ? fmt(q.lo, decOf(sym, q.lo)) + " ~ " + fmt(q.hi, decOf(sym, q.hi)) : "")) + "</td>" +
      '<td class="n">' + bar(y, "52주 " + (q ? fmt(q.l52, decOf(sym, q.l52)) + " ~ " + fmt(q.h52, decOf(sym, q.h52)) : "")) + "</td>";
  }
  function watchPanel(mks, cls) {
    var label = MKLABEL;
    var groups = mks.map(function (mk) {
      return { title: mks.length > 1 ? label[mk] : "", del: mk, rows: watchList(mk).map(function (w) { return [w.symbol, w.name]; }) };
    });
    var n = groups.reduce(function (a, g) { return a + g.rows.length; }, 0);
    var mk = mks.length === 1 ? mks[0] : "";
    var ph = mk === "kr" ? "삼성전자 · 005930" : mk === "fx" ? "금 · GC=F · KRW=X" : mk === "us" ? "엔비디아 · NVDA" : mk === "cr" ? "비트코인 · 도지코인" : "삼성전자 · 엔비디아 · 비트코인";
    var add = '<span class="addw"><input id="iv-add-' + (mk || "all") + '" data-add="' + (mk || "") + '" placeholder="' + ph + '" autocomplete="off" spellcheck="false"><button data-addbtn="' + (mk || "") + '">＋ 추가</button></span>';
    var body = n ? qtable(groups, { code: true, extra: rangeCell, extraHead: "<th>일중 범위</th><th>52주</th>", extraCols: 2, del: true })
      : '<div class="empty-s">관심종목이 없어요. 오른쪽 위 칸에 한글 이름이나 종목코드·티커를 넣어 추가하세요.</div>';
    return panel("WL", "관심종목" + (mk ? " · " + label[mk] : " · 전체"), body, { cls: cls, ex: add, np: true });
  }
  // 매매 신호 (invest/signals.js · scripts/tradesig.py)
  var sigKit = { panel: panel, cls: cls, pct: pct, num: function (sym, v) { v *= mul(sym); return fmt(v, decOf(sym, v)); } };
  function sigPanel(mks, c) {
    if (!window.SigView || !M || !M.signals) return "";
    var list = []; mks.forEach(function (k) { if (k !== "fx") watchList(k).forEach(function (w) { list.push([w.symbol, w.name]); }); });
    return window.SigView.panel(M.signals, list, sigKit, c);
  }
  function indexCard(sym, W, H) {
    var q = Q(sym);
    return '<section class="pn"><div class="ix" data-sym="' + esc(sym) + '" style="cursor:pointer"><div class="top"><span class="nmc">' + esc(nm(sym)) + '</span><span class="px num">' + price(sym) + "</span>" +
      '<span class="cg num ' + cls(q && q.ch) + '">' + chg(sym) + " " + pct(q && q.chp) + "</span></div>" +
      '<div class="mt num"><span>고 ' + (q ? fmt(q.hi * mul(sym), decOf(sym, q.hi)) : "—") + "</span><span>저 " + (q ? fmt(q.lo * mul(sym), decOf(sym, q.lo)) : "—") + "</span><span>" + lightText(q && q.st) + "</span>" +
      (q && q.t ? "<span>" + esc(kst(q.t, true)) + "</span>" : "") + "</div>" + bigChart(sym, W, H) + "</div></section>";
  }
  function miniStrip(syms) {
    return '<div class="mini">' + syms.map(function (s) {
      var q = Q(s), y = isYield(s);
      return '<div data-sym="' + esc(s) + '"><span class="n">' + esc(nm(s)) + '</span><span class="v num">' + (y ? (q && q.p != null ? q.p.toFixed(3) + "%" : "—") : price(s)) + "</span>" +
        '<span class="c num ' + cls(q && q.chp) + '">' + (y ? bp(s) : pct(q && q.chp)) + "</span></div>";
    }).join("") + "</div>";
  }
  function breadth(basket) {
    var u = 0, d = 0, f = 0;
    basket.forEach(function (b) { var q = Q(b[0]); if (!q || q.chp == null) return; if (q.chp > 0.05) u++; else if (q.chp < -0.05) d++; else f++; });
    var t = u + d + f || 1;
    return '<div class="breadth"><div style="width:' + (u / t * 100) + "%;background:" + UP + '">' + (u ? "▲" + u : "") + '</div><div style="width:' + (f / t * 100) + '%;background:' + K.ln2 + '">' + (f ? f : "") +
      '</div><div style="width:' + (d / t * 100) + "%;background:" + DN + '">' + (d ? "▼" + d : "") + "</div></div>" +
      '<div class="ivnote">대형주 ' + t + "종목 중 상승 " + u + " · 보합 " + f + " · 하락 " + d + "</div>";
  }
  // 한투: 코스피·코스닥 전체 상승·보합·하락 종목 수
  function marketBreadth() {
    var B = M && M.kr_breadth; if (!B) return "";
    return [["^KS11", "코스피"], ["^KQ11", "코스닥"]].map(function (x) {
      var b = B[x[0]]; if (!b) return "";
      var t = (b.up + b.flat + b.down) || 1;
      return '<div class="ivnote" style="padding:2px 0 0">' + x[1] + " 전체 " + t.toLocaleString("en-US") + "종목 · 상승 <b class=\"up\">" + b.up + "</b>" + (b.uplim ? "(상한 " + b.uplim + ")" : "") +
        " · 보합 " + b.flat + " · 하락 <b class=\"dn\">" + b.down + "</b>" + (b.dnlim ? "(하한 " + b.dnlim + ")" : "") + "</div>" +
        '<div class="breadth" style="height:8px"><div style="width:' + (b.up / t * 100) + "%;background:" + UP + '"></div><div style="width:' + (b.flat / t * 100) +
        '%;background:' + K.ln2 + '"></div><div style="width:' + (b.down / t * 100) + "%;background:" + DN + '"></div></div>';
    }).join("") + '<div style="height:8px"></div>';
  }
  function sectorBars(basket) {
    var secs = [], idx = {};
    basket.forEach(function (b) { if (!(b[2] in idx)) { idx[b[2]] = secs.length; secs.push({ n: b[2], items: [] }); } secs[idx[b[2]]].items.push(b); });
    secs.forEach(function (s) { s.v = sectorAvg(s.items); });
    secs.sort(function (a, b) { return (b.v || 0) - (a.v || 0); });
    var mx = Math.max.apply(null, secs.map(function (s) { return Math.abs(s.v || 0); }).concat([0.5]));
    return '<div class="bars">' + secs.map(function (s) {
      var w = (Math.abs(s.v || 0) / mx * 100).toFixed(1);
      return '<div class="row"><span class="n">' + esc(s.n) + '</span><span class="l">' + (s.v < 0 ? '<i style="width:' + w + "%;background:" + DN + '"></i>' : "") + '</span><span class="r">' +
        (s.v > 0 ? '<i style="width:' + w + "%;background:" + UP + '"></i>' : "") + '</span><span class="v num ' + cls(s.v) + '">' + pct(s.v) + "</span></div>";
    }).join("") + "</div>";
  }
  function movers(basket, n) {
    var list = basket.filter(function (b) { var q = Q(b[0]); return q && q.chp != null; }).sort(function (a, b) { return Q(b[0]).chp - Q(a[0]).chp; });
    var tb = function (arr) { return '<table class="q">' + arr.map(function (b) { var q = Q(b[0]); return '<tr data-sym="' + esc(b[0]) + '"><td class="nmc">' + esc(b[1]) + '</td><td class="n ' + cls(q.chp) + '">' + pct(q.chp) + "</td></tr>"; }).join("") + "</table>"; };
    var ups = list.filter(function (b) { return Q(b[0]).chp > 0; }).slice(0, n), dns = list.filter(function (b) { return Q(b[0]).chp < 0; }).reverse().slice(0, n);
    return '<div class="mv"><div><h4>상승 상위</h4>' + (ups.length ? tb(ups) : '<div class="empty-s">없음</div>') + "</div><div><h4>하락 상위</h4>" + (dns.length ? tb(dns) : '<div class="empty-s">없음</div>') + "</div></div>";
  }
  var CAT = { kr: "국내", us: "해외", fx: "금리·원자재", cr: "가상자산", wl: "관심종목" };
  // 뉴스: 분류 기사 + 그 시장 관심종목 기사(cat "wl", mk). 종합(cat 없음)은 전부.
  function newsPanel(cat, n, code, title, cls) {
    var list = ((M && M.news) || []).filter(function (x) { return !cat || x.cat === cat || (x.cat === "wl" && x.mk === cat); }).slice(0, n);
    var errs = (M && M.news_errors) || [], myErr = errs.filter(function (e) { return !cat || e.indexOf(cat + ":") === 0; });
    var today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Seoul" });
    var staleNote = list.some(function (x) { return x.stale; }) ? '<div class="ivnote">새 뉴스를 못 받은 분류가 있어(' + esc(myErr.map(function (e) { return e.replace(/^(\w+): /, function (m0, c) { return (CAT[c] || c) + " "; }); }).join(", ") || "오류") + ') 지난 기사를 보여 줘요. 5분 뒤 다시 받아요.</div>' : "";
    var body = list.length ? '<ul class="news">' + list.map(function (x) {
      var t = x.t || "", tm = t.slice(0, 10) === today ? t.slice(11, 16) : t.slice(5, 10).replace("-", ".");
      var tag = x.cat === "wl" ? '<span class="ntag wl">' + esc(x.nm || "관심") + "</span>" : cat ? "" : '<span class="ntag">' + esc(CAT[x.cat] || "") + "</span>";
      return '<li><span class="tm">' + esc(tm) + "</span><span>" + tag +
        '<a href="' + esc(x.url) + '" target="_blank" rel="noopener">' + esc(x.title) + "</a><small>" + esc(x.source) + "</small></span></li>";
    }).join("") + "</ul>" + staleNote : '<div class="empty-s">뉴스를 아직 받지 못했어요' + (myErr.length ? " · " + esc(myErr[0]) : "") + " · 분류마다 차례로 받아요</div>";
    return panel(code, title, body, { cls: cls, ex: "Google 뉴스 · 분류별 " + Math.round(newsMin()) + "분마다" });
  }
  function newsMin() { var c = (M && M.settings) || {}; return (c.news_sec || 1800) / 60; }
  function briefPanel(cls) {
    var b = M && M.brief;
    if (!b) return panel("BRF", "시황 브리핑", '<div class="empty-s">저장된 시황 인포그래픽이 없어요.</div>', { cls: cls });
    var cards = (b.cards || []).map(function (c) {
      var dc = c.dir === "up" ? "up" : c.dir === "down" ? "dn" : "fl";
      return '<div class="cd"><span class="st ' + dc + '">' + esc(c.stat) + '</span><span><span class="tg">' + esc(c.tag) + '</span><span class="h">' + esc(c.h) + "</span></span></div>";
    }).join("");
    var watch = (b.watch || []).length ? '<div class="wt">' + b.watch.slice(0, 6).map(function (w) { return "<div><b>" + esc(w[0]) + "</b><span>" + esc(w[1]) + "</span></div>"; }).join("") + "</div>" : "";
    var dl = b.date.replace(/-/g, ".");
    return panel("BRF", "시황 브리핑 · 아침 인포그래픽", '<div class="brief"><div class="hd">' + esc(b.headline) + '</div><p class="ld">' + esc(b.lede) + '</p><div class="cards">' + cards + "</div>" + watch + "</div>",
      { cls: cls, ex: esc(dl) + ' <a href="#info/' + esc(b.date) + '">인포그래픽 전체 보기 ›</a>' });
  }

  // ---------------------------------------------------------------- 화면별 구성
  function cfg(k) { return (M && M.config && M.config[k]) || []; }
  // ---------------------------------------------------------------- 경제지표 (하이엠 책 두 권의 지표) — scripts/econ.py
  var ecoBook = "memo"; try { ecoBook = localStorage.getItem("dailyGallery.ecoBook") || "memo"; } catch (e) {}
  var ECO = null, ecoBusy = false, ecoErr = "", ecoTried = 0;
  function ecoPaint() { if (cur === "eco" && onTab()) render(); }
  function ecoCall(sub) {
    if (!native || ecoBusy) return;
    ecoBusy = true; ecoPaint();
    post({ op: "eco", sub: sub }, function (res) {
      ecoBusy = false;
      if (res && res.ok && res.data) { ECO = res.data; ecoErr = ""; } else ecoErr = (res && res.error) || "경제지표를 받지 못했어요";
      ecoPaint();
    });
  }
  function ecoLoad() {  // 저장해 둔 것부터 보여 주고, 뒤에서 새로 발표된 것이 있는지 확인
    ecoTried = Date.now();
    if (ECO) { ecoCall("view"); return; }
    var sc = document.createElement("script"); sc.src = "data/econ-data.js?t=" + Date.now();
    sc.onload = function () { ECO = window.ECON || ECO; sc.remove(); ecoPaint(); ecoCall("view"); };
    sc.onerror = function () { sc.remove(); ecoCall("view"); };
    document.head.appendChild(sc);
  }
  var TONE = { good: "●", mid: "●", warn: "▲", bad: "■" };
  function ecoNum(v, d) { return (v < 0 ? "−" : "") + fmt(Math.abs(v), d); }
  // 그래프 기간(년, 0 = 받아 둔 것 전부)
  var ecoYears = 10; try { var ey_ = localStorage.getItem("dailyGallery.ecoYears"); if (ey_ != null && ey_ !== "") ecoYears = +ey_ || 0; } catch (e) {}
  function ecoCut(c) {
    var p = c.pts || [], n = ecoYears ? Math.min(p.length, ecoYears * ({ "분기별": 4, "연간": 1 }[c.freq] || 12) + 1) : p.length;
    return { pts: p.slice(p.length - n), s2: c.second ? c.second.pts.slice(p.length - n) : [] };
  }
  // 그래프 자리 계산 (그릴 때와 마우스를 따라갈 때 같이 씀)
  function ecoGeo(c) {
    var d = ecoCut(c), n = d.pts.length, W = 720, H = 230, L = 50, R = 14, T = 10, B = 24, bw = (W - L - R) / (n || 1);
    var v = d.pts.map(function (p) { return p[1]; }), all = v.concat(d.s2.filter(function (x) { return x != null; }), c.bars ? [0] : []);
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), clip = false;
    if (!c.bars && n > 40) {  // 2020년 고용처럼 몇 달만 크게 튀면 나머지가 납작해진다 → 그 달은 그래프 밖으로
      var o = all.slice().sort(function (a, b) { return a - b; }), a = o[Math.floor(o.length * .02)], b = o[Math.ceil(o.length * .98) - 1], k = (b - a) * .3;
      if (hi - lo > (b - a) * 4) { clip = true; lo = Math.max(lo, a - k); hi = Math.min(hi, b + k); }
    }
    var sp = hi - lo || 1;
    [c.line, c.zero].forEach(function (x) { if (x != null && x > lo - sp * 1.2 && x < hi + sp * 1.2) { lo = Math.min(lo, x); hi = Math.max(hi, x); } });
    var pos = lo >= 0; sp = (hi - lo) || 1; if (!c.bars || lo < 0) lo -= sp * .08; hi += sp * .08; if (pos && lo < 0) lo = 0;
    return { pts: d.pts, s2: d.s2, v: v, n: n, W: W, H: H, L: L, R: R, T: T, B: B, bw: bw, lo: lo, hi: hi, clip: clip,
      X: function (i) { return c.bars ? L + (i + .5) * bw : L + i / (n - 1) * (W - L - R); }, Y: function (y) { return T + (hi - y) / (hi - lo) * (H - T - B); } };
  }
  function ecoAt(c, G, i) {  // 한 점의 글: 26년 11월 · 3.7 % · 실제 발표 3.8
    return G.pts[i][0] + " · " + ecoNum(G.v[i], c.dec) + " " + c.unit + (G.s2[i] != null ? " · " + c.second.name + " " + ecoNum(G.s2[i], c.dec) : "");
  }
  // 펼친 그래프: 선(기준선 line, 0선 zero, 비교 선 second) 또는 막대(bars)
  function ecoSvg(c) {
    var G = ecoGeo(c), n = G.n; if (n < 2) return "";
    var W = G.W, H = G.H, L = G.L, R = G.R, lo = G.lo, hi = G.hi, X = G.X, Y = G.Y, v = G.v, pts = G.pts, id = "eco-clip-" + ecoAll().indexOf(c);
    var path = function (a) {  // 값이 빈 곳에서는 선을 끊는다
      var d = "", on = false; a.forEach(function (y, i) { if (y == null) { on = false; return; } d += (on ? "L" : "M") + X(i).toFixed(1) + " " + Y(y).toFixed(1); on = true; }); return d;
    };
    var hline = function (y, col, x) { return '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(y).toFixed(1) + '" y2="' + Y(y).toFixed(1) + '" stroke="' + col + '"' + (x || "") + "/>"; };
    var txt = function (x, y, a, col, t) { return '<text x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" text-anchor="' + a + '" font-size="11" fill="' + col + '">' + esc(t) + "</text>"; };
    var g = "", inR = function (x) { return x != null && x >= lo && x <= hi; }, dv = hi - lo > 50 ? 0 : hi - lo > 5 ? 1 : 2;
    for (var k = 0; k <= 4; k++) { var yv = lo + (hi - lo) * k / 4; g += hline(yv, K.grid) + txt(L - 7, Y(yv) + 4, "end", K.mute, ecoNum(yv, dv)); }
    if (inR(c.zero) || c.bars) g += hline(0, K.ln2);
    if (inR(c.line)) g += hline(c.line, K.hi, ' stroke-dasharray="4 3"') + txt(W - R, Y(c.line) - 5, "end", K.hi, "기준 " + c.line);
    if (c.bars) pts.forEach(function (p, i) {
      var y = Math.min(Y(p[1]), Y(0)), h = Math.max(1, Math.abs(Y(p[1]) - Y(0)));
      g += '<rect x="' + (X(i) - G.bw * .3).toFixed(1) + '" width="' + (G.bw * .6).toFixed(1) + '" y="' + y.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="' + Math.min(2, G.bw * .15).toFixed(1) + '" fill="' + (p[1] < 0 ? K.dn : K.up) + '"' + (/추정/.test(p[0]) ? ' opacity=".45"' : "") + "/>";
    });
    else {
      var cp = "", w = n > 130 ? 1.5 : 2;
      if (G.clip) { g += '<clipPath id="' + id + '"><rect x="' + L + '" y="' + G.T + '" width="' + (W - L) + '" height="' + (H - G.T - G.B) + '"/></clipPath>'; cp = ' clip-path="url(#' + id + ')"'; }
      if (G.s2.length) g += '<path fill="none" stroke="' + K.dn + '" stroke-width="' + (w - .3) + '" stroke-dasharray="4 3"' + cp + ' d="' + path(G.s2) + '"/>';
      g += '<path fill="none" stroke="' + K.up + '" stroke-width="' + w + '" stroke-linejoin="round"' + cp + ' d="' + path(v) + '"/><circle cx="' + X(n - 1).toFixed(1) + '" cy="' + Y(v[n - 1]).toFixed(1) + '" r="3" fill="' + K.up + '"/>';
    }
    // 가로축: 짧으면 달·분기 이름, 길면 해가 바뀌는 곳에 연도
    var yr = pts.map(function (p) { var m = /^(\d+)년/.exec(p[0]); return !m ? 0 : m[1].length === 4 ? +m[1] : +m[1] + (+m[1] > 80 ? 1900 : 2000); }), span = yr[n - 1] - yr[0];
    if (span >= 5 && c.freq !== "연간") {
      var ys = Math.ceil(span / 10); ys = ys > 2 ? 5 : ys;
      pts.forEach(function (p, i) { if (i && yr[i] !== yr[i - 1] && yr[i] % ys === 0) g += '<line x1="' + X(i).toFixed(1) + '" x2="' + X(i).toFixed(1) + '" y1="' + (H - G.B) + '" y2="' + (H - G.B + 4) + '" stroke="' + K.mute + '"/>' + txt(X(i), H - 6, "middle", K.mute, String(yr[i])); });
    } else {
      var step = Math.ceil(n / 7);
      pts.forEach(function (p, i) { if ((n - 1 - i) % step === 0) g += txt(X(i), H - 6, i === n - 1 && !c.bars ? "end" : i === 0 && !c.bars ? "start" : "middle", K.mute, p[0]); });
    }
    g += '<g class="hx" visibility="hidden"><line y1="' + G.T + '" y2="' + (H - G.B) + '" stroke="' + K.mute + '" stroke-dasharray="2 2"/>' + (c.bars ? "" : '<circle r="3.5" fill="' + K.up + '"/>') + "</g>";
    return '<svg data-eco-svg="' + esc(c.name) + '" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(c.name + " 그래프, " + pts[0][0] + "부터 " + pts[n - 1][0] + "까지") + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + g + "</svg>";
  }
  // 그래프 위에서 마우스를 따라 그 달의 값을 보여 줌
  var ecoHov = null;
  function ecoHover(svg, e) {
    var c = ecoAll().filter(function (x) { return x.name === svg.getAttribute("data-eco-svg"); })[0]; if (!c) return;
    var G = ecoGeo(c), hx = svg.querySelector(".hx"), rd = svg.parentNode.querySelector(".rd"), i = G.n - 1;
    if (e) {
      var r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * G.W - G.L;
      i = Math.max(0, Math.min(G.n - 1, c.bars ? Math.floor(x / G.bw) : Math.round(x / (G.W - G.L - G.R) * (G.n - 1))));
      var ln = hx.querySelector("line"), dot = hx.querySelector("circle"), y = G.v[i];
      ln.setAttribute("x1", G.X(i)); ln.setAttribute("x2", G.X(i));
      if (dot) { dot.setAttribute("cx", G.X(i)); dot.setAttribute("cy", G.Y(Math.max(G.lo, Math.min(G.hi, y)))); }
    }
    hx.setAttribute("visibility", e ? "visible" : "hidden"); if (rd) rd.textContent = ecoAt(c, G, i);
  }
  document.addEventListener("mousemove", function (e) {
    var s = cur === "eco" && ECO && e.target.closest ? e.target.closest("[data-eco-svg]") : null;
    if (ecoHov && ecoHov !== s && document.contains(ecoHov)) ecoHover(ecoHov);
    ecoHov = s; if (s) ecoHover(s, e);
  });
  function ecoLive(c) { var q = c.live && Q(c.live); return q && q.p != null && !q.stale ? q : null; }
  function ecoTag(c) { return c.no ? '<i class="k9" title="『경제지표 9』의 ' + c.no + '번째 지표">핵심 ' + c.no + "</i>" : ""; }
  var ecoOpen = {};  // 펼쳐 둔 지표 (이름). 시세가 갱신되어 화면을 다시 그려도 그대로
  function ecoAll() { return ECO.chapters.reduce(function (a, c) { return a.concat(c.items); }, []).concat(ECO.firms || []); }
  // 한 줄: 지표 · 값 · 판단 · 기준. 누르면 아래에 그래프와 읽는 법
  function ecoRow(c) {
    if (c.empty) return '<div class="ecr"><div class="ecb"><span class="ecn">' + ecoTag(c) + "<b>" + esc(c.name) + '</b></span><span class="w">' + (ecoBusy ? "받는 중…" : "아직 받지 못했어요") + "</span></div></div>";
    var q = ecoLive(c), on = !!ecoOpen[c.name];
    return '<div class="ecr' + (on ? " on" : "") + '"><button class="ecb" data-eco="' + esc(c.name) + '" aria-expanded="' + on + '"><span class="ecn">' + ecoTag(c) + "<b>" + esc(c.name) + "</b></span>" +
      '<span class="vl"><b class="num">' + (c.signed && c.value > 0 ? "+" : "") + ecoNum(q ? q.p : c.value, c.dec) + "</b><small>" + esc(c.unit) + "</small>" + (q ? '<small class="num ' + cls(q.chp) + '">' + pct(q.chp) + "</small>" : "") + "</span>" +
      '<span class="es t-' + c.tone + '">' + (c.state ? "<i>" + (TONE[c.tone] || "") + "</i>" + esc(c.state) : "") + "</span>" +
      '<span class="w">' + (q ? "지금 값" : esc(c.asof)) + " · " + esc(c.freq || "") + '</span><i class="ar" aria-hidden="true">▾</i></button>' + (on ? ecoMore(c, q) : "") + "</div>";
  }
  function ecoMore(c, q) {
    var G = ecoGeo(c);
    return '<div class="ecd"><div class="g"><p class="lg">' + (c.second ? "<i></i>" + esc(c.name) + '<i class="d"></i>' + esc(c.second.name) : "") + '<span class="rd num">' + (G.n ? esc(ecoAt(c, G, G.n - 1)) : "") + "</span></p>" + ecoSvg(c) + "</div><div>" +
      "<p><b>읽는 법</b>" + esc(c.how) + "</p>" + (c.book ? "<p><b>책 기준</b>" + esc(c.book) + "</p>" : "") + (c.note ? "<p><b>덧붙임</b>" + esc(c.note) + "</p>" : "") +
      '<p class="mt">그래프는 ' + esc(c.freq || "") + (c.byday ? " (달마다 마지막 값)" : "") + (G.n ? " · " + esc(G.pts[0][0]) + "부터" : "") + (G.clip ? " · 크게 튄 때는 그래프 밖에 있어요" : "") + (q ? " · 월평균 " + ecoNum(c.value, c.dec) + " (" + esc(c.asof) + ")" : " · " + esc(c.asof) + " 기준") + " · 출처 " + esc(c.src) + "</p>" +
      (c.sym ? '<p class="mt"><button class="re-btn" data-sym="' + esc(c.sym) + '">종목 보기</button></p>' : "") + "</div></div>";
  }
  function ecoRows(a) { return '<div class="ecl">' + a.map(ecoRow).join("") + "</div>"; }
  function viewECO() {
    var E = ECO;
    var bar = '<div class="re-meta eco-meta">' + (ecoBusy ? '<span class="re-spin"></span>' + (E ? "새로 발표된 것이 있는지 확인 중" : "처음이라 3~4년 치를 받는 중이에요 (1분쯤)") : E && E.at ? "마지막으로 받은 때 " + kst(E.at, true) + (E.next ? " · 다음 확인 " + kst(E.next, true) : "") : "") +
      (native ? ' <button class="re-btn" data-eco-refresh' + (ecoBusy ? " disabled" : "") + ">↻ 다시 받기</button>" : "") + "</div>" +
      (ecoErr ? '<div class="re-warn">' + esc(ecoErr) + "</div>" : "") + (E && E.errors && E.errors.length ? '<div class="re-warn">못 받은 것 · ' + esc(E.errors.slice(0, 3).join(" · ")) + (E.errors.length > 3 ? " 외 " + (E.errors.length - 3) + "개" : "") + " (저장해 둔 값을 보여 줘요)</div>" : "");
    if (!E) return bar + '<section class="pn"><div class="bd"><div class="empty-s" style="padding:40px 10px">' + (native ? "경제지표를 준비하고 있어요…" : "경제지표는 맥 앱에서 받아요.") + "</div></div></section>";
    var memo = ecoBook !== "nine", all = ecoAll();  // 장 순서 전체 / 『경제지표 9』에 나온 것만
    var nine = all.filter(function (x) { return x.no; }).sort(function (a, b) { return a.no - b.no; }).concat(E.firms || []), shown = memo ? all : nine;
    var seg = '<div class="eco-top"><span class="seg">' + [["memo", "전체"], ["nine", "핵심 9"]].map(function (o) {
      return '<button data-eco-book="' + o[0] + '" class="' + ((memo ? "memo" : "nine") === o[0] ? "on" : "") + '">' + o[1] + "</button>"; }).join("") + '</span><span class="seg" title="그래프 기간">' + [[5, "5년"], [10, "10년"], [20, "20년"], [0, "최대"]].map(function (o) {
      return '<button data-eco-years="' + o[0] + '" aria-pressed="' + (ecoYears === o[0]) + '" class="' + (ecoYears === o[0] ? "on" : "") + '">' + o[1] + "</button>"; }).join("") + '</span><button class="re-btn" data-eco-all>' + (shown.some(function (x) { return ecoOpen[x.name]; }) ? "모두 접기" : "모두 펼치기") + "</button>" + bar + "</div>";
    var key = '<div class="ivnote">' + (memo ? "<b>핵심</b> 표시는 『흔들리지 않는 투자를 위한 경제지표 9』의 지표 번호예요 · " : "") + '줄을 누르면 그래프와 읽는 법이 펼쳐져요 · ● 괜찮음·보통 ▲ 눈여겨볼 것 ■ 조심 · 색 판정은 널리 쓰는 읽는 법을 단순하게 옮긴 참고용이에요</div>';
    var now = '<section class="pn eco-now c12"><div class="bd"><div class="nowc">' + (E.now || []).map(function (n) { return '<span class="es t-' + n[1] + '"><i>' + (TONE[n[1]] || "") + "</i><small>" + esc(n[0]) + "</small>" + esc(n[2]) + "</span>"; }).join("") + "</div><p>" + esc(E.say || "") + "</p></div></section>";
    if (!memo) return seg + '<div class="grid">' + now + panel("핵심 9", "흔들리지 않는 투자를 위한 경제지표 9", ecoRows(nine) + key, { cls: "c12", ex: "9가지 + 보너스(영업이익)" }) + "</div>";
    return seg + '<div class="grid">' + now + E.chapters.map(function (c) {
      var qs = (c.quotes || []).map(function (g) {
        var cells = g[1].map(function (sym) {
          var q = Q(sym); if (!q || q.p == null) return "";
          var hi = q.h52 ? (q.p / q.h52 - 1) * 100 : null;
          return '<div data-sym="' + esc(sym) + '"><span class="n">' + esc(nm(sym)) + '</span><span class="v num">' + price(sym) + '</span><span class="c num ' + cls(q.chp) + '">' + pct(q.chp) + "</span>" +
            (hi != null ? '<span class="h">52주 최고보다 <b class="num">' + pct(hi) + "</b></span>" : sym === "^VIX" ? '<span class="h">' + (q.p >= 30 ? "공포 구간 (30 이상)" : q.p >= 20 ? "불안 (20~30)" : "차분함 (20 아래)") + "</span>" : "") + "</div>";
        }).join("");
        return cells ? '<h4 class="eco-g">' + esc(g[0]) + '</h4><div class="mini eco-q">' + cells + "</div>" : "";
      }).join("");
      if (c.fg) qs = '<h4 class="eco-g">공포·탐욕지수를 이루는 7가지 <small>0 공포 ~ 100 탐욕 · CNN</small></h4><div class="fgs">' + c.fg.map(function (x) {
        return '<div><span class="n">' + esc(x.n) + "<small>" + esc(x.h) + '</small></span><i class="fgb"><u class="t-' + x.s[0] + '" style="left:' + Math.max(0, Math.min(100, x.v)) + '%"></u></i><b class="num">' + x.v + '</b><span class="es t-' + x.s[0] + '">' + esc(x.s[1]) + "</span></div>";
      }).join("") + "</div>" + qs;
      var firms = c.no === "10장" && (E.firms || []).length ? '<h4 class="eco-g">실적 (바텀업)</h4>' + ecoRows(E.firms) : "";
      return panel(c.no, c.title, '<p class="eco-say">' + esc(c.text) + "</p>" + (c.items.length ? ecoRows(c.items) : "") + qs + firms,
        { cls: "c12", ex: (c.links || []).map(function (l) { return '<a href="' + esc(l[1]) + '" target="_blank" rel="noopener">' + esc(l[0]) + " ↗</a>"; }).join(" · ") });
    }).join("") + panel("원칙", "변하지 않는 다섯 가지", '<ol class="eco-rule"><li>가격은 오르내리고 사이클은 반복되지만, 기술은 진보하고 경제는 성장한다</li><li>인플레이션은 거의 항상 있다</li><li>반도체 산업의 성장은 이어진다 (전기차·데이터센터·AI)</li><li>정치 이벤트는 반복된다</li><li>미국 증시는 길게 보면 올라왔다</li></ol>' + key, { cls: "c12", ex: "내 메모에서" }) + "</div>";
  }
  document.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    if (e.target.closest("[data-eco-refresh]")) { ecoCall("refresh"); return; }
    var bk = e.target.closest("[data-eco-book]");
    if (bk) { ecoBook = bk.getAttribute("data-eco-book"); try { localStorage.setItem("dailyGallery.ecoBook", ecoBook); } catch (er) {} ecoPaint(); return; }
    var yb = e.target.closest("[data-eco-years]");
    if (yb) { ecoYears = +yb.getAttribute("data-eco-years"); try { localStorage.setItem("dailyGallery.ecoYears", ecoYears); } catch (er) {} ecoPaint(); return; }
    if (e.target.closest("[data-eco-all]") && ECO) {
      var on = Object.keys(ecoOpen).length && document.querySelector("#iv .ecr.on"); ecoOpen = {};
      if (!on) document.querySelectorAll("#iv [data-eco]").forEach(function (x) { ecoOpen[x.getAttribute("data-eco")] = 1; });
      ecoPaint(); return;
    }
    var b = e.target.closest("[data-eco]"); if (!b || !ECO) return;
    var name = b.getAttribute("data-eco"), c = ecoAll().filter(function (x) { return x.name === name; })[0]; if (!c) return;
    if (ecoOpen[name]) delete ecoOpen[name]; else ecoOpen[name] = 1;
    var row = b.parentNode, box = document.createElement("div"); box.innerHTML = ecoRow(c);  // 이 줄만 바꿔서 화면이 튀지 않게
    var nw = box.firstChild; row.parentNode.replaceChild(nw, row); nw.querySelector("[data-eco]").focus({ preventScroll: true });
    var ab = document.querySelector("#iv [data-eco-all]"); if (ab) ab.textContent = document.querySelector("#iv .ecr.on") ? "모두 접기" : "모두 펼치기";
  });

  // ---------------------------------------------------------------- 지수선물: 밤·아침엔 '장전 분위기'(야간선물 먼저), 낮엔 주간 선물 먼저
  function futNight() {  // 15:45~다음 날 08:45, 주말이면 야간 쪽을 먼저
    var d = new Date(Date.now() + 9 * 3600e3), hm = d.getUTCHours() * 100 + d.getUTCMinutes(), w = d.getUTCDay();
    return w === 0 || w === 6 || hm < 845 || hm >= 1545;
  }
  function futState(s, q) {
    if (!q) return "자료 없음";
    if (q.stale) return "지난 값";
    if (/^KN-/.test(s)) return q.st === "open" ? "야간장 거래 중" : kst(q.t, true) + " 마감";
    if (/^KF-/.test(s)) return q.st === "open" ? "거래 중" : q.st === "pre" ? "동시호가" : kst(q.t, true) + " 마감";
    return q.st === "open" ? "거래 중" : "마감";
  }
  function futPanel(cls_, usFirst) {
    var night = futNight(), us = ["ES=F", "NQ=F"], kn = ["KN-K200", "KN-KQ150"], kf = ["KF-K200", "KF-KQ150"];
    var list = (usFirst ? us.concat(night ? kn : kf) : night ? kn.concat(us, kf) : kf.concat(us, kn)).filter(Q);
    if (!list.length) return "";
    var cards = list.map(function (s) {
      var q = Q(s);
      return '<div class="fut' + (q.stale ? " stale" : "") + '" data-sym="' + esc(s) + '"><div class="fh"><b>' + esc(nm(s)) + "</b><small>" + esc(futState(s, q)) + "</small></div>" +
        '<div class="fp"><span class="num">' + price(s) + '</span><span class="chp num ' + cls(q.chp) + '">' + pct(q.chp) + "</span></div>" +
        '<div class="fb">' + (q.exp ? '예상 <b class="num">' + fmt(q.exp, 2) + '</b> <span class="' + cls(q.expp) + '">' + pct(q.expp) + "</span>" : (q.bn ? "주간 종가 " : "전일 ") + '<span class="num">' + fmt(q.pc, 2) + "</span> · " + chg(s)) + "</div>" +
        spark(s, 200, 34) + "</div>";
    }).join("");
    var side = ["KRW=X", "^SOX", "^VIX"].filter(Q).map(function (s) { var q = Q(s); return "<span>" + esc(nm(s)) + ' <b class="num">' + price(s) + '</b> <span class="num ' + cls(q.chp) + '">' + pct(q.chp) + "</span></span>"; }).join("");
    var noKr = !usFirst && !list.some(function (s) { return /^K[FN]-/.test(s); });
    return panel("FUT", night && !usFirst ? "장전 분위기 · 지수선물" : "지수선물", '<div class="futs">' + cards + '</div><div class="futx">' + side + "</div>" +
      (noKr ? '<div class="ivnote">코스피200·코스닥150 선물은 한투 앱키가 있을 때 보여요.</div>' : ""), { cls: cls_, ex: "야간선물 18:00~06:00 · 누르면 차트" });
  }
  function viewAll() {
    var ix = [{ title: "국내", rows: cfg("indices_kr") }, { title: "미국", rows: cfg("indices_us") }, { title: "아시아 · 유럽", rows: cfg("indices_global") }];
    var macro = [
      { title: "환율", rows: cfg("fx").slice(0, 5) },
      { title: "美 국채 금리", rows: cfg("rates_us").filter(function (r) { return r[0] === "US1Y" || r[0] === "^TNX" || r[0] === "^TYX"; }).map(function (r) { return [r[0], r[1], "y"]; }) },
      { title: "원자재", rows: cfg("cmdty").filter(function (r) { return ["CL=F", "GC=F", "SI=F", "HG=F"].indexOf(r[0]) >= 0; }) },
      { title: "가상자산", rows: cfg("crypto").slice(0, 2) }];
    var sb = '<h4 style="margin:2px 0 4px;font-size:11px;color:' + K.soft + '">국내 대형주</h4>' + sectorBars(cfg("basket_kr")) +
      '<h4 style="margin:10px 0 4px;font-size:11px;color:' + K.soft + '">미국 대형주</h4>' + sectorBars(cfg("basket_us"));
    return '<div id="iv-a"><div class="grid">' + (window.MorningView && M ? window.MorningView.panel(M.morning, "c12") : "") + futPanel("c12") +
      panel("WEI", "세계 주요 지수", qtable(ix), { cls: "c7", np: true, ex: "클릭하면 상세" }) +
      panel("MAC", "환율 · 금리 · 원자재 · 코인", qtable(macro), { cls: "c5", np: true }) + "</div></div>" +
      infoPanel() +
      '<div id="iv-b">' + viewAllB() + "</div>";
  }
  function viewAllB() {
    var sb = '<h4 style="margin:2px 0 4px;font-size:11px;color:' + K.soft + '">국내 대형주</h4>' + sectorBars(cfg("basket_kr")) +
      '<h4 style="margin:10px 0 4px;font-size:11px;color:' + K.soft + '">미국 대형주</h4>' + sectorBars(cfg("basket_us"));
    return '<div class="grid">' + watchPanel(MKS, "c7") +
      '<div class="c5 stack">' + newsPanel(null, 14, "TOP", "주요 뉴스", "") + panel("SEC", "업종별 등락 (대형주 비중 가중)", sb) + "</div>" + sigPanel(MKS, "c12") + (window.AlertView ? window.AlertView.panel("c12") : "") + "</div>";
  }
  // 시황 인포그래픽 (예전 '시황 인포그래픽' 탭): 날짜 고르기 + 그날 인포그래픽
  function infoList() { return ((window.GALLERY && window.GALLERY.infographics) || []).slice().sort(function (a, b) { return a.date < b.date ? 1 : -1; }); }
  function infoPanel() {
    var list = infoList();
    if (!list.length) return '<section class="pn info-pn" id="iv-info"><h3><span class="code">INFO</span>시황 인포그래픽</h3><div class="bd"><div class="empty-s">아직 저장된 인포그래픽이 없어요. 매일 07:52·19:52 Claude 예약 작업이 <code>infographics/날짜.html</code>로 저장해요.</div></div></section>';
    var curI = list.filter(function (x) { return x.date === infoDate; })[0] || list[0];
    infoDate = curI.date;
    var i = list.indexOf(curI);
    var WD = ["일", "월", "화", "수", "목", "금", "토"];
    var lab = function (d) { var p = d.split("-"); return p[1] + "." + p[2] + " (" + WD[new Date(+p[0], +p[1] - 1, +p[2]).getDay()] + ")"; };
    var sel = '<select id="iv-info-sel" aria-label="날짜">' + list.map(function (x) { return '<option value="' + esc(x.date) + '"' + (x === curI ? " selected" : "") + ">" + esc(lab(x.date)) + "</option>"; }).join("") + "</select>";
    var ex = '<button class="ibtn" data-info-step="1"' + (i >= list.length - 1 ? " disabled" : "") + ' title="이전 날">‹</button>' + sel +
      '<button class="ibtn" data-info-step="-1"' + (i <= 0 ? " disabled" : "") + ' title="다음 날">›</button>' +
      '<button class="ibtn add" data-note-add data-info="' + esc(curI.date) + '">＋ 아이디어</button>' +
      (native ? '<button class="ibtn" data-update="rebuild" title="새로 저장된 인포그래픽 파일을 다시 읽어요">↻ 다시 읽기</button>' : "") +
      '<a href="' + esc(curI.file) + '" target="_blank">새 창 ↗</a>';
    return '<section class="pn info-pn" id="iv-info"><h3><span class="code">INFO</span>시황 인포그래픽<span class="ihd">' + esc(curI.headline || "") + '</span><span class="ex">' + ex + "</span></h3>" +
      '<div class="bd np"><iframe id="iv-info-frame" data-date="' + esc(curI.date) + '" src="' + esc(curI.file) + '" title="' + esc(curI.date) + ' 시황 인포그래픽"></iframe></div></section>';
  }
  function setInfoDate(d) {
    infoDate = d;
    var el = document.getElementById("iv-info");
    if (el) { el.outerHTML = infoPanel(); }
  }
  // ---------------------------------------------------------------- 선물 미결제약정
  function num0(v) { return v == null ? "—" : Math.round(v).toLocaleString("en-US"); }
  function sgn0(v) { return v == null ? "" : (v > 0 ? "+" : v < 0 ? "−" : "±") + Math.abs(Math.round(v)).toLocaleString("en-US"); }
  function mmdd(ds) { return ds ? (+ds.slice(4, 6)) + "/" + (+ds.slice(6, 8)) : ""; }
  // 막대 = 미결제(왼쪽 눈금), 선 = 가격·순매수(오른쪽 눈금). 막대 색: 전보다 늘면 장밋빛, 줄면 보라
  function oiChart(labels, bars, line, W, H, lineName) {
    var L = 4, R = 4, T = 12, B = 16, n = bars.length;
    var bv = bars.filter(function (v) { return v != null; });
    if (n < 1 || !bv.length) return '<div class="empty-s">기록이 쌓이면 그려져요</div>';
    var bmax = Math.max.apply(null, bv), bmin = Math.min.apply(null, bv);
    var lo = bmin - (bmax - bmin) * 0.6, hi = bmax + (bmax - bmin) * 0.1 || bmax * 1.05 || 1;
    if (lo < 0 || bmax === bmin) lo = bmin * 0.9;
    var slot = (W - L - R) / n, bw = Math.max(2, Math.min(18, slot * 0.66));
    var Y = function (v) { return T + (hi - v) / ((hi - lo) || 1) * (H - T - B); };
    var out = "";
    bars.forEach(function (v, i) {
      if (v == null) return;
      var x = L + slot * i + (slot - bw) / 2, y = Y(v), pv = i ? bars[i - 1] : null;
      out += '<rect x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(1, H - B - y).toFixed(1) +
        '" rx="1.5" fill="' + (pv == null ? K.ln2 : v >= pv ? K.up : K.dn) + '" opacity=".75"><title>' + esc(labels[i] + " · 미결제 " + num0(v)) + "</title></rect>";
    });
    var lv = (line || []).filter(function (v) { return v != null; });
    if (lv.length >= 2) {
      var l1 = Math.min.apply(null, lv), l2 = Math.max.apply(null, lv), pad = (l2 - l1) * 0.12 || Math.abs(l2) * 0.01 || 1;
      var YL = function (v) { return T + (l2 + pad - v) / (l2 - l1 + 2 * pad) * (H - T - B); };
      var pts = line.map(function (v, i) { return v == null ? null : (L + slot * i + slot / 2).toFixed(1) + "," + YL(v).toFixed(1); }).filter(Boolean);
      out += '<polyline fill="none" stroke="' + K.hi + '" stroke-width="1.6" points="' + pts.join(" ") + '"/>';
      if (l1 < 0 && l2 > 0) out += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + YL(0).toFixed(1) + '" y2="' + YL(0).toFixed(1) + '" stroke="' + K.ref + '" stroke-dasharray="2 3"/>';
    }
    var tl = '<text x="' + L + '" y="' + (H - 3) + '" fill="' + K.mute + '" font-size="10">' + esc(labels[0]) + "</text>" +
      (n > 1 ? '<text x="' + (W - R) + '" y="' + (H - 3) + '" fill="' + K.mute + '" font-size="10" text-anchor="end">' + esc(labels[n - 1]) + "</text>" : "");
    return '<svg class="oic" viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + out + tl + "</svg>" +
      (lv.length >= 2 ? '<div class="oil"><i class="b"></i>미결제 <i class="l"></i>' + esc(lineName) + "</div>" : "");
  }
  function oiCard(head, sub, big, delta, chart) {
    return '<div class="oicard"><div class="oih"><b>' + esc(head) + "</b><small>" + esc(sub) + '</small></div><div class="oiv"><span class="num">' + big + "</span>" +
      (delta ? ' <span class="num ' + delta[1] + '">' + delta[0] + "</span>" : "") + "</div>" + chart + "</div>";
  }
  function krOI() {
    var o = (M && M.oi && M.oi.kr) || [];
    if (!o.length) return '<div class="empty-s">한투 키가 있으면 장중 5분마다 미결제약정을 기록해요. 아직 기록이 없어요.</div>';
    var first = null;
    var cards = o.map(function (x) {
      var d = x.daily || [];
      first = !first || (d[0] && d[0][0] < first) ? (d[0] && d[0][0]) : first;
      var chart;
      var nT = d.filter(function (r) { return r[1] != null; }).length, nF = d.filter(function (r) { return r[2] != null; }).length;
      if (nT >= 2) {
        chart = oiChart(d.map(function (r) { return mmdd(r[0]); }), d.map(function (r) { return r[1]; }), d.map(function (r) { return r[3]; }), 300, 96, "선물 가격");
      } else if (nF >= 2) {
        chart = oiChart(d.map(function (r) { return mmdd(r[0]); }), d.map(function (r) { return r[2]; }), d.map(function (r) { return r[3]; }), 300, 96, "선물 가격") +
          '<div class="ivnote">기록이 쌓이기 전이라 근월물 미결제(전일은 한투의 전일 대비로 계산)로 보여 줘요</div>';
      } else {
        var t = x.today || [];
        chart = oiChart(t.map(function (r) { return kst(r[0]); }), t.map(function (r) { return r[1]; }), t.map(function (r) { return r[2]; }), 300, 96, "선물 가격") +
          '<div class="ivnote">아직 하루치라 오늘 장중 기록으로 보여 줘요</div>';
      }
      return oiCard(x.name, "근월물 " + (x.front_code || "") + " · " + num0(x.front) + "계약" + (x.d_front != null ? " (" + sgn0(x.d_front) + ")" : "") + " · " + fmt(x.price, 2),
        num0(x.total) + "<small>계약</small>", x.d_total != null ? [sgn0(x.d_total), x.d_total > 0 ? "up" : x.d_total < 0 ? "dn" : "fl"] : null, chart);
    }).join("");
    var at = M.oi.kr_at ? kst(M.oi.kr_at, true) : "";
    return '<div class="oig">' + cards + '</div><div class="ivnote">막대 = 전체 월물 미결제 합계(날마다 마지막 기록), 선 = 근월물 가격. 한투는 지난 날짜의 미결제를 주지 않아 이 앱이 장중 5분마다 ' +
      "<code>data/market.db</code>에 쌓아요" + (first ? " · " + mmdd(first) + "부터" : "") + (at ? " · 마지막 기록 " + esc(at) : "") + "</div>";
  }
  function cotOI(market) {
    var all = (M && M.oi && M.oi.cot) || [], o = all.filter(function (x) { return x.market === market; });
    if (!o.length) return '<div class="empty-s">' + (M && M.oi && M.oi.cot_error ? "CFTC 자료를 받지 못했어요 · " + esc(M.oi.cot_error) : "한투 키가 있으면 12시간마다 CFTC 주간 자료를 받아요. 아직 없어요.") + "</div>";
    return '<div class="oig">' + o.map(function (x) {
      var r = x.rows || [];
      return oiCard(x.name, x.prod + " · " + mmdd(x.date) + " 기준 · 투기 순매수 " + sgn0(x.net) + (x.d_net != null ? " (주간 " + sgn0(x.d_net) + ")" : ""),
        num0(x.oi) + "<small>계약</small>", x.d_oi != null ? [sgn0(x.d_oi), x.d_oi > 0 ? "up" : x.d_oi < 0 ? "dn" : "fl"] : null,
        oiChart(r.map(function (y) { return mmdd(y[0]); }), r.map(function (y) { return y[1]; }), r.map(function (y) { return y[2]; }), 300, 96, "투기 순매수"));
    }).join("") + '</div><div class="ivnote">CFTC 주간 보고(화요일 기준, 금요일 발표) · 막대 = 전체 미결제, 선 = 투기(비상업) 매수−매도. 최근 26주</div>';
  }
  function viewKR() {
    var b = cfg("basket_kr");
    return '<div class="grid">' + cfg("indices_kr").map(function (x) { return '<div class="c4">' + indexCard(x[0], 420, 150) + "</div>"; }).join("") + futPanel("c12") +
      panel("HMAP", "국내 대형주 히트맵 · 칸 크기 = 시가총액 비중(대략)", heatmap(b, "kr"), { cls: "c8 hmp", np: true, ex: legend() }) +
      '<div class="c4 stack">' + panel("FX", "환율", miniStrip(["KRW=X", "JPYKRW=X", "EURKRW=X", "CNYKRW=X"])) +
      panel("BRD", "상승·하락 · 업종", marketBreadth() + breadth(b) + sectorBars(b)) + panel("MOV", "등락 상위", movers(b, 5)) + "</div>" +
      panel("OI", "선물 미결제약정 · 국내 지수선물", krOI(), { cls: "c12" }) +
      watchPanel(["kr"], "c8") + newsPanel("kr", 14, "NWS", "국내 증시 뉴스", "c4") + (window.FlowView && M ? window.FlowView.panel(M.flow, watchList("kr").map(function (w) { return [w.symbol, w.name]; }), "c12") : "") + sigPanel(["kr"], "c12") + "</div>";
  }
  function viewUS() {
    var b = cfg("basket_us"), main = ["^GSPC", "^IXIC", "^DJI", "^SOX"];
    var rest = cfg("indices_us").map(function (x) { return x[0]; }).filter(function (s) { return main.indexOf(s) < 0 && s !== "ES=F" && s !== "NQ=F"; }).concat(["^TNX", "DX-Y.NYB"]);
    return '<div class="grid">' + main.map(function (s) { return '<div class="c3">' + indexCard(s, 320, 130) + "</div>"; }).join("") + futPanel("c12", true) +
      '<div class="c12">' + miniStrip(rest) + "</div>" +
      panel("HMAP", "미국 대형주 히트맵 · 칸 크기 = 시가총액 비중(대략)", heatmap(b, "us"), { cls: "c8 hmp", np: true, ex: legend() }) +
      '<div class="c4 stack">' + panel("BRD", "상승·하락 · 업종", breadth(b) + sectorBars(b)) + panel("MOV", "등락 상위", movers(b, 5)) +
      panel("WEI", "아시아 · 유럽 지수", qtable([{ rows: cfg("indices_global") }]), { np: true }) + "</div>" +
      panel("COT", "미국 지수선물 미결제약정 · CFTC 주간", cotOI("us"), { cls: "c12" }) +
      watchPanel(["us"], "c8") + newsPanel("us", 14, "NWS", "해외 증시 뉴스", "c4") + sigPanel(["us"], "c12") + "</div>";
  }
  function yieldCurve() {
    var r = cfg("rates_us"), W = 560, H = 210, L = 40, R = 16, T = 18, B = 26;
    var now = r.map(function (x) { var q = Q(x[0]); return q && q.p != null ? q.p : null; });
    var prev = r.map(function (x) { var q = Q(x[0]); return q && q.pc != null ? q.pc : null; });
    var vals = now.concat(prev).filter(function (v) { return v != null; });
    if (!vals.length) return '<div class="empty-s">금리 자료 없음</div>';
    var lo = Math.min.apply(null, vals) - 0.1, hi = Math.max.apply(null, vals) + 0.1;
    var X = function (i) { return L + i * (W - L - R) / (r.length - 1); }, Y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B); };
    var line = function (arr, st) {
      var p = arr.map(function (v, i) { return v == null ? null : X(i).toFixed(1) + "," + Y(v).toFixed(1); }).filter(Boolean).join(" ");
      return '<polyline fill="none" points="' + p + '" ' + st + "/>";
    };
    var g = "";
    for (var k = 0; k <= 4; k++) { var v = lo + (hi - lo) * k / 4, yy = Y(v); g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + yy.toFixed(1) + '" y2="' + yy.toFixed(1) + '" stroke="' + K.grid + '"/><text x="' + (L - 6) + '" y="' + (yy + 4).toFixed(1) + '" fill="' + K.mute + '" font-size="10.5" text-anchor="end">' + v.toFixed(2) + "</text>"; }
    var dots = now.map(function (v, i) {
      if (v == null) return "";
      return '<circle cx="' + X(i).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="3.5" fill="' + K.up + '"/><text x="' + X(i).toFixed(1) + '" y="' + (Y(v) - 8).toFixed(1) + '" fill="' + K.hi + '" font-size="11" text-anchor="middle">' + v.toFixed(2) + "</text>" +
        '<text x="' + X(i).toFixed(1) + '" y="' + (H - 8) + '" fill="' + K.soft + '" font-size="11" text-anchor="middle">' + esc(r[i][1].replace("美 ", "")) + "</text>";
    }).join("");
    var s210 = now[1] != null && now[3] != null ? Math.round((now[3] - now[1]) * 100) : null;
    return '<div class="yc"><svg viewBox="0 0 ' + W + " " + H + '" font-family="Inter Tight, -apple-system, Noto Sans KR, sans-serif">' + g + line(prev, 'stroke="' + K.mute + '" stroke-dasharray="4 3" stroke-width="1.4"') +
      line(now, 'stroke="' + K.up + '" stroke-width="2"') + dots + "</svg>" +
      '<div class="ivnote">실선 = 지금 · 점선 = 전일' + (s210 != null ? " · 10년−2년 금리차 <b class=\"num " + (s210 >= 0 ? "up" : "dn") + '">' + (s210 > 0 ? "+" : "") + s210 + "bp</b>" + (s210 < 0 ? " (역전)" : "") : "") + ((Q("UST2Y") || {}).asof ? " · 2년·5년은 미국 재무부 " + mmdd(Q("UST2Y").asof.replace(/-/g, "")) + " 마감 금리" : "") + "</div></div>" +
      qtable([{ rows: r.map(function (x) { return [x[0], x[1], "y"]; }).concat(cfg("rates_other").map(function (x) { return [x[0], x[1], "y"]; })) }], { noSpark: false });
  }
  function krRates() {
    var k = M && M.kr_rates;
    if (!k || k.need_key) return '<div class="ivnote">국고채 금리는 <b>한투 키</b>(<code>kis.env</code>)가 있으면 한투에서 받아요.<br>' +
      '한투 대신 한국은행 ECOS를 쓰려면 <a href="https://ecos.bok.or.kr/api/#/AuthKeyApply" target="_blank" rel="noopener">인증키 신청 ↗</a> 후 <code>settings.json</code>에 <code>"ecos_api_key": "키"</code>.</div>';
    if (!k.items || !k.items.length) return '<div class="empty-s">한국 금리를 받지 못했어요' + (k.errors && k.errors.length ? " · " + esc(k.errors[0]) : "") + "</div>";
    return '<table class="q"><tr><th>구분 · ' + (k.src === "kis" ? "한투" : "한국은행") + '</th><th>금리</th><th>전일 대비</th><th>기준일</th></tr>' + k.items.map(function (x) {
      return '<tr><td class="nmc">' + esc(x.n) + '</td><td class="n">' + (x.v != null ? x.v.toFixed(3) + "%" : "—") + '</td><td class="n ' + cls(x.bp) + '">' + (x.bp == null ? "—" : (x.bp > 0 ? "+" : x.bp < 0 ? "−" : "") + Math.abs(x.bp) + "bp") +
        '</td><td class="n">' + esc((x.d || "").slice(5).replace("-", ".")) + "</td></tr>";
    }).join("") + "</table>";
  }
  function cmdtyTiles() {
    var groups = {}, order = [];
    cfg("cmdty").forEach(function (c) { if (!groups[c[2]]) { groups[c[2]] = []; order.push(c[2]); } groups[c[2]].push(c); });
    return '<div class="tiles">' + order.map(function (g) {
      return groups[g].map(function (c) {
        var q = Q(c[0]);
        return '<div data-sym="' + esc(c[0]) + '" style="background:' + heat(q && q.chp) + '"><span class="g">' + esc(g) + '</span><span class="n">' + esc(c[1]) + '</span><span class="v">' + price(c[0]) +
          '</span><span class="c">' + pct(q && q.chp) + '</span><span class="u">' + esc(c[3] || "") + "</span>" + spark(c[0], 120, 26, "rgba(255,255,255,.85)") + "</div>";
      }).join("");
    }).join("") + "</div>";
  }
  function viewFX() {
    return '<div class="grid">' +
      panel("YCRV", "美 국채 금리 곡선", yieldCurve(), { cls: "c6" }) +
      panel("KRR", "한국 금리", krRates(), { cls: "c3", np: !!(M && M.kr_rates && M.kr_rates.items && M.kr_rates.items.length) }) +
      panel("FX", "환율", qtable([{ rows: cfg("fx") }], { noSpark: true }), { cls: "c3", np: true }) +
      panel("CMDT", "원자재 선물", cmdtyTiles(), { cls: "c8", ex: legend() }) +
      '<div class="c4 stack">' + panel("BOND", "채권 ETF", qtable([{ rows: cfg("bond_etf") }]), { np: true }) + "</div>" +
      panel("COT", "금리 · 원자재 · 통화 선물 미결제약정 · CFTC 주간", cotOI("fx"), { cls: "c12" }) +
      watchPanel(["fx"], "c8") + newsPanel("fx", 14, "NWS", "금리 · 환율 · 원자재 뉴스", "c4") + "</div>";
  }

  // ---------------------------------------------------------------- 머리(명령줄·상태줄·시세 띠)
  function lightText(st) { return st === "open" ? "장중" : st === "pre" ? "장전" : st === "post" ? "시간외" : "마감"; }
  function light(label, sym) { var q = Q(sym), st = (q && q.st) || "closed"; return '<span class="light ' + st + '"><i></i>' + esc(label) + " <b>" + lightText(st) + "</b></span>"; }
  // 못 받은 종목: 무엇을 · 왜 · 지금 화면엔 무엇이 보이는지
  function missList() {
    var out = [], e = (M && M.errors) || {}, k = (M && M.kis && M.kis.errors) || {};
    Object.keys(e).forEach(function (s) { out.push([s, e[s]]); });
    Object.keys(k).forEach(function (s) { if (/^K[FN]-/.test(s)) out.push([s, k[s]]); });
    return out;
  }
  function missWhy(r) {
    r = String(r || "");
    if (/Yahoo 쉬는 중|429/.test(r)) return "Yahoo가 요청이 많다며 막았어요. 15분 쉬었다 다시 받아요.";
    if (/Yahoo 다음 차례/.test(r)) return "Yahoo는 몇 분마다만 받아요. 다음 차례를 기다리는 중이에요.";
    if (/꺼짐/.test(r)) return "관리 › 설정에서 이 출처를 꺼 두었어요.";
    if (/한투 키 없음/.test(r)) return "한투 앱키가 있어야 받을 수 있어요 (kis.env).";
    if (/재무부/.test(r)) return "미국 재무부 자료를 받지 못했어요. 15분 뒤 다시 받아요.";
    if (/야간 값 없음/.test(r)) return "야간장이 막 열렸거나 쉬는 날이라 아직 체결이 없어요.";
    if (/curl|timed? ?out|resolve/i.test(r)) return "연결이 안 됐어요. 인터넷을 확인해 주세요. 다음 갱신 때 다시 받아요.";
    if (/한도 초과|초당/.test(r)) return "한투 요청이 몰렸어요. 다음 갱신 때 다시 받아요.";
    return "출처에서 값을 주지 않았어요. 다음 갱신 때 다시 받아요.";
  }
  function openMiss() {
    var l = missList(); closeDetail();
    var el = document.createElement("div"); el.id = "iv-dt";
    el.innerHTML = '<div class="dtb" role="dialog" aria-modal="true"><h3>못 받은 종목 <small>' + l.length + '개</small><button data-x aria-label="닫기">✕</button></h3><div class="in">' +
      (l.length ? '<ul class="missl">' + l.map(function (x) {
        var q = Q(x[0]);
        return "<li><b>" + esc(nm(x[0])) + "</b> <small>" + esc(x[0]) + "</small><p>" + esc(missWhy(x[1])) + '</p><p class="now">지금 화면: ' +
          (q && q.p != null ? "지난 값 " + (isYield(x[0]) ? q.p.toFixed(3) + "%" : price(x[0])) + (q.t ? " (" + esc(kst(q.t, true)) + " 기준)" : "") : "비어 있음") +
          '</p><p class="raw">' + esc(x[1]) + "</p></li>";
      }).join("") + "</ul>" : '<p class="rgw">지금은 모두 받고 있어요.</p>') +
      '<div class="act"><span class="hint">하루 넘게 못 받은 값은 화면에서 지워요 · Esc 닫기</span></div></div></div>';
    document.body.appendChild(el);
    el.addEventListener("click", function (e) { if (e.target === el || e.target.closest("[data-x]")) closeDetail(); });
  }
  document.addEventListener("click", function (e) { if (e.target.closest && e.target.closest("[data-miss]")) openMiss(); });
  function statusHtml() {
    var errs = missList();
    var left = Math.max(0, lastFetch() + periodMs() - Date.now());
    var upd = M && M.updated_at ? M.updated_at.slice(11, 19) : "—";
    var nk = 0, ny = 0, nu = 0, nt = 0, ki = (M && M.kis) || null;
    if (M && M.quotes) Object.keys(M.quotes).forEach(function (s) { var r = M.quotes[s].src; if (r === "kis") nk++; else if (r === "upbit") nu++; else if (r === "ust") nt++; else ny++; });
    var srcTxt = !M ? "" : ki && ki.on && !ki.error ? '<span title="한투 호출 ' + (ki.calls || 0) + '번">출처 <b style="color:' + K.hi + '">한투 ' + nk + "</b> · 업비트 " + nu + " · 야후 " + ny + (nt ? " · 美재무부 " + nt : "") + "</span>"
      : ki && ki.on && ki.error ? '<span class="err" title="' + esc(ki.error) + '">⚠ 한투 오류 → 야후로 받음 (' + esc(ki.error.slice(0, 40)) + "…)</span>"
      : '<span title="kis.env에 한투 앱키를 넣으면 한투 시세를 먼저 써요">출처 야후 ' + ny + " · 한투 키 없음</span>";
    return light("KRX", "^KS11") + light("NYSE", "^GSPC") + light("선물", "ES=F") + srcTxt +
      '<span>기준 <b class="num" style="color:' + K.ink + '">' + esc(upd) + "</b> KST</span>" +
      (native ? '<span>다음 갱신 <b class="num" id="iv-cd" style="color:' + K.hi + '">' + cd(left) + "</b></span>" : '<span>브라우저 보기 · 앱이 받은 파일을 주기마다 다시 읽어요</span>') +
      (errs.length ? '<button class="err miss" data-miss title="누르면 무엇을 왜 못 받았는지 보여요">⚠ ' + errs.length + "종목 못 받음 ›</button>" : "") +
      (lastErr ? '<span class="err">⚠ ' + esc(lastErr) + "</span>" : "") +
      '<span class="from" title="' + esc((M && M.source) || "") + '">' + esc((M && M.source) || "") + "</span>" +
      '<button class="rf' + (loading ? " busy" : "") + '" data-rf' + (loading ? " disabled" : "") + '><span class="spin"></span>' + (loading ? "받는 중…" : "↻ 새로고침 (R)") + "</button>";
  }
  function cd(ms) { var s = Math.ceil(ms / 1000); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
  function paintStatus() { var el = document.getElementById("iv-stat"); if (el) el.innerHTML = statusHtml(); }
  var TAPE_SEC = 90;
  function tape() {
    var syms = ["^KS11", "^KQ11", futNight() ? "KN-K200" : "KF-K200", "ES=F", "NQ=F", "^GSPC", "^IXIC", "^DJI", "^SOX", "^N225", "^HSI", "KRW=X", "^TNX", "CL=F", "GC=F", "KRW-BTC", "KRW-ETH"];
    var one = syms.filter(Q).map(function (s) {
      var q = Q(s), y = isYield(s);
      return '<span class="t num"><b>' + esc(nm(s)) + "</b>" + (y ? q.p.toFixed(3) + "%" : price(s)) + ' <span class="' + cls(q.chp) + '">' + (y ? bp(s) : pct(q.chp)) + "</span></span>";
    }).join("");
    // 다시 그려도 흐르던 자리에서 이어지게, 시작하는 자리를 시계로 정한다 (한 바퀴 TAPE_SEC초)
    return one ? '<div class="tape"><div style="animation-duration:' + TAPE_SEC + "s;animation-delay:-" + (Date.now() / 1000 % TAPE_SEC).toFixed(2) + 's">' + one + one + "</div></div>" : "";
  }
  /** 1분 갱신: 줄은 두고 글자만 바꾼다 (마우스를 올려 멈춰 둔 줄도 그대로) */
  function paintTape() {
    var el = document.querySelector("#iv .tape"), t = document.createElement("div");
    if (!el) return;
    t.innerHTML = tape();
    if (t.firstChild) el.firstChild.innerHTML = t.firstChild.firstChild.innerHTML; else el.remove();
  }
  function clockHtml() { return "서울 <b>" + tzTime("Asia/Seoul") + "</b> · 뉴욕 <b>" + tzTime("America/New_York") + "</b> · 런던 <b>" + tzTime("Europe/London") + "</b>"; }

  function render() {
    var main = document.getElementById("main");
    if (!main || !onTab()) return;
    var fr = document.getElementById("iv-info-frame");
    if (cur === "all" && M && fr && fr.getAttribute("data-date") === infoDate && document.getElementById("iv-a")) {
      // 1분마다 갱신할 때 인포그래픽은 다시 읽지 않음(읽던 위치 유지)
      var ae2 = document.activeElement, keep2 = ae2 && ae2.id && ae2.id.indexOf("iv-") === 0 ? { id: ae2.id, v: ae2.value, s: ae2.selectionStart } : null;
      paintTape();
      paintStatus();
      document.getElementById("iv-a").outerHTML = viewAll().split('<section class="pn info-pn"')[0];
      document.getElementById("iv-b").innerHTML = viewAllB();
      if (keep2) restoreInput(keep2);
      return;
    }
    if (cur === "sig" && M && window.ViewSig && window.ViewSig.same(M.views)) {  // 판단은 장이 끝날 때만 바뀌니 보던 차트를 그대로 둔다
      paintTape();
      paintStatus(); return;
    }
    if (cur === "pf" && document.getElementById("iv-pf")) {  // 내 성과는 perf.js가 따로 그림 (적던 내용이 지워지지 않게)
      paintTape();
      paintStatus(); return;
    }
    if (cur === "re" && reView === "move" && document.getElementById("iv-mv")) {  // 갈아타기 계산도 movecalc.js가 따로 그림
      paintTape();
      if (window.MoveCalc) window.MoveCalc.refresh();  // 실거래 자료가 바뀌었으면 단지 목록만 새로
      paintStatus(); return;
    }
    // 입력 중이던 칸은 다시 그린 뒤에도 그대로
    var ae = document.activeElement, keep = ae && ae.id && ae.id.indexOf("iv-") === 0 ? { id: ae.id, v: ae.value, s: ae.selectionStart } : null;
    var fk = SUBS.map(function (s) { return '<a href="#invest/' + s[0] + '" class="' + (s[0] === cur ? "on" : "") + '"><b>' + s[2] + "</b>" + esc(s[1]) + "</a>"; }).join("");
    var head = '<div class="cmd"><span class="logo">투자</span><div class="fk">' + fk + "</div>" +
      '<div class="go"><span>&gt;</span><input id="iv-go" placeholder="이름·티커 → 상세 / 관심 추가  (예: 삼성전자, 엔비디아, 비트코인, GC=F)   1~9 화면 · R 새로고침 · / 입력" autocomplete="off" spellcheck="false"><button data-go>GO</button></div>' +
      '<span class="clock" id="iv-clock">' + clockHtml() + "</span></div>" +
      '<div class="stat" id="iv-stat">' + statusHtml() + "</div>";
    var body;
    if (!M && cur === "re") body = viewRE();
    else if (!M && cur === "eco") body = viewECO();
    else if (cur === "pf") body = (M ? tape() : "") + (window.PerfView ? window.PerfView.html() : "");
    else if (!M) {
      body = '<div class="pn"><div class="bd"><div class="empty-s" style="padding:50px 10px">' +
        (native ? "시세를 받아오는 중이에요… (처음엔 10~20초 걸려요)" : "아직 받아 둔 시세가 없어요.<br>맥 앱에서 투자 탭을 열거나, 터미널에서 <code>python3 scripts/market.py</code>를 실행하세요.") + "</div></div></div>";
    } else {
      body = tape() + (cur === "kr" ? viewKR() : cur === "us" ? viewUS() : cur === "fx" ? viewFX() : cur === "cr" ? viewCR() : cur === "re" ? viewRE() : cur === "eco" ? viewECO() : cur === "sig" ? (window.ViewSig ? window.ViewSig.html(M.views) : "") : viewAll()) +
        '<div class="foot">시세는 한국투자증권 Open API(<code>kis.env</code>에 키가 있을 때)를 먼저 쓰고, 가상자산은 업비트(원화), 美 2·5년물은 미국 재무부 일별 금리, 한투에서 못 받은 것은 Yahoo Finance로 3분마다 받아요 · 1분마다 갱신 · 뉴스는 Google 뉴스 · 시황 인포그래픽은 매일 아침 Claude가 만들어 저장한 것이에요. 투자 권유가 아니라 참고용 화면이에요. ' +
        "관심종목은 <code>watchlist.json</code>, 히트맵 종목은 <code>scripts/market.py</code>의 BASKET_KR·BASKET_US에서 바꿀 수 있어요.</div>";
    }
    var wide = [].map.call(main.querySelectorAll("#iv .sgw"), function (e) { return e.scrollLeft; });  // 옆으로 넘겨 둔 표
    main.innerHTML = '<div id="iv">' + head + body + "</div>";
    [].forEach.call(main.querySelectorAll("#iv .sgw"), function (e, i) { if (wide[i]) e.scrollLeft = wide[i]; });
    fitHeatmaps();
    if (cur === "sig" && window.ViewSig) window.ViewSig.draw();
    if (keep) restoreInput(keep);
  }
  function restoreInput(keep) {
    var el = document.getElementById(keep.id);
    if (!el) return;
    el.value = keep.v; el.focus();
    try { el.setSelectionRange(keep.s, keep.s); } catch (e) {}
    if (keep.v) showSug(el);
  }

  // ---------------------------------------------------------------- 종목 상세
  // 1주·1달은 누를 때만 받아 온다 (5분 동안 다시 받지 않음)
  var chartMem = {};
  // 한 달 차트: DB에 쌓아 둔 일봉(data/market-bars.js)을 바로 읽어요. 시세 갱신이 도는 중이어도 기다리지 않아요
  var barsAt = 0;
  function loadBars(cb) {
    if (window.MARKET_BARS && Date.now() - barsAt < 30 * 1000) { cb(); return; }
    var s = document.createElement("script"), fin = function () { s.remove(); cb(); };
    s.src = "data/market-bars.js?t=" + Date.now();
    s.onload = function () { barsAt = Date.now(); fin(); }; s.onerror = fin;
    document.head.appendChild(s);
  }
  function monthBars(sym) {
    var b = (window.MARKET_BARS || {})[sym], q = Q(sym); if (!b || !b.p || b.p.length < 2) return null;
    var p = b.p.map(function (x) { return x.slice(); }), z = p[p.length - 1], day = function (t) { return new Date(t * 1000 + 324e5).toISOString().slice(0, 10); };
    if (q && q.p != null && !q.stale && q.t && /\.(KS|KQ)$|^KRW-|^\^K/.test(sym) && day(z[0]) === day(q.t)) { z[4] = q.p; z[2] = Math.max(z[2], q.p); z[3] = Math.min(z[3], q.p); }  // 오늘 봉은 지금 시세로
    return { kind: "1d", points: p, fresh: Date.now() / 1000 - b.at < 12 * 3600 };
  }
  var KIND = { "5m": "5분", "30m": "30분", "1h": "1시간", "1d": "일봉" };
  var ctype = "candle";  // 상세 차트 모양: candle(기본) | line
  try { ctype = localStorage.getItem("dailyGallery.chartType") || "candle"; } catch (e) {}
  var TTL = { "1d": 60 * 1000, "1w": 5 * 60 * 1000, "1m": 5 * 60 * 1000 };
  function showRange(sym, rg) {
    var box = document.getElementById("iv-dtc"); if (!box) return;
    document.querySelectorAll("#iv-dt [data-rg]").forEach(function (b) { b.classList.toggle("on", b.getAttribute("data-rg") === rg); });
    document.querySelectorAll("#iv-dt [data-ct]").forEach(function (b) { b.classList.toggle("on", b.getAttribute("data-ct") === ctype); });
    var info = document.getElementById("iv-rgi"), kd = document.getElementById("iv-rgk");
    var q = Q(sym), want = rg + "|" + ctype;
    var still = function () { var e = document.getElementById("iv-dtc"); return e && e.getAttribute("data-want") === want; };
    box.setAttribute("data-want", want);
    var dayLine = function (note) {
      box.innerHTML = bigChart(sym, 720, 240); info.innerHTML = note || "";
      if (kd) kd.textContent = q && q.sk === "d" ? "최근 20거래일 (일별)" : "오늘 일중 (5분 선)";
    };
    if (rg === "1d" && ctype === "line") { dayLine(); return; }
    var label = rg === "1d" ? "오늘" : rg === "1w" ? "최근 1주" : "최근 1달";
    var draw = function (ch) {
      if (!still()) return;  // 그 사이 닫거나 바꿈
      var p = ch.points || [], ok = p.length >= 2;
      if (rg === "1d" && !ok) { dayLine('<span class="mt">캔들 자료가 없어 선으로 보여 줘요</span>'); return; }
      box.innerHTML = ctype === "candle" ? candleChart(sym, ch, 720, 240, rg === "1d" && q ? q.pc : null) : periodChart(sym, ch, 720, 240);
      if (rg === "1d") { info.innerHTML = ""; }
      else {
        var a = ok ? p[0][1] : null, b = ok ? p[p.length - 1][p[p.length - 1].length - 1] : null, r = ok && a ? (b - a) / Math.abs(a) * 100 : null;
        var rs = isYield(sym) && ok ? ((b - a) * 100 >= 0 ? "+" : "−") + Math.abs((b - a) * 100).toFixed(1) + "bp" : pct(r);
        info.innerHTML = ok ? label + ' <b class="' + cls(r) + '">' + rs + "</b>" + (ch.stale ? " · 지난 자료" : "") : "";
      }
      if (kd) kd.textContent = label + " (" + (KIND[ch.kind] || ch.kind) + (ctype === "candle" ? " 캔들" : "") + ")";
    };
    var key = sym + "|" + rg, mem = chartMem[key];
    if (mem && Date.now() - mem.got < TTL[rg]) { draw(mem.ch); return; }
    if (rg === "1m") {
      box.innerHTML = '<p class="rgw">차트 여는 중…</p>'; info.textContent = "";
      loadBars(function () {
        if (!still()) return;
        var b = monthBars(sym);
        if (b) draw(b);
        if (!b || (native && !b.fresh)) ask(!!b);
      });
      return;
    }
    ask();
    function ask(quiet) {
    if (!native) { if (rg === "1d") dayLine('<span class="mt">캔들은 앱에서만 받아 와요</span>'); else { box.innerHTML = '<p class="rgw">기간 차트는 앱에서만 받아 와요</p>'; info.textContent = ""; } return; }
    var wait = label + (ctype === "candle" ? " 캔들" : " 차트") + " 받아 오는 중…" + (loading ? " (시세 갱신이 끝나면 이어서)" : "");
    if (rg === "1d") dayLine('<span class="mt">' + wait + "</span>");  // 받는 동안 선 차트
    else if (!quiet) { box.innerHTML = '<p class="rgw">' + wait + "</p>"; info.textContent = ""; }
    post({ op: "chart", symbol: sym, range: rg }, function (res) {
      if (res && res.ok && res.chart) { chartMem[key] = { got: Date.now(), ch: res.chart }; draw(res.chart); return; }
      if (!still() || quiet) return;
      if (rg === "1d") { dayLine('<span class="mt">캔들 자료가 없어 선으로 보여 줘요</span>'); return; }
      box.innerHTML = '<p class="rgw">' + esc((res && res.error) || "차트를 받지 못했어요") + "</p>";
    });
    }
  }
  function closeDetail() { var d = document.getElementById("iv-dt"); if (d) d.remove(); }
  function openDetail(sym) {
    var q = Q(sym); if (!q) { toast("아직 받은 시세가 없어요 · " + esc(sym)); return; }
    closeDetail();
    var w = inWatch(sym), m = mul(sym), y = isYield(sym), d = decOf(sym, q.p * m);
    var kr = /\.(KS|KQ)$/.test(sym);
    var coin = /^KRW-/.test(sym), fut = /^(K[FN]-|UST\dY)/.test(sym);
    var link = kr ? "https://finance.naver.com/item/main.naver?code=" + sym.slice(0, 6) : coin ? "https://upbit.com/exchange?code=CRIX.UPBIT." + sym : "https://finance.yahoo.com/quote/" + encodeURIComponent(sym);
    var f = function (v) { return v == null ? "—" : y ? v.toFixed(3) + "%" : fmt(v * m, d); };
    var el = document.createElement("div"); el.id = "iv-dt";
    el.innerHTML = '<div class="dtb" role="dialog" aria-modal="true"><h3>' + esc(nm(sym)) + " <small>" + esc(sym) + (q.ex ? " · " + esc(q.ex) : "") + '</small><button data-x aria-label="닫기">✕</button></h3><div class="in">' +
      '<div><span class="px">' + f(q.p) + '</span><span class="cg ' + cls(q.ch) + '">' + (y ? bp(sym) : chg(sym)) + " " + pct(q.chp) + "</span></div>" +
      '<div class="rg"><span class="seg">' + [["1d", "1일"], ["1w", "1주"], ["1m", "1달"]].map(function (o) {
        return '<button data-rg="' + o[0] + '" class="' + (o[0] === "1d" ? "on" : "") + '">' + o[1] + "</button>"; }).join("") +
      '</span><span class="seg">' + [["candle", "캔들"], ["line", "선"]].map(function (o) {
        return '<button data-ct="' + o[0] + '" class="' + (o[0] === ctype ? "on" : "") + '">' + o[1] + "</button>"; }).join("") +
      '</span><span class="rgi" id="iv-rgi"></span>' + (window.GalleryIdeas ? '<button type="button" class="idb" data-idea title="보고 있는 차트를 이미지로 담고 생각을 적어요">＋ 아이디어</button>' : "") + '</div><div id="iv-dtc">' + bigChart(sym, 720, 240) + "</div>" +
      "<dl>" + [[q.bn ? "주간 종가" : "전일 종가", f(q.pc)], ["고가", f(q.hi)], ["저가", f(q.lo)], ["거래량", vol(q.vol)], ["52주 최고", f(q.h52)], ["52주 최저", f(q.l52)], ["상태", lightText(q.st)],
        ["기준 시각", kst(q.t, true) + (q.stale ? " (지난 값)" : "")], ["출처", q.src === "kis" ? "한국투자증권" : q.src === "upbit" ? "업비트" : q.src === "ust" ? "미국 재무부 (" + (q.asof || "") + ")" : "Yahoo Finance"],
        ["차트", q.sk === "d" ? "최근 20거래일 (일별)" : "오늘 일중 (5분)"]].map(function (x) { return "<div><dt>" + x[0] + "</dt><dd" + (x[0] === "차트" ? ' id="iv-rgk"' : "") + ">" + esc(x[1]) + "</dd></div>"; }).join("") + "</dl>" + (window.GalleryIdeas ? window.GalleryIdeas.box(sym) : "") + (window.SigView ? window.SigView.detail(M.signals, sym, sigKit) : "") + (window.AlertView && !fut ? window.AlertView.detail(sym) : "") + (window.FlowView ? window.FlowView.detail(M.flow, sym) : "") + (window.MentionView ? window.MentionView.detail(sym) : "") + (window.CompanyView ? window.CompanyView.detail(sym) : "") +
      '<div class="act">' + (fut ? "" : '<button data-tw class="' + (w ? "on" : "") + '">' + (w ? "★ 관심종목 (빼기)" : "☆ 관심종목에 넣기") + "</button>" +
      '<a href="' + esc(link) + '" target="_blank" rel="noopener">' + (kr ? "네이버 증권 ↗" : coin ? "업비트 ↗" : "Yahoo Finance ↗") + "</a>") + '<span class="hint">Esc 닫기 · 통화 ' + esc(q.cur || "") + "</span></div></div></div>";
    document.body.appendChild(el);
    showRange(sym, "1d");  // 기본: 오늘 캔들
    el.addEventListener("click", function (e) {
      if (e.target === el || e.target.closest("[data-x]")) { closeDetail(); return; }
      if (e.target.closest("[data-idea]")) {
        var on1 = el.querySelector("[data-rg].on"), g = el.querySelector("#iv-dtc svg"), now = Q(sym) || q;
        window.GalleryIdeas.add({ sym: sym, name: nm(sym), view: (on1 ? on1.textContent : "1일") + (ctype === "candle" ? " 캔들" : " 선"), svg: g && g.childElementCount > 1 ? g : null,
          sub: f(now.p) + "  " + pct(now.chp) + "  ·  " + kst(now.t, true) + " 시세" });
        return;
      }
      var rb = e.target.closest("[data-rg]");
      if (rb) { showRange(sym, rb.getAttribute("data-rg")); return; }
      var cb = e.target.closest("[data-ct]");
      if (cb) {
        ctype = cb.getAttribute("data-ct"); try { localStorage.setItem("dailyGallery.chartType", ctype); } catch (er) {}
        var on = el.querySelector("[data-rg].on"); showRange(sym, on ? on.getAttribute("data-rg") : "1d"); return;
      }
      if (e.target.closest("[data-tw]")) {
        closeDetail();
        if (w) removeWatch(w, sym); else addWatch(marketOf(sym), sym + " " + (NAME[sym] || ""));
      }
    });
  }

  // ---------------------------------------------------------------- 입력
  function runCommand(raw) {
    var t = String(raw || "").trim(); if (!t) return;
    if (/^[1-9]$/.test(t)) { location.hash = "invest/" + SUBS[+t - 1][0]; return; }
    if (/^(r|refresh|새로고침)$/i.test(t)) { refresh(true); return; }
    var sym = t.split(/\s+/)[0].toUpperCase();
    var cands = /^\d{6}$/.test(sym) ? [sym + ".KS", sym + ".KQ"] : [sym];
    for (var i = 0; i < cands.length; i++) if (Q(cands[i])) { openDetail(cands[i]); return; }
    // 이름으로 찾기 (예: 삼성전자, 엔비디아, 비트코인)
    var hit = Object.keys(NAME).filter(function (s) { return NAME[s] === t || NAME[s].indexOf(t) === 0; })[0];
    if (hit && Q(hit)) { openDetail(hit); return; }
    var nh = window.MARKET_NAMES ? searchNames(t, cur === "all" ? "" : cur)[0] : null;
    if (nh) { if (Q(nh[1])) openDetail(nh[1]); else addWatch(nh[2], nh[1] + " " + nh[0]); return; }
    var mk = /^\d{6}$/.test(sym) ? "kr" : cur === "all" ? marketOf(sym) : cur;
    addWatch(mk, t);
  }
  document.addEventListener("click", function (e) {
    if (!onTab()) return;
    var t = e.target;
    if (t.closest("#iv [data-rf]")) { refresh(true); return; }
    // 부동산
    var rvb = t.closest("#iv [data-re-view]");
    if (rvb) { reView = rvb.getAttribute("data-re-view"); try { localStorage.setItem("dailyGallery.reView", reView); } catch (er) {} render(); return; }
    var cmb = t.closest("#iv [data-re-cmp]");
    if (cmb) { reCmp = cmb.getAttribute("data-re-cmp"); try { localStorage.setItem("dailyGallery.reCmp", reCmp); } catch (er) {} render(); return; }
    var pyb = t.closest("#iv [data-re-py]");
    if (pyb) { rePy = +pyb.getAttribute("data-re-py"); try { localStorage.setItem("dailyGallery.rePy", rePy); } catch (er) {} render(); return; }
    if (t.closest("#iv [data-re-refresh]")) { if (!reLoading) reCall({ sub: "refresh" }); return; }
    // 빼기는 두 번 눌러 확인 (앱 화면에서는 confirm() 창이 뜨지 않고 늘 '취소'가 돼서)
    var rd = t.closest("#iv [data-re-reg-del]");
    if (rd) {
      var lc = rd.getAttribute("data-re-reg-del");
      if (reArm !== "reg:" + lc) { reArm = "reg:" + lc; render(); toast(esc(sigName(lc)) + " — 한 번 더 누르면 빼요 (그 지역 관심단지도 함께)"); setTimeout(function () { if (reArm === "reg:" + lc) { reArm = ""; render(); } }, 4000); return; }
      reArm = "";
      RE.watch.regions = RE.watch.regions.filter(function (x) { return x !== lc; });
      RE.watch.complexes = RE.watch.complexes.filter(function (x) { return x.lawd !== lc; });
      RE.complexes = (RE.complexes || []).filter(function (x) { return x.lawd !== lc; });
      RE.regions = (RE.regions || []).filter(function (x) { return x.lawd !== lc; });
      render();
      reCall({ sub: "region-remove", lawd: lc }, function (res) { toast(res && res.ok ? esc(sigName(lc)) + "을(를) 뺐어요" : "빼지 못했어요 · " + esc((res && res.error) || "")); }, true);
      return;
    }
    var rs = t.closest("#iv [data-re-sel]");
    if (rs) { reSel = rs.getAttribute("data-re-sel"); render(); return; }
    var cd = t.closest("#iv [data-re-cx-del]");
    if (cd) {
      var ck = cd.getAttribute("data-re-cx-del"), cp = ck.split("|");
      if (reArm !== "cx:" + ck) { reArm = "cx:" + ck; render(); setTimeout(function () { if (reArm === "cx:" + ck) { reArm = ""; render(); } }, 4000); return; }
      reArm = "";
      var gone = (RE.complexes || []).filter(function (x) { return x.lawd === cp[0] && (x.seq || x.name) === cp[1]; })[0];
      RE.complexes = (RE.complexes || []).filter(function (x) { return x !== gone; });  // 바로 화면에서 빼고, 저장은 뒤에서
      render();
      reCall({ sub: "complex-remove", lawd: cp[0], seq: cp[1], name: cp[1] }, function (res) {
        toast(res && res.ok ? esc(gone ? gone.name : "단지") + "을(를) 관심단지에서 뺐어요" : "빼지 못했어요 · " + esc((res && res.error) || ""));
      }, true);
      return;
    }
    var ra = t.closest("#iv [data-re-apt]");
    if (ra && !t.closest("#iv a, #iv button, #iv input")) { reDetail(ra.getAttribute("data-re-apt")); return; }
    var hb = t.closest("#iv [data-hm-by]");
    if (hb && !hb.disabled) { hmBy = hb.getAttribute("data-hm-by"); try { localStorage.setItem("dailyGallery.cryptoHm", hmBy); } catch (e) {} render(); return; }
    var stp = t.closest("#iv [data-info-step]");
    if (stp) { var L = infoList(), j = L.map(function (x) { return x.date; }).indexOf(infoDate) + +stp.getAttribute("data-info-step"); if (L[j]) setInfoDate(L[j].date); return; }
    if (t.closest("#iv [data-go]")) { var g = document.getElementById("iv-go"); runCommand(g && g.value); if (g) g.value = ""; return; }
    var del = t.closest("#iv [data-del]");
    if (del) { var p = del.getAttribute("data-del").split("|"); removeWatch(p[0], p.slice(1).join("|")); return; }
    var ab = t.closest("#iv [data-addbtn]");
    if (ab) { var inp = ab.parentNode.querySelector("input"); var mk = ab.getAttribute("data-addbtn"); if (inp && inp.value.trim()) { addWatch(mk || marketOf(inp.value.trim().split(/\s+/)[0].toUpperCase()), inp.value); inp.value = ""; } return; }
    if (t.closest("#iv a, #iv button, #iv input")) return;
    var row = t.closest("#iv [data-sym]");
    if (row) openDetail(row.getAttribute("data-sym"));
  });
  document.addEventListener("change", function (e) {
    if (!onTab() || !e.target) return;
    var id = e.target.id, v = e.target.value;
    var lst = id === "iv-re-reg" ? "iv-re-sig" : id === "iv-re-apt" ? "iv-re-apts" : null;
    if (!lst || !v) return;
    var ok = Array.prototype.some.call(document.querySelectorAll("#" + lst + " option"), function (o) { return o.value === v; });
    if (!ok) return;  // 목록에서 고른 것만 바로 넣음 (직접 친 건 Enter로)
    e.target.value = "";
    if (id === "iv-re-reg") reAddRegion(v); else reAddApt(v);
  });
  document.addEventListener("keydown", function (e) {
    if (!onTab()) return;
    var tg = e.target, typing = tg && (tg.tagName === "INPUT" || tg.tagName === "TEXTAREA" || tg.isContentEditable);
    if (e.key === "Escape" && document.getElementById("iv-dt")) { closeDetail(); return; }
    if (typing && sugFor === tg && document.getElementById("iv-sug")) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); moveSug(e.key === "ArrowDown" ? 1 : -1); return; }
      if (e.key === "Escape") { closeSug(); return; }
      if (e.key === "Enter" && sugItems.length && !e.isComposing) { e.preventDefault(); pickSug(sugIdx); return; }
    }
    if (typing) {
      if (e.isComposing) return;
      if (e.key === "Enter" && tg.id === "iv-go") { e.preventDefault(); runCommand(tg.value); tg.value = ""; }
      else if (e.key === "Enter" && tg.id === "iv-re-reg") { e.preventDefault(); reAddRegion(tg.value); tg.value = ""; }
      else if (e.key === "Enter" && tg.id === "iv-re-apt") { e.preventDefault(); reAddApt(tg.value); tg.value = ""; }
      else if (e.key === "Enter" && tg.hasAttribute("data-add")) { e.preventDefault(); var v = tg.value.trim(); if (v) { var mk = tg.getAttribute("data-add") || marketOf(v.split(/\s+/)[0].toUpperCase()); addWatch(mk, v); tg.value = ""; } }
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey || document.getElementById("nm")) return;
    if (/^[1-9]$/.test(e.key)) { e.preventDefault(); location.hash = "invest/" + SUBS[+e.key - 1][0]; }
    else if (e.key === "r" || e.key === "R" || e.key === "ㄱ") { e.preventDefault(); if (cur === "re" && reView !== "move") { if (!reLoading) reCall({ sub: "refresh" }); } else if (cur === "eco") ecoCall("refresh"); else refresh(true); }
    else if (e.key === "/") { e.preventDefault(); var g = document.getElementById("iv-go"); if (g) g.focus(); }
  });

  // 1초마다: 시계·카운트다운, 1분이 지났으면 새로 받기 (투자 탭을 보고 있을 때만)
  setInterval(function () {
    var bg = native && background();
    if (!onTab() && !bg) return;  // 관리 탭에서 '안 볼 때도 갱신'을 켜면 다른 탭에서도 받는다
    var c = document.getElementById("iv-clock"); if (c) c.innerHTML = clockHtml();
    var el = document.getElementById("iv-cd"); if (el) el.textContent = loading ? "받는 중" : cd(Math.max(0, lastFetch() + periodMs() - Date.now()));
    if ((document.visibilityState === "hidden" && !bg) || loading) return;
    if (native) { if (Date.now() - lastFetch() >= periodMs() && Date.now() - lastTry >= 20000) refresh(false); }
    else if (Date.now() - lastTry >= periodMs()) reloadFile();
  }, 1000);

  window.renderInvest = function (sub, extra) {
    setK();
    if (sub && SUBS.some(function (s) { return s[0] === sub; })) cur = sub;
    if (cur === "all" && extra && /^\d{4}-\d{2}-\d{2}$/.test(extra)) {
      infoDate = extra;
      setTimeout(function () { var el = document.getElementById("iv-info"); if (el) el.scrollIntoView({ block: "start" }); }, 30);
    }
    try { localStorage.setItem(LS_SUB, cur); } catch (e) {}
    render();
    if (cur === "re" && !reLoading && Date.now() - reTried > 60000) reLoad();
    if (cur === "pf" && window.PerfView) window.PerfView.enter();
    if (cur === "eco" && !ecoBusy && Date.now() - ecoTried > 60000) ecoLoad();
    if (native && !loading && Date.now() - lastFetch() >= periodMs() && Date.now() - lastTry >= 15000) refresh(false);
    if (!native && !lastTry) lastTry = Date.now();
  };
  window.InvestKit = { deals: function () { return (RE && RE.complexes) || []; }, pyeong: pyeong, esc: esc, cls: cls, pct: pct, panel: panel, toast: toast, native: native, num: sigKit.num, mul: mul, nm: nm, quote: Q, inWatch: inWatch, render: function () { if (onTab()) render(); }, K: function () { return K; },
    /** 어느 탭에서든 종목 창을 연다 */
    open: function (sym) {
      if (onTab()) { openDetail(sym); return; }
      window.addEventListener("hashchange", function () { openDetail(sym); }, { once: true });
      location.hash = "invest/" + marketOf(sym);
    } };
  window.leaveInvest = function () { closeDetail(); closeSug(); };

  setData(window.MARKET);
})();
