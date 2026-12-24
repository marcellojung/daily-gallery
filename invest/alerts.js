/* 투자 탭 '가격 알림' — 관심종목의 목표가·매수 희망가·손절가 (scripts/pricealert.py). 알려 주기만 하고 주문은 하지 않는다.
 * 요청: {action:"admin", payload:{op:"alert", sub:"save"|"test"}} → 시세 갱신을 기다리지 않는 줄
 * 값은 받은 시세 단위로 저장하고(엔화는 1엔), 화면에서는 보이는 단위(100엔)로 바꿔 보여 준다.
 */
(function () {
  "use strict";
  var KIT = window.InvestKit, esc = KIT.esc;
  var KINDS = [["target", "목표가", "이상"], ["buy", "매수 희망가", "이하"], ["stop", "손절가", "이하"]];
  var A = window.PRICE_ALERTS || { rules: [] }, busy = false;

  // 앱과 주고받기: 번호 70만 번대 (80만 = 내 성과, 90만 = 뉴스 스탠드)
  var N = 700000, pend = {}, prev = window.onAdminData;
  window.onAdminData = function (r, res) {
    if (!(r > 700000 && r < 800000)) { if (prev) prev(r, res); return; }
    var cb = pend[r]; delete pend[r]; if (cb) cb(res || { ok: false });
  };
  function call(body, cb) {
    var r = ++N; body.op = body.op || "alert"; pend[r] = cb;
    window.webkit.messageHandlers.gallery.postMessage({ action: "admin", req: r, payload: body });
    setTimeout(function () { if (pend[r]) { delete pend[r]; cb({ ok: false, error: "앱이 답하지 않아요. 잠시 뒤 다시 해 주세요" }); } }, 60000);
  }

  function rules(sym) { return A.rules.filter(function (r) { return r.s === sym; }); }
  function rule(sym, k) { return rules(sym).filter(function (r) { return r.k === k; })[0]; }
  function label(k) { return KINDS.filter(function (x) { return x[0] === k; })[0]; }
  function when(t) { return +t.slice(5, 7) + "/" + +t.slice(8, 10) + " " + t.slice(11, 16); }
  function gap(r) { var q = KIT.quote(r.s); return q && q.p ? (r.v / q.p - 1) * 100 : null; }
  function plain(sym, v) { return String(+(v * KIT.mul(sym)).toPrecision(12)); }
  function set(a) {
    var had = {}; A.rules.forEach(function (r) { if (r.hit) had[r.s + r.k + r.hit] = 1; });
    var fresh = a.rules.filter(function (r) { return r.hit && !had[r.s + r.k + r.hit]; });
    A = a;
    if (fresh.length) KIT.toast(fresh.map(function (r) { return esc(KIT.nm(r.s) + " " + label(r.k)[1]) + " 도달"; }).join(" · "));
  }

  function badge(sym) {
    var rs = rules(sym); if (!rs.length) return "";
    var hit = rs.filter(function (r) { return r.hit; });
    var tip = rs.map(function (r) { return label(r.k)[1] + " " + KIT.num(sym, r.v) + (r.hit ? " · " + when(r.hit) + " 도달" : ""); }).join("\n");
    return '<span class="sg sm' + (hit.length ? " on" : "") + '" title="' + esc(tip) + '">' + (hit.length ? esc(label(hit[0].k)[1]) + " 도달" : "알림") + "</span>";
  }

  function note() {
    if (!KIT.native) return "가격 알림은 맥 앱에서만 정하고 받을 수 있어요.";
    return (window.SETTINGS || {}).market_background ? "앱이 켜져 있으면 시세를 받을 때마다, 꺼져 있으면 30분마다 확인해요 (맥이 켜져 있을 때)."
      : '투자 탭을 보고 있으면 시세를 받을 때마다, 그 밖에는 <b>30분마다</b> 확인해요 (맥이 켜져 있을 때). 다른 탭을 볼 때도 자주 확인하려면 <a href="#admin">관리 탭</a>에서 \'투자 탭을 안 볼 때도 갱신\'을 켜세요.';
  }

  function panel(c) {
    var rs = A.rules.filter(function (r) { return KIT.inWatch(r.s); }).sort(function (a, b) {
      return (b.hit ? 1 : 0) - (a.hit ? 1 : 0) || (a.hit ? (a.hit < b.hit ? 1 : -1) : Math.abs(gap(a) || 0) - Math.abs(gap(b) || 0));
    });
    var body = rs.length ? '<div class="sgw"><table class="q sgt"><tr><th>종목</th><th class="l">알림</th><th>기준 가격</th><th>지금</th><th>남은 폭</th><th class="l">상태</th></tr>' + rs.map(function (r) {
      var q = KIT.quote(r.s), L = label(r.k);
      return '<tr data-sym="' + esc(r.s) + '"><td class="nmc">' + esc(KIT.nm(r.s)) + '</td><td class="l">' + L[1] + ' <small class="mt">' + L[2] + '</small></td><td class="n">' + KIT.num(r.s, r.v) +
        '</td><td class="n">' + (q && q.p ? KIT.num(r.s, q.p) : "—") + '</td><td class="n">' + (r.hit ? "—" : KIT.pct(gap(r))) + '</td><td class="l">' +
        (r.hit ? '<span class="sg on">도달</span> <small class="mt">' + when(r.hit) + " · " + KIT.num(r.s, r.px) + "</small>" : '<span class="mt">지켜보는 중</span>') + "</td></tr>";
    }).join("") + "</table></div>"
      : '<div class="empty-s">관심종목을 누르면 열리는 창에서 목표가·매수 희망가·손절가를 적어 두세요. 닿으면 맥 알림으로 알려 드려요.</div>';
    return KIT.panel("ALT", "가격 알림", body + '<div class="ivnote" style="padding:8px 10px 0">' + note() + "</div>",
      { cls: c, np: true, ex: KIT.native ? '<button class="al-t" data-al="test">알림 시험</button>' : "" });
  }

  function form(sym) {
    if (!KIT.inWatch(sym)) return '<h4>가격 알림</h4><p class="al-n">관심종목에 넣으면 목표가·매수 희망가·손절가 알림을 걸 수 있어요.</p>';
    var dis = KIT.native ? "" : " disabled";
    return "<h4>가격 알림 <small>닿으면 맥 알림 한 번 · 비워 두면 꺼짐</small></h4>" +
      '<div class="al-f">' + KINDS.map(function (k) {
        var r = rule(sym, k[0]);
        return "<label><span>" + k[1] + " <small>" + k[2] + '</small></span><input data-al-k="' + k[0] + '" inputmode="decimal" autocomplete="off" placeholder="—" value="' + (r ? esc(plain(sym, r.v)) : "") + '"' + dis + ">" +
          "<small>" + (!r ? "&nbsp;" : r.hit ? '<b class="up">' + when(r.hit) + " 도달</b> · <a href=\"#\" data-al=\"rearm\" data-k=\"" + k[0] + '">다시 켜기</a>' : "지금보다 " + KIT.pct(gap(r))) + "</small></label>";
      }).join("") + '<button data-al="save"' + dis + ">저장</button></div>" + '<p class="al-n" id="iv-al-msg">' + note() + "</p>";
  }
  function detail(sym) { return '<div class="sgd" id="iv-al" data-s="' + esc(sym) + '">' + form(sym) + "</div>"; }

  function save(box, only) {
    if (busy || !KIT.native) return;
    var sym = box.getAttribute("data-s"), vals = {}, bad = "";
    box.querySelectorAll("[data-al-k]").forEach(function (i) {
      var k = i.getAttribute("data-al-k"), t = i.value.replace(/[,\s원$]/g, "");
      if (only && k !== only) return;
      if (t && !(+t > 0)) { bad = label(k)[1]; return; }
      var r = rule(sym, k);
      vals[k] = !t ? null : r && t === plain(sym, r.v) ? r.v : +t / KIT.mul(sym);
    });
    var msg = box.querySelector("#iv-al-msg");
    if (bad) { msg.innerHTML = '<b class="up">' + bad + "는 숫자로 적어 주세요</b>"; return; }
    busy = true;
    call({ sub: "save", symbol: sym, values: vals, rearm: !!only }, function (res) {
      busy = false;
      if (!res.ok) { if (msg.isConnected) msg.innerHTML = '<b class="up">' + esc(res.error || "저장하지 못했어요") + "</b>"; else KIT.toast(esc(res.error || "저장하지 못했어요")); return; }
      A = res.alerts;
      if (box.isConnected) box.innerHTML = form(sym);
      KIT.toast(rules(sym).length ? "가격 알림을 저장했어요" : "가격 알림을 껐어요");
      KIT.render();
    });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-al]"); if (!b) return;
    var what = b.getAttribute("data-al"), box = b.closest("#iv-al");
    e.preventDefault();
    if (what === "test") { call({ sub: "test" }, function (res) { KIT.toast(res.ok ? "시험 알림을 보냈어요 · 안 보이면 맥 설정 › 알림 › 스크립트 편집기를 켜 주세요" : esc(res.error || "보내지 못했어요")); }); return; }
    if (box) save(box, what === "rearm" ? b.getAttribute("data-k") : "");
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.isComposing && e.target.matches && e.target.matches("#iv-al [data-al-k]")) { e.preventDefault(); save(e.target.closest("#iv-al")); }
  });
  window.AlertView = { set: set, badge: badge, panel: panel, detail: detail, call: call };
})();
