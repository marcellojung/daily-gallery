/* 투자 탭 '외국인·기관 수급' — 국내 종목과 코스피·코스닥의 투자자별 순매수 (scripts/flow.py). 단위 억원.
 * FlowView.panel(자료, [[종목, 이름]…], 칸): 국내주식 화면 표 · FlowView.detail(자료, 종목): 종목 창
 * 자료 = {종목: [[날짜, 종가, 외국인, 기관, 연기금, 개인, 기타법인]…]} 오래된 것부터 20거래일. 시험은 node invest/flow.test.js */
(function (root) {
  "use strict";
  var F = 2, O = 3, G = 4, P = 5, E = 6;  // 한 줄에서 외국인·기관·연기금·개인·기타법인의 자리
  function sum(rows, i, n) { return rows.slice(-n).reduce(function (a, r) { return a + (r[i] || 0); }, 0); }
  /** 마지막 날까지 며칠째 같은 쪽인지. 순매수면 +, 순매도면 − */
  function streak(rows, i) {
    var last = rows.length ? Math.sign(rows[rows.length - 1][i] || 0) : 0, n = 0;
    if (!last) return 0;
    for (var k = rows.length - 1; k >= 0 && Math.sign(rows[k][i] || 0) === last; k--) n++;
    return n * last;
  }
  /** 억원 → "+5,515억" · "−1.2조" */
  function won(v) {
    if (v == null || isNaN(v)) return "—";
    var a = Math.abs(v), s = v > 0 ? "+" : v < 0 ? "−" : "";
    if (a >= 1e4) return s + (a / 1e4).toFixed(a >= 1e5 ? 0 : 1) + "조";
    if (a > 0 && a < 1) return s + "1억 미만";
    return (Math.round(a) ? s : "") + Math.round(a).toLocaleString("en-US") + "억";
  }
  /** 눈에 띄는 흐름: 외국인과 기관이 5일 합계로 같은 쪽이거나, 어느 한쪽이 나흘 이상 이어지거나, 기타법인(자사주 매입 등)이 20일 동안 가장 크게 움직였을 때 */
  function notes(rows) {
    var out = [], f5 = sum(rows, F, 5), o5 = sum(rows, O, 5);
    if (rows.length >= 5 && f5 > 0 && o5 > 0) out.push({ t: "둘 다 5일 순매수", on: true });
    if (rows.length >= 5 && f5 < 0 && o5 < 0) out.push({ t: "둘 다 5일 순매도" });
    [[F, "외국인"], [O, "기관"]].forEach(function (x) {
      var n = streak(rows, x[0]);
      if (Math.abs(n) >= 4) out.push({ t: x[1] + " " + Math.abs(n) + "일째 " + (n > 0 ? "순매수" : "순매도") });
    });
    var e20 = sum(rows, E, 20), most = Math.max.apply(null, [F, O, P].map(function (k) { return Math.abs(sum(rows, k, 20)); }));
    if (Math.abs(e20) > most) out.push({ t: "기타법인 20일 " + won(e20), tip: "회사가 자사주를 사거나 팔 때, 또는 다른 회사가 지분을 사고팔 때 크게 움직여요" });
    return out;
  }
  var API = { sum: sum, streak: streak, won: won, notes: notes };
  if (typeof module !== "undefined" && module.exports) { module.exports = API; return; }

  // ---------------------------------------------------------------- 화면
  var KIT = root.InvestKit, esc = KIT.esc, mem = {};
  function md(d) { return +d.slice(4, 6) + "/" + +d.slice(6, 8); }
  function cell(v, bold) { return '<td class="n ' + KIT.cls(v) + '">' + (bold ? "<b>" + won(v) + "</b>" : won(v)) + "</td>"; }

  function panel(data, list, c) {
    var opt = { cls: c, np: true, ex: "한국투자증권 · 장이 끝난 뒤 갱신" };
    if (!data) return "";
    var all = [["^KS11", "코스피 전체"], ["^KQ11", "코스닥 전체"]].concat(list), days = all.map(function (w) { var r = data[w[0]]; return r ? r[r.length - 1][0] : ""; }).sort(), last = days[days.length - 1];
    if (!last) return KIT.panel("FLOW", "외국인·기관 수급", '<div class="empty-s">아직 받은 자료가 없어요. 한국투자증권 키가 있으면 다음 갱신 때 받아요.</div>', opt);
    var body = '<div class="sgw"><table class="q sgt fl-t"><tr><th rowspan="2">종목</th><th colspan="3">외국인</th><th colspan="3">기관</th><th rowspan="2" class="l">눈에 띄는 흐름</th></tr><tr>' +
      ["", ""].map(function () { return "<th>" + md(last) + "</th><th>5일</th><th>20일</th>"; }).join("") + "</tr>" +
      all.map(function (w, i) {
        var r = data[w[0]], h = '<tr data-sym="' + esc(w[0]) + '"' + (i === 1 ? ' class="fl-m"' : "") + '><td class="nmc">' + esc(w[1]) + "</td>";
        if (!r) return h + '<td class="l mt" colspan="7">아직 받지 못했어요</td></tr>';
        var z = r[r.length - 1], old = z[0] !== last ? ' <small class="mt">' + md(z[0]) + "까지</small>" : "";
        return h + [F, O].map(function (k) { return cell(z[k]) + cell(sum(r, k, 5)) + cell(sum(r, k, 20), true); }).join("") +
          '<td class="l">' + (notes(r).map(function (n) { return '<span class="sg' + (n.on ? " on" : "") + '"' + (n.tip ? ' title="' + n.tip + '"' : "") + ">" + n.t + "</span>"; }).join(" ") || '<span class="mt">—</span>') + old + "</td></tr>";
      }).join("") + "</table></div>" +
      '<div class="ivnote" style="padding:8px 10px 0">산 금액에서 판 금액을 뺀 값이에요. 기관에는 연기금이 들어 있고, 회사의 자사주 매입은 기타법인에 잡혀요. 종목을 누르면 날짜별로 볼 수 있어요.</div>';
    return KIT.panel("FLOW", "외국인·기관 수급", body, opt);
  }

  var W = 300, H = 34;
  function bars(rows, k, mx) {  // 0을 가운데 두고 산 날은 위로, 판 날은 아래로. 세 줄이 같은 눈금
    var step = W / rows.length, mid = H / 2;
    return '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" aria-hidden="true"><line x1="0" x2="' + W + '" y1="' + mid + '" y2="' + mid + '"/>' + rows.map(function (r, i) {
      var h = Math.max(Math.abs(r[k] || 0) / mx * (mid - 1), r[k] ? .7 : 0);
      return '<rect class="' + KIT.cls(r[k]) + '" x="' + (i * step + 1.5).toFixed(1) + '" width="' + (step - 3).toFixed(1) + '" y="' + (r[k] > 0 ? mid - h : mid).toFixed(1) + '" height="' + h.toFixed(1) + '"/>' +
        '<rect class="hit" data-fl-i="' + i + '" x="' + (i * step).toFixed(1) + '" width="' + step.toFixed(1) + '" y="0" height="' + H + '"/>';
    }).join("") + "</svg>";
  }
  function dayText(r) {
    return "<b>" + md(r[0]) + "</b> · 종가 " + (r[1] == null ? "—" : r[1].toLocaleString("en-US")) + " · 외국인 " + won(r[F]) + " · 기관 " + won(r[O]) + " (연기금 " + won(r[G]) + ") · 개인 " + won(r[P]) + " · 기타법인 " + won(r[E]);
  }
  function body(sym, rows, err, wait) {
    var h = "<h4>외국인·기관 수급 <small>" + (rows && rows.length ? "최근 " + rows.length + "거래일 · " + md(rows[rows.length - 1][0]) + "까지" : "") + "</small></h4>";
    if (!rows || !rows.length) return h + '<p class="al-n">' + (wait ? "받아 오는 중…" : esc(err || "맥 앱에서만 받아 와요.")) + "</p>";
    var who = [["외국인", F], ["기관", O], ["개인", P], ["기타법인", E]];
    var mx = Math.max.apply(null, who.map(function (w) { return Math.max.apply(null, rows.map(function (r) { return Math.abs(r[w[1]] || 0); })); }).concat([1]));
    return h + '<div class="sgw"><table class="co-t fl-d"><tr><th></th><th>' + md(rows[rows.length - 1][0]) + "</th><th>5일</th><th>" + rows.length + '일</th><th class="fl-b">날짜별 · 위로 순매수, 아래로 순매도 (같은 눈금)</th></tr>' +
      who.map(function (w) {
        return "<tr><td>" + w[0] + "</td>" + [1, 5, rows.length].map(function (n) { var v = sum(rows, w[1], n); return '<td><span class="' + KIT.cls(v) + '">' + won(v) + "</span></td>"; }).join("") + '<td class="fl-b">' + bars(rows, w[1], mx) + "</td></tr>";
      }).join("") + '</table></div><p class="al-n" id="iv-fl-day">' + dayText(rows[rows.length - 1]) + "</p>" + '<p class="al-n">회사의 자사주 매입은 기타법인에 잡혀요.</p>' + (err ? '<p class="al-n"><b class="up">' + esc(err) + "</b></p>" : "");
  }
  function show(sym, rows, err) {
    var box = document.getElementById("iv-fl");
    if (box && box.getAttribute("data-s") === sym) { box.innerHTML = body(sym, rows, err); box._rows = rows; }
  }
  function detail(data, sym) {
    if (!/^\d{5}[0-9A-Z]\.(KS|KQ)$/.test(sym) && !/^\^K[SQ]11$/.test(sym)) return "";
    var rows = (data || {})[sym] || mem[sym], ask = !rows && KIT.native && sym[0] !== "^";
    if (!rows && sym[0] === "^") return "";
    setTimeout(function () {
      var box = document.getElementById("iv-fl"); if (box) box._rows = rows;
      if (ask) root.AlertView.call({ op: "flow", symbol: sym }, function (res) {
        if (res.ok && res.flow.length && !res.err) mem[sym] = res.flow;
        show(sym, res.flow || [], res.err || res.error || (res.flow && res.flow.length ? "" : "수급 자료가 없는 종목이에요."));
      });
    }, 0);
    return '<div class="sgd" id="iv-fl" data-s="' + esc(sym) + '">' + body(sym, rows, "", ask) + "</div>";
  }
  document.addEventListener("mouseover", function (e) {
    var box = e.target.closest && e.target.closest("#iv-fl"); if (!box || !box._rows || !box._rows.length) return;
    var i = e.target.getAttribute("data-fl-i"), n = box._rows.length, at = i == null ? n - 1 : +i;
    document.getElementById("iv-fl-day").innerHTML = dayText(box._rows[at]);
    box.querySelectorAll(".hit").forEach(function (x) { x.classList.toggle("on", i != null && x.getAttribute("data-fl-i") === i); });
  });
  API.panel = panel; API.detail = detail; root.FlowView = API;
})(typeof window !== "undefined" ? window : globalThis);
