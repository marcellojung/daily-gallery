/* 투자 탭 '가격 알림' — 관심종목의 목표가·매수 희망가·손절가 (scripts/pricealert.py). 알려 주기만 하고 주문은 하지 않는다.
 * 요청: {action:"admin", payload:{op:"alert", sub:"save"|"test"|"tg-token"|"tg-link"|"tg-off"}} → 시세 갱신을 기다리지 않는 줄
 * 종류마다 값을 MAX개까지 둔다. 텔레그램 토큰은 넣을 때 한 번 앱으로 보낼 뿐, 앱이 화면으로 돌려주지 않는다 (scripts/telegram.py)
 * 값은 받은 시세 단위로 저장하고(엔화는 1엔), 화면에서는 보이는 단위(100엔)로 바꿔 보여 준다.
 */
(function () {
  "use strict";
  var KIT = window.InvestKit, esc = KIT.esc;
  var KINDS = [["target", "목표가", "이상"], ["buy", "매수 희망가", "이하"], ["stop", "손절가", "이하"]];
  var A = window.PRICE_ALERTS || { rules: [] }, busy = false, MAX = 5;
  function tg() { return A.tg || { step: "off" }; }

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
  function label(k) { return KINDS.filter(function (x) { return x[0] === k; })[0]; }
  function when(t) { return +t.slice(5, 7) + "/" + +t.slice(8, 10) + " " + t.slice(11, 16); }
  function gap(r) { var q = KIT.quote(r.s); return q && q.p ? (r.v / q.p - 1) * 100 : null; }
  function plain(sym, v) { return String(+(v * KIT.mul(sym)).toPrecision(12)); }
  function set(a) {
    var had = {}; A.rules.forEach(function (r) { if (r.hit) had[r.s + r.k + r.v + r.hit] = 1; });
    var fresh = a.rules.filter(function (r) { return r.hit && !had[r.s + r.k + r.v + r.hit]; });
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
      : '<div class="empty-s">관심종목을 누르면 열리는 창에서 목표가·매수 희망가·손절가를 추가해 두세요. 닿으면 맥 알림' + (tg().step === "on" ? "과 텔레그램" : "") + '으로 알려 드려요.</div>';
    return KIT.panel("ALT", "가격 알림", body + (KIT.native ? '<div class="al-g">' + tgLine() + "</div>" : "") + '<div class="ivnote" style="padding:8px 10px 0">' + note() + "</div>",
      { cls: c, np: true, ex: KIT.native ? '<button class="al-t" data-al="test">알림 시험</button>' : "" });
  }

  // 종목 창: 종류와 가격을 정해 '추가'하면 아래 표에 쌓인다
  var pick = "target";
  function form(sym) {
    if (!KIT.inWatch(sym)) return '<h4>가격 알림</h4><p class="al-n">관심종목에 넣으면 목표가·매수 희망가·손절가 알림을 걸 수 있어요.</p>';
    var q = KIT.quote(sym), n = rules(sym).length;
    return "<h4>가격 알림 <small>" + (n ? n + "개 · " : "") + "닿으면 맥 알림" + (tg().step === "on" ? "과 텔레그램" : "") + " 한 번</small></h4>" +
      (KIT.native ? '<div class="al-a"><span class="seg" role="group" aria-label="알림 종류">' + KINDS.map(function (k) { return '<button type="button" data-al="kind" data-k="' + k[0] + '" aria-pressed="' + (k[0] === pick) + '"' + (k[0] === pick ? ' class="on"' : "") + ">" + k[1] + "</button>"; }).join("") + "</span>" +
        '<input id="iv-al-v" aria-label="알림 받을 가격" inputmode="decimal" autocomplete="off" placeholder="가격' + (q && q.p ? " (지금 " + esc(KIT.num(sym, q.p)) + ")" : "") + '"><button type="button" data-al="add">추가</button></div><p class="al-n" id="iv-al-msg" role="status">' + hint(sym, "") + "</p>" : "") +
      table(sym) + '<p class="al-n">' + note() + "</p>" + (KIT.native ? '<div class="al-g">' + tgLine() + "</div>" : "");
  }
  function read(t) { return t.replace(/[,\s원$]/g, ""); }
  /** 가격 칸 아래 한 줄: 적는 동안 지금 가격에서 얼마나 떨어졌는지 */
  function hint(sym, t) {
    var q = KIT.quote(sym), L = label(pick), v = +read(t) / KIT.mul(sym);
    return v > 0 && q && q.p ? "지금보다 <b>" + KIT.pct((v / q.p - 1) * 100) + "</b> · 이 가격 " + L[2] + "이면 알려요" : L[1] + "는 적은 가격 " + L[2] + "이면 알려요. 종류마다 " + MAX + "개까지 둘 수 있어요";
  }
  /** 등록한 알림. 높은 가격부터 놓고 사이에 지금 가격을 끼워 넣어, 위아래로 얼마나 남았는지 보이게 */
  function table(sym) {
    var l = rules(sym).sort(function (a, b) { return b.v - a.v; }), q = KIT.quote(sym), px = q && q.p, put = !px;
    if (!l.length) return '<p class="al-e">아직 등록한 알림이 없어요.</p>';
    var now = '<tr class="al-now"><td>지금</td><td>' + (px ? KIT.num(sym, px) : "") + '</td><td></td><td class="l"></td><td></td></tr>';
    return '<div class="sgw"><table class="q al-t2"><thead><tr><th>알림</th><th>가격</th><th>남은 폭</th><th class="l">상태</th><th><span class="al-h">지우기</span></th></tr></thead><tbody>' + l.map(function (r) {
      var L = label(r.k), at = ' data-k="' + r.k + '" data-v="' + r.v + '"', top = put || r.v > px ? "" : now;
      if (top) put = true;
      return top + "<tr><td>" + L[1] + " <small>" + L[2] + "</small></td><td><b>" + KIT.num(sym, r.v) + "</b></td><td>" + (r.hit ? "—" : KIT.pct(gap(r))) + '</td><td class="l">' +
        (r.hit ? '<span class="sg on">도달</span> <small>' + when(r.hit) + "</small>" + (KIT.native ? ' <a href="#" data-al="rearm"' + at + ">다시 켜기</a>" : "") : "<small>지켜보는 중</small>") + "</td><td>" +
        (KIT.native ? '<button type="button" data-al="del"' + at + ' title="이 알림 지우기" aria-label="' + L[1] + " " + KIT.num(sym, r.v) + ' 알림 지우기">✕</button>' : "") + "</td></tr>";
    }).join("") + (put ? "" : now) + "</tbody></table></div>";
  }
  function detail(sym) { return '<div class="sgd" id="iv-al" data-s="' + esc(sym) + '">' + form(sym) + "</div>"; }

  /** what = add(적은 값 더하기) | del(빼기) | rearm(울린 값 다시 켜기). 저장은 그 종류의 값 목록을 통째로 보낸다 (rearm은 그 값만) */
  function save(box, what, k, v) {
    if (busy || !KIT.native) return;
    var sym = box.getAttribute("data-s"), inp = box.querySelector("#iv-al-v"), t = read(inp.value), list = rules(sym).filter(function (r) { return r.k === k; });
    function say(m) { var el = box.querySelector("#iv-al-msg"); if (el && el.isConnected) el.innerHTML = '<b class="up">' + esc(m) + "</b>"; else KIT.toast(esc(m)); }
    if (what === "add") {
      if (!(+t > 0)) { say(t ? "가격은 숫자로 적어 주세요" : "가격을 적어 주세요"); inp.focus(); return; }
      if (list.some(function (r) { return +t === +plain(sym, r.v); })) { say("이미 등록한 " + label(k)[1] + "예요"); inp.select(); return; }
      v = +t / KIT.mul(sym);
    }
    var vals = list.map(function (r) { return r.v; }).filter(function (x) { return what !== "del" || x !== v; }), body = {};
    body[k] = what === "rearm" ? [v] : what === "add" ? vals.concat(v) : vals;
    busy = true;
    call({ sub: "save", symbol: sym, values: body, rearm: what === "rearm" }, function (res) {
      busy = false;
      if (!res.ok) { say(res.error || "저장하지 못했어요"); return; }
      A = res.alerts;
      if (box.isConnected) {
        var typed = what === "add" ? "" : inp.value;
        box.innerHTML = form(sym);
        inp = box.querySelector("#iv-al-v"); inp.value = typed; if (typed) box.querySelector("#iv-al-msg").innerHTML = hint(sym, typed);
        if (what === "add") inp.focus();
      }
      KIT.toast(esc(label(k)[1] + " " + KIT.num(sym, v)) + (what === "add" ? " 알림을 추가했어요" : what === "del" ? " 알림을 지웠어요" : " 알림을 다시 켰어요"));
      KIT.render();
    });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-al]"); if (!b) return;
    var what = b.getAttribute("data-al"), box = b.closest("#iv-al");
    e.preventDefault();
    if (what === "test") { call({ sub: "test" }, function (res) { if (res.alerts) A = res.alerts; KIT.toast(res.ok ? "시험 알림을 보냈어요 · " + (res.how === "script" ? "누르면 앱이 열리게 하려면 맥 설정 › 알림 › 데일리 갤러리에서 알림을 켜 주세요" : "안 보이면 맥 설정 › 알림 › 데일리 갤러리를 확인해 주세요") : esc(res.error || "보내지 못했어요")); tgPaint(); }); return; }
    if (what === "tg") { tgOpen(); return; }
    if (what.indexOf("tg-") === 0) { tgDo(what, b); return; }
    if (!box) return;
    if (what === "kind") {
      pick = b.getAttribute("data-k"); var i = box.querySelector("#iv-al-v");
      box.querySelectorAll('[data-al="kind"]').forEach(function (x) { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
      box.querySelector("#iv-al-msg").innerHTML = hint(box.getAttribute("data-s"), i.value); i.focus(); return;
    }
    save(box, what, what === "add" ? pick : b.getAttribute("data-k"), +b.getAttribute("data-v"));
  });
  document.addEventListener("input", function (e) {
    if (e.target.id === "iv-al-v") { var x = e.target.closest("#iv-al"); x.querySelector("#iv-al-msg").innerHTML = hint(x.getAttribute("data-s"), e.target.value); }
  });

  // ---------------------------------------------------------------- 텔레그램 연결
  function tgLine() {
    var t = tg();
    return t.step === "on" ? "텔레그램 <b>연결됨</b>" + (t.error ? ' <span class="up">⚠ ' + esc(t.error) + "</span>" : "") + ' <a href="#" data-al="tg">관리</a>'
      : "텔레그램 " + (t.step === "link" ? "연결하는 중" : "연결 안 됨") + ' <a href="#" data-al="tg">연결하기</a>';
  }
  function tgHtml() {
    var t = tg(), url = "https://t.me/" + encodeURIComponent(t.bot || "") + (t.step === "link" ? "?start=" + encodeURIComponent(t.code) : "");
    var end = '<p class="al-n" id="iv-tg-msg" role="status"></p>';
    if (t.step === "on") return "<p>가격이 닿으면 <b>@" + esc(t.bot) + "</b> 봇이 " + (t.who ? "<b>" + esc(t.who) + "</b>님에게" : "나에게") + " 알려 드려요.</p>" + (t.error ? '<p class="up">⚠ 마지막으로 보내지 못했어요. ' + esc(t.error) + "</p>" : "") +
      '<div class="act"><button data-al="test">시험 알림 보내기</button><a href="' + esc(url) + '" target="_blank" rel="noopener">봇 대화 열기 ↗</a><button data-al="tg-off">연결 끊기</button></div>' + end;
    if (t.step === "link") return "<ol><li>아래 <b>봇 대화 열기</b>를 눌러 텔레그램에서 <b>시작</b>(START)을 눌러 주세요.<br><small>시작 단추가 안 보이면 봇에게 <code>" + esc(t.code) + "</code> 를 보내도 돼요.</small></li><li>돌아와서 <b>연결 확인</b>을 눌러 주세요.</li></ol>" +
      '<div class="act"><a href="' + esc(url) + '" target="_blank" rel="noopener">봇 대화 열기 ↗</a><button class="on" data-al="tg-link">연결 확인</button><button data-al="tg-off">처음부터</button></div>' + end;
    return '<ol><li>텔레그램에서 <a href="https://t.me/BotFather" target="_blank" rel="noopener">@BotFather ↗</a>를 열어 <code>/newbot</code> 을 보내고, 묻는 대로 이름을 정하면 내 봇이 생겨요. 아이디는 <code>bot</code>으로 끝나야 해요.</li><li>BotFather가 준 토큰을 여기에 붙여 넣어 주세요.</li></ol>' +
      '<div class="al-f"><label><input id="iv-tg-t" type="password" autocomplete="off" spellcheck="false" aria-label="봇 토큰" placeholder="123456789:ABC…"></label><button data-al="tg-token">다음</button></div>' + end +
      '<p class="al-n">토큰은 이 맥에만 저장하고 다시 보여 주지 않아요. 다른 프로그램이 쓰는 봇이 있으면 그것 말고 새로 만들어 주세요.</p>';
  }
  function tgPaint() { var b = document.getElementById("iv-tg"); if (b) b.innerHTML = tgHtml(); document.querySelectorAll(".al-g").forEach(function (x) { x.innerHTML = tgLine(); }); }
  function tgOpen() {
    var old = document.getElementById("iv-dt"); if (old) old.remove();
    var el = document.createElement("div"); el.id = "iv-dt";
    el.innerHTML = '<div class="dtb" role="dialog" aria-modal="true" aria-label="텔레그램 알림"><h3>텔레그램 알림 <button data-x aria-label="닫기">✕</button></h3><div class="in al-tg" id="iv-tg">' + tgHtml() + "</div></div>";
    el.addEventListener("click", function (e) { if (e.target === el || e.target.closest("[data-x]")) el.remove(); });
    document.body.appendChild(el);
    var i = document.getElementById("iv-tg-t"); if (i) i.focus();
  }
  function tgDo(what, b) {
    var i = document.getElementById("iv-tg-t"), msg = document.getElementById("iv-tg-msg"), say = function (t) { if (msg && msg.isConnected) msg.innerHTML = t; };
    if (busy) return;
    if (what === "tg-off" && !b.classList.contains("sure")) { b.classList.add("sure"); b.textContent = "한 번 더 누르면 끊어요"; return; }
    if (what === "tg-token" && !i.value.trim()) { say('<b class="up">토큰을 붙여 넣어 주세요</b>'); i.focus(); return; }
    busy = true; b.disabled = true; say("텔레그램에 묻는 중…");
    call(what === "tg-token" ? { sub: what, token: i.value.trim() } : { sub: what }, function (res) {
      busy = false; b.disabled = false;
      if (res.alerts) A = res.alerts;
      if (!res.ok) { say('<b class="up">' + esc(res.error || "하지 못했어요") + "</b>"); return; }
      tgPaint(); KIT.render();
      if (what === "tg-link") KIT.toast("텔레그램을 연결했어요");
    });
  }
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || e.isComposing || !e.target.matches) return;
    if (e.target.id === "iv-al-v") { e.preventDefault(); save(e.target.closest("#iv-al"), "add", pick); }
    if (e.target.id === "iv-tg-t") { e.preventDefault(); tgDo("tg-token", document.querySelector('[data-al="tg-token"]')); }
  });
  window.AlertView = { set: set, badge: badge, panel: panel, detail: detail, call: call };
})();
